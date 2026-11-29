# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Image-codec adapter; deliberately outside the portable numeric kernel."""
from __future__ import annotations
from pathlib import Path
from PIL import Image, ImageOps

from .errors import RequestError, RequestTypeError
from .frames import GrayFrame, validate_dimensions


def frame_from_pillow(image: Image.Image) -> GrayFrame:
    """Snapshot a normalized Pillow ``L`` image as owned, packed luminance.

    This does not orient, composite or convert the caller's image. Use
    ``load_gray`` for normalized files; the caller still owns the Pillow image.
    """
    if not isinstance(image, Image.Image):
        raise RequestTypeError("expected a Pillow image", operation="frame_from_pillow",
                               field="image", expected="PIL.Image.Image")
    if image.mode != "L":
        raise RequestError("expected a normalized Pillow L image", operation="frame_from_pillow",
                           field="mode", expected="L")
    width, height = image.size
    validate_dimensions(width, height, operation="frame_from_pillow")
    return GrayFrame.packed(image.tobytes(), width=width, height=height)


def load_gray(path: str | Path) -> Image.Image:
    """Return an independent Pillow L image normalized for display and scanning.

    Use the first frame of a Pillow-readable file. Check Barry's axis and area
    limits on the header before decoding the raster. Apply EXIF orientation
    before defining pixel coordinates, then composite alpha/palette transparency
    over white and convert to 8-bit luminance. No resize or inference occurs.
    The encoded file is closed before return; the caller owns/closes the image.
    Pillow warnings follow the caller's policy; filesystem/codec errors propagate.
    """
    with Image.open(path) as encoded:
        validate_dimensions(*encoded.size, operation="load_gray")
        image = ImageOps.exif_transpose(encoded)
        if image.mode in ("RGBA", "LA") or "transparency" in image.info:
            rgba = image.convert("RGBA")
            background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            image = Image.alpha_composite(background, rgba)
        elif image.mode == "L":
            return image  # exif_transpose returns an independent image.
        return image.convert("L")


def timing_canvas(path: str | Path) -> Image.Image:
    """Return a white 1280x720 L canvas with a centered normalized thumbnail.

    Preserve aspect ratio and never enlarge the image. This timing input changes
    scale/offset, so original-image geometry cannot be reused without mapping.
    The caller owns the returned image; load/decode errors propagate.
    """
    image = load_gray(path)
    image.thumbnail((1280, 720), Image.Resampling.LANCZOS)
    canvas = Image.new("L", (1280, 720), 255)
    canvas.paste(image, ((1280-image.width)//2, (720-image.height)//2))
    return canvas
