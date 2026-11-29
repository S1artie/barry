# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Pillow's established still-image normalization, outside native clocks."""
from dataclasses import dataclass
import hashlib
from pathlib import Path

from barry.images import frame_from_pillow, load_gray
from .model import Frame

IMAGE_SUFFIXES = frozenset(("jpg", "jpeg", "png", "bmp", "tif", "tiff", "webp", "gif",
                            "pbm", "pgm", "ppm", "ico", "avif"))


@dataclass(frozen=True, slots=True)
class FileIdentity:
    """Bind references to encoded and normalized bytes, not merely a filename.

    ``source_sha512`` hashes encoded file bytes; ``normalized_sha256`` hashes
    grayscale pixels. ``width`` and ``height`` describe the normalized pixel axes.
    """
    source_sha512: str
    normalized_sha256: str
    width: int
    height: int

    def kwargs(self):
        """Return identity fields under the reference parser's keyword names."""
        return {name: getattr(self, name) for name in self.__slots__}


@dataclass(frozen=True, slots=True)
class LoadedImage:
    """Resolved ``path``, independent normalized ``frame`` and matching hash ``identity``."""
    path: Path
    frame: Frame
    identity: FileIdentity


def load_image(path, frame_id):
    """Decode without inference and return a tightly packed independent grayscale image.

    File/codec failures propagate. A changed file across normalization raises
    ValueError rather than allowing reference hashes to describe different bytes.
    ``frame_id`` is supplied by source-generation ownership, not inferred from disk.
    """
    path = Path(path).resolve(strict=True)
    encoded = path.read_bytes()
    with load_gray(path) as image:
        gray = frame_from_pillow(image)
    if path.read_bytes() != encoded:
        raise ValueError("Image changed during normalization; reopen it")
    identity = FileIdentity(hashlib.sha512(encoded).hexdigest(), hashlib.sha256(gray.pixels).hexdigest(),
                            gray.width, gray.height)
    return LoadedImage(path, Frame(frame_id, gray), identity)
