from __future__ import annotations

import json
import logging
import signal
import sys
import time
from pathlib import Path
from threading import Event
from uuid import UUID

import httpx
import typer
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from ldi.config import load_client, load_settings
from ldi.db import database

app = typer.Typer(pretty_exceptions_enable=False)
db_app = typer.Typer()
hermes = typer.Typer()
review_app = typer.Typer()
app.add_typer(db_app, name="db")
app.add_typer(hermes, name="hermes")
app.add_typer(review_app, name="review")


def output(value):
    typer.echo(json.dumps(value, ensure_ascii=False, default=str))


def connect():
    cfg = load_settings()
    engine, sessions = database(cfg.database_url.get_secret_value())
    return cfg, engine, sessions


def request(method, path, payload=None, params=None):
    cfg = load_client()
    try:
        with httpx.Client(
            timeout=cfg.http_timeout, trust_env=False, follow_redirects=False
        ) as client:
            response = client.request(
                method,
                cfg.api_base + path,
                headers={"Authorization": "Bearer " + cfg.client_token.get_secret_value()},
                json=payload,
                params=params,
            )
            if response.is_error:
                output({"error": "api_request_failed", "status": response.status_code})
                raise typer.Exit(1)
            return response.json()
    except httpx.HTTPError:
        output({"error": "api_unreachable"})
        raise typer.Exit(1) from None


@app.command()
def doctor():
    cfg, engine, _ = connect()
    result = {
        "python": sys.version.split()[0],
        "venv": sys.prefix != sys.base_prefix,
        "embeddings": "configured" if cfg.embedding_base else "disabled",
        "paperless_enabled": cfg.paperless_enabled,
    }
    try:
        with engine.connect() as c:
            c.execute(text("SELECT 1"))
        result["database"] = "reachable"
    except Exception:
        result["database"] = "unreachable"
    try:
        response = httpx.get(
            cfg.chat_base + "/models",
            timeout=10,
            trust_env=False,
            headers=(
                {"Authorization": "Bearer " + cfg.chat_token.get_secret_value()}
                if cfg.chat_token.get_secret_value()
                else {}
            ),
        )
        response.raise_for_status()
        result["chat_model_present"] = cfg.chat_model in [m["id"] for m in response.json()["data"]]
    except Exception:
        result["chat"] = "unreachable"
    try:
        from ldi.domain import Taxonomy

        Taxonomy(cfg.taxonomy)
        result["taxonomy"] = "valid"
    except Exception:
        result["taxonomy"] = "invalid_or_missing"
    from ldi.docling_models import ready

    result["ocr_models"] = "configured_unprobed" if ready(cfg.docling_artifacts) else "missing"
    if cfg.paperless_enabled:
        try:
            from ldi.adapters.paperless import Paperless

            response = Paperless(cfg).client.get(
                "/api/documents/", params={"page_size": 1, "fields": "id"}
            )
            response.raise_for_status()
            result["paperless"] = "reachable"
        except Exception:
            result["paperless"] = "unreachable_or_unauthorized"
    output(result)


@db_app.command("upgrade")
def db_upgrade():
    _, engine, _ = connect()
    config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    output({"database": "upgraded"})


@app.command()
def api(port: int = 8090):
    import uvicorn

    from ldi.api import create_app

    cfg, _, sessions = connect()
    uvicorn.run(create_app(cfg, sessions), host="127.0.0.1", port=port, access_log=False)


@app.command("review-ui")
def review_ui(port: int = 8092, actor: str = "review", open_browser: bool = True):
    """Geschützte lokale PDF- und Metadatenprüfung im Browser."""
    import secrets
    import webbrowser

    import uvicorn

    from ldi.review_ui import create_review_app
    from ldi.web_auth import install_auth

    cfg, _, sessions = connect()
    principal = next((p for p in cfg.principals if p.actor == actor and p.role == "review"), None)
    if principal is None:
        raise ValueError("Review-Konto fehlt")
    token = secrets.token_urlsafe(32)
    url = f"http://127.0.0.1:{port}/"
    typer.echo("Review öffnen (privater Sitzungslink): " + url)
    if open_browser:
        from threading import Timer

        Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run(
        install_auth(create_review_app(cfg, sessions, token, principal), cfg, token),
        host="127.0.0.1",
        port=port,
        access_log=False,
    )


@app.command("admin-ui")
def admin_ui(
    port: int = 8093,
    actor: str = "operator",
    open_browser: bool = True,
    manage_worker: bool = False,
):
    """Lokale Betriebsverwaltung; --manage-worker erst nach Stop externer LDI-Worker."""
    import secrets
    import webbrowser

    import uvicorn

    from ldi.admin_ui import create_admin_app
    from ldi.web_auth import install_auth
    from ldi.worker_supervisor import WorkerSupervisor

    cfg, _, sessions = connect()
    principal = next((p for p in cfg.principals if p.actor == actor and p.role == "operator"), None)
    if principal is None:
        raise ValueError("Operator-Konto fehlt")
    token = secrets.token_urlsafe(32)
    url = f"http://127.0.0.1:{port}/"
    typer.echo("Administration öffnen (privater Sitzungslink): " + url)
    if open_browser:
        from threading import Timer

        Timer(1.5, lambda: webbrowser.open(url)).start()
    supervisor = WorkerSupervisor(cfg) if manage_worker else None
    uvicorn.run(
        install_auth(create_admin_app(cfg, sessions, token, principal, supervisor), cfg, token),
        host="127.0.0.1",
        port=port,
        access_log=False,
    )


@app.command("ocr-ui")
def ocr_ui(port: int = 8091):
    """Lokale Testoberfläche für Docling und Apple-OCR."""
    import uvicorn

    from ldi.ocr_ui import create_ocr_app
    from ldi.web_auth import install_auth

    cfg = load_settings()
    uvicorn.run(
        install_auth(create_ocr_app(cfg), cfg), host="127.0.0.1", port=port, access_log=False
    )


@app.command("docling-models")
def docling_models(
    allow_download: bool = typer.Option(False, help="Download von Hugging Face zustimmen."),
    source: Path | None = typer.Option(None, help="Vorbereiteter Ordner statt Internet."),
):
    """Docling-Modelle einrichten; ohne Zustimmung nur Quelle und Größe anzeigen."""
    from ldi import docling_models as models

    cfg = load_settings()
    target = cfg.docling_artifacts
    if target is None:
        typer.echo("docling_artifacts ist in der Serverkonfiguration nicht gesetzt.")
        raise typer.Exit(1)
    for entry in models.describe():
        typer.echo("Quelle: {source}, {megabytes} MB, Lizenz {license}".format(**entry))
        typer.echo("  Revision " + entry["revision"])
    total = round(sum(f.size for f in models.FILES) / 1e6)
    typer.echo(f"Zusammen {total} MB nach {target}")
    if not (allow_download or source):
        if models.ready(target):
            typer.echo("Modelle sind eingerichtet.")
            return
        typer.echo("Noch nichts geladen. Zum Herunterladen: ldi docling-models --allow-download")
        typer.echo("Ohne Internet: ldi docling-models --source ORDNER")
        raise typer.Exit(1)
    try:
        models.install(target, source)
    except models.ModelSetupError as error:
        typer.echo(str(error))
        raise typer.Exit(1) from None


@app.command()
def embed():
    """Semantischen Index für freigegebene Dokumente ergänzen."""
    from ldi.precompute import backfill
    from ldi.semantic import EmbeddingUnavailable

    cfg, _, sessions = connect()
    try:
        backfill(cfg, sessions, output)
    except EmbeddingUnavailable as error:
        output({"error": type(error).__name__, "message": str(error)})
        raise typer.Exit(1) from None


@app.command()
def worker(once: bool = False):
    from ldi.pipeline import Worker

    logger = logging.getLogger("ldi.jobs")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False

    cfg, _, sessions = connect()
    instance = Worker(cfg, sessions)
    output({"worked": instance.once()}) if once else instance.run()


@app.command()
def scan(watch: bool = False):
    from ldi.intake import Intake

    cfg, _, sessions = connect()
    cfg.inbox.mkdir(parents=True, exist_ok=True)
    scanner = Intake(cfg, sessions)
    stopped = False

    def stop(*_):
        nonlocal stopped
        stopped = True

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    observer = Observer()
    changed = Event()

    class Events(FileSystemEventHandler):
        def on_any_event(self, event):
            changed.set()

    if watch:
        try:
            observer.schedule(Events(), str(cfg.inbox), recursive=True)
            observer.start()
        except OSError:  # Ordner nicht lesbar oder Freigabe ohne Ereignisse: regelmäßig abfragen
            observer = None
    try:
        scanner.scan()
        time.sleep(cfg.stable_seconds)
        previous = None
        while not stopped:
            result = scanner.scan()
            # Im Dauerbetrieb nur Übernahmen und Fehler melden, denselben Fehler einmal.
            if not watch or (result and result != previous):
                output(result)
            previous = result
            if not watch:
                break
            changed.wait(cfg.scan_interval)
            changed.clear()
    finally:
        if watch and observer:
            observer.stop()
            observer.join()


@app.command()
def reconcile():
    from ldi.intake import Intake

    cfg, _, sessions = connect()
    output(Intake(cfg, sessions).reconcile())


@app.command()
def search(query: str):
    output(request("GET", "/search", params={"q": query}))


@app.command()
def ask(query: str):
    output(request("POST", "/ask", {"query": query}))


@app.command()
def status(document_id: UUID):
    output(request("GET", f"/documents/{document_id}"))


@app.command()
def retry(job_id: UUID):
    output(request("POST", f"/jobs/{job_id}/retry"))


@app.command()
def reindex(document_id: UUID):
    output(request("POST", f"/documents/{document_id}/reindex"))


@app.command()
def pause():
    output(request("POST", "/control/pause"))


@app.command()
def resume():
    output(request("POST", "/control/resume"))


@review_app.command("list")
def review_list():
    output(request("GET", "/reviews"))


@review_app.command("show")
def review_show(document_id: UUID):
    output(request("GET", f"/reviews/{document_id}"))


@review_app.command("submit")
def review_submit(document_id: UUID):
    output(request("POST", f"/reviews/{document_id}", json.load(sys.stdin)))


def hermes_call(action):
    from pydantic import BaseModel, ConfigDict, Field

    class Input(BaseModel):
        model_config = ConfigDict(extra="forbid")
        query: str | None = Field(default=None, min_length=1, max_length=1000)
        document_id: UUID | None = None

    try:
        raw = sys.stdin.read(65537)
        if len(raw) > 65536:
            raise ValueError()
        body = Input.model_validate_json(raw)
        if action in {"search", "ask"}:
            if body.query is None or body.document_id is not None:
                raise ValueError()
            result = (
                request("GET", "/search", params={"q": body.query})
                if action == "search"
                else request("POST", "/ask", {"query": body.query})
            )
        else:
            if body.document_id is None or body.query is not None:
                raise ValueError()
            result = request(
                "GET",
                f"/documents/{body.document_id}" + ("/sources" if action == "sources" else ""),
            )
        output(result)
    except (ValueError, TypeError):
        output({"error": "invalid_input"})
        raise typer.Exit(2) from None


@hermes.command("search")
def hermes_search():
    hermes_call("search")


@hermes.command("ask")
def hermes_ask():
    hermes_call("ask")


@hermes.command("sources")
def hermes_sources():
    hermes_call("sources")


@hermes.command("status")
def hermes_status():
    hermes_call("status")


@app.command("backup")
def backup_command(destination: Path):
    from ldi.backup import snapshot

    cfg, engine, _ = connect()
    from ldi.runtime_guard import runtime_guard

    with runtime_guard(cfg.data_root, exclusive=True):
        output(snapshot(engine, cfg.data_root, destination))


@app.command("restore")
def restore_command(source: Path):
    from ldi.backup import restore

    cfg, engine, _ = connect()
    from ldi.runtime_guard import runtime_guard

    with runtime_guard(cfg.data_root, exclusive=True):
        output(restore(engine, cfg.data_root, source))


def main():
    try:
        from ldi.runtime_guard import runtime_guard

        if len(sys.argv) > 1 and sys.argv[1] in {
            "embed",
            "worker",
            "scan",
            "api",
            "review-ui",
            "admin-ui",
            "ocr-ui",
            "reconcile",
            "db",
        }:
            with runtime_guard(load_settings().data_root):
                app()
        else:
            app()
    except Exception as error:
        output(
            {
                "error": type(error).__name__,
                "message": "Operation fehlgeschlagen; Konfiguration und Dienststatus prüfen.",
            }
        )
        raise SystemExit(1) from None
