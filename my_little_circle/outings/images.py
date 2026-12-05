"""Upload processing: downscale originals, strip metadata, make thumbnails.

``optimise_upload`` runs during form validation (forms.py) on every new
banner and gallery photo. It
- applies the EXIF orientation, then re-encodes the image *without* EXIF
  metadata, so camera GPS positions never reach the server's media folder;
- shrinks anything larger than ``MAX_DIMENSION`` on its longest side;
- leaves animated GIF/WebP files untouched (re-encoding would drop frames).

``make_thumbnail`` produces the small ``OutingImage.thumbnail`` used on list
cards and the edit page's gallery grid.
"""

from io import BytesIO
from pathlib import Path

from django.core.files.base import ContentFile
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_DIMENSION = 2048
THUMBNAIL_SIZE = (480, 480)
JPEG_QUALITY = 85

# Pillow format -> (save format, file extension)
OUTPUT_FORMATS = {
    "JPEG": ("JPEG", ".jpg"),
    "PNG": ("PNG", ".png"),
    "WEBP": ("WEBP", ".webp"),
    "GIF": ("GIF", ".gif"),
}


class ImageProcessingError(Exception):
    pass


def _open(file):
    if hasattr(file, "seek"):
        file.seek(0)
    try:
        image = Image.open(file)
        image.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ImageProcessingError(str(exc)) from None
    return image


def _encode(image, fmt):
    """Encode ``image`` in ``fmt`` (a Pillow format name) without metadata."""
    buffer = BytesIO()
    if fmt == "JPEG":
        if image.mode not in ("RGB", "L"):
            image = image.convert("RGB")
        image.save(buffer, "JPEG", quality=JPEG_QUALITY, optimize=True, progressive=True)
    elif fmt == "WEBP":
        image.save(buffer, "WEBP", quality=JPEG_QUALITY, method=4)
    elif fmt == "GIF":
        image.save(buffer, "GIF", optimize=True)
    else:
        if image.mode not in ("RGB", "RGBA", "L", "LA", "P"):
            image = image.convert("RGBA")
        image.save(buffer, "PNG", optimize=True)
    return buffer.getvalue()


def is_animated(image):
    return bool(getattr(image, "is_animated", False))


def optimise_upload(uploaded):
    """Return a metadata-free, size-capped copy of ``uploaded`` (a File).

    The copy keeps the original file name and format. Animated images are
    returned unchanged. Raises ImageProcessingError if Pillow can't decode it.
    """
    image = _open(uploaded)
    fmt = image.format
    if fmt not in OUTPUT_FORMATS or is_animated(image):
        uploaded.seek(0)
        return uploaded

    image = ImageOps.exif_transpose(image)
    image.thumbnail((MAX_DIMENSION, MAX_DIMENSION), Image.Resampling.LANCZOS)
    data = _encode(image, OUTPUT_FORMATS[fmt][0])
    return ContentFile(data, name=Path(uploaded.name).name)


def make_thumbnail(file, size=THUMBNAIL_SIZE):
    """Return ``(ContentFile, extension)`` for a small preview of ``file``.

    GIFs become PNG thumbnails (first frame), other formats keep theirs.
    """
    image = _open(file)
    fmt = image.format if image.format in OUTPUT_FORMATS else "PNG"
    if fmt == "GIF":
        fmt = "PNG"
    image.seek(0)
    image = ImageOps.exif_transpose(image.copy())
    image.thumbnail(size, Image.Resampling.LANCZOS)
    save_format, extension = OUTPUT_FORMATS[fmt]
    return ContentFile(_encode(image, save_format)), extension
