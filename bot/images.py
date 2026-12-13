"""Profile photos on disk: a clear copy plus two blurred ones, re-encoded (no EXIF or location
data survives) and kept under data/photos/<user id>/."""
from __future__ import annotations

import shutil
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps

Image.MAX_IMAGE_PIXELS = 50_000_000

STRONG, LIGHT, CLEAR = 0, 1, 2     # also the chat stage at which each is shown
MAX_SIDE = 1280
BLUR_SIDE = 640
BadImage = (OSError, ValueError, Image.DecompressionBombError)


def path(root: Path, uid: int, version: int, level: int) -> Path:
    return root / str(uid) / f"v{version}-{level}.jpg"


def make_levels(raw: bytes, root: Path, uid: int, version: int, strong_pct: float, light_pct: float) -> None:
    with Image.open(BytesIO(raw)) as src:
        img = ImageOps.exif_transpose(src).convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    folder = root / str(uid)
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    img.save(path(root, uid, version, CLEAR), "JPEG", quality=88, optimize=True)
    small = img.copy()
    small.thumbnail((BLUR_SIDE, BLUR_SIDE))
    for level, pct in ((LIGHT, light_pct), (STRONG, strong_pct)):
        radius = max(small.size) * pct / 100
        small.filter(ImageFilter.GaussianBlur(radius)).save(path(root, uid, version, level), "JPEG", quality=85)


def prune(root: Path, uid: int, keep_version: int) -> None:
    for f in (root / str(uid)).glob("v*.jpg"):
        if not f.name.startswith(f"v{keep_version}-"):
            f.unlink(missing_ok=True)


def remove_all(root: Path, uid: int) -> None:
    shutil.rmtree(root / str(uid), ignore_errors=True)
