# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Offline training pixel preparation; no inference or localization entrypoint."""
from __future__ import annotations

import numpy as np
import torch

from barry.frames import validate_gray

CANVAS_SIZE = 320


def letterbox_gray(data, width, height, stride, canvas_size=CANVAS_SIZE):
    """Return independent float32 [1,1,S,S] pixels and actual (sx,sy,ox,oy).

    Pixel-center bilinear sampling borrows a read-only, strided NumPy view of
    the original immutable bytes.  Only the at-most-S-square sampled arrays are
    copied; neither source padding nor a full-frame intermediate is copied.
    The last source row need not contain trailing stride padding.  Letterbox
    padding is white, rounded resized dimensions define the geometry mapping,
    and the returned writable canvas never refers to the source buffer.
    """
    validate_gray(data, width, height, stride, operation="letterbox_gray")
    if type(canvas_size) is not int or not 1 <= canvas_size <= CANVAS_SIZE:
        raise ValueError("canvas_size must be an integer in 1..320")
    scale = min(canvas_size / width, canvas_size / height)
    resized_width = max(1, min(canvas_size, round(width * scale)))
    resized_height = max(1, min(canvas_size, round(height * scale)))
    sx, sy = resized_width / width, resized_height / height
    ox, oy = (canvas_size - resized_width) // 2, (canvas_size - resized_height) // 2
    source = np.ndarray((height, width), dtype=np.uint8, buffer=data,
                        strides=(stride, 1))
    x = (np.arange(resized_width, dtype=np.float64) + 0.5) / sx - 0.5
    y = (np.arange(resized_height, dtype=np.float64) + 0.5) / sy - 0.5
    np.clip(x, 0, width - 1, out=x)
    np.clip(y, 0, height - 1, out=y)
    x0, y0 = x.astype(np.intp), y.astype(np.intp)
    x1, y1 = np.minimum(x0 + 1, width - 1), np.minimum(y0 + 1, height - 1)
    wx = (x - x0).astype(np.float32)[None, :]
    wy = (y - y0).astype(np.float32)[:, None]
    upper = source[y0[:, None], x0[None, :]].astype(np.float32)
    upper *= 1.0 - wx
    upper += source[y0[:, None], x1[None, :]] * wx
    lower = source[y1[:, None], x0[None, :]].astype(np.float32)
    lower *= 1.0 - wx
    lower += source[y1[:, None], x1[None, :]] * wx
    upper *= 1.0 - wy
    lower *= wy
    upper += lower
    upper *= 1.0 / 255.0
    np.clip(upper, 0.0, 1.0, out=upper)
    canvas = np.ones((1, 1, canvas_size, canvas_size), dtype=np.float32)
    canvas[0, 0, oy:oy + resized_height, ox:ox + resized_width] = upper
    return torch.from_numpy(canvas), (sx, sy, ox, oy)
