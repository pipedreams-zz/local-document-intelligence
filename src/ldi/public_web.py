"""Ein HTTPS-Ursprung für alle LDI-Seiten hinter dem vorhandenen Proxy."""

import secrets
from contextlib import asynccontextmanager

from fastapi import FastAPI

from ldi.admin_ui import create_admin_app
from ldi.ocr_ui import create_ocr_app
from ldi.review_ui import create_review_app
from ldi.web_auth import install_auth


def create_public_app(cfg, sessions, supervisor=None):
    if not cfg.public_origin:
        raise ValueError("public_origin fehlt")
    token = secrets.token_urlsafe(32)
    admin = create_admin_app(
        cfg, sessions, token, next(p for p in cfg.principals if p.role == "operator"), supervisor
    )
    review = create_review_app(
        cfg, sessions, token, next(p for p in cfg.principals if p.role == "review")
    )
    ocr = create_ocr_app(cfg)

    @asynccontextmanager
    async def lifespan(app):
        async with admin.router.lifespan_context(admin):
            yield

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    class Dispatch:
        async def __call__(self, scope, receive, send):
            path = scope["path"]
            if path in {"/admin", "/admin/"}:
                target = admin
                scope = {**scope, "path": "/", "raw_path": b"/"}
            elif path in {"/ocr", "/ocr/"}:
                target = ocr
                scope = {**scope, "path": "/", "raw_path": b"/"}
            elif path.startswith("/admin-backend/") or path in {
                "/admin.js",
                "/admin.css",
                "/model-lab.js",
                "/backup.js",
                "/inbox.js",
            }:
                target = admin
            elif path in {"/convert", "/capabilities"}:
                target = ocr
            else:
                target = review
            await target(scope, receive, send)

    app.mount("/", Dispatch())
    install_auth(app, cfg, token)
    return app


def main():
    import uvicorn

    from ldi.config import load_settings
    from ldi.db import database
    from ldi.runtime_guard import runtime_guard
    from ldi.worker_supervisor import WorkerSupervisor

    cfg = load_settings()
    _, sessions = database(cfg.database_url.get_secret_value())
    with runtime_guard(cfg.data_root):
        uvicorn.run(
            create_public_app(cfg, sessions, WorkerSupervisor(cfg)),
            host="0.0.0.0",
            port=8080,
            access_log=False,
            proxy_headers=False,
        )


if __name__ == "__main__":
    main()
