"""Manueller Modelltest: synthetisches PDF gegen separaten lokalen MLX-Dienst."""

import os
import time


def main():
    os.environ.update(
        HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK="True"
    )
    import numpy as np
    import pypdfium2 as pdfium
    from paddleocr import PaddleOCRVL

    from ldi.adapters.paddle import layout_name, model_path
    from ldi.config import load_settings

    cfg = load_settings()
    root = model_path(cfg)
    version = cfg.paddle_model_version
    t = time.monotonic()
    p = PaddleOCRVL(
        pipeline_version="v" + version,
        device="cpu",
        layout_detection_model_dir=str(root / layout_name(version)),
        vl_rec_backend="mlx-vlm-server",
        vl_rec_server_url="http://127.0.0.1:18111",
        vl_rec_api_model_name=str(root / ("PaddleOCR-VL-" + version)),
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_layout_detection=True,
        use_queues=False,
        use_chart_recognition=False,
        use_seal_recognition=False,
        use_ocr_for_image_block=True,
        markdown_ignore_labels=[],
    )
    d = pdfium.PdfDocument("tests/fixtures/01-text-de.pdf")
    im = d[0].render(scale=3).to_pil().convert("RGB")
    for r in p.predict(np.asarray(im)[:, :, ::-1].copy(), max_new_tokens=1024):
        print(r.markdown["markdown_texts"])
    print("SECONDS", round(time.monotonic() - t, 2))


if __name__ == "__main__":
    main()
