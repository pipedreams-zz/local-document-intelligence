import hashlib
import json
from importlib.metadata import PackageNotFoundError, version

from ldi.taxonomy import Taxonomy


def processing_fingerprint(cfg, original_hash):
    from ldi.model_defaults import effective_settings
    from ldi.ocr_profiles import selected

    cfg = effective_settings(cfg)
    try:
        docling_version = version("docling")
    except PackageNotFoundError:
        docling_version = "not-installed"
    manifest = cfg.docling_artifacts / "ldi-model-manifest.json" if cfg.docling_artifacts else None
    value = {
        "original": original_hash,
        "pipeline": "ldi-1",
        "provenance": 1,
        "docling": docling_version,
        "languages": cfg.languages,
        "ocr_engine": cfg.ocr_engine,
        "apple_ocr_url": cfg.apple_ocr_url,
        "tesseract_languages": cfg.tesseract_languages,
        "full_page_ocr": cfg.full_page_ocr,
        "extraction_mode": cfg.extraction_mode,
        "ocr_profile": selected(cfg),
        "paddle_backend": cfg.paddle_backend,
        "paddle_model_version": cfg.paddle_model_version,
        "paddle_image_ocr": cfg.paddle_image_ocr,
        "ocr_comparison": 1,
        "taxonomy_sha256": Taxonomy(cfg.taxonomy).fingerprint(),
        "prompt": "classification-11-consolidated",
        "schema": "claims-3-to-proposal-3",
        "model": cfg.chat_model,
        "chat_format": cfg.chat_format,
        "context_tokens": cfg.context_tokens,
        "models_manifest": hashlib.sha256(manifest.read_bytes()).hexdigest()
        if manifest and manifest.is_file()
        else None,
    }
    if cfg.extraction_mode in {"apple_paddle", "paddle"}:
        from ldi.adapters.paddle import model_path

        paddle_manifest = model_path(cfg) / "ldi-model-manifest.json"
        value["paddle_manifest"] = (
            hashlib.sha256(paddle_manifest.read_bytes()).hexdigest()
            if paddle_manifest.is_file()
            else None
        )
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
