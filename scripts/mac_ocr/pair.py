"""Einmalige Kopplung in der Portainer-Konsole. Token nur verdeckt einlesen."""

import base64
import getpass
import ipaddress
import json
import os
import ssl
import sys
from pathlib import Path

import httpx
import yaml

from ldi.config import Settings
from ldi.intake import atomic_write


def pair(path, code):
    value = json.loads(base64.urlsafe_b64decode(code))
    host = ipaddress.IPv4Address(value["ip"])
    url = f"https://{host}:8094"
    ca = value["cert"]
    token = value["token"]
    cfg = yaml.safe_load(path.read_text())
    if cfg.get("apple_ocr_url") not in (None, "", url):
        raise SystemExit("Bereits mit anderem Mac verbunden. Konfiguration prüfen.")
    cert = path.with_name("mac-ocr-ca.pem")
    cfg.update(
        apple_ocr_url=url,
        apple_ocr_token=token,
        apple_ocr_ca=str(cert),
        ocr_engine="apple",
        extraction_mode="apple_direct",
        mlx_remote=value["mlx"],
    )
    cfg["remote_allowlist"] = sorted(set(cfg.get("remote_allowlist", [])) | {url})
    Settings.model_validate(cfg)
    with httpx.Client(
        verify=ssl.create_default_context(cadata=ca), trust_env=False, timeout=10
    ) as client:
        client.get(
            url + "/lab-capabilities?version=1.8", headers={"Authorization": "Bearer " + token}
        ).raise_for_status()
    backup = path.with_name("server.before-mac.yaml")
    if not backup.exists():
        atomic_write(backup, path.read_bytes())
    atomic_write(cert, ca.encode())
    atomic_write(path, yaml.safe_dump(cfg, sort_keys=False).encode())


if __name__ == "__main__":
    os.umask(0o077)
    if not sys.stdin.isatty():
        raise SystemExit("Interaktive Konsole erforderlich")
    try:
        pair(
            Path(os.environ["LDI_CONFIG"]),
            getpass.getpass("Privaten Kopplungscode einfügen und Enter drücken: ").strip(),
        )
    except Exception as exc:
        raise SystemExit(
            f"Kopplung fehlgeschlagen ({type(exc).__name__}). Code, IP, Firewall und Dienst prüfen."
        ) from None
    print("Verbindung geprüft und gespeichert. Jetzt LDI-Container neu starten.")
