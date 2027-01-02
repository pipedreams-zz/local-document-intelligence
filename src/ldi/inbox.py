"""Inbox-Status und PDF-Upload für die Administration."""

from __future__ import annotations

import hmac
import os
import shutil
from pathlib import PurePosixPath
from urllib.parse import unquote

from fastapi import HTTPException, Request
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from ldi.db import Control, uid
from ldi.document_formats import accepts_inbox_path
from ldi.intake import REJECTED, Intake, failure_reason

VISIBLE = REJECTED | {"deferred", "move_failed"}


def status(cfg, sessions):
    with sessions() as s:
        paused = s.get(Control, "paused")
        last = s.get(Control, "inbox:last")
        rows = [
            row.value
            for row in s.scalars(select(Control).where(Control.key.like("scan:%")))
            if row.value.get("state") in VISIBLE and row.value.get("name")
        ]
    # Entfernte oder ersetzte Dateien sind erledigt.
    rows = [row for row in rows if os.path.lexists(cfg.inbox / row["name"])]
    rows.sort(key=lambda row: row["time"], reverse=True)
    return {
        "path": str(cfg.inbox),
        "source": os.environ.get("LDI_INBOX_SOURCE", "").strip() or None,
        "readable": cfg.inbox.is_dir() and os.access(cfg.inbox, os.R_OK | os.X_OK),
        "writable": cfg.inbox.is_dir() and os.access(cfg.inbox, os.W_OK | os.X_OK),
        "paused": bool(paused and paused.value.get("enabled")),
        "last": last.value if last else None,
        "max_bytes": cfg.max_bytes,
        "rejected_total": len(rows),
        "rejected": [
            {key: row.get(key) for key in ("name", "state", "reason", "time")} for row in rows[:100]
        ],
    }


def clean_name(value):
    name = PurePosixPath(unquote(value).replace("\\", "/")).name
    return "".join(c for c in name if c.isprintable()).strip()


def install_upload(app, cfg, sessions, token):
    """Außerhalb der API, deren Anfragen auf 64 KiB begrenzt sind."""

    async def upload(request: Request):
        supplied = request.headers.get("x-ldi-review-session", "")
        if not hmac.compare_digest(supplied.encode(), token.encode()):
            raise HTTPException(401, "review_session_required")
        name = clean_name(request.headers.get("x-ldi-filename", ""))
        if not accepts_inbox_path(name) or len(name.encode()) > 240:
            return {"state": "rejected", "reason": "unsupported_format"}
        # Eigener privater Ordner; ab hier gelten dieselben Prüfungen wie für die Inbox.
        root = cfg.data_root.resolve() / "uploads" / uid()
        try:
            root.mkdir(parents=True, mode=0o700)
            size = 0
            with (root / name).open("xb") as target:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > cfg.max_bytes:
                        return {"state": "rejected", "reason": "size_limit"}
                    target.write(chunk)
            return await run_in_threadpool(Intake(cfg, sessions).ingest, root / name, root)
        except (OSError, ValueError) as error:
            return {"state": "rejected", "reason": failure_reason(error)}
        finally:
            shutil.rmtree(root, ignore_errors=True)

    for prefix in ("/backend", "/admin-backend"):
        app.post(prefix + "/v1/admin/inbox/upload")(upload)
