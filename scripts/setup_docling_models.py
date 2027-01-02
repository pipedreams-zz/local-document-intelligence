"""Explicit separate setup only; never called by API/worker/startup."""

import argparse
import hashlib
import json
from importlib.metadata import version
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--destination", type=Path, required=True)
parser.add_argument("--allow-download", action="store_true", required=True)
args = parser.parse_args()
if args.destination.exists() and any(args.destination.iterdir()):
    raise SystemExit("Ziel muss leer sein; bestehende Modellbestände bleiben unverändert")
from docling.utils.model_downloader import download_models  # noqa: E402

root = download_models(
    output_dir=args.destination,
    with_layout=True,
    with_tableformer=True,
    with_form_field_classifier=False,
    with_code_formula=False,
    with_picture_classifier=False,
    with_easyocr=False,
    with_rapidocr=False,
    with_smolvlm=False,
    with_granite_vision=False,
)
manifest = {
    str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
    for p in root.rglob("*")
    if p.is_file()
}
(root / "ldi-model-manifest.json").write_text(
    json.dumps({"docling": version("docling"), "files": manifest}, indent=2)
)
print("Layout/TableFormer heruntergeladen; Manifest erstellt. Laufzeit bleibt offline.")
