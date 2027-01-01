"""Nur synthetische Quellen. Keine Anfragen an Modellserver oder externe Dienste."""

import httpx
import pytest
from fastapi.testclient import TestClient

from ldi import updates
from ldi.admin_ui import create_admin_app


def test_catalogue_and_privacy(monkeypatch):
    def handler(request):
        assert request.url.host == "api.github.com"
        assert request.url.path == "/repos/" + updates.PROJECTS["LDI"] + "/releases"
        assert request.url.query == b"per_page=30"
        assert "authorization" not in request.headers and "cookie" not in request.headers
        return httpx.Response(
            200,
            json=[
                {"tag_name": "v3.0.0", "draft": True},
                {"tag_name": "v1.0.1", "body": None},
                {
                    "tag_name": "v1.0.2",
                    "body": "## Features\n- Suche\n## Bug fixes\n- Anzeige\n## Breaking changes\n- Schema",
                },
                {
                    "tag_name": "v1.1.0-alpha.2",
                    "prerelease": True,
                    "html_url": "https://untrusted.example.test",
                },
                {"tag_name": "invalid"},
            ],
        )

    client = httpx.Client
    monkeypatch.setattr(
        httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(handler), **kw)
    )
    result = updates.fetch("LDI")
    assert result["stable"]["version"] == "1.0.2"
    assert result["stable"]["notes"] == dict(
        features=["Suche"], fixes=["Anzeige"], migration=["Schema"]
    )
    assert result["preview"]["version"] == "1.1.0a2"
    assert result["preview"]["url"].startswith("https://github.com/")
    assert not any(result["preview"]["notes"].values())


@pytest.mark.parametrize("response", [503, 302, "offline"])
def test_failed_sources(monkeypatch, response):
    def handler(request):
        if response == "offline":
            raise httpx.ConnectError("offline")
        return httpx.Response(response)

    client = httpx.Client
    monkeypatch.setattr(
        httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(handler), **kw)
    )
    assert updates.fetch("LDI") is None


def test_operator_check(env, principal, monkeypatch):
    cfg, sessions = env
    cfg.principals = [principal]
    client = TestClient(
        create_admin_app(cfg, sessions, "synthetic", principal), base_url="http://localhost"
    )
    url = "/backend/v1/admin/updates"
    headers = {"x-ldi-review-session": "synthetic"}
    calls = []

    def fake(project):
        calls.append(project)
        return {"stable": {"version": "1.0.0"}, "preview": {"version": "2.0.0a1"}}

    monkeypatch.setattr(updates, "fetch", fake)
    monkeypatch.setattr(
        updates,
        "installed",
        lambda cfg, probe: {"LDI": "1.0.0", "Docling": "0.9", "PaddleOCR": "2.0.0"},
    )
    assert client.get(url).status_code == 401
    assert (
        client.post(url + "/enable", headers={"x-ldi-review-session": "review"}).status_code == 401
    )
    assert client.post(url + "/check", headers=headers).status_code == 403
    assert client.post(url + "/enable", headers=headers).json()["enabled"]
    assert client.get(url, headers=headers).json()["checked"] is None
    assert not calls
    data = client.post(url + "/check", headers=headers).json()
    assert set(calls) == set(updates.PROJECTS)
    assert data["successful"]
    assert [r["updates"] for r in data["rows"]] == [["preview"], ["stable", "preview"], []]
    monkeypatch.setattr(updates, "fetch", lambda project: None)
    failed = client.post(url + "/check", headers=headers).json()
    assert failed["successful"] == data["successful"]
    assert all("nicht erreichbar" in row["status"] for row in failed["rows"])
    assert not client.post(url + "/disable", headers=headers).json()["enabled"]
    assert client.post(url + "/check", headers=headers).status_code == 403


def test_optional_services(env, monkeypatch):
    from ldi.adapters.paperless import Paperless

    cfg, _ = env
    cfg.apple_ocr_url = "https://ocr.example.test"
    cfg.paperless_enabled = True
    monkeypatch.setattr("ldi.apple_ocr.lab_capabilities", lambda cfg: {"ldi_version": "1.1.0"})

    def fake(self, cfg):
        self.client = httpx.Client(
            base_url="https://archive.example.test",
            transport=httpx.MockTransport(
                lambda req: httpx.Response(200, headers={"X-Version": "v3.1.0"})
            ),
        )

    monkeypatch.setattr(Paperless, "__init__", fake)
    assert updates.installed(cfg, False)[updates.MAC] is None
    result = updates.installed(cfg, True)
    assert result[updates.MAC] == "1.1.0"
    assert result["Paperless-ngx"] == "3.1.0"
    data = updates.overview(
        cfg, {"checked": "synthetic", "catalogue": {"LDI": {"stable": {"version": "1.0"}}}}
    )
    assert (
        next(item for item in data["rows"] if item["name"] == updates.MAC)["status"]
        == "Installierte Version unbekannt"
    )


def test_mac_inventory_and_comparison(env, monkeypatch):
    cfg, sessions = env
    cfg.apple_ocr_url = "https://ocr.example.test"
    monkeypatch.setattr(updates, "packages", lambda: {"Docling": "2.0"})
    monkeypatch.setattr(updates, "tesseract_version", lambda: "5.1")
    info = {
        "ldi_version": "1.0",
        "components": {
            "Docling": "1.0",
            "PaddleOCR": "3.1",
            "MLX-VLM": "0.2",
            "unknown": "private",
        },
    }
    monkeypatch.setattr("ldi.apple_ocr.lab_capabilities", lambda cfg: info)
    monkeypatch.setattr(updates, "fetch", lambda project: {"stable": {"version": "2.0"}})
    updates.check(cfg, sessions, "enable")
    updates.check(cfg, sessions, "check")
    state = updates.check(cfg, sessions)
    rows = {r["name"]: r for r in state["rows"]}
    assert state["successful"]
    assert rows["Docling"]["updates"] == []
    assert rows["Mac · Docling"]["updates"] == ["stable"]
    assert rows["Mac · PaddleOCR"]["installed"] == "3.1"
    assert rows["Mac · MLX-VLM"]["runtime"] == "Mac · MLX"
    assert rows["Tesseract"]["status"] == "Nur Versionsanzeige"
    assert "private" not in str(rows)
    info.clear()
    rows = updates.check(cfg, sessions, "check")["rows"]
    assert not any(r["name"].startswith("Mac · ") for r in rows)
    assert next(r["installed"] for r in rows if r["name"] == updates.MAC) is None


def test_mac_capabilities_with_isolated_mlx(env, tmp_path, monkeypatch):
    from pydantic import SecretStr

    from ldi import component_versions as versions
    from ldi.apple_ocr import create_apple_app

    cfg, _ = env
    cfg.apple_ocr_token = SecretStr("x" * 40)
    python = tmp_path / "mlx-lab/bin/python"
    python.parent.mkdir(parents=True)
    python.touch()
    metadata = python.parent.parent / "lib/python3.12/site-packages/mlx_vlm-0.8.dist-info"
    metadata.mkdir(parents=True)
    (metadata / "METADATA").write_text("Name: mlx-vlm\nVersion: 0.8\n")
    monkeypatch.setattr("ldi.adapters.paddle_mlx.python_path", lambda: python)
    monkeypatch.setattr(versions, "packages", lambda: {"PaddleOCR": "3.2"})
    with TestClient(create_apple_app(cfg)) as client:
        url = "/lab-capabilities?version=1.5"
        assert client.get(url).status_code == 401
        result = client.get(url, headers={"Authorization": "Bearer " + "x" * 40})
        assert result.json()["components"] == {"PaddleOCR": "3.2", "MLX-VLM": "0.8"}


@pytest.mark.parametrize(
    "status,header,expected",
    [(200, "3.5.1", "3.5.1"), (200, "invalid", None), (302, "3.5.1", None), (403, "3.5.1", None)],
)
def test_paperless_through_bridge(env, monkeypatch, status, header, expected):
    from ldi.adapters.paperless import Paperless
    from ldi.mac_bridge import BridgeConfig, create_app

    cfg, _ = env
    cfg.paperless_enabled = True
    bridge = BridgeConfig(
        upstream=cfg.paperless_base,
        token="x" * 40,
        kind="paperless",
        upstream_authorization="Token synthetic",
    )
    seen = []

    def respond(request):
        seen.append(request.url.path)
        assert request.headers["authorization"] == "Token synthetic"
        return httpx.Response(
            status, headers={"X-Version": header, "Set-Cookie": "unrelated=value"}, json={}
        )

    with TestClient(create_app(bridge, httpx.MockTransport(respond))) as client:

        def forward(request):
            reply = client.get(
                request.url.path,
                headers={"Authorization": "Token " + "x" * 40},
                follow_redirects=False,
            )
            assert "set-cookie" not in reply.headers
            return httpx.Response(reply.status_code, headers=reply.headers)

        def fake(self, cfg):
            self.client = httpx.Client(
                base_url="https://bridge.example.test", transport=httpx.MockTransport(forward)
            )

        monkeypatch.setattr(Paperless, "__init__", fake)
        assert updates.installed(cfg, True)["Paperless-ngx"] == expected
    assert seen == ["/api/profile/"]
