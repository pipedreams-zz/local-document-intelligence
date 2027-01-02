import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from ldi.adapters.docling import DoclingAdapter
from ldi.fingerprint import processing_fingerprint
from scripts.init_portable import initialize


def test_private_portable_initialization(tmp_path):
    destination = tmp_path / "installation"
    initialize(destination, "https://models.example.test/v1", "existing-model")
    path = destination / "config/server.yaml"
    cfg = yaml.safe_load(path.read_text())
    assert path.stat().st_mode & 0o777 == 0o600
    assert cfg["ocr_engine"] == "tesseract"
    assert cfg["full_page_ocr"]
    assert cfg["remote_allowlist"] == ["https://models.example.test"]
    assert len({p["token"] for p in cfg["principals"]}) == 3
    assert all(len(p["token"]) >= 32 for p in cfg["principals"])
    assert (destination / "inbox/ingested").is_dir()
    before = path.read_bytes()
    with pytest.raises(ValueError):
        initialize(destination, "https://models.example.test/v1", "existing-model")
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "url",
    [
        "http://models.example.test/v1",
        "https://user:password@models.example.test/v1",
        "https://models.example.test/not-api",
    ],
)
def test_portable_rejects_unsafe_endpoint(tmp_path, url):
    target = tmp_path / "installation"
    with pytest.raises(ValueError):
        initialize(target, url, "model")
    assert not target.exists()


def test_ocr_engine_affects_fingerprint(env):
    cfg, _ = env
    original = processing_fingerprint(cfg, "synthetic")
    cfg.ocr_engine = "tesseract"
    assert processing_fingerprint(cfg, "synthetic") != original


def test_tesseract_settings_reach_isolated_converter(env, tmp_path, monkeypatch):
    cfg, _ = env
    cfg.ocr_engine = "tesseract"
    cfg.docling_artifacts = tmp_path
    (tmp_path / "synthetic.safetensors").touch()
    cfg.full_page_ocr = True
    from ldi.domain import Extraction

    output = tmp_path / "result.json"

    def run(command, **kwargs):
        payload = json.loads(kwargs["input"])
        assert payload["engine"] == "tesseract"
        assert payload["tesseract_languages"] == ["deu", "eng"]
        assert payload["force"] is True
        assert kwargs["env"]["HF_HUB_OFFLINE"] == "1"
        output.write_text(Extraction(sources=[], markdown="", docling={}).model_dump_json())
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr("ldi.adapters.docling.subprocess.run", run)
    DoclingAdapter(cfg).extract(
        Path("synthetic.pdf"), SimpleNamespace(id="test", sha256="hash", generation=1), output
    )
