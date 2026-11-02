"""An image made ready for the vision model: decoded (so a file that only starts like an image is refused), turned
upright, shrunk and sent as a JPEG. Re-encoding also drops its metadata, such as where a photo was taken."""

from __future__ import annotations

import base64
import io
import warnings

from PIL import Image, ImageOps, UnidentifiedImageError

from app.errors import AttachmentUnreadable

MAX_SIDE = 1600  # enough to read a booking screenshot's small print; keeps the model's image tokens down
_JPEG_QUALITY = 85


def image_data_url(data: bytes) -> str:
    """The image as a JPEG data URL for the model."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as image:
                image.load()
                upright = ImageOps.exif_transpose(image).convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError,
            Image.DecompressionBombWarning) as exc:
        raise AttachmentUnreadable("That image couldn't be opened. It may be damaged.") from exc
    upright.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    upright.save(out, format="JPEG", quality=_JPEG_QUALITY)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()
