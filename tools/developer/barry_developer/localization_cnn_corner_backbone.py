# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Shared bounded stride-four FPN for controlled higher-capacity corner trials.

The feature field is always24x80x80 for the fixed320grayscale canvas. No input,
coordinate image, learned position prior, batch statistics or result is retained.
"""
from __future__ import annotations

import torch
from torch import nn
from torch.nn import functional as F

from .localization_cnn_spatialcorners import _Separable


CANVAS_SIZE = 320
MAP_SIZE = 80
FEATURE_CHANNELS = 24


def _lateral(incoming):
    """Project a pyramid level to 24 channels with four-group normalization."""
    return nn.Sequential(nn.Conv2d(incoming, FEATURE_CHANNELS, 1, bias=False),
                         nn.GroupNorm(4, FEATURE_CHANNELS), nn.ReLU(inplace=True))


class CornerBackbone(nn.Module):
    """Fixed16/24/32/48/64feature channels, four pyramid levels, independent outputs."""

    def __init__(self):
        """Register the stride-4/8/16/32 feature layers and top-down smoothing; names are checkpoint state keys."""
        super().__init__()
        self.stem = nn.Sequential(
            nn.Conv2d(1, 16, 3, 2, 1, bias=False),
            nn.GroupNorm(4, 16), nn.ReLU(inplace=True),
            _Separable(16, 24, 2, 5), _Separable(24, 24))
        self.stage8 = nn.Sequential(_Separable(24, 32, 2, 5), _Separable(32, 32))
        self.stage16 = nn.Sequential(_Separable(32, 48, 2, 5), _Separable(48, 48))
        self.stage32 = nn.Sequential(_Separable(48, 64, 2, 5), _Separable(64, 64, kernel=5))
        self.lateral4 = _lateral(24)
        self.lateral8 = _lateral(32)
        self.lateral16 = _lateral(48)
        self.lateral32 = _lateral(64)
        self.smooth16 = _Separable(24, 24)
        self.smooth8 = _Separable(24, 24)
        self.smooth4 = _Separable(24, 24)

    def forward(self, images):
        """Validate nonempty float32 NCHW 320-square input and return a fresh [B,24,80,80] feature field; invalid layout raises ValueError."""
        if (images.ndim != 4 or images.shape[0] < 1
                or images.shape[1:] != (1, CANVAS_SIZE, CANVAS_SIZE)
                or images.dtype != torch.float32):
            raise ValueError('expected nonempty float32 [B,1,320,320] canvas')
        c4 = self.stem(images)
        c8 = self.stage8(c4)
        c16 = self.stage16(c8)
        c32 = self.stage32(c16)
        p16 = self.smooth16(self.lateral16(c16) + F.interpolate(
            self.lateral32(c32), size=c16.shape[-2:], mode='nearest'))
        p8 = self.smooth8(self.lateral8(c8) + F.interpolate(
            p16, size=c8.shape[-2:], mode='nearest'))
        return self.smooth4(self.lateral4(c4) + F.interpolate(
            p8, size=c4.shape[-2:], mode='nearest'))
