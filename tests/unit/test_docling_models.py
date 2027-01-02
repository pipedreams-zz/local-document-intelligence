import hashlib
import io
import json
import urllib.error
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from ldi import docling_models
from ldi.admin_ui import create_admin_app
from ldi.cli import app
from ldi.docling_models import MANIFEST, ModelFile, ModelSetupError, install, ready, required

CONTENT = {"a/one.bin": b"synthetic one", "two.bin": b"synthetic two"}
FILES = tuple(
    ModelFile("example/models", "1" * 40, path, len(data), hashlib.sha256(data).hexdigest())
    for path, data in CONTENT.items()
)


def server(monkeypatch, calls, fail_on=None, content=CONTENT):
    def urlopen(url, timeout):
        calls.append(url)
        path = url.split("/resolve/" + "1" * 40 + "/")[1]
        if path == fail_on:
            raise urllib.error.URLError("unterbrochen")
        return io.BytesIO(content[path])

    monkeypatch.setattr("urllib.request.urlopen", urlopen)


def test_interrupted_download_is_not_ready_and_resumes(tmp_path, monkeypatch):
    root, calls = tmp_path / "docling", []
    server(monkeypatch, calls, fail_on="two.bin")
    with pytest.raises(ModelSetupError, match="erneut ausführen"):
        install(root, files=FILES, report=lambda _: None)
    assert not ready(root) and not list(root.rglob("*.part"))
    calls.clear()
    server(monkeypatch, calls)
    install(root, files=FILES, report=lambda _: None)
    assert ready(root) and len(calls) == 1  # nur die fehlende Datei
    assert set(json.loads((root / MANIFEST).read_text())["files"]) == {
        "example--models/a/one.bin",
        "example--models/two.bin",
    }


def test_wrong_checksum_and_foreign_files_are_rejected(tmp_path, monkeypatch):
    root = tmp_path / "docling"
    server(monkeypatch, [], content={**CONTENT, "two.bin": b"changed"})
    with pytest.raises(ModelSetupError, match="Prüfsumme"):
        install(root, files=FILES, report=lambda _: None)
    assert not ready(root) and not (root / "example--models/two.bin").exists()
    foreign = root / "example--models/two.bin"
    foreign.write_bytes(b"foreign")
    with pytest.raises(ModelSetupError, match="anderen Modellstand"):
        install(root, files=FILES, report=lambda _: None)
    assert foreign.read_bytes() == b"foreign"


def test_offline_source_and_existing_models_stay(tmp_path, monkeypatch):
    server(monkeypatch, [])
    source, root = tmp_path / "source", tmp_path / "docling"
    install(source, files=FILES, report=lambda _: None)
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: pytest.fail("Netzwerkzugriff"))
    install(root, source, files=FILES, report=lambda _: None)
    assert ready(root)
    (root / MANIFEST).write_text("{}")
    install(root, source, files=FILES, report=lambda _: None)
    assert (root / MANIFEST).read_text() == "{}"
    with pytest.raises(ModelSetupError, match="fehlt in der Quelle"):
        install(tmp_path / "other", tmp_path / "empty", files=FILES, report=lambda _: None)


def test_command_names_source_and_needs_consent(env, tmp_path, monkeypatch):
    cfg, _ = env
    cfg.docling_artifacts = tmp_path / "docling"
    monkeypatch.setattr("ldi.cli.load_settings", lambda: cfg)
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: pytest.fail("Netzwerkzugriff"))
    result = CliRunner().invoke(app, ["docling-models"])
    assert result.exit_code == 1
    for text in ("huggingface.co/docling-project", "384 MB", "Apache-2.0", "--allow-download"):
        assert text in result.output
    assert not cfg.docling_artifacts.exists()
    calls = []
    monkeypatch.setattr(docling_models, "install", lambda *args: calls.append(args))
    result = CliRunner().invoke(app, ["docling-models", "--allow-download"])
    assert result.exit_code == 0 and calls == [(cfg.docling_artifacts, None)]


def test_administration_reports_missing_models(env, principal, tmp_path):
    from fastapi.testclient import TestClient

    cfg, sessions = env
    cfg.docling_artifacts = tmp_path / "docling"
    cfg.principals = [principal]
    client = TestClient(
        create_admin_app(cfg, sessions, "s" * 32, principal), base_url="http://localhost"
    )
    get = lambda: client.get(  # noqa: E731
        "/backend/v1/admin/ocr-profiles", headers={"X-LDI-Review-Session": "s" * 32}
    ).json()["docling_models"]
    assert get() == {"required": True, "ready": False}
    cfg.docling_artifacts.mkdir()
    (cfg.docling_artifacts / MANIFEST).write_text("{}")
    assert get() == {"required": True, "ready": True}
    cfg.ocr_engine, cfg.apple_ocr_url = "apple", "https://ocr.example.test"
    assert not required(cfg)


def test_worker_names_missing_models(env, tmp_path):
    from ldi.adapters.docling import DoclingAdapter
    from ldi.jobs import NeedsReview

    cfg, _ = env
    cfg.docling_artifacts = tmp_path / "docling"
    cfg.docling_artifacts.mkdir()
    doc = SimpleNamespace(id="synthetic", sha256="0" * 64, generation=1)
    with pytest.raises(NeedsReview, match="docling_models_missing"):
        DoclingAdapter(cfg).extract(tmp_path / "x.pdf", doc, tmp_path / "out.json")
