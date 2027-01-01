import json

import pytest

from scripts import setup_paddle_models as setup


def test_add_version_without_replacing_existing_weights(tmp_path, monkeypatch):
    calls = []

    def fake_fetch(stage, models):
        calls.append(models)
        for name in models:
            (stage / name).mkdir()
            (stage / name / "weights").write_text("synthetic")
        return {name + "/weights": "synthetic" for name in models}

    monkeypatch.setattr(setup, "fetch", fake_fetch)
    old = setup.MODELS
    new = {"PP-DocLayoutV4": "v4", "PaddleOCR-VL-1.8": "v18"}
    setup.install(tmp_path, old)
    setup.install(tmp_path, new)
    setup.install(tmp_path, new)
    assert calls == [old, new]
    manifest = json.loads((tmp_path / "ldi-model-manifest.json").read_text())
    assert manifest["models"] == old | new
    assert len(manifest["files"]) == 4
    with pytest.raises(SystemExit):
        setup.install(tmp_path, {"PP-DocLayoutV3": "different"})
    assert (tmp_path / "PP-DocLayoutV3/weights").read_text() == "synthetic"


def test_failed_download_keeps_manifest(tmp_path, monkeypatch):
    def fail(stage, models):
        (stage / "partial").mkdir()
        raise OSError("synthetic")

    monkeypatch.setattr(setup, "fetch", fail)
    manifest = tmp_path / "ldi-model-manifest.json"
    original = json.dumps({"models": {}, "files": {}})
    manifest.write_text(original)
    with pytest.raises(OSError):
        setup.install(tmp_path, setup.MODELS)
    assert list(tmp_path.iterdir()) == [manifest]
    assert manifest.read_text() == original
