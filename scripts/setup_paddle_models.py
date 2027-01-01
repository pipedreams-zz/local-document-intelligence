"""Einmaliger, ausdrücklich freigegebener Download; nie aus Worker/API aufrufen."""

import argparse
import hashlib
import json
import tempfile
from pathlib import Path

MODELS = {
    "PP-DocLayoutV3": "241f8bdfc77a7c7bee915a5057aaee58c235a8d3",
    "PaddleOCR-VL-1.5": "2a4195faa5e7914c12f2fc601d72c81caf8d2da5",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--allow-download", action="store_true", required=True)
    parser.add_argument("--version", choices=["1.5", "1.6", "1.8"], default="1.8")
    args = parser.parse_args()
    root = args.destination.expanduser().resolve()
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    models = dict(MODELS)
    if args.version == "1.8":
        models = {
            "PP-DocLayoutV4": "d77d29861881a39d6ca2585a586c34d8e0caffb1",
            "PaddleOCR-VL-1.8": "7ce6ff8e4aac449e61f6086641912161b09216ae",
        }
    elif args.version == "1.6":
        del models["PaddleOCR-VL-1.5"]
        models["PaddleOCR-VL-1.6"] = "132c45f52c0a26ed5a6b2f6bd8e3985794cc27dd"
    install(root, models)


def install(root, models):
    manifest = root / "ldi-model-manifest.json"
    existing = {"models": {}, "files": {}}
    if manifest.exists():
        existing = json.loads(manifest.read_text())
    elif any(root.iterdir()):
        raise SystemExit("Nichtleeres Modellverzeichnis ohne Manifest.")
    missing = {}
    for name, revision in models.items():
        target = root / name
        if target.exists() or target.is_symlink():
            if (
                target.is_symlink()
                or not target.is_dir()
                or existing["models"].get(name) != revision
            ):
                raise SystemExit("Vorhandenes Modell wird nicht überschrieben: " + name)
            continue
        missing[name] = revision
    if not missing:
        print("Modelle bereits vorhanden.")
        return
    with tempfile.TemporaryDirectory(dir=root) as temp:
        stage = Path(temp)
        existing["files"].update(fetch(stage, missing))
        existing["models"].update(missing)
        updated = stage / manifest.name
        updated.write_text(json.dumps(existing, indent=2))
        moved = []
        try:
            for name in missing:
                (stage / name).rename(root / name)
                moved.append(name)
            updated.replace(manifest)
        except OSError:
            for name in reversed(moved):
                (root / name).rename(stage / name)
            raise
    print("PaddleOCR-VL und Layout-Modell lokal gespeichert; Manifest erstellt.")


def fetch(root, models):
    from huggingface_hub import snapshot_download

    for name, revision in models.items():
        snapshot_download(
            "PaddlePaddle/" + name,
            revision=revision,
            local_dir=root / name,
            allow_patterns=[
                "*.json",
                "*.yml",
                "*.safetensors",
                "*.pdiparams",
                "*.model",
                "*.jinja",
                "LICENSE",
                "README.md",
            ],
        )
    files = {}
    for path in root.rglob("*"):
        if path.is_file() and ".cache" not in path.parts:
            with path.open("rb") as stream:
                files[str(path.relative_to(root))] = hashlib.file_digest(
                    stream, "sha256"
                ).hexdigest()
    return files


if __name__ == "__main__":
    main()
