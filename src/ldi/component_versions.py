"""Versionsinventar ohne Modellimporte oder Ausführung fremder Python-Umgebungen."""

import re
import shutil
import subprocess
from importlib.metadata import PackageNotFoundError, distributions, version

from packaging.version import InvalidVersion, Version

PACKAGES = {
    "Docling": "docling",
    "Docling Core": "docling-core",
    "PaddleOCR": "paddleocr",
    "PaddlePaddle": "paddlepaddle",
    "OCRmac": "ocrmac",
}
MLX = {"mlx": "MLX", "mlx-vlm": "MLX-VLM", "mlx-metal": "MLX Metal", "mlx-lm": "MLX-LM"}
MAC_PACKAGES = tuple(PACKAGES) + tuple(MLX.values())


def parse(value):
    if not isinstance(value, str) or len(value) > 80:
        return None
    try:
        return Version(value)
    except InvalidVersion:
        return None


def packages():
    result = {}
    for name, distribution in PACKAGES.items():
        try:
            v = parse(version(distribution))
        except PackageNotFoundError:
            continue
        result[name] = str(v) if v else None
    return result


def mac_packages():
    from ldi.adapters.paddle_mlx import python_path

    result = packages()
    python = python_path()
    if python.is_file():
        paths = list((python.parent.parent / "lib").glob("python*/site-packages"))
        for dist in distributions(path=paths):
            name = MLX.get((dist.metadata.get("Name") or "").lower().replace("_", "-"))
            if name:
                v = parse(dist.version)
                result[name] = str(v) if v else None
    return result


def tesseract_version():
    binary = shutil.which("tesseract")
    if binary:
        try:
            response = subprocess.run(
                [binary, "--version"], capture_output=True, timeout=3, check=True
            )
            match = re.match(rb"tesseract\s+(\S+)", response.stdout)
            if match:
                v = parse(match[1].decode("ascii", errors="replace"))
                if v:
                    return str(v)
        except (OSError, subprocess.SubprocessError):
            pass
    return None
