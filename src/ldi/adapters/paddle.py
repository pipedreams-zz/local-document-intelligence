"""Lokales PaddleOCR-VL mit Layout-Erkennung für Labor und Gegenprüfung."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from ldi.adapters.granite import repeated_tail
from ldi.domain import Extraction, Source
from ldi.jobs import NeedsReview


class GenerationGuard:
    """Prüft während der Generierung, nicht erst nach 8192 Ausgabetoken."""

    def __init__(self, tokenizer, prompt_length, seconds=300):
        self.tokenizer = tokenizer
        self.prompt_length = prompt_length
        self.deadline = time.monotonic() + seconds
        self.last_check = 0

    def __deepcopy__(self, memo):
        # Paddle kopiert Kriterien beim Ergänzen des Tokenlimits. Der Tokenizer
        # enthält nicht kopierbare Jinja-Templates; Zustand gehört zu diesem Lauf.
        return self

    def __call__(self, input_ids, scores, **kwargs):
        if time.monotonic() >= self.deadline:
            raise NeedsReview("paddle_block_timeout")
        count = input_ids.shape[-1] - self.prompt_length
        if count - self.last_check >= 32:
            self.last_check = count
            for row in input_ids.tolist():
                tail = row[max(self.prompt_length, len(row) - 1024) :]
                text = self.tokenizer.decode(tail, skip_special_tokens=True)
                if repeated_tail(text):
                    raise NeedsReview("paddle_repetition_loop")
        return False


def model_path(cfg):
    return (
        (cfg.paddle_artifacts or cfg.data_root / "models" / "paddleocr-vl").expanduser().resolve()
    )


def layout_name(version):
    return "PP-DocLayoutV4" if version == "1.8" else "PP-DocLayoutV3"


def availability(cfg):
    root = model_path(cfg)
    name = "PaddleOCR-VL-" + cfg.paddle_model_version
    files = [
        "ldi-model-manifest.json",
        f"{layout_name(cfg.paddle_model_version)}/inference.json",
        f"{layout_name(cfg.paddle_model_version)}/inference.pdiparams",
        f"{layout_name(cfg.paddle_model_version)}/inference.yml",
        f"{name}/config.json",
        f"{name}/inference.yml",
        f"{name}/model.safetensors",
        f"{name}/tokenizer.json",
        f"{name}/preprocessor_config.json",
    ]
    installed = all(importlib.util.find_spec(name) is not None for name in ("paddle", "paddleocr"))
    ready = installed and all((root / name).is_file() for name in files)
    return {
        "ready": ready,
        "message": (
            f"PaddleOCR-VL {cfg.paddle_model_version} mit Layout-Erkennung lokal vorhanden. Laufzeitprüfung beim Start."
            if ready
            else "PaddleOCR ist noch nicht eingerichtet: Laufzeit oder lokale Modelle fehlen; kein automatischer Download."
        ),
    }


class PaddleAdapter:
    def __init__(self, cfg):
        self.cfg = cfg

    def extract(self, path, doc, output):
        if not availability(self.cfg)["ready"]:
            raise NeedsReview("paddle_models_missing")
        payload = {
            "path": str(path),
            "model": str(model_path(self.cfg)),
            "document_id": doc.id,
            "sha256": doc.sha256,
            "generation": doc.generation,
            "lock": str(self.cfg.data_root / "ocr.lock"),
            "timeout": self.cfg.process_timeout,
            "image_ocr": self.cfg.paddle_image_ocr,
            "version": self.cfg.paddle_model_version,
        }
        result = subprocess.run(
            [sys.executable, "-m", "ldi.adapters.paddle", str(output)],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            timeout=self.cfg.process_timeout,
            env={
                **os.environ,
                "HF_HUB_OFFLINE": "1",
                "TRANSFORMERS_OFFLINE": "1",
                "HF_HUB_DISABLE_TELEMETRY": "1",
                "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK": "True",
            },
        )
        if result.returncode:
            if result.returncode == 2 and output.is_file():
                reason = json.loads(output.read_text()).get("reason")
                if reason in {
                    "paddle_block_timeout",
                    "paddle_repetition_loop",
                    "paddle_output_truncated",
                    "paddle_empty_page",
                }:
                    raise NeedsReview(reason)
            raise NeedsReview("paddle_failed_or_incomplete")
        extraction = Extraction.model_validate_json(output.read_text())
        if not extraction.sources or any(
            s.document_id != doc.id or s.sha256 != doc.sha256 or s.generation != doc.generation
            for s in extraction.sources
        ):
            raise NeedsReview("paddle_invalid_sources")
        return extraction


def page_sources(data, document_id, sha256, generation, page):
    """Jeder Text-/Tabellenblock bleibt seiner Originalseite zugeordnet."""
    sources = []
    for index, block in enumerate(data["parsing_res_list"]):
        text = block["block_content"].strip()
        if not text:
            continue
        if repeated_tail(text):
            raise NeedsReview("paddle_repetition_loop")
        element = f"paddle/page/{page}/block/{index}/{block['block_label']}"
        box = block.get("block_bbox")
        bbox = None
        if box is not None and len(box) == 4:
            bbox = dict(
                l=box[0],
                t=box[1],
                r=box[2],
                b=box[3],
                coord_origin="TOPLEFT",
                unit="pixel",
                page_width=data["width"],
                page_height=data["height"],
            )
        sources.append(
            Source(
                id=str(uuid5(NAMESPACE_URL, f"{document_id}:{generation}:{element}")),
                document_id=document_id,
                sha256=sha256,
                generation=generation,
                page=page,
                element=element,
                text=text,
                bbox=bbox,
            )
        )
    if not sources:
        raise NeedsReview("paddle_empty_page")
    return sources


def convert(
    path, model, document_id, sha256, generation, server_url=None, image_ocr=True, version="1.8"
):
    import numpy as np
    import paddle
    import pypdfium2 as pdfium
    from paddleocr import PaddleOCRVL

    if version not in {"1.5", "1.6", "1.8"}:
        raise ValueError("unsupported_paddle_version")
    root = Path(model)
    name = "PaddleOCR-VL-" + version
    backend = (
        {
            "vl_rec_backend": "mlx-vlm-server",
            "vl_rec_server_url": server_url,
            "vl_rec_api_model_name": str(root / name),
        }
        if server_url
        else {"vl_rec_model_dir": str(root / name)}
    )
    pipeline = PaddleOCRVL(
        **backend,
        pipeline_version="v" + version,
        device="cpu",
        layout_detection_model_dir=str(root / layout_name(version)),
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_layout_detection=True,
        use_queues=False,
        use_chart_recognition=False,
        use_seal_recognition=False,
        use_ocr_for_image_block=image_ocr,
        markdown_ignore_labels=[],
    )
    if not server_url:
        # Die gepinnte PaddleX-Version gibt nach dem Decodieren keinen Abbruchgrund
        # mehr aus. Deshalb das Tokenlimit vor dem Verlust dieser Information prüfen.
        from paddlex.inference.models.common.transformers.generation.stopping_criteria import (
            StoppingCriteriaList,
        )

        processor = pipeline.paddlex_pipeline.vl_rec_model.processor
        network = pipeline.paddlex_pipeline.vl_rec_model.infer
        # Der PaddleX-Wrapper verwirft stopping_criteria. Den darunterliegenden
        # Generator der gepinnten Version aufrufen; keine Änderung installierter Dateien.
        generate = super(type(network), network).generate

        def guarded_generate(inputs, **kwargs):
            guard = GenerationGuard(processor.tokenizer, inputs["input_ids"].shape[-1])
            with paddle.no_grad():
                return generate(
                    **inputs,
                    max_new_tokens=kwargs.get("max_new_tokens", 8192),
                    use_cache=kwargs.get("use_cache", True),
                    stopping_criteria=StoppingCriteriaList([guard]),
                )

        network.generate = guarded_generate
        decode = processor.postprocess

        def checked_decode(prediction, **kwargs):
            if prediction[0].shape[-1] >= 8192:
                raise NeedsReview("paddle_output_truncated")
            return decode(prediction, **kwargs)

        processor.postprocess = checked_decode
    sources, markdown, pages = [], [], []
    with closing(pdfium.PdfDocument(path)) as pdf:
        for number in range(len(pdf)):
            with closing(pdf[number]) as page:
                with closing(page.render(scale=min(3, 4096 / max(page.get_size())))) as bitmap:
                    image = bitmap.to_pil().convert("RGB")
                    try:
                        # Paddle erwartet BGR. Seiteneinzelverarbeitung begrenzt den Speicher.
                        results = list(
                            pipeline.predict(
                                np.asarray(image)[:, :, ::-1].copy(),
                                max_new_tokens=8192,
                            )
                        )
                    finally:
                        image.close()
            if len(results) != 1 or "error" in results[0]:
                raise NeedsReview("paddle_invalid_page")
            data = results[0].json["res"]
            page_items = page_sources(data, document_id, sha256, generation, number + 1)
            sources.extend(page_items)
            # Kein pauschales Entfernen von Leerzeichen; Kopf- und Fußzeilen erhalten.
            text = results[0].markdown["markdown_texts"]
            markdown.append(f"## Seite {number + 1}\n\n{text}")
            pages.append({"page": number + 1, "blocks": data["parsing_res_list"]})
    if not sources:
        raise NeedsReview("empty_extraction")
    return Extraction(
        sources=sources,
        markdown="\n\n".join(markdown),
        docling={"engine": "paddleocr-vl-" + version, "pages": pages},
    )


def main():
    import resource
    import socket

    from filelock import FileLock

    from ldi.intake import atomic_write

    # Auch Paddle-eigene Downloadwege sperren, nicht nur Hugging Face.
    def offline(*args, **kwargs):
        raise RuntimeError("Netzwerkzugriffe sind im OCR-Unterprozess deaktiviert")

    payload = json.load(sys.stdin)
    server_url = payload.get("server_url")
    original_connect = socket.socket.connect
    if server_url:
        from urllib.parse import urlsplit

        parsed = urlsplit(server_url)
        if parsed.hostname != "127.0.0.1" or parsed.scheme != "http":
            raise ValueError("Nur lokaler MLX-Testdienst erlaubt")

        def local_connect(sock, address):
            if address != ("127.0.0.1", parsed.port):
                return offline()
            return original_connect(sock, address)

        setattr(socket.socket, "connect", local_connect)
    else:
        setattr(socket.socket, "connect", offline)
    setattr(socket.socket, "connect_ex", offline)
    socket.create_connection = offline
    try:
        lock, timeout = payload.pop("lock"), payload.pop("timeout")
        budget = timeout * max(1, os.cpu_count() or 1)
        resource.setrlimit(resource.RLIMIT_CPU, (budget, budget + 5))
        resource.setrlimit(resource.RLIMIT_FSIZE, (256 * 1024 * 1024, 256 * 1024 * 1024))
        with FileLock(lock, timeout=timeout):
            extraction = convert(**payload)
        atomic_write(Path(sys.argv[1]), extraction.model_dump_json().encode())
    except NeedsReview as error:
        reason = str(error)
        if reason in {
            "paddle_block_timeout",
            "paddle_repetition_loop",
            "paddle_output_truncated",
            "paddle_empty_page",
        }:
            atomic_write(Path(sys.argv[1]), json.dumps({"reason": reason}).encode())
            sys.exit(2)
        sys.exit(1)
    except Exception:
        sys.exit(1)


if __name__ == "__main__":
    main()
