# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Small, raster-exact label-space defects, isolated from camera RNG streams."""
from __future__ import annotations

import hashlib
import math
import random

from PIL import Image, ImageDraw

SUPERSAMPLING = 8
KINDS = ("missing-print", "dirt", "debris")


def seed(scene_seed):
    """Derive a domain-separated 128-bit physical-defect seed from the scene seed."""
    return int.from_bytes(hashlib.sha256(f"physical-damage-v1:{scene_seed}".encode()).digest()[:16], "big")


def _mask(points):
    """Rasterize a polygon into a tightly bounded binary mask; caller closes the mask."""
    left, top = min(x for x, y in points), min(y for x, y in points)
    right, bottom = max(x for x, y in points) + 1, max(y for x, y in points) + 1
    mask = Image.new("1", (right - left, bottom - top), 0)
    ImageDraw.Draw(mask).polygon([(x - left, y - top) for x, y in points], fill=1)
    return (left, top, right, bottom), mask


def plan(body, ppm, damage_seed, policy, *, clean):
    """Return exact logical-pixel polygons and covered supersample union area."""
    result = {"seed_domain": "physical-damage", "marks": [],
              "covered_body_fraction": 0.0, "covered_body_pixels": 0,
              "supersampling": SUPERSAMPLING}
    rng = random.Random(damage_seed)
    if clean or not policy or rng.random() >= policy["probability"]:
        return result
    s = SUPERSAMPLING
    left, top, right, _, _, bottom, _, _ = body
    # Raster cells fully inside the continuous intended body. All mark pixels
    # stay inside it; quiet borders and decorative print cannot inflate the cap.
    x0, y0 = math.ceil(left * s), math.ceil(top * s)
    width, height = math.floor(right * s) - x0, math.floor(bottom * s) - y0
    body_area = (right - left) * (bottom - top) * s * s
    cap = math.floor(policy["max_body_fraction"] * body_area)
    count = rng.randint(*policy["marks"])
    with Image.new("1", (width, height), 0) as union:
        for _ in range(count):
            kind = rng.choice(KINDS)
            w = max(1, min(width, math.floor(rng.uniform(*policy["size_modules"]) * ppm * s)))
            h = max(1, min(height, math.floor(rng.uniform(*policy["size_modules"]) * ppm * s)))
            # Bounding boxes are a conservative cap even for overlapping shapes.
            allowance = cap // count
            while w * h > allowance and max(w, h) > 1:
                if w >= h:
                    w -= 1
                else:
                    h -= 1
            if not allowance:
                continue
            x, y = rng.randrange(width - w + 1), rng.randrange(height - h + 1)
            if kind == "missing-print":
                points = [(x, y), (x + w - 1, y), (x + w - 1, y + h - 1), (x, y + h - 1)]
                color, opacity = [248, 247, 242], 255
            else:
                points = [(x + round((w - 1) * fx), y + round((h - 1) * fy))
                          for fx, fy in ((.15, .1), (.7, 0), (1, .4), (.8, .9), (.3, 1), (0, .55))]
                color = [rng.randint(25, 65), rng.randint(20, 50), rng.randint(15, 40)]
                opacity = rng.randint(100, 190) if kind == "dirt" else rng.randint(210, 255)
            bounds, patch = _mask(points)
            with patch:
                union.paste(1, bounds, patch)
            result["marks"].append({"kind": kind, "shape": "polygon",
                                    "points": [[(x0 + x) / s, (y0 + y) / s] for x, y in points],
                                    "size_modules": [w / (s * ppm), h / (s * ppm)],
                                    "color": color, "opacity": opacity})
        with union.convert("L") as coverage:
            covered = coverage.histogram()[255]
    result.update(covered_body_pixels=covered, covered_body_fraction=covered / body_area)
    return result


def apply(label, recipe):
    """Apply recorded masks before the label is projected, never in frame space."""
    s = recipe["supersampling"]
    for mark in recipe["marks"]:
        points = [(round(x * s), round(y * s)) for x, y in mark["points"]]
        bounds, binary = _mask(points)
        with binary:
            with binary.convert("L") as mask:
                if mark["opacity"] != 255:
                    with mask.point(lambda v: v * mark["opacity"] // 255) as translucent:
                        label.paste(tuple(mark["color"]), bounds, translucent)
                else:
                    label.paste(tuple(mark["color"]), bounds, mask)
