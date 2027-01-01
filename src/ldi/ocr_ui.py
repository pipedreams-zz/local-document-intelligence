"""Local, temporary OCR playground using the production Docling adapter."""

from __future__ import annotations

import hashlib
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from threading import Lock
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from ldi.adapters.apple_vision import AppleVisionAdapter
from ldi.adapters.apple_vision import availability as apple_availability
from ldi.adapters.docling import DoclingAdapter
from ldi.adapters.granite import GraniteAdapter, GraniteIncomplete, availability
from ldi.adapters.paddle import PaddleAdapter
from ldi.adapters.paddle import availability as paddle_availability
from ldi.adapters.paddle_mlx import PaddleMLXAdapter
from ldi.adapters.paddle_mlx import availability as mlx_availability
from ldi.apple_ocr import lab_capabilities, remote_extract
from ldi.jobs import NeedsReview
from ldi.ocr_hybrid import combine
from ldi.ocr_preview import render_preview
from ldi.web_routes import browser_hosts, page_html


def create_ocr_app(
    cfg,
    adapter_factory=DoclingAdapter,
    granite_factory=GraniteAdapter,
    paddle_factory=PaddleAdapter,
    apple_factory=AppleVisionAdapter,
    mlx_factory=PaddleMLXAdapter,
):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    from ldi.theme import install_theme

    install_theme(app)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=browser_hosts(cfg))
    token = secrets.token_urlsafe(32)
    busy = Lock()
    active_mlx: dict[str, Any] = {}

    @app.post("/cancel-mlx")
    def cancel_mlx(request: Request):
        if not secrets.compare_digest(request.headers.get("x-ldi-ocr-token", ""), token):
            raise HTTPException(403, "Bitte die Testseite neu laden.")
        adapter = active_mlx.get("adapter")
        if adapter is None:
            raise HTTPException(409, "Aktuell läuft kein MLX-Verfahren.")
        if cfg.mlx_remote:
            raise HTTPException(
                409, "Remote-MLX läuft auf dem Mac weiter; Fernabbruch wird noch nicht unterstützt."
            )
        adapter.cancel_event.set()
        return {"message": "MLX-Abbruch angefordert."}

    @app.middleware("http")
    async def private_responses(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.get("/", response_class=HTMLResponse)
    def home():
        return (
            page_html(cfg, "ocr_ui.html")
            .replace("__TOKEN__", token)
            .replace("__OCR_ENGINE__", "Apple Vision" if cfg.ocr_engine == "apple" else "Tesseract")
        )

    def direct_status():
        if cfg.apple_ocr_url:
            return {
                "ready": True,
                "message": "Apple Vision direkt über den Mac-Dienst konfiguriert. Verbindung wird beim Start geprüft.",
            }
        return apple_availability()

    def lab_status(required, settings=cfg):
        status = {"granite": availability(settings), "paddle": paddle_availability(settings)}
        missing = [key for key in required if not status[key]["ready"]]
        if settings.apple_ocr_url and missing:
            remote = lab_capabilities(settings)
            for key in missing:
                name = (
                    "Granite-Docling"
                    if key == "granite"
                    else f"PaddleOCR-VL {settings.paddle_model_version} (CPU)"
                )
                ready = remote.get(key) is True
                status[key] = {
                    "ready": ready,
                    "message": name
                    + (
                        " über den Mac-Dienst verfügbar."
                        if ready
                        else " im Container nicht eingerichtet und vom Mac-Dienst nicht als verfügbar gemeldet."
                    ),
                }
        return status

    def version_status(version):
        if cfg.paddle_model_version == version:
            return lab_status(["paddle"])["paddle"]
        settings = cfg.model_copy(update={"paddle_model_version": version})
        return lab_status(["paddle"], settings)["paddle"]

    @app.get("/capabilities")
    def capabilities():
        status = lab_status(["granite", "paddle"])
        return {
            **status,
            "paddle_version": cfg.paddle_model_version,
            "paddle_versions": {
                version: status["paddle"]["ready"]
                if version == cfg.paddle_model_version
                else version_status(version)["ready"]
                for version in ("1.5", "1.8")
            },
            "paddle_mlx": mlx_availability(cfg),
            "apple_direct": direct_status(),
            "lab_timeout": True,
        }

    def convert(path, mode, timeout_minutes, repetition_penalty, dpi):
        valid = subprocess.run(
            [sys.executable, "-m", "ldi.pdfcheck", str(path), str(cfg.max_pages)],
            capture_output=True,
            timeout=60,
        )
        if valid.returncode:
            raise HTTPException(
                422, "PDF ist beschädigt, verschlüsselt oder überschreitet das Seitenlimit."
            )
        doc = SimpleNamespace(
            id=str(uuid4()), sha256=hashlib.sha256(path.read_bytes()).hexdigest(), generation=1
        )
        results: list[dict[str, Any]] = []
        extracted = {}
        variants = {
            "compare-versions": ["paddle-1.8", "paddle-1.5"],
            "compare": ["standard", "full"],
            "compare-granite": ["full", "granite"],
            "compare-paddle": ["full", "paddle"],
            "direct-mlx": ["apple-direct", "paddle-mlx"],
            "compare-mlx": ["paddle", "paddle-mlx"],
            "compare-direct": ["apple-direct", "paddle"],
            "hybrid": ["apple-direct", "paddle"],
        }.get(mode, [mode])
        for variant in variants:
            version = cfg.paddle_model_version
            if variant in {"paddle-1.5", "paddle-1.8"}:
                version = variant.removeprefix("paddle-")
                variant = "paddle"
            force = variant == "full"
            settings = cfg.model_copy(
                update={
                    "full_page_ocr": force,
                    "paddle_model_version": version,
                    "process_timeout": timeout_minutes * 60,
                    "granite_repetition_penalty": repetition_penalty,
                    "granite_dpi": dpi,
                }
            )
            started = time.monotonic()
            try:
                adapter = (
                    {
                        "granite": granite_factory,
                        "paddle": paddle_factory,
                        "paddle-mlx": mlx_factory,
                        "apple-direct": apple_factory,
                    }.get(variant, adapter_factory)
                )(settings)
                if variant == "paddle-mlx":
                    active_mlx["adapter"] = adapter
                try:
                    if cfg.apple_ocr_url and (
                        (variant == "granite" and not availability(cfg)["ready"])
                        or (variant == "paddle" and not paddle_availability(settings)["ready"])
                    ):
                        extraction = remote_extract(settings, path, doc, mode=variant)
                    else:
                        extraction = adapter.extract(path, doc, path.parent / "result.json")
                finally:
                    active_mlx.pop("adapter", None)
            except GraniteIncomplete as error:
                results.append(
                    {
                        "mode": "Granite · unvollständig",
                        "complete": False,
                        "seconds": round(time.monotonic() - started, 2),
                        "sources": [],
                        "markdown": "",
                        "warning": f"Seite {error.page}: "
                        + (
                            "Wiederholungsschleife erkannt. Erkennung abgebrochen; keine vollständige Extraktion."
                            if error.reason == "granite_repetition_loop"
                            else "Tokenlimit erreicht. Keine vollständige Extraktion."
                        ),
                        "settings": {"repetition_penalty": repetition_penalty, "dpi": dpi},
                    }
                )
                continue
            except (NeedsReview, subprocess.TimeoutExpired) as error:
                if variant not in {"paddle", "paddle-mlx", "apple-direct"}:
                    raise
                results.append(
                    {
                        "mode": (
                            f"PaddleOCR-VL {version}"
                            if variant in {"paddle", "paddle-mlx"}
                            else "Apple Vision direkt"
                        )
                        + " · unvollständig",
                        "complete": False,
                        "seconds": round(time.monotonic() - started, 2),
                        "sources": [],
                        "markdown": "",
                        "settings": None,
                        "warning": {
                            "paddle_cancelled": "MLX-Erkennung auf deinen Wunsch abgebrochen. Keine vollständige Erkennung.",
                            "paddle_block_timeout": "PaddleOCR: Ein Text-/Tabellenbereich benötigt länger als fünf Minuten. Abgebrochen; keine vollständige Erkennung.",
                            "paddle_repetition_loop": "PaddleOCR: Wiederholungsschleife erkannt und abgebrochen. Keine vollständige Erkennung.",
                            "paddle_output_truncated": "PaddleOCR: Tokenlimit erreicht. Keine vollständige Erkennung.",
                            "paddle_empty_page": "PaddleOCR: Eine Seite enthält keine erkannten Textstellen. Bitte Original prüfen.",
                        }.get(
                            str(error),
                            "Das Verfahren konnte nicht vollständig durchlaufen. Zeitlimit, lokale Modelle und Laufzeit prüfen. Ein vorhandenes Vergleichsergebnis bleibt erhalten.",
                        ),
                    }
                )
                continue
            extracted[variant] = extraction
            results.append(
                {
                    "mode": {
                        "full": "Docling · Ganzseiten-OCR · "
                        + ("Apple Vision" if cfg.ocr_engine == "apple" else "Tesseract"),
                        "standard": "Docling · Standardextraktion",
                        "apple-direct": "Apple Vision direkt · ohne Docling",
                        "granite": "Granite-Docling-258M · experimentell",
                        "paddle": f"PaddleOCR-VL {version} · Layout + OCR · experimentell",
                        "paddle-mlx": f"PaddleOCR-VL {version} · MLX / Mac-GPU · experimentell",
                    }[variant],
                    "complete": True,
                    "warning": (
                        f"MLX: {extraction.docling['mlx_recovered_regions']} Bereich(e) nach Wiederholungsschleife mit weißem Rand erneut gelesen. Bitte am Original prüfen."
                        if extraction.docling.get("mlx_recovered_regions")
                        else None
                    ),
                    "settings": {"repetition_penalty": repetition_penalty, "dpi": dpi}
                    if variant == "granite"
                    else None,
                    "seconds": round(time.monotonic() - started, 2),
                    "markdown": extraction.markdown,
                    "raw_text": "\n\n".join(
                        f"Seite {s.page} · {s.element}\n{s.text}" for s in extraction.sources
                    )
                    if variant == "apple-direct"
                    else extraction.markdown,
                    "preview_html": render_preview(extraction.markdown),
                    "sources": [s.model_dump(mode="json") for s in extraction.sources],
                }
            )
        if mode == "hybrid":
            if len(extracted) == 2:
                merged = combine(extracted["apple-direct"], extracted["paddle"])
                results.insert(
                    0,
                    {
                        "mode": "Hybrid · Paddle-Layout + Apple-Text",
                        "complete": True,
                        "seconds": round(sum(r["seconds"] for r in results), 2),
                        "warning": "Experimenteller räumlicher Abgleich. Tabellen und Zahlenabweichungen am Original prüfen; keine automatische Freigabe.",
                        "markdown": merged.markdown,
                        "preview_html": render_preview(merged.markdown),
                        "sources": [s.model_dump(mode="json") for s in merged.sources],
                        "associations": merged.docling,
                    },
                )
            else:
                results.insert(
                    0,
                    {
                        "mode": "Hybrid · nicht verfügbar",
                        "complete": False,
                        "seconds": 0,
                        "markdown": "",
                        "sources": [],
                        "warning": "Beide Verfahren müssen erfolgreich sein. Einzelresultate bleiben unten erhalten.",
                    },
                )
        return {"results": results}

    @app.post("/convert")
    async def upload(
        request: Request,
        mode: str = "compare",
        timeout_minutes: int = Query(default=30, ge=1, le=120),
        repetition_penalty: float = Query(default=1.05, ge=1.0, le=1.2),
        dpi: int = Query(default=144, ge=96, le=216),
    ):
        if not secrets.compare_digest(request.headers.get("x-ldi-ocr-token", ""), token):
            raise HTTPException(403, "Bitte die Testseite neu laden.")
        if mode not in {
            "standard",
            "full",
            "compare",
            "granite",
            "compare-granite",
            "paddle",
            "compare-paddle",
            "compare-versions",
            "paddle-1.5",
            "paddle-mlx",
            "compare-mlx",
            "direct-mlx",
            "apple-direct",
            "compare-direct",
            "hybrid",
        }:
            raise HTTPException(400, "Unbekannter Modus.")
        if (
            mode in {"paddle-mlx", "compare-mlx", "direct-mlx"}
            and not mlx_availability(cfg)["ready"]
        ):
            raise HTTPException(409, mlx_availability(cfg)["message"])
        if mode in {"paddle-1.5", "compare-versions"}:
            for version in ("1.8", "1.5") if mode == "compare-versions" else ("1.5",):
                info = await run_in_threadpool(version_status, version)
                if not info["ready"]:
                    raise HTTPException(409, info["message"])
        required = []
        if mode in {"granite", "compare-granite"}:
            required.append("granite")
        if mode in {"paddle", "compare-paddle", "compare-direct", "hybrid", "compare-mlx"}:
            required.append("paddle")
        if required:
            status = await run_in_threadpool(lab_status, required)
            for name in required:
                if not status[name]["ready"]:
                    raise HTTPException(409, status[name]["message"])
        if (
            mode in {"apple-direct", "compare-direct", "hybrid", "direct-mlx"}
            and not direct_status()["ready"]
        ):
            raise HTTPException(409, direct_status()["message"])
        if not busy.acquire(blocking=False):
            raise HTTPException(409, "Eine Erkennung läuft bereits. Bitte warten.")
        try:
            with tempfile.TemporaryDirectory(prefix="ldi-ocr-test-") as directory:
                path = Path(directory) / "input.pdf"
                size = 0
                with path.open("wb") as stream:
                    async for chunk in request.stream():
                        size += len(chunk)
                        if size > cfg.max_bytes:
                            raise HTTPException(
                                413, "PDF überschreitet das konfigurierte Größenlimit."
                            )
                        stream.write(chunk)
                if not size:
                    raise HTTPException(400, "Bitte eine PDF auswählen.")
                return await run_in_threadpool(
                    convert, path, mode, timeout_minutes, repetition_penalty, dpi
                )
        except HTTPException:
            raise
        except subprocess.TimeoutExpired:
            raise HTTPException(
                504,
                f"Zeitlimit von {timeout_minutes} Minuten pro Verfahren erreicht. Mehr Zeit wählen oder eine kleinere Seitenauswahl testen.",
            ) from None
        except Exception:
            raise HTTPException(
                422,
                "Extraktion fehlgeschlagen oder unvollständig. PDF, lokale Modelldateien und Laufzeitkompatibilität prüfen.",
            ) from None
        finally:
            busy.release()

    return app
