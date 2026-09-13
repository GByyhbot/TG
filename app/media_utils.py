"""Pure media inspection helpers used by the collector pipeline."""
import hashlib
import mimetypes
from pathlib import Path

from PIL import Image

from .phash import difference_hash, perceptual_hash


def is_image_message(message):
    if getattr(message, "photo", None):
        return True
    document = getattr(message, "document", None)
    mime = getattr(document, "mime_type", "") if document else ""
    return bool(mime and mime.lower().startswith("image/"))


def ext_from_message(message, downloaded: Path):
    suffix = downloaded.suffix.lower()
    if suffix and len(suffix) <= 8:
        return suffix
    document = getattr(message, "document", None)
    mime = getattr(document, "mime_type", None) if document else None
    return mimetypes.guess_extension(mime or "") or ".jpg"


def sha256_file(path: Path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def image_meta(path: Path, max_pixels=0, compute_phash=True, compute_dhash=True):
    with Image.open(path) as image:
        width, height = image.size
        if max_pixels and width * height > max_pixels:
            raise ValueError(f"image has {width * height} pixels; limit is {max_pixels}")
        phash_value = perceptual_hash(image) if compute_phash else None
        dhash_value = difference_hash(image) if compute_dhash else None
    return width, height, phash_value, dhash_value
