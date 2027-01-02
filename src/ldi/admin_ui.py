"""Lokale Betriebsoberfläche mit separater Operator-Sitzung."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from starlette.middleware.trustedhost import TrustedHostMiddleware

from ldi.api import create_app
from ldi.db import Audit, Control, Document, Job, Occurrence
from ldi.jobs import job_info
from ldi.review_ui import ReviewGateway
from ldi.web_routes import asset_js, browser_hosts, page_html


class OCRDefaultRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile: str


class BackupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    directory: str
    secrets_directory: str | None = None


class ComparisonRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_id: str
    models: list[str]


class FeedbackRequest(BaseModel):
    field: str
    status: str
    expected: str = ""
    note: str = ""


class DefaultRequest(BaseModel):
    comparison_id: str
    model: str


def create_admin_app(cfg, sessions, token, principal, supervisor=None):
    if principal.role != "operator" or principal not in cfg.principals:
        raise ValueError("Konfiguriertes Operator-Konto erforderlich")

    @asynccontextmanager
    async def lifespan(app):
        if supervisor:
            supervisor.start()
        try:
            yield
        finally:
            if supervisor:
                supervisor.close()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    from ldi.theme import install_theme

    install_theme(app)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=browser_hosts(cfg))

    @app.middleware("http")
    async def privacy(request, call_next):
        response = await call_next(request)
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "X-Frame-Options": "DENY",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
            }
        )
        return response

    @app.get("/", response_class=HTMLResponse)
    def page():
        return page_html(cfg, "admin_ui.html")

    @app.get("/admin.js")
    def javascript():
        return Response(asset_js(cfg, "admin_ui.js"), media_type="text/javascript")

    @app.get("/admin.css")
    def styles():
        return Response(Path(__file__).with_name("admin_ui.css").read_text(), media_type="text/css")

    @app.get("/model-lab.js")
    def model_lab_script():
        return Response(asset_js(cfg, "model_lab.js"), media_type="text/javascript")

    @app.get("/backup.js")
    def backup_script():
        return Response(asset_js(cfg, "backup_ui.js"), media_type="text/javascript")

    @app.get("/inbox.js")
    def inbox_script():
        return Response(asset_js(cfg, "inbox_ui.js"), media_type="text/javascript")

    from ldi.inbox import install_upload
    from ldi.inbox import status as inbox_status

    install_upload(app, cfg, sessions, token)
    backend = create_app(cfg, sessions)

    @backend.get("/v1/admin/inbox")
    def inbox():
        return inbox_status(cfg, sessions)

    from ldi.backup_control import BackupControl

    backups = BackupControl(cfg)

    from ldi.updates import check

    @backend.get("/v1/admin/updates")
    def update_status():
        return check(cfg, sessions)

    @backend.post("/v1/admin/updates/{action}")
    def update_action(action: Literal["enable", "disable", "check"]):
        try:
            return check(cfg, sessions, action)
        except PermissionError:
            raise HTTPException(403, "Versionsprüfung deaktiviert") from None

    @backend.get("/v1/admin/backups")
    def backup_status():
        return {
            "managed": backups.managed(),
            "jobs": backups.history(),
            "host": backups.host_status(),
        }

    @backend.post("/v1/admin/backups")
    def backup_start(body: BackupRequest):
        try:
            return backups.request(body.directory, body.secrets_directory)
        except ValueError as error:
            raise HTTPException(409, str(error)) from None

    @backend.post("/v1/admin/backups/{identity}/verify")
    def backup_verify(identity: str):
        try:
            return backups.verify(identity)
        except ValueError as error:
            raise HTTPException(409, str(error)) from None

    @backend.post("/v1/admin/backups/{identity}/probe")
    def backup_probe(identity: str):
        try:
            return backups.probe(identity)
        except ValueError as error:
            raise HTTPException(409, str(error)) from None

    from ldi.model_defaults import effective_settings, set_default
    from ldi.model_lab import ModelLab

    lab = ModelLab(cfg, sessions, principal)

    @backend.get("/v1/admin/models")
    def models():
        try:
            return {"models": lab.models(), "default": effective_settings(cfg).chat_model}
        except Exception:
            raise HTTPException(503, "Modellserver nicht erreichbar") from None

    @backend.post("/v1/admin/comparisons")
    def compare(body: ComparisonRequest):
        try:
            return lab.start(body.document_id, body.models)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None

    @backend.get("/v1/admin/comparisons")
    def comparisons(document_id: str):
        return lab.history(document_id)

    @backend.get("/v1/admin/comparisons/{id}")
    def comparison(id: str):
        return lab.get(id)

    @backend.post("/v1/admin/comparisons/{id}/feedback")
    def feedback(id: str, body: FeedbackRequest):
        try:
            return lab.feedback(id, **body.model_dump())
        except ValueError as e:
            raise HTTPException(422, str(e)) from None

    @backend.post("/v1/admin/model-default")
    def model_default(body: DefaultRequest):
        result = lab.get(body.comparison_id)
        if (
            result["state"] != "completed"
            or result["taxonomy_changed"]
            or not any(
                r["model"] == body.model and r["state"] == "succeeded" for r in result["results"]
            )
        ):
            raise HTTPException(409, "Erst einen vollständigen erfolgreichen Vergleich durchführen")
        if body.model not in lab.models():
            raise HTTPException(409, "Modell ist nicht verfügbar")
        with sessions.begin() as s:
            if s.scalar(
                select(Job.id).where(Job.state.in_(["pending", "running", "retry_wait"])).limit(1)
            ):
                raise HTTPException(409, "Warteschlange zuerst vollständig abarbeiten lassen")
            set_default(cfg, body.model)
            s.add(
                Audit(
                    actor=principal.actor,
                    action="model_default_changed",
                    details={"model": body.model, "comparison": body.comparison_id},
                )
            )
        return {"model": body.model}

    @backend.get("/v1/admin/ocr-profiles")
    def ocr_profiles():
        from ldi.ocr_profiles import catalogue

        return catalogue(cfg)

    @backend.post("/v1/admin/ocr-default")
    def ocr_default(body: OCRDefaultRequest):
        from ldi.ocr_profiles import set_default as set_ocr_default

        with sessions.begin() as s:
            control = s.get(Control, "paused")
            if not control or not control.value.get("enabled"):
                raise HTTPException(409, "Verarbeitung zuerst pausieren")
            if s.scalar(
                select(Job.id).where(Job.state.in_(["pending", "running", "retry_wait"])).limit(1)
            ):
                raise HTTPException(409, "Warteschlange zuerst vollständig abarbeiten lassen")
            try:
                set_ocr_default(cfg, body.profile)
            except ValueError as error:
                raise HTTPException(422, str(error)) from None
            s.add(
                Audit(
                    actor=principal.actor,
                    action="ocr_default_changed",
                    details={"profile": body.profile},
                )
            )
        return {"profile": body.profile}

    @backend.get("/v1/admin/status")
    def status():
        with sessions() as s:
            control = s.get(Control, "paused")
            docs = s.scalars(
                select(Document)
                .where(Document.active.is_(True), Document.domain.in_(principal.domains))
                .order_by(Document.created.desc())
            ).all()
            rows = []
            for d in docs:
                origin = s.scalar(select(Occurrence.source).where(Occurrence.document_id == d.id))
                fields = d.fields or d.proposal.get("fields", {})
                jobs = s.scalars(
                    select(Job)
                    .where(Job.document_id == d.id, Job.generation == d.generation)
                    .order_by(Job.created)
                ).all()
                rows.append(
                    {
                        "id": d.id,
                        "label": fields.get("title")
                        or (Path(origin).name if origin else "Dokument"),
                        "created": d.created,
                        "document_date": fields.get("document_date"),
                        "generation": d.generation,
                        "review_status": d.review_status,
                        "jobs": [
                            {
                                "id": j.id,
                                "stage": j.stage,
                                "state": j.state,
                                "error": j.error,
                                "attempts": j.attempts,
                                "hint": job_info(j),
                            }
                            for j in jobs
                        ],
                    }
                )
            return {
                "paused": bool(control and control.value.get("enabled")),
                "database": "ok",
                "paperless": {
                    "enabled": cfg.paperless_enabled,
                    "base": (cfg.paperless_browser_base or cfg.paperless_base)
                    if cfg.paperless_enabled
                    else None,
                },
                "worker": supervisor.status() if supervisor else {"state": "unmanaged"},
                "documents": rows,
            }

    @backend.post("/v1/admin/worker/restart")
    def restart():
        if not supervisor:
            raise HTTPException(409, "worker_unmanaged")
        if not supervisor.restart():
            raise HTTPException(409, "restart_in_progress")
        with sessions.begin() as s:
            s.add(Audit(actor=principal.actor, action="worker_restart_requested", details={}))
        return {"state": "restarting"}

    # Nur dieser Gateway ist erreichbar; Review-Sitzungen erhalten keinen Operatorzugang.
    app.mount("/backend", ReviewGateway(backend, token, principal))
    app.mount("/admin-backend", ReviewGateway(backend, token, principal))
    return app
