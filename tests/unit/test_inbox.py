import errno
import os
from pathlib import Path
from urllib.parse import quote

import pytest
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from ldi.admin_ui import create_admin_app
from ldi.config import load_settings
from ldi.db import Control, Document, Job, Occurrence
from ldi.inbox import status
from ldi.intake import Intake

FIXTURES = Path(__file__).parents[1] / "fixtures"
SESSION = {"x-ldi-review-session": "admin-secret"}


@pytest.fixture
def client(env, principal):
    cfg, sessions = env
    cfg.principals = [principal]
    app = create_admin_app(cfg, sessions, "admin-secret", principal)
    return TestClient(app, base_url="http://localhost")


def send(client, name, content, headers=SESSION):
    return client.post(
        "/backend/v1/admin/inbox/upload",
        content=content,
        headers={**headers, "x-ldi-filename": quote(name)},
    )


def no_links(monkeypatch, code=errno.EOPNOTSUPP):
    def link(*args, **kwargs):
        raise OSError(code, "synthetic")

    monkeypatch.setattr("ldi.intake.os.link", link)


def test_upload_uses_inbox_checks(env, client):
    cfg, sessions = env
    content = (FIXTURES / "01-text-de.pdf").read_bytes() + b"\n%" + b"x" * 100_000
    assert send(client, "a.pdf", content, {}).status_code == 401
    first = send(client, "C:\\Ablage\\Prüfung ä.pdf", content).json()
    assert first["state"] == "accepted"
    assert send(client, "kopie.pdf", content).json() == first
    for name, file, reason in (
        ("defekt.pdf", "22-corrupt.pdf", "invalid_encrypted_or_page_limit"),
        ("geschuetzt.pdf", "23-encrypted.pdf", "invalid_encrypted_or_page_limit"),
        ("notiz.txt", "01-text-de.pdf", "unsupported_format"),
        ("../", "01-text-de.pdf", "unsupported_format"),
    ):
        assert send(client, name, (FIXTURES / file).read_bytes()).json()["reason"] == reason
    cfg.max_bytes = 1000
    assert send(client, "gross.pdf", b"x" * 1001).json()["reason"] == "size_limit"
    with sessions() as s:
        assert s.scalar(select(func.count()).select_from(Document)) == 1
        assert s.scalar(select(func.count()).select_from(Job)) == 1
        names = {Path(source).name for source in s.scalars(select(Occurrence.source))}
    assert names == {"Prüfung ä.pdf", "kopie.pdf"}
    assert not list((cfg.data_root / "uploads").iterdir()) and not list(cfg.inbox.glob("*.pdf"))


def test_status_shows_rejections_until_file_is_gone(env, client, pdf):
    cfg, sessions = env
    (cfg.inbox / "defekt.pdf").write_bytes((FIXTURES / "22-corrupt.pdf").read_bytes())
    scanner = Intake(cfg, sessions)
    scanner.scan()
    assert {r["state"] for r in scanner.scan()} == {"accepted", "quarantine"}
    result = client.get("/backend/v1/admin/inbox", headers=SESSION).json()
    assert result["readable"] and result["writable"] and not result["paused"]
    assert result["last"]["error"] is None and result["source"] is None
    assert [(r["name"], r["reason"]) for r in result["rejected"]] == [
        ("defekt.pdf", "invalid_encrypted_or_page_limit")
    ]
    assert scanner.scan() == []
    (cfg.inbox / "defekt.pdf").unlink()
    with sessions.begin() as s:
        s.merge(Control(key="paused", value={"enabled": True}))
    result = client.get("/backend/v1/admin/inbox", headers=SESSION).json()
    assert result["paused"] and result["rejected"] == []


def test_earlier_rejection_becomes_visible(env, pdf):
    cfg, sessions = env
    pdf.write_bytes((FIXTURES / "22-corrupt.pdf").read_bytes())
    scanner = Intake(cfg, sessions)
    scanner.scan()
    scanner.scan()
    with sessions.begin() as s:  # Stand vor diesem Update
        row = s.scalar(select(Control).where(Control.key.like("scan:%")))
        row.value = {key: row.value[key] for key in ("signature", "state")}
    assert status(cfg, sessions)["rejected"] == []
    scanner.scan()
    assert status(cfg, sessions)["rejected"][0]["name"] == pdf.name


def test_unavailable_inbox_is_reported_and_recovers(env, pdf):
    cfg, sessions = env
    away = cfg.inbox.with_name("away")
    cfg.inbox.rename(away)
    scanner = Intake(cfg, sessions)
    assert scanner.scan() == [{"state": "inbox_unavailable", "reason": "read_failed"}]
    result = status(cfg, sessions)
    assert not result["readable"] and result["last"]["error"] == "read_failed"
    away.rename(cfg.inbox)
    scanner.scan()
    assert scanner.scan()[0]["state"] == "accepted"
    assert status(cfg, sessions)["last"]["error"] is None


@pytest.mark.parametrize("code", [errno.EPERM, errno.EACCES, errno.EOPNOTSUPP])
def test_move_without_hard_links(env, pdf, monkeypatch, code):
    cfg, sessions = env
    no_links(monkeypatch, code)
    expected = pdf.read_bytes()
    (cfg.inbox / "ingested").mkdir()
    (cfg.inbox / "ingested" / pdf.name).write_bytes(b"existing")
    scanner = Intake(cfg, sessions)
    scanner.scan()
    assert scanner.scan()[0]["state"] == "accepted"
    files = {p.name: p.read_bytes() for p in (cfg.inbox / "ingested").iterdir()}
    assert files.pop(pdf.name) == b"existing" and list(files.values()) == [expected]
    assert not pdf.exists() and scanner.scan() == []


def test_change_during_rename_is_returned(env, pdf, monkeypatch):
    cfg, sessions = env
    no_links(monkeypatch)
    scanner = Intake(cfg, sessions)
    doc = scanner.ingest(pdf)["document_id"]
    replace = os.replace

    def changed(source, target):
        if source == pdf:
            pdf.write_bytes(b"new input")
        replace(source, target)

    monkeypatch.setattr("ldi.intake.os.replace", changed)
    with pytest.raises(ValueError, match="source_changed"):
        scanner.move_ingested(pdf, doc)
    assert pdf.read_bytes() == b"new input" and not list((cfg.inbox / "ingested").iterdir())


def test_read_only_share_is_ingested_once(env, pdf, monkeypatch):
    cfg, sessions = env
    (cfg.inbox / "ingested").mkdir()
    access = os.access
    monkeypatch.setattr(
        "ldi.intake.os.access", lambda path, mode: mode != os.W_OK and access(path, mode)
    )
    scanner = Intake(cfg, sessions)
    ingested = []
    ingest = scanner.ingest
    monkeypatch.setattr(scanner, "ingest", lambda p: ingested.append(p) or ingest(p))
    for _ in range(4):
        scanner.scan()
    assert len(ingested) == 1 and pdf.exists()
    row = status(cfg, sessions)["rejected"][0]
    assert (row["state"], row["reason"]) == ("move_failed", "permission_denied")


def test_stack_variable_selects_mounted_inbox(tmp_path, monkeypatch):
    path = tmp_path / "server.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "database_url": "sqlite:///x.db",
                "data_root": str(tmp_path),
                "inbox": str(tmp_path / "own"),
            }
        )
    )
    path.chmod(0o600)
    for value, expected in (("", tmp_path / "own"), ("/srv/scans", Path("/inbox"))):
        monkeypatch.setenv("LDI_INBOX_SOURCE", value)
        assert load_settings(path).inbox == expected
    stack = yaml.safe_load(
        (Path(__file__).parents[2] / "infra/portable/portainer-easy.yml").read_text()
    )
    service = stack["services"]["ldi"]
    assert "${LDI_INBOX:-ldi_state}:/inbox" in service["volumes"]
    assert service["environment"]["LDI_INBOX_SOURCE"] == "${LDI_INBOX:-}"
    assert set(stack["volumes"]) == {"ldi_state"}
