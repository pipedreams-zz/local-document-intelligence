"""Manuelle, rein lesende Versionsprüfung ohne Installationsdaten in öffentlichen Anfragen."""

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from urllib.parse import quote

import httpx
from packaging.version import Version

from ldi import __version__
from ldi.component_versions import MAC_PACKAGES, MLX, packages, parse, tesseract_version
from ldi.db import Control

PROJECTS = {
    "LDI": "pipedreams-zz/local-document-intelligence",
    "Docling": "docling-project/docling",
    "PaddleOCR": "PaddlePaddle/PaddleOCR",
    "Paperless-ngx": "paperless-ngx/paperless-ngx",
}
MAC = "LDI Mac OCR"
KEY = "update_check"


MAC_PREFIX = "Mac · "


def project_for(name):
    if name == MAC:
        return "LDI"
    package = name.removeprefix(MAC_PREFIX)
    return package if package in PROJECTS else None


def runtime(name):
    if name == "Paperless-ngx":
        return "Integration"
    if name == MAC or name.startswith(MAC_PREFIX):
        return "Mac · MLX" if name.removeprefix(MAC_PREFIX) in MLX.values() else "Mac · OCR"
    return "LDI"


def installed(cfg, probe):
    result = {"LDI": __version__, **packages()}
    if probe:
        detected = tesseract_version()
        if detected:
            result["Tesseract"] = detected
    if cfg.apple_ocr_url:
        result[MAC] = None
        if probe:
            from ldi.apple_ocr import lab_capabilities

            try:
                info = lab_capabilities(cfg)
                if isinstance(info, dict):
                    result[MAC] = info.get("ldi_version")
                    components = info.get("components")
                    if isinstance(components, dict):
                        for name in MAC_PACKAGES:
                            if name in components:
                                result[MAC_PREFIX + name] = components[name]
            except (OSError, ValueError):
                pass
    if cfg.paperless_enabled:
        result["Paperless-ngx"] = None
        if probe:
            from ldi.adapters.paperless import Paperless

            try:
                with Paperless(cfg).client as client:
                    # Ausschließlich den Versionsheader auswerten, keine Profildaten lesen.
                    with client.stream("GET", "/api/profile/", timeout=4) as response:
                        response.raise_for_status()
                        result["Paperless-ngx"] = response.headers.get("X-Version")
            except (OSError, httpx.HTTPError, ValueError):
                pass
    return {k: str(parse(v)) if parse(v) else None for k, v in result.items()}


def highlights(body):
    groups = {"features": [], "fixes": [], "migration": []}
    heading = None
    for line in body[:30000].splitlines():
        text = line.strip().lstrip("#-* ").strip()
        if not text:
            continue
        category = None
        if re.search(
            r"breaking|incompatib|migration|deprecated|inkompatibel|upgrade|umstellung|vor dem update",
            text,
            re.I,
        ):
            category = "migration"
        elif re.search(
            r"\b(fix(?:es|ed)?|bug[- ]?fixes|fehler\w*|korrekturen|behoben)\b", text, re.I
        ):
            category = "fixes"
        elif re.search(
            r"\b(feat|features?|added|new|neu\w*|verbesserungen|unterstützt|enhancements?)\b",
            text,
            re.I,
        ):
            category = "features"
        if line.lstrip().startswith("#"):
            heading = category
            continue
        key = category or heading
        if key and len(groups[key]) < 3:
            groups[key].append(text[:220])
    return groups


def fetch(project):
    repo = PROJECTS[project]
    try:
        # Eigener Client je Projekt. Keine Anmeldedaten, gemeinsamen Cookies oder Redirects.
        with httpx.Client(timeout=5, trust_env=False, follow_redirects=False) as client:
            response = client.get(f"https://api.github.com/repos/{repo}/releases?per_page=30")
            response.raise_for_status()
            releases = response.json()
        if not isinstance(releases, list):
            return None
        channels = {}
        for item in releases:
            if not isinstance(item, dict) or item.get("draft"):
                continue
            tag = item.get("tag_name")
            v = parse(tag)
            if not v:
                continue
            channel = "preview" if v.is_prerelease or item.get("prerelease") else "stable"
            if channel in channels and Version(channels[channel]["version"]) >= v:
                continue
            body = item.get("body")
            channels[channel] = dict(
                version=str(v),
                tag=tag,
                url=f"https://github.com/{repo}/releases/tag/{quote(tag, safe='')}",
                notes=highlights(body if isinstance(body, str) else ""),
            )
        return channels
    except (httpx.HTTPError, ValueError, OSError):
        return None


def overview(cfg, state):
    rows = []
    inventory = installed(cfg, False)
    for name, value in state.get("remote", {}).items():
        if name == "Tesseract" or (cfg.apple_ocr_url and name.startswith(MAC_PREFIX)):
            inventory[name] = value
    for name, local in inventory.items():
        project = project_for(name)
        if name in (MAC, "Paperless-ngx"):
            local = state.get("remote", {}).get(name)
        channels = state.get("catalogue", {}).get(project)
        status = "Nicht geprüft"
        updates = []
        if state.get("checked"):
            if project is None:
                status = "Nur Versionsanzeige" if local else "Installierte Version unbekannt"
            elif channels is None:
                status = "Quelle nicht erreichbar oder ungültig"
            elif not local:
                status = "Installierte Version unbekannt"
            elif not channels:
                status = "Keine Versionsangaben"
            else:
                updates = [
                    k for k, item in channels.items() if Version(item["version"]) > Version(local)
                ]
                if "stable" in updates:
                    status = "Update verfügbar"
                elif "preview" in updates:
                    status = "Neue Vorabversion"
                elif "stable" not in channels:
                    status = "Nur Vorabversionen bekannt"
                else:
                    status = "Kein neueres Release gefunden"
        rows.append(
            dict(
                name=name,
                runtime=runtime(name),
                installed=local,
                status=status,
                channels=channels or {},
                updates=updates,
            )
        )
    return dict(
        enabled=state.get("enabled", False),
        checked=state.get("checked"),
        successful=state.get("successful"),
        rows=rows,
    )


def check(cfg, sessions, action="status"):
    with sessions() as s:
        record = s.get(Control, KEY)
        state = dict(record.value) if record else {}
    if action == "status":
        return overview(cfg, state)
    if action == "check":
        if not state.get("enabled"):
            raise PermissionError
        with ThreadPoolExecutor(max_workers=4) as pool:
            catalogue = dict(zip(PROJECTS, pool.map(fetch, PROJECTS), strict=True))
        versions = installed(cfg, True)
        state["remote"] = {
            k: v
            for k, v in versions.items()
            if k in (MAC, "Paperless-ngx", "Tesseract") or k.startswith(MAC_PREFIX)
        }
        state["catalogue"] = catalogue
        state["checked"] = datetime.now(UTC).isoformat()
        if all(
            v and (project_for(k) is None or catalogue[project_for(k)]) for k, v in versions.items()
        ):
            state["successful"] = state["checked"]
    else:
        state["enabled"] = action == "enable"
    with sessions.begin() as s:
        current = s.get(Control, KEY, with_for_update=True)
        if action == "check" and (not current or not current.value.get("enabled")):
            raise PermissionError
        if current:
            current.value = state
        else:
            s.add(Control(key=KEY, value=state))
    return overview(cfg, state)
