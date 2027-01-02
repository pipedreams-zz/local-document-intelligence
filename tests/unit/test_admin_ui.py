import pytest
from fastapi.testclient import TestClient

from ldi.admin_ui import create_admin_app
from ldi.db import Control, Document


def test_admin_access_controls_and_reindex(env, principal, processed):
    cfg, sessions = env
    cfg.principals = [principal]
    client = TestClient(
        create_admin_app(cfg, sessions, "admin-secret", principal), base_url="http://localhost"
    )
    headers = {"x-ldi-review-session": "admin-secret"}
    assert client.get("/").status_code == 200
    assert "admin-secret" not in client.get("/").text
    assert client.get("/").headers["cache-control"] == "no-store"
    assert client.get("/backend/v1/admin/status").status_code == 401
    assert (
        client.get(
            "/backend/v1/admin/status", headers={"x-ldi-review-session": "review-secret"}
        ).status_code
        == 401
    )
    assert (
        client.get(
            "/backend/v1/admin/status",
            headers={"Authorization": "Bearer " + principal.token.get_secret_value()},
        ).status_code
        == 401
    )
    data = client.get("/backend/v1/admin/status", headers=headers).json()
    assert data["documents"][0]["id"] == processed
    assert data["worker"]["state"] == "unmanaged"
    assert data["paperless"] == {"enabled": False, "base": None}
    cfg.paperless_enabled, cfg.paperless_base = True, "https://archive.example.test"
    data = client.get("/backend/v1/admin/status", headers=headers).json()
    assert data["paperless"] == {"enabled": True, "base": "https://archive.example.test"}
    cfg.paperless_enabled = False
    assert client.post("/backend/v1/admin/worker/restart", headers=headers).status_code == 409
    assert client.post("/backend/v1/control/pause", headers=headers).status_code == 200
    with sessions() as s:
        assert s.get(Control, "paused").value["enabled"]
    with sessions.begin() as s:
        d = s.get(Document, processed)
        d.fields = {"title": "Manuell"}
        generation = d.generation
    assert (
        client.post("/backend/v1/documents/" + processed + "/reindex", headers=headers).status_code
        == 200
    )
    with sessions() as s:
        d = s.get(Document, processed)
        assert d.generation == generation + 1
        assert d.fields["title"] == "Manuell"
    with sessions.begin() as s:
        s.get(Document, processed).domain = "private-other"
    assert client.get("/backend/v1/admin/status", headers=headers).json()["documents"] == []
    assert (
        client.post("/backend/v1/documents/" + processed + "/reindex", headers=headers).status_code
        == 404
    )
    assert client.get("/", headers={"host": "evil.example"}).status_code == 400


def test_admin_rejects_review_principal(env, principal):
    cfg, sessions = env
    principal.role = "review"
    cfg.principals = [principal]
    with pytest.raises(ValueError):
        create_admin_app(cfg, sessions, "secret", principal)


def test_supervisor_restarts_only_own_child(env, monkeypatch):
    from ldi.worker_supervisor import WorkerSupervisor

    cfg, _ = env
    children = []

    class Child:
        pid = 123

        def __init__(self):
            self.done = False

        def poll(self):
            return 0 if self.done else None

        def terminate(self):
            self.done = True

        def wait(self, timeout):
            assert self.done

    def spawn(*args, **kwargs):
        assert args[0][-1] == "worker"
        child = Child()
        children.append(child)
        return child

    monkeypatch.setattr("ldi.worker_supervisor.subprocess.Popen", spawn)
    supervisor = WorkerSupervisor(cfg)
    supervisor.start()
    assert supervisor.status()["state"] == "running"
    assert supervisor.restart()
    supervisor.thread.join(2)
    assert len(children) == 2 and children[0].done
    supervisor.close()
    assert children[1].done
    assert not supervisor.restart()
