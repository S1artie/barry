# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Owned luminance windows in the input pixel coordinate system."""
from collections.abc import Buffer
from dataclasses import dataclass
import sys
from typing import Self

from .errors import RequestError, RequestTypeError


def validate_dimensions(width: int, height: int, *, operation: str) -> None:
    """Check the scanner's axis and pixel limits without allocating a raster."""
    for field, value in (("width", width), ("height", height)):
        if not isinstance(value, int) or isinstance(value, bool) or not 1 <= int.__index__(value) <= 65535:
            raise RequestError("invalid image dimensions", operation=operation, field=field,
                               expected="integer in 1..65535")
    if int.__index__(width) * int.__index__(height) > 100_000_000:
        raise RequestError("invalid image dimensions", operation=operation, field="dimensions",
                           expected="at most 100000000 pixels")


def _span(width: int, height: int, stride: int, *, operation: str) -> int:
    validate_dimensions(width, height, operation=operation)
    if (not isinstance(stride, int) or isinstance(stride, bool)
            or not int.__index__(width) <= int.__index__(stride) <= sys.maxsize):
        raise RequestError("invalid stride", operation=operation, field="stride",
                           expected=f"integer in {width}..{sys.maxsize}")
    return (int.__index__(height) - 1) * int.__index__(stride) + int.__index__(width)


def _check_extent(size: int, required: int, *, operation: str, field: str) -> None:
    if size < required:
        raise RequestError("image buffer too small", operation=operation, field=field,
                           expected=f"at least {required} bytes")


def validate_gray(data: bytes, width: int, height: int, stride: int, *, operation: str) -> None:
    """Validate a borrowed immutable grayscale window before taking a pointer."""
    required = _span(width, height, stride, operation=operation)
    if not isinstance(data, bytes):
        raise RequestTypeError(f"{operation} requires immutable bytes", operation=operation,
                               field="data", expected="bytes")
    _check_extent(bytes.__len__(data), required, operation=operation, field="data")


@dataclass(slots=True, frozen=True)
class GrayFrame:
    """Stable unsigned 8-bit luminance, including any pitch between visible rows."""

    pixels: bytes
    width: int
    height: int
    stride: int

    def __post_init__(self) -> None:
        validate_gray(self.pixels, self.width, self.height, self.stride, operation="GrayFrame")

    @classmethod
    def packed(cls, pixels: bytes, *, width: int, height: int) -> Self:
        """Use immutable bytes directly, with no padding between rows."""
        return cls(pixels, width, height, width)

    @classmethod
    def from_buffer(cls, source: Buffer, *, width: int, height: int, stride: int | None = None) -> Self:
        """Snapshot a byte window or pack a 2-D unsigned-byte image in logical row order.

        Keep the exporter stable during this call. Only exact immutable bytes can
        be retained directly; a read-only view alone does not guarantee immutability.
        One-dimensional views start at the view's offset and need no final padding.
        Two-dimensional views already describe their own positive row/column strides.
        """
        operation = "GrayFrame.from_buffer"
        pitch = width if stride is None else stride
        if type(source) is bytes:
            return cls(source, width, height, pitch)
        try:
            view = memoryview(source)
        except (TypeError, ValueError, BufferError) as error:
            raise RequestTypeError("source must export a readable buffer", operation=operation,
                                   field="source", expected="buffer protocol") from error
        with view:
            if view.format != 'B' or view.itemsize != 1 or any(offset >= 0 for offset in view.suboffsets):
                raise RequestError("source must be a direct unsigned-byte buffer", operation=operation,
                                   field="source", expected="direct format B")
            if view.ndim == 1 and view.strides == (1,):
                required = _span(width, height, pitch, operation=operation)
                _check_extent(view.nbytes, required, operation=operation, field="source")
                pixels = view[:required].tobytes()
            elif view.ndim == 2:
                validate_dimensions(width, height, operation=operation)
                if stride is not None:
                    raise RequestError("2-D source describes its own row pitch", operation=operation,
                                       field="stride", expected=None)
                if view.shape != (height, width) or any(step <= 0 for step in view.strides):
                    raise RequestError("invalid 2-D shape or strides", operation=operation, field="source",
                                       expected=f"shape ({height}, {width}) and positive strides")
                pixels = view.tobytes(order="C")
            else:
                raise RequestError("source requires unit 1-D stride or a 2-D luminance plane",
                                   operation=operation, field="source", expected="1-D or 2-D luminance")
        return cls(pixels, width, height, pitch)

    @property
    def gray_args(self) -> tuple[bytes, int, int, int]:
        """Arguments shared by scan_gray, find_regions_gray, and decode_regions_gray."""
        return self.pixels, self.width, self.height, self.stride
