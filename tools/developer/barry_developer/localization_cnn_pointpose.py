# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""BoxPose geometry with a positive-only spatial centroid query.

The query is a normalized density over recorded positive centroids, not a
binary claim that unrecorded photo pixels are background. Decode adds a fixed
log-density ranking term; resulting scores are not calibrated probabilities.
No images, features, predictions or targets are retained between calls.
"""
from __future__ import annotations

import math

import torch
from torch import nn

from . import localization_cnn_boxpose as boxpose
from .localization_cnn_spatialcorners import _gaussian_log_distribution

CANVAS_SIZE = 320
PREDICTION_GEOMETRY = "directional"
MODEL_ID = "cnn-center-query-ltrb-pointpose-320-v1"
_MAP_SIZE = CANVAS_SIZE // 4


class PointPoseCNN(boxpose.BoxPoseCNN):
    """BoxPose pyramid augmented with a one-channel spatial centroid-density query. Inherited box/shape heads keep their checkpoint names and geometry conventions."""
    def __init__(self):
        """Register the centroid query with zero final weights/bias, initially giving uniform spatial density."""
        super().__init__()
        self.point_query = nn.Sequential(
            boxpose._Separable(24, 12), nn.Conv2d(12, 1, 1))
        nn.init.zeros_(self.point_query[-1].weight)
        nn.init.zeros_(self.point_query[-1].bias)

    def forward(self, images: torch.Tensor) -> dict[str, torch.Tensor]:
        """Compute shared features once and return box/shape outputs plus [B,1,80,80] point logits."""
        features = self._features(images)
        outputs = self._prediction_heads(features)
        outputs["point_logits"] = self.point_query(features)
        return outputs


def build_model() -> nn.Module:
    """Return a new trainable PointPose model; no checkpoint or image is loaded."""
    return PointPoseCNN()


def _validated_heads(outputs: dict[str, torch.Tensor], *, single: bool):
    """Check fixed 80-square channel layouts, finite floating values and shared dtype/device; optionally remove a singleton batch or raise ValueError."""
    heads = {}
    for name, channels in (("heatmap", 1), ("offsets", 2), ("ltrb", 4),
                           ("shape", 8), ("point_logits", 1)):
        value = outputs[name]
        if not isinstance(value, torch.Tensor):
            raise ValueError("prediction heads must be floating tensors")
        if single:
            value = boxpose._single(value, channels)
            expected = (channels, _MAP_SIZE, _MAP_SIZE)
        else:
            if value.ndim != 4 or value.shape[0] < 1:
                raise ValueError("expected nonempty batched prediction heads")
            expected = (outputs["heatmap"].shape[0], channels, _MAP_SIZE, _MAP_SIZE)
        if value.shape != expected:
            raise ValueError("prediction heads require the fixed 80-square grid")
        if not value.is_floating_point():
            raise ValueError("prediction heads must share floating dtype/device")
        if heads:
            reference = heads["heatmap"]
            if value.dtype != reference.dtype or value.device != reference.device:
                raise ValueError("prediction heads must share floating dtype/device")
        if not bool(torch.isfinite(value).all()):
            raise ValueError("prediction heads must be finite")
        heads[name] = value
    return heads


def loss(outputs: dict[str, torch.Tensor], targets: list[dict]):
    """Unchanged BoxPose objective plus mean positive-image query cross entropy."""
    heads = _validated_heads(outputs, single=False)
    logits = heads["point_logits"]
    if len(targets) != logits.shape[0]:
        raise ValueError("one target dictionary is required per batch item")
    quads = []
    for target in targets:
        corners = target["corners"]
        if (not isinstance(corners, torch.Tensor) or corners.ndim != 3 or
                corners.shape[1:] != (4, 2)):
            raise ValueError("known corners must have shape [N,4,2]")
        corners = corners.detach().to(device=logits.device, dtype=logits.dtype)
        if not bool(torch.isfinite(corners).all()):
            raise ValueError("known corners must be finite")
        quads.append(corners)
    # Validate before invoking the base objective, which assumes valid targets.
    base_total, diagnostics = boxpose.loss(outputs, targets)
    query_terms = []
    for b, corners in enumerate(quads):
        if corners.shape[0]:
            with torch.no_grad():
                # Each raw centroid owns one independently normalized sigma-one
                # Gaussian, including outside-canvas centroids. Average AFTER
                # normalization so every recorded positive has equal mass.
                centers = corners.mean(dim=1)[None]
                mixture = _gaussian_log_distribution(centers).exp().mean(dim=1)[0]
            log_p = logits[b, 0].flatten().log_softmax(dim=0)
            query_terms.append(-(mixture.flatten() * log_p).sum())
    query_ce = (torch.stack(query_terms).mean() if query_terms else
                logits.flatten()[0] * 0)
    total = base_total + 0.1 * query_ce
    return total, {**diagnostics, "query_ce": query_ce.detach(),
                   "total": total.detach()}




@torch.no_grad()
def decode(outputs: dict[str, torch.Tensor], *, score_threshold=0.15,
           max_candidates=256):
    """Rank learned boxes with fixed density enrichment, without geometry edits."""
    heads = _validated_heads(outputs, single=True)
    query = heads["point_logits"]
    log_density = query.flatten().log_softmax(dim=0).reshape_as(query)
    ranked = dict(outputs)
    ranked["heatmap"] = heads["heatmap"] + 0.5 * (
        log_density + math.log(_MAP_SIZE * _MAP_SIZE))
    return boxpose.decode(ranked, score_threshold=score_threshold,
                          max_candidates=max_candidates)
