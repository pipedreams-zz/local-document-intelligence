"""Lokale Installation und Versionswechsel für den Mac-OCR-Dienst."""

import base64
import fcntl
import hashlib
import io
import ipaddress
import json
import os
import plistlib
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

BUILD = 1
REPO = "pipedreams-zz/local-document-intelligence"
SRC = Path(__file__).resolve().parents[2]
BASE = Path.home() / "Library/Application Support/LDI Mac OCR"
CURRENT = BASE / "current"
CFG = BASE / "server.yaml"
LABEL = "de.ldi.office.ocr"
AGENT = Path.home() / f"Library/LaunchAgents/{LABEL}.plist"
DOMAIN = f"gui/{os.getuid()}"
UV = BASE / "uv"
MODELS = BASE / "data/models"


def run(*args, **kwargs):
    return subprocess.run(list(map(str, args)), check=True, **kwargs)


def write(path, data):
    temp = path.with_suffix(".new")
    temp.write_bytes(data)
    temp.replace(path)


def configure(ip):
    ip = ipaddress.IPv4Address(ip)
    if not ip.is_private or ip.is_loopback or ip.is_unspecified or ip.is_link_local:
        raise SystemExit("Private LAN-Adresse des Macs erforderlich.")
    ip = str(ip)
    with socket.socket() as sock:
        sock.bind((ip, 8094))
    conf = BASE / "tls.cnf"
    conf.write_text(f"""[req]
prompt=no
distinguished_name=dn
x509_extensions=ext
[dn]
CN=LDI Mac OCR
[ext]
subjectAltName=IP:{ip}
basicConstraints=critical,CA:TRUE
keyUsage=critical,digitalSignature,keyEncipherment,keyCertSign
extendedKeyUsage=serverAuth
subjectKeyIdentifier=hash
""")
    run(
        "/usr/bin/openssl",
        "req",
        "-new",
        "-x509",
        "-newkey",
        "rsa:3072",
        "-nodes",
        "-days",
        "825",
        "-config",
        conf,
        "-keyout",
        BASE / "key.pem",
        "-out",
        BASE / "cert.pem",
        stderr=subprocess.DEVNULL,
    )
    MODELS.mkdir(parents=True, exist_ok=True)
    data = BASE / "data"
    write(BASE / "ip", ip.encode())
    write(
        CFG,
        json.dumps(
            dict(
                database_url="sqlite:///" + str(data / "unused.db"),
                data_root=str(data),
                inbox=str(data / "inbox"),
                docling_artifacts=str(MODELS / "docling"),
                ocr_engine="apple",
                full_page_ocr=True,
                apple_ocr_token=secrets.token_urlsafe(48),
                process_timeout=1800,
            )
        ).encode(),
    )


def check():
    ip = (BASE / "ip").read_text()
    ctx = ssl.create_default_context(cafile=str(BASE / "cert.pem"))
    client = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=ctx)
    )
    req = urllib.request.Request(
        f"https://{ip}:8094/lab-capabilities?version=1.8",
        headers={"Authorization": "Bearer " + json.loads(CFG.read_text())["apple_ocr_token"]},
    )
    with client.open(req, timeout=3) as response:
        return json.load(response)


def start(path):
    ip = (BASE / "ip").read_text()
    args = [
        path / ".venv/bin/python",
        "-m",
        "ldi.apple_ocr",
        "--host",
        ip,
        "--port",
        "8094",
        "--cert",
        BASE / "cert.pem",
        "--key",
        BASE / "key.pem",
    ]
    plist = dict(
        Label=LABEL,
        ProgramArguments=list(map(str, args)),
        WorkingDirectory=str(path),
        RunAtLoad=True,
        KeepAlive=True,
        ThrottleInterval=20,
        StandardErrorPath=str(BASE / "service.log"),
        EnvironmentVariables=dict(
            LDI_CONFIG=str(CFG),
            HF_HUB_OFFLINE="1",
            TRANSFORMERS_OFFLINE="1",
            HF_DATASETS_OFFLINE="1",
        ),
    )
    AGENT.parent.mkdir(parents=True, exist_ok=True)
    write(AGENT, plistlib.dumps(plist))
    run("launchctl", "bootstrap", DOMAIN, AGENT)
    for _ in range(45):
        try:
            check()
            return
        except OSError:
            time.sleep(1)
    raise RuntimeError("Dienststart fehlgeschlagen. service.log prüfen.")


def activate(path):
    previous = CURRENT.resolve() if CURRENT.exists() else None
    if not previous and AGENT.exists():
        raise SystemExit("Vorhandenen LaunchAgent prüfen.")
    for status in (BASE / "data/apple-ocr-jobs").glob("*/status.json"):
        if json.loads(status.read_text())["state"] in ("queued", "running"):
            raise SystemExit("Bitte laufende OCR abwarten und erneut starten.")
    if previous:
        run("launchctl", "bootout", DOMAIN + "/" + LABEL)
    try:
        start(path)
        link = BASE / "next"
        link.unlink(missing_ok=True)
        link.symlink_to(path)
        link.replace(CURRENT)
    except BaseException:
        subprocess.run(["launchctl", "bootout", DOMAIN + "/" + LABEL], check=False)
        if previous:
            start(previous)
        else:
            AGENT.unlink(missing_ok=True)
        raise


def prepare(path, mlx=False):
    os.environ["UV_PYTHON_INSTALL_DIR"] = str(BASE / "python")
    run(
        UV,
        "sync",
        "--managed-python",
        "--python",
        "3.12",
        "--locked",
        "--no-dev",
        "--extra",
        "ocr",
        *(["--extra", "paddle"] if mlx else []),
        cwd=path,
    )
    py = path / ".venv/bin/python"
    run(
        py,
        "-c",
        "from ocrmac import ocrmac; from ldi.apple_ocr import create_apple_app; from ldi.config import load_settings; load_settings()",
        env={**os.environ, "LDI_CONFIG": str(CFG)},
        cwd=path,
    )
    if mlx:
        target = path / ".venv/mlx-lab"
        run(UV, "venv", "--python", py, target, cwd=path)
        run(
            UV,
            "pip",
            "install",
            "--python",
            target / "bin/python",
            "-r",
            path / "scripts/mlx-lab-requirements.txt",
            cwd=path,
        )
        run(target / "bin/python", "-c", "import mlx_vlm")


def install():
    if CURRENT.exists() and int((CURRENT / "BUILD").read_text()) >= BUILD:
        print("Diese oder eine neuere Version ist installiert.")
        return
    if not CFG.exists():
        while True:
            ip = input("Feste LAN-IP dieses Macs eingeben: ").strip()
            try:
                configure(ip)
                break
            except (ipaddress.AddressValueError, OSError) as exc:
                print("Bitte lokale IPv4-Adresse und freien Port 8094 prüfen.", exc)
    location = Path(tempfile.mkdtemp(dir=BASE, prefix=f"build-{BUILD}-"))
    shutil.copytree(
        SRC,
        location,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns(".venv", ".git", "__pycache__", "dist"),
    )
    (location / "BUILD").write_text(str(BUILD))
    prepare(location, (BASE / "mlx").exists())
    activate(location)
    print("Apple Vision ist bereit. Für die Portainer-Kopplung Verbindung.command öffnen.")


def models():
    if (
        input("Docling Layout und Tabellen jetzt einmalig herunterladen? [ja/nein] ")
        .strip()
        .lower()
        == "ja"
    ):
        download("docling", "setup_docling_models.py")
    if (
        input(
            "Paddle CPU und MLX samt PaddleOCR-VL 1.8 jetzt einmalig installieren und herunterladen? [ja/nein] "
        )
        .strip()
        .lower()
        == "ja"
    ):
        location = Path(tempfile.mkdtemp(dir=BASE, prefix="paddle-"))
        shutil.copytree(
            CURRENT,
            location,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns(".venv", "__pycache__"),
        )
        prepare(location, True)
        download("paddleocr-vl", "setup_paddle_models.py", location)
        activate(location)
        (BASE / "mlx").touch()
        print("Bitte Verbindung.command erneut ausführen, um MLX in LDI zu aktivieren.")


def download(name, script, location=CURRENT):
    target = MODELS / name
    if name == "paddleocr-vl":
        run(
            location / ".venv/bin/python",
            location / "scripts" / script,
            "--destination",
            target,
            "--allow-download",
            cwd=location,
        )
        return
    if (target / "ldi-model-manifest.json").exists():
        print("Modelle bereits vorhanden.")
        return
    with tempfile.TemporaryDirectory(dir=MODELS) as temp:
        run(
            location / ".venv/bin/python",
            location / "scripts" / script,
            "--destination",
            temp,
            "--allow-download",
            cwd=location,
        )
        Path(temp).rename(target)


def pair():
    check()
    code = dict(
        ip=(BASE / "ip").read_text(),
        token=json.loads(CFG.read_text())["apple_ocr_token"],
        cert=(BASE / "cert.pem").read_text(),
        mlx=(BASE / "mlx").exists(),
    )
    cmd = (
        "/app/.venv/bin/python -c 'exec("
        + repr((CURRENT / "scripts/mac_ocr/pair.py").read_text()).replace("'", "'\\''")
        + ")'"
    )
    run("/usr/bin/pbcopy", input=cmd.encode())
    input(
        "Befehl kopiert. In der LDI-Containerkonsole einfügen und dort Enter drücken. Bei der Codeabfrage hier Enter drücken."
    )
    run("/usr/bin/pbcopy", input=base64.urlsafe_b64encode(json.dumps(code).encode()))
    input(
        "Privater Code kopiert. Nur in die verdeckte Abfrage einfügen. Danach hier Enter zum Leeren der Zwischenablage."
    )
    run("/usr/bin/pbcopy", input=b"")


def update():
    raw = run(
        "/usr/bin/curl",
        "-fsS",
        f"https://api.github.com/repos/{REPO}/releases?per_page=100",
        capture_output=True,
    ).stdout
    choices = []
    for release in json.loads(raw):
        for a in release["assets"]:
            match = re.fullmatch(r"LDI-Mac-OCR-(\d+)\.zip", a["name"])
            if match and not release["draft"]:
                choices.append((int(match[1]), a))
    if not choices:
        raise SystemExit("Kein veröffentlichtes Mac-Paket gefunden.")
    number, asset = max(choices, key=lambda item: item[0])
    if number <= int((CURRENT / "BUILD").read_text()):
        print("Bereits aktuell.")
        return
    url = asset["browser_download_url"]
    if not url.startswith(f"https://github.com/{REPO}/releases/download/"):
        raise SystemExit("Ungültige Quelle")
    data = run(
        "/usr/bin/curl",
        "--proto",
        "=https",
        "--proto-redir",
        "=https",
        "-fsSL",
        url,
        capture_output=True,
    ).stdout
    if asset.get("digest") != "sha256:" + hashlib.sha256(data).hexdigest():
        raise SystemExit("Prüfsumme falsch")
    with tempfile.TemporaryDirectory() as temp:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            archive.extractall(temp)
        run("/bin/zsh", Path(temp) / "LDI Mac OCR/Installieren.command")


if __name__ == "__main__":
    os.umask(0o077)
    BASE.mkdir(parents=True, exist_ok=True)
    with (BASE / "manage.lock").open("a") as lock:
        # Der heruntergeladene Installer übernimmt die Sperre beim Versionswechsel.
        if sys.argv[1] != "update":
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        {
            "install": install,
            "models": models,
            "pair": pair,
            "update": update,
            "status": lambda: print("Build", (CURRENT / "BUILD").read_text(), check()),
        }[sys.argv[1]]()
