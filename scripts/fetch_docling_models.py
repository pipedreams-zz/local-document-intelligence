"""Lädt die Docling-Modelle für den Containertest in fester Version; nur auf Anforderung."""

import argparse
import hashlib
import json
import os
import urllib.request
from pathlib import Path

LAYOUT = "docling-project/docling-layout-heron"
TABLES = "docling-project/docling-models"
REVISIONS = {
    LAYOUT: "8f39ad3c0b4c58e9c2d2c84a38465abf757272d8",
    TABLES: "fc0f2d45e2218ea24bce5045f58a389aed16dc23",  # v2.3.0
}
ACCURATE = "model_artifacts/tableformer/accurate/"
FILES = {
    (LAYOUT, "config.json"): "fdea30805ce2f5666b147fca941dcdd27ad468e27d6ed21902207d3da056a97d",
    (
        LAYOUT,
        "preprocessor_config.json",
    ): "cd38cd59999e7a95d68e487fbe5132df3d4e5c32a0836add57e6126ba0c4eaf1",
    (
        LAYOUT,
        "model.safetensors",
    ): "00333a43451945aaf89db8ca9c0a17e75d1537c17db60fdb91aa95f4c7929e0c",
    (
        TABLES,
        ACCURATE + "tm_config.json",
    ): "984e122ceb8ccf84d84c9d2882f6f2302a44b4f1e577babd6289892c36f3cffd",
    (
        TABLES,
        ACCURATE + "tableformer_accurate.safetensors",
    ): "2a7d6c924b3cd12fb99a09280ca9c33a89c5d60b93253617d2e088c1a40374d9",
}
MANIFEST = "ldi-model-manifest.json"


def name(repo, file):
    return repo.replace("/", "--") + "/" + file


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def verify(root):
    """Fehlende oder abweichende Dateien; leer bedeutet vollständig."""
    return [
        name(*key)
        for key, expected in FILES.items()
        if not (root / name(*key)).is_file() or digest(root / name(*key)) != expected
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--allow-download", action="store_true")
    args = parser.parse_args()
    root = args.destination
    missing = verify(root)
    if missing and not args.allow_download:
        raise SystemExit("Modelle fehlen oder weichen ab: " + ", ".join(missing))
    for (repo, file), expected in FILES.items():
        target = root / name(repo, file)
        if name(repo, file) not in missing:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".part")
        url = f"https://huggingface.co/{repo}/resolve/{REVISIONS[repo]}/{file}"
        with urllib.request.urlopen(url, timeout=60) as source, partial.open("wb") as output:
            while chunk := source.read(1024 * 1024):
                output.write(chunk)
        if digest(partial) != expected:
            raise SystemExit("Prüfsumme weicht ab: " + name(repo, file))
        os.replace(partial, target)
        print("Geladen:", name(repo, file), flush=True)
    files = {name(*key): value for key, value in FILES.items()}
    (root / MANIFEST).write_text(json.dumps({"files": files}, indent=2))
    print("Docling-Modelle vollständig.")


if __name__ == "__main__":
    main()
