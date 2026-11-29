# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Higher-capacity full-2D known-positive corner-query hypothesis.

The shared 24-channel stride-four FPN supplies four independent joint spatial
queries and unbounded local offsets in map cells. Loss and decode are the
existing Spatial corner contract, including actual unclipped clockwise quads
and rejection rather than a geometry fallback. Score 1 is a known-positive
nomination, not a calibrated probability. Capacity alone establishes neither
localization accuracy nor public-call latency.
"""
from __future__ import annotations

import torch
from torch import nn

from .localization_cnn_corner_backbone import (
    CANVAS_SIZE, FEATURE_CHANNELS, MAP_SIZE, CornerBackbone,
)
from .localization_cnn_spatialcorners import decode, loss


PREDICTION_GEOMETRY = "directional"
MODEL_ID = "single-positive-wide24-spatial-corners-320-v1"


class WideSpatialCornerCNN(nn.Module):
    """Four joint 80x80 corner maps, without stored inputs or position priors."""

    def __init__(self):
        """Register the shared backbone and independent corner/offset heads; small random weights and zero biases initialize unbounded offsets."""
        super().__init__()
        self.backbone = CornerBackbone()
        self.corner_maps = nn.Conv2d(FEATURE_CHANNELS, 4, 1)
        self.corner_offsets = nn.Conv2d(FEATURE_CHANNELS, 8, 1)
        nn.init.normal_(self.corner_maps.weight, std=0.01)
        nn.init.zeros_(self.corner_maps.bias)
        nn.init.normal_(self.corner_offsets.weight, std=0.001)
        nn.init.zeros_(self.corner_offsets.bias)

    def forward(self, images: torch.Tensor) -> dict[str, torch.Tensor]:
        """Return [B,4,80,80] corner logits and [B,4,2,80,80] x/y cell offsets without retaining input features."""
        features = self.backbone(images)
        return {
            "corner_logits": self.corner_maps(features),
            "corner_offsets": self.corner_offsets(features).reshape(
                images.shape[0], 4, 2, MAP_SIZE, MAP_SIZE),
        }


def build_model() -> nn.Module:
    """Return a newly initialized trainable wide-corner model; checkpoint loading is separate."""
    return WideSpatialCornerCNN()
