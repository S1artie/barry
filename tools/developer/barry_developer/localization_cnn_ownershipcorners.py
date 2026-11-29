# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Experimental positive-only ownership branch; never a public model selector."""
from __future__ import annotations

import math
import torch
from torch import nn
from .localization_cnn_widecorners import WideSpatialCornerCNN
from .localization_cnn_corner_backbone import CANVAS_SIZE, MAP_SIZE

MODEL_ID = 'frozen-wide24-positive-ownership-320-v1'
PREDICTION_GEOMETRY = 'directional'
MODEL_MODULE = 'localization_cnn_ownershipcorners'
NEW_PARAMETERS = frozenset(('ownership.weight', 'ownership.bias'))


class OwnershipCornerCNN(WideSpatialCornerCNN):
    """Wide corner model with an eleven-channel positive-cell ownership head. Only ownership weight/bias require gradients; inherited parameters remain frozen and evaluation mode is selected."""
    def __init__(self):
        """Initialize ownership reproducibly inside an RNG fork, preserve the caller RNG stream, and freeze all ancestor state."""
        super().__init__()
        # Local generator leaves the caller's RNG stream unchanged.
        with torch.random.fork_rng(devices=[]):
            torch.manual_seed(0)
            self.ownership = nn.Conv2d(24, 11, 1)
            nn.init.normal_(self.ownership.weight, mean=0., std=.001,
                            generator=torch.Generator(device='cpu').manual_seed(0))
            nn.init.zeros_(self.ownership.bias)
            with torch.no_grad():
                self.ownership.bias[0] = math.log(.1 / .9)
        for name, parameter in self.named_parameters():
            parameter.requires_grad_(name in NEW_PARAMETERS)
        self.eval()

    def forward(self, images):
        """Return inherited corner maps/offsets and [B,11,80,80] ownership logits and geometry displacements."""
        features = self.backbone(images)
        return {'corner_logits': self.corner_maps(features),
                'corner_offsets': self.corner_offsets(features).reshape(images.shape[0], 4, 2, MAP_SIZE, MAP_SIZE),
                'ownership': self.ownership(features)}


def build_model():
    """Return a fresh evaluation-mode ownership experiment with only its new head trainable."""
    return OwnershipCornerCNN()


def tensor_bits(value):
    """Return copied raw bytes of a detached, contiguous CPU tensor for exact ancestor-state comparison."""
    return value.detach().cpu().contiguous().view(torch.uint8).numpy().tobytes()


def validate_state(state, ancestor):
    """Explicit architecture allowlist, including bitwise frozen normalization."""
    expected = build_model().state_dict()
    if set(state) != set(expected) or set(ancestor) != set(expected) - NEW_PARAMETERS:
        raise ValueError('ownership tensor inventory differs')
    for name, reference in expected.items():
        value = state[name]
        if (type(value) is not torch.Tensor or value.device.type != 'cpu'
                or value.dtype != reference.dtype or value.layout != torch.strided
                or value.shape != reference.shape or not torch.isfinite(value).all()):
            raise ValueError('invalid ownership tensor: ' + name)
        if name not in NEW_PARAMETERS and tensor_bits(value) != tensor_bits(ancestor[name]):
            raise ValueError('frozen ancestor bits changed: ' + name)


def from_ancestor(state):
    """Strictly load ancestor keys plus freshly initialized ownership keys, validate frozen bits, and return the model; mismatched state raises ValueError or load errors."""
    model = build_model()
    model.load_state_dict({**state, **{k: v for k, v in model.state_dict().items()
                                    if k in NEW_PARAMETERS}}, strict=True)
    validate_state(model.state_dict(), state)
    return model


def loss(maps, instances):
    """One context, with only authenticated interior cells carrying any weight.

    Instance schema: cells [N,2] in y,x order, centerness [N], corners [4,2]
    in normalized 320-canvas coordinates. Geometry is unbounded displacement.
    """
    if maps.shape != (1, 11, 80, 80) or not torch.isfinite(maps).all():
        raise ValueError('invalid ownership maps')
    if not instances:
        raise ValueError('empty contexts must be skipped')
    device, dtype = maps.device, maps.dtype
    quads = [torch.as_tensor(i['corners'], device=device, dtype=dtype) for i in instances]
    centers = [q.mean(0) for q in quads]
    terms = []
    smooth = lambda a, b: torch.nn.functional.smooth_l1_loss(a, b, beta=.05, reduction='mean')
    for index, instance in enumerate(instances):
        cells = torch.as_tensor(instance['cells'], device=device, dtype=torch.long)
        target = torch.as_tensor(instance['centerness'], device=device, dtype=dtype)
        if (cells.ndim != 2 or cells.shape[1] != 2 or len(cells) < 9
                or target.shape != (len(cells),) or (cells < 8).any() or (cells > 71).any()
                or not torch.isfinite(target).all() or (target < 0).any() or (target > 1).any()):
            raise ValueError('invalid positive cell target')
        q = quads[index]
        if q.shape != (4, 2) or not torch.isfinite(q).all():
            raise ValueError('invalid positive quad')
        values = maps[0, :, cells[:, 0], cells[:, 1]].T
        origin = (cells[:, [1, 0]].to(dtype) + .5) / 80
        center = origin + values[:, 1:3]
        corners = origin[:, None, :] + values[:, 3:].reshape(-1, 4, 2)
        extent = torch.as_tensor([instance['width'], instance['height']], device=device, dtype=dtype).clamp_min(1 / 80)
        costs = [smooth(corners / extent, q.roll(-r, 0).expand_as(corners) / extent) for r in range(4)]
        rotation = min(range(4), key=lambda r: float(costs[r].detach()))
        central = torch.nn.functional.binary_cross_entropy_with_logits(values[:, 0], target)
        center_loss = smooth(center / extent, centers[index].expand_as(center) / extent)
        consistency = smooth(center / extent, corners.mean(1) / extent)
        rankings = []
        for other, other_center in enumerate(centers):
            separation = (centers[index] - other_center).square().sum()
            if other != index and float(separation.detach()) >= (4 / 80) ** 2:
                own = (center - centers[index]).square().sum(1)
                alien = (center - other_center).square().sum(1)
                rankings.append(((own - alien) / separation + .25).clamp_min(0).mean())
        ranking = torch.stack(rankings).mean() if rankings else values.sum() * 0
        terms.append(torch.stack((central, center_loss, costs[rotation], consistency, ranking)))
    means = torch.stack(terms).mean(0)
    total = (means * maps.new_tensor([1, 1, 2, .25, .25])).sum()
    return total, dict(zip(('centerness', 'center', 'corners', 'consistency', 'ownership_rank'), means.detach().tolist()))
