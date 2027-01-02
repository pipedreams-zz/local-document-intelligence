"""Isolierter Compose-Test mit synthetischen Daten: Start, Update und ein Dokument von der
Inbox bis zur Suche. Benötigt LDI_TEST_IMAGE und LDI_DOCLING_MODELS (fetch_docling_models.py).
"""

import base64
import http.client
import json
import os
import secrets
import socket
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

from container_models import CERT, CHAT_MODEL, EMBEDDING_MODEL, HOST, TOKEN
from fetch_docling_models import MANIFEST, verify

ROOT = Path(__file__).resolve().parents[1]
models = Path(os.environ.get("LDI_DOCLING_MODELS", "")).resolve()
if not os.environ.get("LDI_DOCLING_MODELS") or verify(models) or not (models / MANIFEST).is_file():
    raise SystemExit("LDI_DOCLING_MODELS: geprüfte Modelle fehlen, siehe fetch_docling_models.py")

with socket.socket() as listener:
    listener.bind(("127.0.0.1", 0))
    test_port = listener.getsockname()[1]
project = "ldi-easy-test-" + uuid.uuid4().hex[:8]
network = project + "-proxy"
volume = project + "_ldi_state"
model_server = project + "-models"
root = Path(tempfile.mkdtemp(prefix=project))
override = root / "ports.yaml"
override.write_text(f'services:\n  ldi:\n    ports: ["127.0.0.1:{test_port}:8080"]\n')
env = {
    **os.environ,
    "LDI_IMAGE": os.environ.get("LDI_UPGRADE_FROM") or os.environ["LDI_TEST_IMAGE"],
    "LDI_HOST": "ldi.example.test",
    "LDI_CHAT_BASE": f"https://{HOST}/v1",
    "LDI_CHAT_MODEL": CHAT_MODEL,
    "LDI_CHAT_TOKEN": TOKEN,
    "LDI_PROXY_NETWORK": network,
}
compose = [
    "docker",
    "compose",
    "-p",
    project,
    "-f",
    "infra/portable/portainer-easy.yml",
    "-f",
    str(override),
]


def run(args, check=True, input=None):
    result = subprocess.run(args, env=env, capture_output=True, encoding="utf-8", input=input)
    if check and result.returncode:
        raise AssertionError(f"{args[:3]} fehlgeschlagen: {result.stderr[-2000:]}")
    return result


def inside(code, input=None):
    """Python im laufenden LDI-Container ausführen."""
    return run(compose + ["exec", "-T", "ldi", "python", "-c", code], input=input).stdout.strip()


def request(path, method="GET", body=None, cookie=None, timeout=5):
    conn = http.client.HTTPConnection("127.0.0.1", test_port, timeout=timeout)
    headers = {"Host": "ldi.example.test", "Origin": "https://ldi.example.test"}
    if cookie:
        headers["Cookie"] = cookie
    if body is not None:
        headers["Content-Type"] = "application/json"
    conn.request(method, path, json.dumps(body) if body is not None else None, headers)
    r = conn.getresponse()
    out = (r.status, dict(r.getheaders()), r.read())
    conn.close()
    return out


def ready():
    for _ in range(60):
        try:
            if request("/login")[0] == 200:
                return
        except OSError:
            pass
        time.sleep(1)
    raise AssertionError("Startzeitlimit")


def start_model_server():
    source = (ROOT / "scripts/container_models.py").read_text(encoding="utf-8")
    run(
        ["docker", "run", "-d", "--name", model_server, "--network", network]
        + ["--network-alias", HOST, "--tmpfs", "/tmp", "--entrypoint", "python"]
        + [os.environ["LDI_TEST_IMAGE"], "-c", source]
    )
    for _ in range(30):
        if "bereit" in run(["docker", "logs", model_server]).stdout:
            return run(["docker", "exec", model_server, "cat", CERT]).stdout
        time.sleep(1)
    raise AssertionError("Nachgebildeter Modellserver startet nicht")


def model_requests():
    code = (
        "import ssl,urllib.request as u;c=ssl._create_unverified_context();"
        "print(u.urlopen('https://127.0.0.1/counts',context=c).read().decode())"
    )
    return json.loads(run(["docker", "exec", model_server, "python", "-c", code]).stdout)


def api(path, cookie, body=None):
    status, _, raw = request(
        "/backend/v1" + path, "POST" if body is not None else "GET", body, cookie, timeout=120
    )
    assert status == 200, (path, status, raw[:500])
    return json.loads(raw)


def wait_for(stage, document, cookie, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        detail = api("/reviews/" + document, cookie)
        for job in detail["jobs"]:
            assert job["state"] not in {"failed", "needs_review"}, job
            assert not job["error"], job
        if any(j["stage"].startswith(stage) and j["state"] == "succeeded" for j in detail["jobs"]):
            return detail
        time.sleep(2)  # Unter dem Anfragelimit von 60 je Minute bleiben.
    raise AssertionError(f"Zeitlimit: {stage}, Aufträge: {detail['jobs']}")


def document_flow(cookie):
    """Synthetischer Scan: Inbox, Docling mit Tesseract, Auswertung, Freigabe, Index, Frage."""
    ca = start_model_server()
    run(
        ["docker", "run", "--rm", "--network", "none", "--user", "0", "--entrypoint", "sh"]
        + ["-v", volume + ":/state", "-v", f"{models}:/models:ro", os.environ["LDI_TEST_IMAGE"]]
        + ["-c", 'cp -r /models/. "$0" && chown -R 1000:1000 "$0"']
        + ["/state/installation/models/docling"]
    )
    settings = {
        "remote_ca": "/state/installation/config/test-ca.pem",
        "embedding_base": f"https://{HOST}/v1",
        "embedding_model": EMBEDDING_MODEL,
        "embedding_token": TOKEN,
    }
    inside(
        "import json,os,sys,yaml;from pathlib import Path;from ldi.config import Settings;"
        "from ldi.intake import atomic_write;new,ca=json.load(sys.stdin);"
        "p=Path(os.environ['LDI_CONFIG']);d=yaml.safe_load(p.read_text());d.update(new);"
        "atomic_write(Path(new['remote_ca']),ca.encode());Settings.model_validate(d);"
        "atomic_write(p,yaml.safe_dump(d,sort_keys=False).encode())",
        json.dumps([settings, ca]),
    )
    run(compose + ["restart"])
    ready()
    scan = base64.b64encode((ROOT / "tests/fixtures/03-scan.pdf").read_bytes()).decode()
    inside(
        "import base64,sys;from ldi.config import load_settings;"
        "(load_settings().inbox/'synthetischer-scan.pdf').write_bytes(base64.b64decode(sys.stdin.read()))",
        scan,
    )
    for _ in range(45):
        documents = api("/reviews?status=pending", cookie)
        if documents:
            break
        time.sleep(2)
    assert len(documents) == 1, "Scan wurde nicht aus der Inbox übernommen"
    document = documents[0]["id"]
    wait_for("extract", document, cookie, 300)
    detail = wait_for("classify", document, cookie, 60)
    fields = detail["proposal"]["fields"]
    expected = {
        "title": "Rechnung LDI-003",
        "type": "invoice",
        "document_date": "2026-01-15",
        "amount": "30.00",
        "currency": "EUR",
        "invoice_number": "LDI-003",
    }
    assert {k: fields.get(k) for k in expected} == expected, fields
    assert detail["proposal"]["joint_ocr"]["engines"] == ["docling"]
    assert all(fields["evidence"].get(k) for k in expected), fields["evidence"]
    assert model_requests()["passages"] == 0, "Ungeprüfter Inhalt ging an den Embedding-Server"
    api(
        "/reviews/" + document,
        cookie,
        {
            "revision": detail["revision"],
            "generation": detail["generation"],
            "action": "accept",
            "reason": "Synthetischer Test",
        },
    )
    wait_for("embed:", document, cookie, 60)
    indexed = model_requests()
    assert indexed["passages"] > 0 and indexed["queries"] == 0, indexed
    result = api("/ask", cookie, {"query": "Wie hoch ist der Gesamtbetrag der Rechnung LDI-003?"})
    assert "30.00 EUR" in result["answer"] and result["retrieval"] == "hybrid", result
    assert {s["document_id"] for s in result["sources"]} == {document}, result
    asked = model_requests()
    assert asked["queries"] == 1 and asked["passages"] == indexed["passages"], asked
    print("Synthetischer Scan von der Inbox bis zur belegten Antwort: bestanden.")


run(["docker", "network", "create", network])
try:
    run(compose + ["up", "-d"])
    ready()
    assert request("/admin")[0] == 401
    token = run(
        compose + ["exec", "-T", "ldi", "python", "-m", "ldi.container_runtime", "--setup-token"]
    ).stdout.strip()
    password = secrets.token_urlsafe(32)
    status, headers, _ = request("/auth/login", "POST", {"setup": token, "password": password})
    assert status == 200
    cookie = headers["set-cookie"].split(";")[0]
    assert request("/admin", cookie=cookie)[0] == 200
    assert request("/admin-backend/v1/admin/ocr-profiles", cookie=cookie)[0] == 200
    if os.environ.get("LDI_UPGRADE_FROM"):
        env["LDI_IMAGE"] = os.environ["LDI_TEST_IMAGE"]
        run(compose + ["up", "-d", "--force-recreate"])
        ready()
        assert request("/admin", cookie=cookie)[0] == 200
        assert request("/admin-backend/v1/admin/ocr-profiles", cookie=cookie)[0] == 200
        print("Update mit vorhandenem Volume und bestehender Anmeldung bestanden.")
    run(compose + ["restart"])
    ready()
    assert request("/admin", cookie=cookie)[0] == 200
    assert (
        "kein Einrichtungscode"
        in run(
            compose
            + ["exec", "-T", "ldi", "python", "-m", "ldi.container_runtime", "--setup-token"]
        ).stdout
    )
    uid = run(compose + ["exec", "-T", "ldi", "id", "-u"]).stdout.strip()
    assert uid == "1000"
    print(
        "Compose-Neuinstallation mit frischem Named Volume, UID 1000, Anmeldung, OCR-API und Sitzungserhalt nach Neustart: bestanden."
    )
    document_flow(cookie)
finally:
    run(["docker", "rm", "-f", model_server], check=False)
    run(compose + ["down", "--timeout", "30"], check=False)
    run(["docker", "volume", "rm", volume], check=False)
    run(["docker", "network", "rm", network], check=False)
    import shutil

    shutil.rmtree(root)
print("Nur temporäre Testressourcen entfernt.")
