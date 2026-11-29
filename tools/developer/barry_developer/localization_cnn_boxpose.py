# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Development-only sparse-center CNN with independent box and directional shape.

White-letterboxed float32 grayscale canvases use the shared 320-square contract.
A stride-four feature pyramid predicts a center, four positive normalized LTRB
box distances, and eight independently learned shape coordinates.  Box losses
compare reference enclosing AABBs directly, with relative edge errors so small
objects do not disappear behind large ones.  Shape supervision uses the actual
clockwise reference quad normalized into its own AABB; decoding fits that learned
shape into the predicted box without inventing an angle or replacing bad shapes.

Incomplete photographs supervise ONLY recorded positive centers and geometry.
Complete independently generated scenes additionally supervise background.  No
image, output, target, or proposal is retained between calls.

Remaining risks: one stride-four cell cannot represent two centers; nearby local
maxima can suppress one another.  Shape regression does not guarantee convexity,
so decode rejects invalid learned shapes, even when their predicted boxes fit.
The direct AABB objective does not itself establish directional-shape accuracy.
"""
from __future__ import annotations

import math

import torch
from torch import nn
from torch.nn import functional as F
from .validation import DecodedCandidates


CANVAS_SIZE = 320
PREDICTION_GEOMETRY = "directional"
MODEL_ID = "cnn-center-direct-ltrb-boxpose-320-v1"


class _Separable(nn.Sequential):
    """Depthwise spatial convolution followed by pointwise channel mixing and four-group normalization."""
    def __init__(self, incoming: int, outgoing: int, stride: int = 1):
        """Register trainable layers with fixed checkpoint names; initialization is local to model construction."""
        super().__init__(
            nn.Conv2d(incoming, incoming, 3, stride, 1, groups=incoming,
                      bias=False),
            nn.ReLU(inplace=True),
            nn.Conv2d(incoming, outgoing, 1, bias=False),
            nn.GroupNorm(4, outgoing),
            nn.ReLU(inplace=True),
        )


def _lateral(incoming: int) -> nn.Module:
    """Project one feature-pyramid level into the common 24-channel space."""
    return nn.Sequential(
        nn.Conv2d(incoming, 24, 1, bias=False),
        nn.GroupNorm(4, 24),
        nn.ReLU(inplace=True),
    )


def _head(channels: int) -> nn.Sequential:
    """Build a separate 24-channel prediction branch with the requested output channels."""
    return nn.Sequential(_Separable(24, 24), nn.Conv2d(24, channels, 1))


class BoxPoseCNN(nn.Module):
    """Four-scale pyramid; static layer dimensions give 22,927 parameters.

    All heads have an 80x80 grid.  Offsets are continuous cell coordinates, not
    sigmoid-bounded: a boundary cell can represent a reference whose centroid
    lies outside the canvas without clipping the target box.  Positive LTRB
    distances are in normalized canvas units.  Shape coordinates are relative
    to their own AABB and are not angles or fixed rectangle corners.
    """

    def __init__(self):
        """Register trainable layers with fixed checkpoint names; initialization is local to model construction."""
        super().__init__()
        self.stem = nn.Sequential(
            nn.Conv2d(1, 12, 3, 2, 1, bias=False),
            nn.GroupNorm(4, 12),
            nn.ReLU(inplace=True),
            _Separable(12, 16, 2),
        )
        self.stage8 = nn.Sequential(_Separable(16, 24, 2), _Separable(24, 24))
        self.stage16 = nn.Sequential(_Separable(24, 40, 2), _Separable(40, 40))
        self.stage32 = nn.Sequential(_Separable(40, 64, 2), _Separable(64, 64))
        self.lateral4 = _lateral(16)
        self.lateral8 = _lateral(24)
        self.lateral16 = _lateral(40)
        self.lateral32 = _lateral(64)
        self.smooth16 = _Separable(24, 24)
        self.smooth8 = _Separable(24, 24)
        self.smooth4 = _Separable(24, 24)
        self.heatmap = _head(1)
        self.offsets = _head(2)
        self.ltrb = _head(4)
        self.shape = _head(8)
        for head in (self.heatmap, self.offsets, self.ltrb, self.shape):
            nn.init.normal_(head[-1].weight, std=0.001)
            nn.init.zeros_(head[-1].bias)
        nn.init.constant_(self.heatmap[-1].bias, math.log(0.01 / 0.99))
        nn.init.constant_(self.offsets[-1].bias, 0.5)
        nn.init.constant_(self.ltrb[-1].bias, math.log(math.expm1(0.08)))
        # Ordinary trainable initialization, never a decode fallback.  Every
        # shape coordinate receives supervision from the provided real geometry.
        with torch.no_grad():
            self.shape[-1].bias.copy_(torch.tensor(
                [0., 0., 1., 0., 1., 1., 0., 1.]))

    def _features(self, images: torch.Tensor) -> torch.Tensor:
        """Validate grayscale [B,1,320,320] shape and fuse coarse-to-fine features into an 80-square stride-four map."""
        if images.ndim != 4 or images.shape[1:] != (1, CANVAS_SIZE, CANVAS_SIZE):
            raise ValueError("expected [B, 1, 320, 320] grayscale canvas")
        c4 = self.stem(images)
        c8 = self.stage8(c4)
        c16 = self.stage16(c8)
        c32 = self.stage32(c16)
        p32 = self.lateral32(c32)
        p16 = self.smooth16(self.lateral16(c16) + F.interpolate(
            p32, size=c16.shape[-2:], mode="nearest"))
        p8 = self.smooth8(self.lateral8(c8) + F.interpolate(
            p16, size=c8.shape[-2:], mode="nearest"))
        p4 = self.smooth4(self.lateral4(c4) + F.interpolate(
            p8, size=c4.shape[-2:], mode="nearest"))
        return p4

    def _prediction_heads(self, features: torch.Tensor) -> dict[str, torch.Tensor]:
        """Return heatmap logits, x/y offsets, positive normalized LTRB distances and eight unconstrained shape coordinates."""
        p4 = features
        return {"heatmap": self.heatmap(p4),
                "offsets": self.offsets(p4),
                "ltrb": F.softplus(self.ltrb(p4)) + 1e-6,
                "shape": self.shape(p4)}

    def forward(self, images: torch.Tensor) -> dict[str, torch.Tensor]:
        """Return differentiable prediction heads from the shared pyramid without caching image-dependent tensors."""
        return self._prediction_heads(self._features(images))




def _boxes(centers: torch.Tensor, distances: torch.Tensor) -> torch.Tensor:
    """Convert normalized x/y centers and left/top/right/bottom distances to enclosing [left,top,right,bottom] boxes."""
    return torch.cat((centers - distances[:, :2],
                      centers + distances[:, 2:]), dim=1)


def _box_overlap(predicted: torch.Tensor, truth: torch.Tensor):
    """Return per-box IoU and generalized IoU, flooring denominators to handle degenerate extents."""
    intersection = (torch.minimum(predicted[:, 2:], truth[:, 2:]) -
                    torch.maximum(predicted[:, :2], truth[:, :2])).clamp_min(0)
    intersection = intersection.prod(dim=1)
    predicted_area = (predicted[:, 2:] - predicted[:, :2]).prod(dim=1)
    truth_area = (truth[:, 2:] - truth[:, :2]).prod(dim=1)
    union = (predicted_area + truth_area - intersection).clamp_min(1e-8)
    enclosure = (torch.maximum(predicted[:, 2:], truth[:, 2:]) -
                 torch.minimum(predicted[:, :2], truth[:, :2])).prod(dim=1)
    enclosure = enclosure.clamp_min(1e-8)
    iou = intersection / union
    return iou, iou - (enclosure - union) / enclosure


def _unit_shape(quads: torch.Tensor) -> torch.Tensor:
    """Normalize quad coordinates to their own enclosing box, flooring spans rather than clipping corners."""
    low = quads.amin(dim=1, keepdim=True)
    span = quads.amax(dim=1, keepdim=True) - low
    return (quads - low) / span.clamp_min(1e-6)


def loss(outputs: dict[str, torch.Tensor], targets: list[dict]):
    """Positive-only photo heatmaps, direct relative-edge/GIoU boxes, real shapes.

    Colliding centers share a positive heatmap cell; the target nearest the cell
    center owns regression, with stable input-order ties.  Target centroids and
    all box/shape coordinates remain unclipped, including outside-canvas corners.
    The independently supervised shape objective is cyclic-invariant but does
    not match reversed winding.  It supervises both raw shape coordinates and
    the AABB-normalized shape actually used by decode.
    """
    logits = outputs["heatmap"]
    offsets, distances, shapes = outputs["offsets"], outputs["ltrb"], outputs["shape"]
    batch, _, height, width = logits.shape
    if len(targets) != batch:
        raise ValueError("one target dictionary is required per batch item")
    heat = torch.zeros_like(logits)
    negative_mask = torch.zeros_like(logits, dtype=torch.bool)
    batches, rows, columns, truth_offsets, truth_quads = [], [], [], [], []
    with torch.no_grad():
        for b, target in enumerate(targets):
            if target["complete"]:
                negative_mask[b] = True
            quads = target["corners"].to(device=logits.device, dtype=logits.dtype)
            quads = quads.reshape(-1, 4, 2)
            centers = quads.mean(dim=1)
            scale = centers.new_tensor((width, height))
            grid_centers = centers * scale
            cells = (centers.clamp(0, 1 - 1e-6) * scale).floor().to(torch.long)
            selected = {}
            for n in range(quads.shape[0]):
                x, y = cells[n].tolist()
                heat[b, 0, y, x] = 1
                if target["complete"]:
                    extent = (quads[n].amax(dim=0) - quads[n].amin(dim=0)) * scale
                    radius = min(16, max(1, int(extent.amin().item() / 6)))
                    x0, x1 = max(0, x - radius), min(width, x + radius + 1)
                    y0, y1 = max(0, y - radius), min(height, y + radius + 1)
                    gx = torch.arange(x0, x1, device=logits.device,
                                      dtype=logits.dtype) - x
                    gy = torch.arange(y0, y1, device=logits.device,
                                      dtype=logits.dtype) - y
                    sigma = max(radius / 2, 0.5)
                    gaussian = torch.exp(-(gy[:, None].square() +
                                           gx[None, :].square()) / (2 * sigma * sigma))
                    patch = heat[b, 0, y0:y1, x0:x1]
                    patch.copy_(torch.maximum(patch, gaussian))
                distance = (grid_centers[n] - cells[n] - 0.5).square().sum().item()
                key = (y, x)
                if key not in selected or distance < selected[key][0]:
                    selected[key] = (distance, n)
            for (y, x), (_, n) in selected.items():
                batches.append(b)
                rows.append(y)
                columns.append(x)
                truth_offsets.append(grid_centers[n] - cells[n])
                truth_quads.append(quads[n])

    positive = heat.eq(1)
    probability = logits.sigmoid().clamp(1e-6, 1 - 1e-6)
    positive_loss = -(probability.log() * (1 - probability).square())[positive].sum()
    negative = negative_mask & ~positive
    negative_loss = -((1 - probability).log() * probability.square() *
                      (1 - heat).pow(4))[negative].sum()
    positive_count = positive.sum().clamp_min(1).to(logits.dtype)
    heatmap_loss = (positive_loss + negative_loss) / positive_count

    # Connect every regression head even for empty, incomplete photo batches;
    # no unknown location receives an invented objectness or geometry target.
    zero = offsets.sum() * 0 + distances.sum() * 0 + shapes.sum() * 0
    offset_loss, edge_loss, giou_loss, shape_loss, mean_iou = zero, zero, zero, zero, zero
    if batches:
        b = torch.tensor(batches, device=logits.device, dtype=torch.long)
        y = torch.tensor(rows, device=logits.device, dtype=torch.long)
        x = torch.tensor(columns, device=logits.device, dtype=torch.long)
        predicted_offsets = offsets[b, :, y, x]
        offset_loss = F.smooth_l1_loss(
            predicted_offsets, torch.stack(truth_offsets), beta=0.1)
        scale = predicted_offsets.new_tensor((width, height))
        origins = torch.stack((x, y), dim=1).to(logits.dtype)
        predicted_centers = (origins + predicted_offsets) / scale
        predicted_boxes = _boxes(predicted_centers, distances[b, :, y, x])
        target_quads = torch.stack(truth_quads)
        low, high = target_quads.amin(dim=1), target_quads.amax(dim=1)
        target_boxes = torch.cat((low, high), dim=1)
        extent = (high - low).clamp_min(1e-6)
        edge_scale = torch.cat((extent, extent), dim=1)
        relative_error = (predicted_boxes - target_boxes) / edge_scale
        edge_loss = F.smooth_l1_loss(
            relative_error, torch.zeros_like(relative_error), beta=0.1)
        iou, giou = _box_overlap(predicted_boxes, target_boxes)
        mean_iou = iou.mean()
        giou_loss = (1 - giou).mean()

        predicted_shape = shapes[b, :, y, x].reshape(-1, 4, 2)
        fitted_shape = _unit_shape(predicted_shape)
        target_shape = (target_quads - low[:, None, :]) / extent[:, None, :]
        alignments = torch.stack([target_shape.roll(k, dims=1) for k in range(4)], dim=1)
        raw_errors = F.smooth_l1_loss(
            predicted_shape[:, None].expand_as(alignments), alignments,
            beta=0.05, reduction="none").mean(dim=(2, 3))
        fitted_errors = F.smooth_l1_loss(
            fitted_shape[:, None].expand_as(alignments), alignments,
            beta=0.05, reduction="none").mean(dim=(2, 3))
        shape_loss = ((raw_errors + fitted_errors) * 0.5).amin(dim=1).mean()
    total = heatmap_loss + offset_loss + 2 * edge_loss + 2 * giou_loss + 2 * shape_loss
    return total, {"heatmap": heatmap_loss.detach(), "center": offset_loss.detach(),
                   "relative_edges": edge_loss.detach(), "giou": giou_loss.detach(),
                   "box_iou": mean_iou.detach(), "shape": shape_loss.detach(),
                   "total": total.detach()}


def _single(tensor: torch.Tensor, channels: int) -> torch.Tensor:
    """Accept a channel-first head or remove a singleton batch; reject other channel/batch layouts with ValueError."""
    if tensor.ndim == 4 and tensor.shape[0] == 1:
        tensor = tensor[0]
    if tensor.ndim != 3 or tensor.shape[0] != channels:
        raise ValueError("decode requires outputs for exactly one image")
    return tensor




@torch.no_grad()
def decode(outputs: dict[str, torch.Tensor], *, score_threshold=0.15,
           max_candidates=256) -> DecodedCandidates:
    """Return bounded valid learned quads and exact pre-geometry queue overflow.

    Fixed-grid max-pooling finds peaks; top-k plus stable row-major tie-breaking
    bounds geometry work to at most 256 candidates.  Overflow counts all raw
    above-threshold peaks before rejecting nonfinite or nonconvex geometry.
    Neither box clipping nor NMS is performed here; the shared runtime owns both.
    """
    limit = min(256, max(0, int(max_candidates)))
    if not math.isfinite(float(score_threshold)):
        raise ValueError("score_threshold must be finite")
    heatmap = _single(outputs["heatmap"], 1)
    offsets = _single(outputs["offsets"], 2)
    distances = _single(outputs["ltrb"], 4)
    shapes = _single(outputs["shape"], 8)
    height, width = heatmap.shape[-2:]
    if (height, width) != (CANVAS_SIZE // 4, CANVAS_SIZE // 4):
        raise ValueError("expected the fixed 80-square center grid")
    if any(head.shape[-2:] != (height, width) for head in (offsets, distances, shapes)):
        raise ValueError("prediction heads must share a spatial grid")
    probabilities = heatmap.sigmoid()
    pooled = F.max_pool2d(probabilities[None], 3, stride=1, padding=1)[0]
    peaks = (probabilities == pooled) & torch.isfinite(heatmap)
    eligible = peaks & (probabilities >= score_threshold)
    queue_truncated = bool(eligible.sum().item() > limit)
    if not limit:
        return DecodedCandidates(queue_truncated=queue_truncated)
    flat = torch.where(peaks, probabilities, -torch.ones_like(probabilities)).flatten()
    count = min(limit, flat.numel())
    cutoff = torch.topk(flat, count, sorted=False).values.amin()
    indices = torch.nonzero(eligible.flatten() & (flat >= cutoff),
                            as_tuple=False).flatten()
    if indices.numel() == 0:
        return DecodedCandidates(queue_truncated=queue_truncated)
    order = torch.argsort(flat[indices], descending=True, stable=True)[:count]
    indices = indices[order]
    x, y = indices.remainder(width), indices.div(width, rounding_mode="floor")
    centers = (torch.stack((x, y), dim=1).to(offsets.dtype) +
               offsets[:, y, x].transpose(0, 1)) / offsets.new_tensor((width, height))
    selected_distances = distances[:, y, x].transpose(0, 1)
    boxes = _boxes(centers, selected_distances)
    raw_shape = shapes[:, y, x].transpose(0, 1).reshape(-1, 4, 2)
    shape_span = raw_shape.amax(dim=1) - raw_shape.amin(dim=1)
    fitted_shape = _unit_shape(raw_shape)
    quads = (boxes[:, None, :2] + fitted_shape *
             (boxes[:, None, 2:] - boxes[:, None, :2]))
    edges = quads.roll(-1, dims=1) - quads
    next_edges = edges.roll(-1, dims=1)
    cross = edges[..., 0] * next_edges[..., 1] - edges[..., 1] * next_edges[..., 0]
    valid = (torch.isfinite(quads).all(dim=(1, 2)) &
             torch.isfinite(raw_shape).all(dim=(1, 2)) &
             torch.isfinite(selected_distances).all(dim=1) &
             (selected_distances > 0).all(dim=1) & (shape_span > 1e-6).all(dim=1) &
             ((cross > 1e-10).all(dim=1) | (cross < -1e-10).all(dim=1)))
    selected_quads = quads[valid].cpu().tolist()
    selected_scores = flat[indices][valid].cpu().tolist()
    result = []
    for points, score in zip(selected_quads, selected_scores):
        area2 = sum(points[i][0] * points[(i + 1) % 4][1] -
                    points[(i + 1) % 4][0] * points[i][1] for i in range(4))
        if area2 < 0:
            points.reverse()
        first = min(range(4), key=lambda i: (points[i][1], points[i][0]))
        points = points[first:] + points[:first]
        result.append({"corners": tuple(value for point in points for value in point),
                       "score": float(score)})
    return DecodedCandidates(result, queue_truncated=queue_truncated)
