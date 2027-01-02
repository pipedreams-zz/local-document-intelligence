"""Versionierte OCR-Profile; keine Downloads, keine Änderung von Modellservern."""

from __future__ import annotations

import importlib.util
import json
import shutil
from dataclasses import dataclass

from ldi import docling_models
from ldi.intake import atomic_write


@dataclass(frozen=True)
class Profile:
    id: str
    label: str
    updates: dict
    requires: tuple[str, ...]
    experimental: bool = False


# Erweiterungen werden als geprüfter Anwendungscode ausgeliefert, nicht aus dem Web geladen.
PROFILES = (
    Profile(
        "docling-apple-v1",
        "Docling + Apple Vision",
        dict(extraction_mode="docling", ocr_engine="apple", full_page_ocr=True),
        ("apple", "docling"),
    ),
    Profile(
        "docling-tesseract-v1",
        "Docling + Tesseract (Linux / CPU)",
        dict(extraction_mode="docling", ocr_engine="tesseract", full_page_ocr=True),
        ("tesseract", "docling"),
    ),
    Profile(
        "apple-direct-v1",
        "Apple Vision direkt",
        dict(extraction_mode="apple_direct", ocr_engine="apple"),
        ("apple",),
    ),
    Profile(
        "apple-paddle-cpu-v1",
        "Apple Vision + Paddle-Gegenprüfung (CPU)",
        dict(
            extraction_mode="apple_paddle",
            ocr_engine="apple",
            paddle_backend="cpu",
            paddle_image_ocr=False,
        ),
        ("apple", "paddle"),
        True,
    ),
    Profile(
        "apple-paddle-mlx-v1",
        "Apple Vision + Paddle-Gegenprüfung (Mac-GPU)",
        dict(
            extraction_mode="apple_paddle",
            ocr_engine="apple",
            paddle_backend="mlx",
            paddle_image_ocr=False,
        ),
        ("apple", "mlx"),
        True,
    ),
    Profile(
        "paddle-cpu-v1",
        "PaddleOCR-VL (CPU)",
        dict(extraction_mode="paddle", paddle_backend="cpu", paddle_image_ocr=False),
        ("paddle",),
        True,
    ),
    Profile(
        "paddle-mlx-v1",
        "PaddleOCR-VL (Mac-GPU)",
        dict(extraction_mode="paddle", paddle_backend="mlx", paddle_image_ocr=False),
        ("mlx",),
        True,
    ),
)


def profile(identity):
    for entry in PROFILES:
        if entry.id == identity:
            return entry
    raise ValueError("Unbekanntes OCR-Profil; Anwendung und gespeicherten Standard prüfen")


def effective_settings(cfg):
    path = cfg.data_root / "ocr-default.json"
    if not path.exists():
        return cfg
    value = json.loads(path.read_text())
    entry = profile(value["profile"])
    return cfg.model_copy(update=entry.updates)


def selected(cfg):
    path = cfg.data_root / "ocr-default.json"
    return profile(json.loads(path.read_text())["profile"]).id if path.exists() else None


def capabilities(cfg):
    from ldi.adapters.apple_vision import availability as apple
    from ldi.adapters.paddle import availability as paddle
    from ldi.adapters.paddle_mlx import availability as mlx

    remote = bool(cfg.apple_ocr_url)
    return {
        "apple": remote or apple()["ready"],
        "docling": bool(
            docling_models.ready(cfg.docling_artifacts) and importlib.util.find_spec("docling")
        ),
        "tesseract": bool(shutil.which("tesseract")),
        "paddle": paddle(cfg)["ready"],
        "mlx": mlx(cfg)["ready"],
    }


def catalogue(cfg):
    available = capabilities(cfg)
    rows = []
    for entry in PROFILES:
        requirements = entry.requires
        # Der konfigurierte Mac-Dienst führt Docling selbst aus.
        if cfg.apple_ocr_url and entry.id == "docling-apple-v1":
            requirements = ("apple",)
        missing = [key for key in requirements if not available[key]]
        rows.append(
            dict(
                id=entry.id,
                label=entry.label,
                experimental=entry.experimental,
                available=not missing,
                message="Fehlende lokale Voraussetzungen: " + ", ".join(missing)
                if missing
                else "Voraussetzungen vorhanden; Laufzeit und OCR-Qualität bitte im Labor prüfen.",
            )
        )
    return dict(
        selected=selected(cfg),
        profiles=rows,
        current_mode=effective_settings(cfg).extraction_mode,
        remote_apple=bool(cfg.apple_ocr_url),
        docling_models=dict(
            required=docling_models.required(cfg),
            ready=docling_models.ready(cfg.docling_artifacts),
        ),
    )


def set_default(cfg, identity):
    row = next((r for r in catalogue(cfg)["profiles"] if r["id"] == identity), None)
    if row is None:
        raise ValueError("Unbekanntes OCR-Profil")
    if not row["available"]:
        raise ValueError(row["message"])
    atomic_write(cfg.data_root / "ocr-default.json", json.dumps({"profile": identity}).encode())
