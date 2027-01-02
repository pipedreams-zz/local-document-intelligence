"""Linux-Containerstarter; ausschließlich eigene LDI-Kindprozesse."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import signal
import subprocess
import sys
import time
from pathlib import Path

from filelock import FileLock

from ldi.config import load_settings
from ldi.intake import atomic_write
from ldi.launcher import PORTS, serve
from ldi.web_auth import AuthStore


def run():
    os.umask(0o077)
    cfg = load_settings()
    cfg.data_root.mkdir(parents=True, exist_ok=True)
    try:
        cfg.inbox.mkdir(parents=True, exist_ok=True)
    except OSError:
        print("Inbox nicht erreichbar; Hinweis in der Administration beachten.", flush=True)
    folder = cfg.data_root / "container"
    folder.mkdir(exist_ok=True)
    with FileLock(str(folder / "runtime.lock"), timeout=0):
        subprocess.run(
            [sys.executable, "-c", "from ldi.cli import main; main()", "db", "upgrade"], check=True
        )
        AuthStore(cfg.data_root)
        state = folder / "session.json"
        atomic_write(
            state, json.dumps({n: secrets.token_urlsafe(32) for n in ("admin", "review")}).encode()
        )
        stopped = False

        def stop(*_):
            nonlocal stopped
            stopped = True

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        commands = [
            [sys.executable, "-m", "ldi.container_runtime", "--service", n, "--state", str(state)]
            for n in PORTS
        ]
        if cfg.public_origin:
            commands = [[sys.executable, "-m", "ldi.public_web"]]
        commands.append(
            [sys.executable, "-c", "from ldi.cli import main; main()", "scan", "--watch"]
        )
        children = []
        try:
            for command in commands:
                children.append(subprocess.Popen(command))
            print(
                "LDI-Container gestartet. Passwort-Einrichtung siehe Installationsanleitung.",
                flush=True,
            )
            while not stopped:
                if any(p.poll() is not None for p in children):
                    raise RuntimeError("LDI-Teildienst beendet; Container wird geordnet beendet")
                time.sleep(1)
        finally:
            for child in children:
                if child.poll() is None:
                    child.terminate()
            for child in children:
                child.wait(timeout=cfg.process_timeout + cfg.http_timeout + 60)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service", choices=PORTS)
    parser.add_argument("--state", type=Path)
    parser.add_argument("--setup-token", action="store_true")
    args = parser.parse_args()
    if args.setup_token:
        token = AuthStore(load_settings().data_root).read().get("setup")
        print(token or "Passwort bereits eingerichtet; kein Einrichtungscode mehr vorhanden.")
    elif args.service:
        if not args.state:
            parser.error("--state erforderlich")
        serve(args.service, args.state, host="0.0.0.0")
    else:
        run()


if __name__ == "__main__":
    main()
