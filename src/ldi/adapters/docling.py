from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from ldi.domain import Extraction, Source
from ldi.jobs import NeedsReview


def convert(
    path,
    document_id,
    sha256,
    generation,
    artifacts,
    languages,
    force=False,
    engine="apple",
    tesseract_languages=None,
):
    # Offline flags must precede imports. Explicit local artifacts prevent implicit setup.
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    if not Path(artifacts).is_dir() or (engine == "apple" and sys.platform != "darwin"):
        raise NeedsReview("macOS_or_models_unavailable")
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import (
        OcrMacOptions,
        OcrMode,
        OcrOptions,
        PdfPipelineOptions,
        TesseractCliOcrOptions,
    )
    from docling.document_converter import DocumentConverter, PdfFormatOption

    ocr: OcrOptions
    if engine == "apple":
        ocr = OcrMacOptions(lang=languages, mode=OcrMode.FULL_PAGE if force else OcrMode.DEFAULT)
    elif engine == "tesseract":
        ocr = TesseractCliOcrOptions(
            lang=tesseract_languages or ["deu", "eng"], mode=OcrMode.FULL_PAGE if force else OcrMode.DEFAULT
        )
    else:
        raise NeedsReview("unsupported_ocr_engine")
    options = PdfPipelineOptions(
        artifacts_path=Path(artifacts),
        enable_remote_services=False,
        ocr_options=ocr,
        do_ocr=True,
        do_table_structure=True,
    )
    converter = DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
    )
    result = converter.convert(Path(path))
    doc = result.document
    sources = []
    for item, _ in doc.iterate_items():
        text = getattr(item, "text", "")
        table = None
        if hasattr(item, "data") and hasattr(item.data, "table_cells"):
            table = item.data.model_dump(mode="json")
            text = getattr(item, "export_to_markdown")(doc=doc)
        for i, prov in enumerate(getattr(item, "prov", [])):
            if not text.strip():
                continue
            element = item.self_ref
            # Docling 2.31 does not always assign individual multi-page table cells
            # to pages. Never repeat all table values as evidence for each page.
            source_text = text
            if table is not None and len(getattr(item, "prov", [])) > 1:
                source_text = "Mehrseitige Tabelle; Zellzuordnung muss am Original geprüft werden."
            elif table is None and getattr(prov, "charspan", None):
                start, end = prov.charspan
                source_text = text[start:end] or text

            evidence_id = str(uuid5(NAMESPACE_URL, f"{document_id}:{generation}:{element}:{i}"))
            sources.append(
                Source(
                    id=evidence_id,
                    document_id=document_id,
                    sha256=sha256,
                    generation=generation,
                    page=prov.page_no,
                    element=element,
                    text=source_text,
                    bbox=prov.bbox.model_dump(mode="json") if prov.bbox else None,
                    table=table,
                )
            )
    if not sources:
        raise NeedsReview("empty_extraction")
    return Extraction(
        sources=sources, markdown=doc.export_to_markdown(), docling=doc.export_to_dict()
    )


class DoclingAdapter:
    def __init__(self, settings):
        self.cfg = settings

    def extract(self, path, doc, output):
        if self.cfg.ocr_engine == "apple" and self.cfg.apple_ocr_url:
            from ldi.apple_ocr import remote_extract

            return remote_extract(self.cfg, path, doc)
        if not self.cfg.docling_artifacts:
            raise NeedsReview("docling_models_not_configured")
        # Ältere Ordner ohne Manifest bleiben nutzbar; ohne Gewichte fehlen die Modelle sicher.
        if next(self.cfg.docling_artifacts.rglob("*.safetensors"), None) is None:
            raise NeedsReview("docling_models_missing")
        payload = dict(
            path=str(path),
            document_id=doc.id,
            sha256=doc.sha256,
            generation=doc.generation,
            artifacts=str(self.cfg.docling_artifacts),
            languages=self.cfg.languages,
            force=self.cfg.full_page_ocr,
            engine=self.cfg.ocr_engine,
            tesseract_languages=self.cfg.tesseract_languages,
            lock_path=str(self.cfg.data_root / "ocr.lock"),
            cpu_seconds=self.cfg.process_timeout,
        )
        result = subprocess.run(
            [sys.executable, "-m", "ldi.adapters.docling", str(output)],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            timeout=self.cfg.process_timeout,
            env={**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"},
        )
        if result.returncode:
            raise NeedsReview("docling_failed")
        return Extraction.model_validate_json(output.read_text())


if __name__ == "__main__":
    from ldi.intake import atomic_write

    try:
        import resource

        from filelock import FileLock

        payload = json.load(sys.stdin)
        lock_path = payload.pop("lock_path")
        cpu_seconds = payload.pop("cpu_seconds")
        cpu_budget = cpu_seconds * max(1, os.cpu_count() or 1)
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_budget, cpu_budget + 5))
        resource.setrlimit(resource.RLIMIT_FSIZE, (256 * 1024 * 1024, 256 * 1024 * 1024))
        with FileLock(lock_path):
            extraction = convert(**payload)
        atomic_write(Path(sys.argv[1]), extraction.model_dump_json().encode())
    except Exception:
        sys.exit(1)
