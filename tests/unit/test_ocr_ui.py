import re

from fastapi.testclient import TestClient

from ldi.ocr_ui import create_ocr_app


def test_ocr_ui_limits_and_modes(env, pdf):
    from conftest import FakeExtractor

    cfg, _ = env
    modes = []

    def adapter(settings):
        modes.append(settings.full_page_ocr)
        return FakeExtractor()

    client = TestClient(create_ocr_app(cfg, adapter), base_url="http://localhost")
    page = client.get("/")
    assert page.headers["cache-control"] == "no-store"
    token = re.search(r"'X-LDI-OCR-Token':'([^']+)'", page.text).group(1)
    assert client.post("/convert", content=pdf.read_bytes()).status_code == 403
    headers = {"x-ldi-ocr-token": token}
    result = client.post("/convert?mode=compare", content=pdf.read_bytes(), headers=headers)
    assert result.status_code == 200
    assert modes == [False, True]
    assert len(result.json()["results"]) == 2
    assert client.post("/convert", content=b"not a pdf", headers=headers).status_code == 422
    cfg.max_bytes = 1024
    assert client.post("/convert", content=b"x" * 1025, headers=headers).status_code == 413
    assert client.get("/", headers={"host": "untrusted.example"}).status_code == 400


def test_granite_missing_is_explicit_and_does_not_run(env, pdf):
    cfg, _ = env

    def forbidden(settings):
        raise AssertionError("Kein Verfahren darf bei fehlendem Modell starten")

    client = TestClient(create_ocr_app(cfg, forbidden, forbidden), base_url="http://localhost")
    token = re.search(r"'X-LDI-OCR-Token':'([^']+)'", client.get("/").text).group(1)
    assert client.get("/capabilities").json()["granite"]["ready"] is False
    for mode in ["granite", "compare-granite"]:
        response = client.post(
            "/convert?mode=" + mode, content=pdf.read_bytes(), headers={"x-ldi-ocr-token": token}
        )
        assert response.status_code == 409
        assert "kein automatischer Download" in response.json()["detail"]


def test_granite_comparison_uses_separate_adapter(env, pdf, tmp_path):
    from conftest import FakeExtractor

    cfg, _ = env
    cfg.granite_artifacts = tmp_path / "synthetic-model"
    cfg.granite_artifacts.mkdir()
    for name in [
        "config.json",
        "preprocessor_config.json",
        "tokenizer_config.json",
        "tokenizer.json",
        "model.safetensors",
    ]:
        (cfg.granite_artifacts / name).write_text("{}")
    calls = []

    def standard(settings):
        calls.append(("standard", settings.full_page_ocr))
        return FakeExtractor()

    def granite(settings):
        calls.append(("granite", settings.full_page_ocr))
        return FakeExtractor()

    client = TestClient(create_ocr_app(cfg, standard, granite), base_url="http://localhost")
    token = re.search(r"'X-LDI-OCR-Token':'([^']+)'", client.get("/").text).group(1)
    response = client.post(
        "/convert?mode=compare-granite",
        content=pdf.read_bytes(),
        headers={"x-ldi-ocr-token": token},
    )
    assert response.status_code == 200
    assert calls == [("standard", True), ("granite", False)]
    assert "Granite" in response.json()["results"][1]["mode"]
    assert cfg.full_page_ocr is False


def test_granite_subprocess_is_offline_and_bounded(env, tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace

    from conftest import FakeExtractor

    from ldi.adapters.granite import GraniteAdapter

    cfg, _ = env
    cfg.granite_artifacts = tmp_path
    for name in [
        "config.json",
        "preprocessor_config.json",
        "tokenizer_config.json",
        "tokenizer.json",
        "model.safetensors",
    ]:
        (tmp_path / name).write_text("{}")
    doc = SimpleNamespace(id="synthetic", generation=1, sha256="a" * 64)
    output = tmp_path / "result.json"

    def run(command, **kwargs):
        assert command[2] == "ldi.adapters.granite"
        assert kwargs["env"]["HF_HUB_OFFLINE"] == "1"
        assert kwargs["env"]["TRANSFORMERS_OFFLINE"] == "1"
        assert kwargs["timeout"] == cfg.process_timeout
        assert json.loads(kwargs["input"])["model"] == str(tmp_path)
        output.write_text(FakeExtractor().extract(None, doc, None).model_dump_json())
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr("ldi.adapters.granite.subprocess.run", run)
    assert GraniteAdapter(cfg).extract(tmp_path / "input.pdf", doc, output).sources


def test_lab_timeout_is_separate_and_bounded(env, pdf):
    from conftest import FakeExtractor

    cfg, _ = env
    original = cfg.process_timeout
    observed = []

    def adapter(settings):
        observed.append(settings.process_timeout)
        return FakeExtractor()

    client = TestClient(create_ocr_app(cfg, adapter), base_url="http://localhost")
    token = re.search(r"'X-LDI-OCR-Token':'([^']+)'", client.get("/").text).group(1)
    headers = {"x-ldi-ocr-token": token}
    for query, expected in [("", 1800), ("&timeout_minutes=120", 7200)]:
        assert (
            client.post(
                "/convert?mode=full" + query, content=pdf.read_bytes(), headers=headers
            ).status_code
            == 200
        )
        assert observed[-1] == expected
    for minutes in [0, 121]:
        assert (
            client.post(
                f"/convert?mode=full&timeout_minutes={minutes}",
                content=pdf.read_bytes(),
                headers=headers,
            ).status_code
            == 422
        )
    assert cfg.process_timeout == original


def test_granite_loop_detection_ignores_structure_and_short_repeats():
    from ldi.adapters.granite import repeated_tail

    assert repeated_tail("Dv.05.25 0.95 Deutsche " * 8)
    assert not repeated_tail("Dv.05.25 0.95 Deutsche " * 3)
    assert not repeated_tail("<row><cell></cell></row>" * 100)
    assert not repeated_tail("Datum Betrag Absender Rechnung Zahlung Summe")


def test_granite_options_and_incomplete_comparison(env, pdf, monkeypatch):
    from conftest import FakeExtractor

    from ldi.adapters.granite import GraniteIncomplete

    cfg, _ = env
    monkeypatch.setattr("ldi.ocr_ui.availability", lambda cfg: {"ready": True})

    def granite(settings):
        assert settings.granite_repetition_penalty == 1.1
        assert settings.granite_dpi == 216

        class Broken:
            def extract(self, *args):
                raise GraniteIncomplete("granite_repetition_loop", 2)

        return Broken()

    client = TestClient(
        create_ocr_app(cfg, lambda settings: FakeExtractor(), granite), base_url="http://localhost"
    )
    token = re.search(r"'X-LDI-OCR-Token':'([^']+)'", client.get("/").text).group(1)
    headers = {"x-ldi-ocr-token": token}
    response = client.post(
        "/convert?mode=compare-granite&repetition_penalty=1.1&dpi=216",
        content=pdf.read_bytes(),
        headers=headers,
    )
    assert response.status_code == 200
    results = response.json()["results"]
    assert results[0]["complete"] is True
    assert results[1]["complete"] is False
    assert "Seite 2" in results[1]["warning"]
    assert results[1]["sources"] == []
    assert cfg.granite_repetition_penalty == 1.05
    for query in ("dpi=400", "repetition_penalty=2", "repetition_penalty=nan"):
        assert (
            client.post("/convert?" + query, content=pdf.read_bytes(), headers=headers).status_code
            == 422
        )


def test_mac_bridge_direct_mlx_without_cpu(env, pdf, monkeypatch):
    from conftest import FakeExtractor

    cfg, _ = env
    cfg = cfg.model_copy(update={"apple_ocr_url": "https://mac.example", "mlx_remote": True})
    monkeypatch.setattr("ldi.ocr_ui.lab_capabilities", lambda cfg: {})
    monkeypatch.setattr("ldi.ocr_ui.apple_availability", lambda: {"ready": False})
    monkeypatch.setattr("ldi.ocr_ui.mlx_availability", lambda cfg: {"ready": True})
    app = create_ocr_app(
        cfg, apple_factory=lambda _: FakeExtractor(), mlx_factory=lambda _: FakeExtractor()
    )
    client = TestClient(app, base_url="http://localhost")
    assert client.get("/capabilities").json()["apple_direct"]["ready"]
    page = client.get("/").text
    assert 'value="direct-mlx"' in page
    token = re.search(r"'X-LDI-OCR-Token':'([^']+)'", page).group(1)
    headers = {"x-ldi-ocr-token": token}
    result = client.post("/convert?mode=direct-mlx", content=pdf.read_bytes(), headers=headers)
    assert len(result.json()["results"]) == 2
    assert (
        client.post(
            "/convert?mode=compare-mlx", content=pdf.read_bytes(), headers=headers
        ).status_code
        == 409
    )


def test_remote_lab_modes(env, pdf, monkeypatch):
    from conftest import FakeExtractor

    cfg, _ = env
    cfg = cfg.model_copy(update={"apple_ocr_url": "https://mac.example"})
    monkeypatch.setattr(
        "ldi.ocr_ui.lab_capabilities", lambda cfg: {"granite": True, "paddle": True}
    )
    monkeypatch.setattr("ldi.ocr_ui.mlx_availability", lambda cfg: {"ready": True})
    calls = []

    versions = []

    def remote(settings, path, doc, mode):
        versions.append(settings.paddle_model_version)
        calls.append(
            (
                mode,
                settings.granite_dpi,
                settings.granite_repetition_penalty,
                settings.process_timeout,
            )
        )
        return FakeExtractor().extract(path, doc, path.parent / "fake.json")

    monkeypatch.setattr("ldi.ocr_ui.remote_extract", remote)

    def fake(cfg):
        return FakeExtractor()

    client = TestClient(
        create_ocr_app(cfg, fake, apple_factory=fake, mlx_factory=fake), base_url="http://localhost"
    )
    token = re.search(r"'X-LDI-OCR-Token':'([^']+)'", client.get("/").text).group(1)
    caps = client.get("/capabilities").json()
    assert caps.pop("paddle_versions") == {"1.5": True, "1.8": True}
    assert caps["paddle_version"] == "1.8"
    assert all(v["ready"] for v in caps.values() if isinstance(v, dict))
    for mode in (
        "granite",
        "compare-granite",
        "paddle",
        "compare-paddle",
        "compare-direct",
        "compare-mlx",
        "hybrid",
    ):
        resp = client.post(
            f"/convert?mode={mode}&dpi=216&repetition_penalty=1.2&timeout_minutes=20",
            content=pdf.read_bytes(),
            headers={"x-ldi-ocr-token": token},
        )
        assert resp.status_code == 200, mode
        assert calls[-1] == ("granite" if "granite" in mode else "paddle", 216, 1.2, 1200)

    for mode, expected in [
        ("paddle-1.5", ["1.5"]),
        ("compare-versions", ["1.8", "1.5"]),
        ("paddle", ["1.8"]),
    ]:
        versions.clear()
        resp = client.post(
            f"/convert?mode={mode}", content=pdf.read_bytes(), headers={"x-ldi-ocr-token": token}
        )
        assert resp.status_code == 200
        assert versions == expected
        assert [row["mode"].split()[1] for row in resp.json()["results"]] == expected
