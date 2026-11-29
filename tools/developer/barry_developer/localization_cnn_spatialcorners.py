# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Shared selected-CNN separable layers, continuous corner-map loss and decode.

Four 80x80 spatial softmax distributions nominate actual clockwise corners.
Each location also learns an unbounded local offset in MAP_SIZE cells, not a
canvas-sized residual. There is no learned position image, coordinate MLP,
objectness head, or geometry fallback. Decode never clips the learned quad.

Relative enclosing edges/GIoU and cyclic corner regression are primary. The
same cyclic assignment supplies one known corner per map for Gaussian/JS
supervision and local offset regression. These are distributions for a known
point query, NOT binary labels claiming unannotated pixels are background.
Exactly one recorded positive is required; complete never supplies negatives.
A small probability-weighted penalty discourages offsets beyond two cells,
without bounding them or refusing finite outside-canvas targets.

The Gaussian/JS hypothesis follows Nibali et al., section 5.1:
https://arxiv.org/html/1801.07372v2 . That pose-estimation evidence establishes
neither barcode accuracy nor CPU latency. Multimodal averaging, corner identity
ambiguity and invalid predicted geometry remain possible. Score 1 denotes the
single-positive nomination contract, not a calibrated probability. No inputs,
outputs, targets or image-dependent tensors are retained between calls.
"""
from __future__ import annotations

import math

import torch
from torch import nn
from torch.nn import functional as F
from .validation import DecodedCandidates



MAP_SIZE = 80
GAUSSIAN_SIGMA_CELLS = 1.0
SPATIAL_WEIGHT = 1.0
LOCAL_OFFSET_WEIGHT = 0.25
OFFSET_MAGNITUDE_WEIGHT = 0.01


class _Separable(nn.Sequential):
    """Depthwise/pointwise feature block with four-group normalization and an in-place activation."""
    def __init__(self, incoming: int, outgoing: int, stride: int = 1,
                 kernel: int = 3):
        """Register channel mixing and padded spatial filtering with the requested stride/kernel."""
        super().__init__(
            nn.Conv2d(incoming, incoming, kernel, stride, kernel // 2,
                      groups=incoming, bias=False),
            nn.Conv2d(incoming, outgoing, 1, bias=False),
            nn.GroupNorm(4, outgoing), nn.ReLU(inplace=True),
        )




def _heads(outputs: dict[str, torch.Tensor]):
    """Require batched four-corner maps and paired x/y offsets on the fixed 80-square grid with matching floating dtype/device."""
    logits, offsets = outputs["corner_logits"], outputs["corner_offsets"]
    if (logits.ndim != 4 or logits.shape[0] < 1 or
            logits.shape[1:] != (4, MAP_SIZE, MAP_SIZE) or
            offsets.shape != (logits.shape[0], 4, 2, MAP_SIZE, MAP_SIZE)):
        raise ValueError("expected maps [B,4,80,80] and offsets [B,4,2,80,80]")
    if (not logits.is_floating_point() or offsets.dtype != logits.dtype or
            offsets.device != logits.device):
        raise ValueError("maps and offsets must share floating dtype/device")
    return logits, offsets


def _axis(reference: torch.Tensor):
    """Create normalized cell-center coordinates on the reference tensor device and dtype."""
    return (torch.arange(MAP_SIZE, device=reference.device,
                         dtype=reference.dtype) + 0.5) / MAP_SIZE


def _coordinates(probabilities: torch.Tensor, offsets: torch.Tensor):
    """Compute spatial expected x/y positions plus probability-weighted unbounded offsets converted from cells to canvas units."""
    axis = _axis(probabilities)
    x = (probabilities.sum(dim=-2) * axis).sum(dim=-1)
    y = (probabilities.sum(dim=-1) * axis).sum(dim=-1)
    local = (probabilities[:, :, None] * offsets).sum(dim=(-2, -1)) / MAP_SIZE
    return torch.stack((x, y), dim=-1) + local


def _gaussian_log_distribution(points: torch.Tensor):
    """One normalized Gaussian query for EACH already-assigned known corner.

    Separable relative energies avoid exp(-huge distance squared) producing an
    all-zero map for outside-support queries. The reference is the nearest
    support boundary ONLY for cancelling the common Gaussian energy; points
    themselves are unchanged. Extreme tail energy saturates far below floating
    probability resolution, before multiplication can overflow. This does not
    clip coordinate/offset supervision or restrict representable geometry.
    """
    axis = _axis(points)
    sigma = GAUSSIAN_SIGMA_CELLS / MAP_SIZE
    reference = points.clamp(float(axis[0]), float(axis[-1]))
    delta = (axis - reference[..., None]) / sigma
    tail = ((reference - points) / sigma).clamp(-1e6, 1e6)
    relative_energy = -0.5 * delta * (delta + 2 * tail[..., None])
    log_axes = relative_energy.log_softmax(dim=-1)
    return log_axes[:, :, 0, None, :] + log_axes[:, :, 1, :, None]


def _crosses(quads: torch.Tensor):
    """Return consecutive-edge cross products for winding and convexity checks."""
    edges = quads.roll(-1, dims=1) - quads
    following = edges.roll(-1, dims=1)
    return edges[..., 0] * following[..., 1] - edges[..., 1] * following[..., 0]


def _enclosing(quads: torch.Tensor):
    """Reduce each quad to its axis-aligned [left,top,right,bottom] bounds without clipping."""
    return torch.cat((quads.amin(dim=1), quads.amax(dim=1)), dim=-1)


def _overlap(predicted: torch.Tensor, truth: torch.Tensor):
    """Return enclosing-box IoU and generalized IoU with denominator floors for numerical stability."""
    intersection = (torch.minimum(predicted[:, 2:], truth[:, 2:]) -
                    torch.maximum(predicted[:, :2], truth[:, :2])).clamp_min(0).prod(dim=-1)
    union = ((predicted[:, 2:] - predicted[:, :2]).prod(dim=-1) +
             (truth[:, 2:] - truth[:, :2]).prod(dim=-1) - intersection).clamp_min(1e-8)
    enclosure = (torch.maximum(predicted[:, 2:], truth[:, 2:]) -
                 torch.minimum(predicted[:, :2], truth[:, :2])).prod(dim=-1).clamp_min(1e-8)
    iou = intersection / union
    return iou, iou - (enclosure - union) / enclosure


def loss(outputs: dict[str, torch.Tensor], targets: list[dict]):
    """Positive-only geometry, assigned-Gaussian JS, and local offset learning."""
    logits, offsets = _heads(outputs)
    if len(targets) != logits.shape[0]:
        raise ValueError("one target dictionary is required per batch item")
    truth = []
    for target in targets:
        quad = target["corners"]
        if not isinstance(quad, torch.Tensor) or quad.shape != (1, 4, 2):
            raise ValueError("each crop requires exactly one known positive [1,4,2]")
        quad = quad.detach().to(device=logits.device, dtype=logits.dtype)
        if not bool(torch.isfinite(quad).all()):
            raise ValueError("known positive corners must be finite")
        if not bool((_crosses(quad) > 1e-10).all()):
            raise ValueError("known positive must be a nondegenerate convex clockwise quad")
        # Canonical labels also make exact assignment ties cyclic-invariant.
        first = min(range(4), key=lambda i: (float(quad[0, i, 1]), float(quad[0, i, 0])))
        truth.append(quad[0].roll(-first, dims=0))
    if not bool(torch.isfinite(logits).all() & torch.isfinite(offsets).all()):
        raise ValueError("training corner predictions must be finite")
    actual = torch.stack(truth)
    log_p = logits.flatten(2).log_softmax(dim=-1).reshape_as(logits)
    p = log_p.exp()
    predicted = _coordinates(p, offsets)
    target_box, predicted_box = _enclosing(actual), _enclosing(predicted)
    extent = (target_box[:, 2:] - target_box[:, :2]).clamp_min(1e-6)
    edge_delta = (predicted_box - target_box) / torch.cat((extent, extent), dim=-1)
    relative_edges = F.smooth_l1_loss(edge_delta, torch.zeros_like(edge_delta), beta=0.1)
    iou, giou = _overlap(predicted_box, target_box)
    giou_loss = (1 - giou).mean()
    alignments = torch.stack([actual.roll(k, dims=1) for k in range(4)], dim=1)
    corner_delta = (predicted[:, None] - alignments) / extent[:, None, None]
    corner_costs = F.smooth_l1_loss(corner_delta, torch.zeros_like(corner_delta),
                                  beta=0.05, reduction="none").mean(dim=(-2, -1))
    assignment = corner_costs.argmin(dim=1)
    batch = torch.arange(logits.shape[0], device=logits.device)
    assigned = alignments[batch, assignment]
    corner_loss = corner_costs[batch, assignment].mean()
    log_q = _gaussian_log_distribution(assigned)
    q = log_q.exp()
    log_m = torch.logaddexp(log_p, log_q) - math.log(2)
    spatial_js = (0.5 * (p * (log_p - log_m) + q * (log_q - log_m))
                  .sum(dim=(-2, -1))).mean()
    axis = _axis(logits)
    # Supervise actual coordinates at local Gaussian support, including the
    # necessary learned displacement when that support lies on a canvas edge.
    local_x = axis[None, None, None, :] + offsets[:, :, 0] / MAP_SIZE
    local_y = axis[None, None, :, None] + offsets[:, :, 1] / MAP_SIZE
    dx = (local_x - assigned[:, :, 0, None, None]) / extent[:, 0, None, None, None]
    dy = (local_y - assigned[:, :, 1, None, None]) / extent[:, 1, None, None, None]
    local_cost = 0.5 * (F.smooth_l1_loss(dx, torch.zeros_like(dx), beta=0.05, reduction="none") +
                        F.smooth_l1_loss(dy, torch.zeros_like(dy), beta=0.05, reduction="none"))
    local_offsets = (q * local_cost).sum(dim=(-2, -1)).mean()
    excess = (offsets.abs() - 2).clamp_min(0)
    magnitude = (p[:, :, None] * F.smooth_l1_loss(
        excess, torch.zeros_like(excess), beta=1, reduction="none")).sum(dim=(-2, -1)).mean()
    total = (2 * relative_edges + 2 * giou_loss + corner_loss +
             SPATIAL_WEIGHT * spatial_js + LOCAL_OFFSET_WEIGHT * local_offsets +
             OFFSET_MAGNITUDE_WEIGHT * magnitude)
    diagnostics = {"relative_edges": relative_edges, "giou": giou_loss,
                   "box_iou": iou.mean(), "corners": corner_loss,
                   "spatial_js": spatial_js, "local_offsets": local_offsets,
                   "offset_magnitude": magnitude, "total": total}
    return total, {name: float(value.detach()) for name, value in diagnostics.items()}




@torch.no_grad()
def decode(outputs: dict[str, torch.Tensor], *, score_threshold=0.15,
           max_candidates=256) -> DecodedCandidates:
    """Return one actual learned CW quad or reject it; no repair/fallback.

    Queue accounting is before invalid-geometry rejection. Canonicalization
    only rotates the learned cyclic order to its minimum (y,x) corner.
    """
    logits, offsets = _heads(outputs)
    if logits.shape[0] != 1:
        raise ValueError("decode requires outputs for exactly one image")
    if not math.isfinite(float(score_threshold)):
        raise ValueError("score_threshold must be finite")
    limit = min(256, max(0, int(max_candidates)))
    nominated = score_threshold <= 1.0
    result = DecodedCandidates(queue_truncated=bool(nominated and not limit))
    if not nominated or not limit:
        return result
    if not bool(torch.isfinite(logits).all() & torch.isfinite(offsets).all()):
        return result
    p = logits.flatten(2).softmax(dim=-1).reshape_as(logits)
    quad = _coordinates(p, offsets)
    if not bool(torch.isfinite(quad).all() & (_crosses(quad) > 1e-10).all()):
        return result
    points = quad[0].cpu().tolist()
    first = min(range(4), key=lambda i: (points[i][1], points[i][0]))
    points = points[first:] + points[:first]
    result.append({"corners": tuple(value for point in points for value in point),
                   "score": 1.0})
    return result
