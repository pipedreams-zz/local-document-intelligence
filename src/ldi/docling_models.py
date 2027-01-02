"""Docling-Modelle ausdrücklich bereitstellen; weder Start noch Worker rufen dies auf."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import urllib.request
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from filelock import FileLock, Timeout

from ldi.intake import atomic_write

MANIFEST = "ldi-model-manifest.json"


@dataclass(frozen=True)
class ModelFile:
    repo: str
    revision: str
    path: str
    size: int
    sha256: str

    @property
    def target(self):
        # Ordnerschema von Docling: „/“ im Repositorynamen wird zu „--“.
        return Path(self.repo.replace("/", "--")) / self.path

    @property
    def url(self):
        return f"https://huggingface.co/{self.repo}/resolve/{self.revision}/{self.path}"


_LAYOUT = ("docling-project/docling-layout-heron", "8f39ad3c0b4c58e9c2d2c84a38465abf757272d8")
_TABLES = ("docling-project/docling-models", "fc0f2d45e2218ea24bce5045f58a389aed16dc23")
LICENSES = {_LAYOUT[0]: "Apache-2.0", _TABLES[0]: "CDLA-Permissive-2.0"}
# Nur Layout und genaues Tabellenmodell, passend zur Docling-Version in uv.lock.
FILES = (
    ModelFile(
        *_LAYOUT,
        "config.json",
        3268,
        "fdea30805ce2f5666b147fca941dcdd27ad468e27d6ed21902207d3da056a97d",
    ),
    ModelFile(
        *_LAYOUT,
        "preprocessor_config.json",
        444,
        "cd38cd59999e7a95d68e487fbe5132df3d4e5c32a0836add57e6126ba0c4eaf1",
    ),
    ModelFile(
        *_LAYOUT,
        "model.safetensors",
        171658996,
        "00333a43451945aaf89db8ca9c0a17e75d1537c17db60fdb91aa95f4c7929e0c",
    ),
    ModelFile(
        *_TABLES,
        "model_artifacts/tableformer/accurate/tm_config.json",
        7060,
        "984e122ceb8ccf84d84c9d2882f6f2302a44b4f1e577babd6289892c36f3cffd",
    ),
    ModelFile(
        *_TABLES,
        "model_artifacts/tableformer/accurate/tableformer_accurate.safetensors",
        212758388,
        "2a7d6c924b3cd12fb99a09280ca9c33a89c5d60b93253617d2e088c1a40374d9",
    ),
)


class ModelSetupError(ValueError):
    pass


def ready(root):
    """Erst das zuletzt geschriebene Manifest macht einen Ordner nutzbar."""
    return bool(root and (root / MANIFEST).is_file())


def required(cfg):
    """Braucht das aktive OCR-Profil lokale Docling-Modelle?"""
    from ldi.ocr_profiles import effective_settings

    cfg = effective_settings(cfg)
    return cfg.extraction_mode == "docling" and not (
        cfg.ocr_engine == "apple" and cfg.apple_ocr_url
    )


def describe():
    return [
        {
            "source": "https://huggingface.co/" + repo,
            "revision": next(f.revision for f in FILES if f.repo == repo),
            "license": license_,
            "megabytes": round(sum(f.size for f in FILES if f.repo == repo) / 1e6),
        }
        for repo, license_ in LICENSES.items()
    ]


def _digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _open(file, source):
    if source:
        return (source / file.target).open("rb")
    return urllib.request.urlopen(file.url, timeout=60)


def install(root, source=None, report=print, files=FILES):
    """Fehlende Dateien laden oder kopieren, prüfen und zuletzt das Manifest schreiben."""
    if ready(root):
        report("Modelle sind bereits eingerichtet; der Ordner bleibt unverändert.")
        return
    try:
        root.mkdir(parents=True, exist_ok=True)
        with FileLock(str(root / ".ldi-setup.lock"), timeout=0):
            _install(root, source, report, files)
    except Timeout:
        raise ModelSetupError("Die Einrichtung läuft bereits in einem anderen Fenster.") from None
    except FileNotFoundError as error:
        raise ModelSetupError(f"Datei fehlt in der Quelle: {error.filename}") from None
    except OSError as error:  # enthält URLError und Zeitüberschreitungen
        reason = getattr(error, "reason", None) or error.strerror or type(error).__name__
        raise ModelSetupError(
            f"Abgebrochen ({reason}). Denselben Befehl erneut ausführen; "
            "vollständige Dateien bleiben erhalten."
        ) from None


def _install(root, source, report, files):
    open_files = []
    for file in files:
        target = root / file.target
        if not target.exists():
            open_files.append(file)
        elif _digest(target) != file.sha256:
            raise ModelSetupError(
                f"{target} gehört zu einem anderen Modellstand. Nichts überschrieben; "
                "Ordner prüfen und leeren."
            )
    if shutil.disk_usage(root).free < sum(f.size for f in open_files) + 500_000_000:
        raise ModelSetupError("Zu wenig freier Speicherplatz für die Modelle.")
    for file in open_files:
        target = root / file.target
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".part")
        report(f"{file.target} ({max(1, round(file.size / 1e6))} MB) …")
        try:
            with _open(file, source) as stream, partial.open("wb") as output:
                shutil.copyfileobj(stream, output, 1024 * 1024)
            if _digest(partial) != file.sha256:
                raise ModelSetupError(f"Prüfsumme weicht ab: {file.target}. Nichts übernommen.")
            os.replace(partial, target)
        finally:
            partial.unlink(missing_ok=True)
    try:
        docling = version("docling")
    except PackageNotFoundError:
        docling = "not-installed"
    manifest = {"docling": docling, "files": {f.target.as_posix(): f.sha256 for f in files}}
    atomic_write(root / MANIFEST, json.dumps(manifest, indent=2).encode())
    report("Docling-Modelle vollständig eingerichtet. Die Laufzeit bleibt offline.")
