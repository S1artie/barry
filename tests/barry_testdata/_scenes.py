# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Deterministic planar barcode scenes, independent of recognition and corpora.

All geometry is construction truth in continuous pixel-edge coordinates.  Only
surrounding artwork suggests curved/folded packaging: the label itself is planar.
"""
from __future__ import annotations

import math
import hashlib
import json
import copy
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from barry.geometry import canonical_corners

from ._encoding import EncodedBarcode
from ._profiles import PHASE_SEED_VERSION, frame_fractions as _frame_fractions, resolve_profile
from . import _aztec, _damage, _databar, _datamatrix, _dotcode, _ean_upc, _maxicode, _pdf417, _qr
from . import _hanxin
from . import _itf

CATEGORIES = (
    "clean", "clean", "packaging", "motion-blur", "defocus", "low-light",
    "overexposure", "jpeg-artifacts", "uneven-light", "combined",
)
_CLEAN_SIZES = ((1024, 768), (1280, 960), (1600, 1200), (2048, 1536))
_SCENE_SIZES = ((1024, 768), (1280, 960), (1600, 1200), (1920, 1440), (2048, 1536))
_ANGLES = (0, 90, 180, 270, 17, 37, 73, 123)
_TEMPLATES = ("taped-carton", "retail-carton", "cylinder-sticker", "flexible-wrapper")


def _schedule(index: int, rng: random.Random, resolution_lift: int = 0) -> tuple[str, tuple[int, int], float, int]:
    """Cycle clean/camera categories and orientations independently of worker scheduling."""
    slot, cycle = index % 10, index // 10
    clean = slot < 2
    size = (_CLEAN_SIZES[min(3, cycle % 4 + resolution_lift)] if clean
            else _SCENE_SIZES[min(4, (cycle + slot) % 5 + resolution_lift)])
    if cycle % 2:
        size = size[::-1]
    angle = float(_ANGLES[(2 * cycle + slot) % 8]) if clean else rng.uniform(-180, 180)
    return CATEGORIES[slot], size, angle, (cycle + slot) % 4


def _display(value: str) -> str:
    # The payload remains exact in the reference; the print is only decoration.
    """Escape nonprintable payload characters for decorative print without changing truth."""
    return "".join(c if 32 <= ord(c) <= 126 else f"\\x{ord(c):02x}" for c in value)


def _label(encoded: EncodedBarcode, *, pixels_per_module: float = 3.0,
           body_height: int = 110, show_text: bool = True,
           bearer: bool = True) -> tuple[Image.Image, tuple[float, ...], dict]:
    """Retain an 8x raster; all exposed geometry stays in logical label pixels."""
    if isinstance(encoded, _maxicode.MaxiCodeBarcode):
        return _hex_label(encoded, pixels_per_module, body_height)
    if isinstance(encoded, _databar.DataBarBarcode):
        return _databar_label(encoded, pixels_per_module, body_height)
    if isinstance(encoded, _dotcode.DotCodeBarcode):
        return _dot_label(encoded, pixels_per_module, body_height)
    if isinstance(encoded, (_aztec.AztecBarcode, _hanxin.HanXinBarcode, _qr.MatrixBarcode,
                            _datamatrix.MatrixBarcode, _pdf417.StackedBarcode)):
        family = (_hanxin if isinstance(encoded, _hanxin.HanXinBarcode) else
                  _aztec if isinstance(encoded, _aztec.AztecBarcode) else
                  _pdf417 if isinstance(encoded, _pdf417.StackedBarcode) else
                  _datamatrix if isinstance(encoded, _datamatrix.MatrixBarcode) else _qr)
        body, metadata = family.label_geometry(encoded, body_height, pixels_per_module)
        pitch = metadata["pixels_per_module"]
        row_pitch = metadata.get("pixels_per_row", pitch)
        width, height = metadata["label_size"]
        quiet = metadata["quiet_modules"][0]
        paper, ink = ("black", "white") if metadata.get("inverted") else ("white", "black")
        image = Image.new("RGB", (width * 8, height * 8), paper)
        draw = ImageDraw.Draw(image)
        for y, row in enumerate(encoded.matrix):
            for x, dark in enumerate(row):
                if dark:
                    left = round((x + quiet) * pitch * 8)
                    top = round((quiet * pitch + y * row_pitch) * 8)
                    right = round((x + quiet + 1) * pitch * 8)
                    bottom = round((quiet * pitch + (y + 1) * row_pitch) * 8)
                    draw.rectangle((left, top, right - 1, bottom - 1), fill=ink)
        return image, body, metadata
    retail = isinstance(encoded, _ean_upc.RetailBarcode)
    if retail:
        retail_body, retail_label = _ean_upc.label_geometry(encoded, body_height, pixels_per_module,
                                                            show_text=show_text)
        addon = retail_label["supplement_corners"]
    modules = math.fsum(encoded.runs)
    content_width = math.ceil(modules * pixels_per_module)
    xscale = content_width / modules
    # Frame bearers must not consume the encoded ten-module quiet runs.
    padding = 6 if encoded.symbology == "ITF_14" else 0
    width = content_width + 2 * padding
    top = 12
    bottom = top + body_height
    height = bottom + (36 if show_text else 12)
    supersampling = 8
    image = Image.new("RGB", (width * supersampling, height * supersampling), "white")
    draw = ImageDraw.Draw(image)
    edge = 0.0
    for index, run in enumerate(encoded.runs):
        end = edge + run
        if index % 2:
            left = round((padding + edge * xscale) * supersampling)
            right = round((padding + end * xscale) * supersampling)
            if right > left:
                y0, y1 = top, bottom
                if retail and addon is not None and edge >= encoded.runs[0] + encoded.primary_modules:
                    y0, y1 = addon[1], addon[5]
                draw.rectangle((left, round(y0 * supersampling), right - 1,
                                round(y1 * supersampling) - 1), fill="black")
        edge = end
    body = (padding + encoded.runs[0] * xscale, float(top),
            width - padding - encoded.runs[-1] * xscale, float(top),
            width - padding - encoded.runs[-1] * xscale, float(bottom),
            padding + encoded.runs[0] * xscale, float(bottom))
    if bearer and encoded.symbology == "ITF_14":
        # Outside both the annotated body and its quiet support.
        draw.rectangle((0, 5 * supersampling, width * supersampling - 1,
                        9 * supersampling - 1), fill="black")
        draw.rectangle((0, (bottom + 3) * supersampling, width * supersampling - 1,
                        (bottom + 7) * supersampling - 1), fill="black")
        draw.rectangle((0, 5 * supersampling, 3 * supersampling - 1,
                        (bottom + 7) * supersampling - 1), fill="black")
        draw.rectangle(((width - 3) * supersampling, 5 * supersampling,
                        width * supersampling - 1, (bottom + 7) * supersampling - 1), fill="black")
    if show_text:
        text = _display(encoded.value)
        font = ImageFont.load_default(size=14 * supersampling)
        # Bound decorative text to the label without silently changing payloads.
        while text and draw.textlength(text, font=font) > (width - 8) * supersampling:
            text = text[:-1]
        draw.text((width * supersampling / 2, (bottom + 12) * supersampling),
                  text, font=font, fill=(25, 25, 25), anchor="mt")
    if retail:
        return image, retail_body, retail_label
    return image, body, {"pixels_per_module": xscale, "body_height": body_height,
                         "supersampling": supersampling, "label_size": [width, height],
                         "quiet_modules": [encoded.runs[0], encoded.runs[-1]],
                         "horizontal_padding": padding,
                         "display_text": _display(encoded.value),
                         "bearer_bars": bearer and encoded.symbology == "ITF_14"}


def _databar_label(encoded, pitch, body_height):
    body, metadata = _databar.label_geometry(encoded, body_height, pitch)
    width, height = metadata["label_size"]
    image = Image.new("RGB", (width * 8, height * 8), "white")
    draw = ImageDraw.Draw(image)
    scale, quiet = pitch * 8, metadata["quiet_modules"][0]
    edges = metadata["row_edges_modules"]
    for y, row in enumerate(encoded.matrix):
        top, bottom = (round((edges[i] + quiet) * scale) for i in (y, y + 1))
        left = None
        for x, dark in enumerate((*row, 0)):
            if dark and left is None:
                left = round((x + quiet) * scale)
            elif not dark and left is not None:
                right = round((x + quiet) * scale)
                if left < right and top < bottom:
                    draw.rectangle((left, top, right - 1, bottom - 1), fill="black")
                left = None
    return image, body, metadata


def _dot_label(encoded, pitch, body_height):
    body, metadata = _dotcode.label_geometry(encoded, body_height, pitch)
    width, height = metadata["label_size"]
    scale = metadata["supersampling"]
    image = Image.new("RGB", (width * scale, height * scale), "white")
    draw = ImageDraw.Draw(image)
    pitch = metadata["pixels_per_module"] * scale
    radius = metadata["dot_diameter_modules"] * pitch / 2
    origin = body[0] * scale + pitch / 2
    for y, row in enumerate(encoded.matrix):
        cy = origin + y * pitch
        for x, dark in enumerate(row):
            if dark:
                cx = origin + x * pitch
                draw.ellipse((round(cx - radius), round(cy - radius),
                              round(cx + radius) - 1, round(cy + radius) - 1), fill="black")
    return image, body, metadata


def _hex_label(encoded, pitch, body_height):
    body, metadata = _maxicode.label_geometry(encoded, body_height, pitch)
    width, height = metadata["label_size"]
    image = Image.new("RGB", (width * 8, height * 8), "white")
    draw = ImageDraw.Draw(image)
    scale, offset = pitch * 4, pitch * 8

    def hexagon(x, y, diameter):
        x, y, r = offset + x * scale, offset + y * scale, diameter * scale / 2
        half_width = math.sqrt(3) * r / 2
        draw.polygon(((x, y - r), (x + half_width, y - r / 2), (x + half_width, y + r / 2),
                      (x, y + r), (x - half_width, y + r / 2), (x - half_width, y - r / 2)),
                     fill="black")

    printed = set()
    for row, column, x, y, diameter in encoded.hexagons:
        printed.add((row, column))
        if encoded.matrix[row][column]:
            hexagon(x, y, diameter)
    for row, bits in enumerate(encoded.matrix):
        for column, dark in enumerate(bits):
            if dark and (row, column) not in printed:
                hexagon(*encoded.cell_center(row, column), 2)
    for x, y, diameter, stroke in encoded.rings:
        center_x, center_y = offset + x * scale, offset + y * scale
        outer = (diameter + stroke) * scale / 2
        inner = (diameter - stroke) * scale / 2
        draw.ellipse((center_x - outer, center_y - outer, center_x + outer, center_y + outer), fill="black")
        draw.ellipse((center_x - inner, center_y - inner, center_x + inner, center_y + inner), fill="white")
    return image, body, metadata


def _homography(source, destination) -> np.ndarray:
    """Float64 forward homography for four corresponding, ordered UV corners."""
    rows, values = [], []
    for (x, y), (u, v) in zip(np.asarray(source, dtype=np.float64).reshape(4, 2),
                             np.asarray(destination, dtype=np.float64).reshape(4, 2)):
        rows.extend(((x, y, 1, 0, 0, 0, -u * x, -u * y),
                     (0, 0, 0, x, y, 1, -v * x, -v * y)))
        values.extend((u, v))
    return np.append(np.linalg.solve(np.asarray(rows, dtype=np.float64),
                                     np.asarray(values, dtype=np.float64)), 1).reshape(3, 3)


def _transform_points(matrix: np.ndarray, corners) -> tuple[float, ...]:
    """Transform source UV order first; canonicalize only at the consumer boundary."""
    points = np.asarray(corners, dtype=np.float64).reshape(-1, 2)
    homogeneous = np.column_stack((points, np.ones(len(points)))) @ matrix.T
    return tuple(float(v) for v in (homogeneous[:, :2] / homogeneous[:, 2:]).ravel())


def _project(background: Image.Image, package: Image.Image,
             matrix: np.ndarray, alpha: Image.Image | None = None) -> Image.Image:
    """Inverse-map a planar package and optional alpha into the supplied background image."""
    inverse = np.linalg.inv(matrix)
    coefficients = (inverse / inverse[2, 2]).ravel()[:8].tolist()
    pixels = package.transform(background.size, Image.Transform.PERSPECTIVE,
                               coefficients, Image.Resampling.BICUBIC, fillcolor=(0, 0, 0))
    if alpha is None:
        alpha = Image.new("L", package.size, 255)
    mask = alpha.transform(background.size, Image.Transform.PERSPECTIVE,
                           coefficients, Image.Resampling.BICUBIC, fillcolor=0)
    result = background.copy()
    result.paste(pixels, (0, 0), mask)
    return result


def _project_label(background: Image.Image, label: Image.Image,
                   matrix: np.ndarray) -> Image.Image:
    """Project the retained 8x label, reducing only its clipped frame ROI once.

    ``matrix`` maps logical label pixel edges to frame pixel edges.  RGBa
    keeps filtering and the final BOX area reduction premultiplied, so partially
    covered sticker edges do not acquire a black or white transparent fringe.
    """
    supersampling = 8
    width, height = label.width / supersampling, label.height / supersampling
    corners = np.asarray(_transform_points(
        matrix, (0, 0, width, 0, width, height, 0, height))).reshape(4, 2)
    left = max(0, math.floor(float(corners[:, 0].min())))
    top = max(0, math.floor(float(corners[:, 1].min())))
    right = min(background.width, math.ceil(float(corners[:, 0].max())))
    bottom = min(background.height, math.ceil(float(corners[:, 1].max())))
    if left >= right or top >= bottom:
        return background.copy()
    roi_size = (right - left, bottom - top)
    # High-resolution ROI pixel edges -> frame edges -> logical source edges
    # -> retained source raster edges.  No full-frame 8x buffer is constructed.
    roi_to_frame = np.asarray(((1 / supersampling, 0, left),
                               (0, 1 / supersampling, top), (0, 0, 1)))
    source_scale = np.diag((supersampling, supersampling, 1))
    inverse = source_scale @ np.linalg.inv(matrix) @ roi_to_frame
    coefficients = (inverse / inverse[2, 2]).ravel()[:8].tolist()
    with label.convert("RGBA") as opaque:
        source = opaque.convert("RGBa")
    try:
        with source.transform((roi_size[0] * supersampling, roi_size[1] * supersampling),
                              Image.Transform.PERSPECTIVE, coefficients,
                              Image.Resampling.BICUBIC, fillcolor=(0, 0, 0, 0)) as projected:
            with projected.resize(roi_size, Image.Resampling.BOX) as reduced:
                with reduced.convert("RGBA") as pixels:
                    result = background.copy()
                    result.paste(pixels, (left, top), pixels)
    finally:
        source.close()
    return result


def _background_products(size, rng):
    """Sample shelf artwork separately so placement seeds can be replayed."""
    width, height = size
    for row in range(3):
        shelf_y = round((row + .35) * height / 3)
        products = []
        for column in range(9):
            left = round(column * width / 8 + rng.uniform(-.03, .03) * width)
            minimum, maximum = max(4, width // 24), max(5, width // 12)
            product_width = minimum + min(
                maximum - minimum, int(rng.random() * (maximum - minimum + 1)))
            color = tuple(rng.randint(35, 220) for _ in range(3))
            products.append((left, product_width, color))
        yield shelf_y, products


def _background(size: tuple[int, int], template: int, rng: random.Random,
                noise: np.random.Generator) -> tuple[Image.Image, dict]:
    """Build independent nonbarcode shelf texture and return its sampled decoration metadata."""
    width, height = size
    y, x = np.ogrid[:height, :width]
    colors = ((139, 143, 146), (182, 178, 165), (91, 104, 109), (147, 111, 78))
    color = colors[template]
    base = np.empty((height, width, 3), dtype=np.float32)
    for channel in range(3):
        base[:, :, channel] = color[channel] + 14 * y / height - 10 * x / width
    texture_sigma = (4.5, 7.0, 2.0, 2.5)[template]
    base += noise.normal(0, texture_sigma, (height, width, 1)).astype(np.float32)
    if template == 3:
        base += (8 * np.sin(x / max(1, width / 70))
                 + 3 * np.sin(x / max(1, width / 210) + y / height))[:, :, None]
    result = Image.fromarray(np.clip(base, 0, 255).astype(np.uint8))
    draw = ImageDraw.Draw(result)
    if template == 2:
        # Shelves and colored product silhouettes are background-only depth blurred.
        for shelf_y, products in _background_products(size, rng):
            for left, product_width, color in products:
                draw.rounded_rectangle((left, shelf_y - height // 6, left + product_width,
                                        shelf_y), radius=max(2, width // 100), fill=color)
            draw.rectangle((0, shelf_y, width, shelf_y + max(2, height // 70)), fill=(48, 40, 35))
        result = result.filter(ImageFilter.GaussianBlur(max(2, width / 130)))
    elif template == 0:
        draw.line((0, height * .82, width, height * .67), fill=(101, 105, 108), width=2)
    elif template == 3:
        for fraction in (.22, .54, .83):
            draw.line((width * fraction, 0, width * (fraction + .04), height),
                      fill=(100, 74, 51), width=max(1, width // 500))
    return result, {"base_color": list(colors[template]), "texture_sigma": texture_sigma,
                    "depth_blur": max(2, width / 130) if template == 2 else 0}


def _print_rows(rng, rows, size, width):
    """Draw decorative word rows from a caller-provided stream, never payload truth."""
    return [" ".join("".join(rng.choice("AEFKLMNORSTUVXZ") for _ in range(rng.randint(3, 8)))
                     for _ in range(max(2, width // (size * 6)))) for _ in range(rows)]


def _fake_text(draw: ImageDraw.ImageDraw, position, rng: random.Random,
               *, rows: int, size: int, width: int, fill) -> list[str]:
    """Paint decorative text and return the sampled rows for the recipe."""
    font = ImageFont.load_default(size=size)
    text_rows = _print_rows(rng, rows, size, width)
    for row, text in enumerate(text_rows):
        draw.text((position[0], position[1] + row * (size + 4)), text, font=font, fill=fill)
    return text_rows


def _package_style(rng):
    """Keep parent scene draws independent from variable decorative word counts."""
    accent = tuple(rng.randint(35, 170) for _ in range(3))
    brand = "".join(rng.choice("AEFKLMNORSTUVXZ") for _ in range(7))
    return accent, brand, random.Random(rng.getrandbits(64))


def _package(logical_label_size: tuple[int, int], body, template: int, rng: random.Random,
             noise: np.random.Generator, geometry: dict | None = None) -> tuple[Image.Image, Image.Image, tuple, dict]:
    """Place a label on a sampled carrier and return carrier alpha, translated body and recipe."""
    geometry = geometry or resolve_profile(None)["geometry"]
    label_width, label_height = logical_label_size
    width = math.ceil(max(label_width + geometry["package_padding"], geometry["package_min_width"]))
    height = math.ceil(max(label_height + geometry["package_vertical_padding"],
                           width * geometry["package_height_ratio"]))
    label_x = (width - label_width) // 2
    label_y = height - label_height - max(25, height // 14)
    colors = ((175, 125, 76), (238, 232, 207), (67, 128, 142), (189, 54, 83))
    color = colors[template]
    y, x = np.ogrid[:height, :width]
    shading = np.zeros((height, width), dtype=np.float32)
    if template == 0:
        shading += noise.normal(0, 2.0, (height, width)).astype(np.float32)
    elif template == 2:
        shading += 34 * np.cos((x / width - .5) * math.pi) - 30
    elif template == 3:
        shading += 17 * np.sin(x / width * 24 + y / height * 8)
        shading += 10 * np.cos(x / width * 49 - y / height * 13)
    else:
        shading += 8 * x / width - 4 * y / height
    pixels = np.clip(np.asarray(color, dtype=np.float32) + shading[:, :, None], 0, 255).astype(np.uint8)
    package = Image.fromarray(pixels)
    alpha = Image.new("L", package.size, 255)
    draw = ImageDraw.Draw(package)
    font = ImageFont.load_default(size=max(20, width // 18))
    accent, brand, print_rng = _package_style(rng)
    details = {"base_color": list(color), "accent_color": list(accent), "brand": brand}
    if template == 0:
        draw.line((width * .5, 0, width * .5, height), fill=(91, 64, 43), width=3)
        # Semi-transparent tape preserves the paper/seam beneath it.
        tape = Image.new("RGBA", package.size, (0, 0, 0, 0))
        td = ImageDraw.Draw(tape)
        td.rectangle((width * .43, 0, width * .57, height), fill=(239, 205, 130, 75))
        td.line((width * .44, 0, width * .44, height), fill=(255, 245, 211, 150), width=3)
        package = Image.alpha_composite(package.convert("RGBA"), tape).convert("RGB")
        draw = ImageDraw.Draw(package)
        draw.rectangle((22, 20, width * .39, height * .36), fill=(239, 223, 190), outline=(155, 39, 36), width=3)
        draw.rectangle((30, 28, width * .37, 54), fill=(164, 47, 42))
        for row in range(4):
            draw.line((31, 69 + row * 21, width * .36, 69 + row * 21), fill=(159, 54, 47), width=2)
        details["print_rows"] = _fake_text(draw, (width * .61, 30), print_rng, rows=3, size=12,
                                             width=round(width * .33), fill=(63, 47, 33))
    elif template == 1:
        draw.rectangle((0, 0, width, height * .21), fill=accent)
        draw.text((25, 18), brand, font=font, fill="white")
        draw.ellipse((width * .69, height * .23, width * .94, height * .49), fill=(223, 148, 57), outline=(102, 130, 58), width=5)
        draw.polygon(((width * .78, height * .25), (width * .81, height * .17),
                      (width * .87, height * .24)), fill=(77, 127, 54))
        artwork_top = min(height * .25, label_y - 24)
        draw.rectangle((23, artwork_top, width * .6, label_y - 12), outline=(62, 60, 55), width=2)
        details["print_rows"] = _fake_text(draw, (30, height * .27), print_rng, rows=4, size=11,
                                             width=round(width * .53), fill=(61, 58, 49))
        for row in range(3):
            yy = height * .30 + row * 17
            draw.line((25, yy, width * .6, yy), fill=(99, 94, 80), width=1)
    elif template == 2:
        alpha = Image.new("L", package.size, 0)
        ImageDraw.Draw(alpha).rounded_rectangle((0, 0, width - 1, height - 1),
                                                radius=max(12, min(width // 5, height // 14)), fill=255)
        draw.ellipse((width * .1, 2, width * .9, height * .16), fill=(104, 157, 165), outline=(34, 80, 89), width=3)
        draw.rectangle((width * .14, height * .2, width * .86, height * .41), fill=accent)
        draw.text((width * .2, height * .23), brand, font=font, fill="white")
        details["print_rows"] = _fake_text(draw, (width * .18, height * .37), print_rng, rows=2,
                                             size=12, width=round(width * .7), fill=(220, 241, 233))
    else:
        draw.rectangle((0, 0, width, 17), fill=(118, 35, 51))
        draw.rectangle((0, height - 17, width, height), fill=(118, 35, 51))
        for xx in range(5, width, 11):
            draw.line((xx, 0, xx + 3, 17), fill=(236, 128, 146), width=2)
        draw.text((25, 28), brand, font=font, fill=(255, 233, 196))
        details["print_rows"] = _fake_text(draw, (25, 70), print_rng, rows=5, size=11,
                                             width=round(width * .72), fill=(255, 226, 210))
        cx, cy = width * .88, height * .29
        draw.line(((cx, cy - 20), (cx + 18, cy + 12), (cx - 18, cy + 12), (cx, cy - 20)),
                  fill=(240, 232, 209), width=4)
        draw.polygon(((cx, cy - 20), (cx + 11, cy - 11), (cx - 4, cy - 8)), fill=(240, 232, 209))
    # Sticker shadow and border are strictly outside the entire quiet-zone patch.
    draw.rectangle((label_x - 3, label_y - 3, label_x + label_width + 4,
                    label_y + label_height + 5), fill=(75, 66, 51))
    draw.rectangle((label_x, label_y, label_x + label_width - 1,
                    label_y + label_height - 1), fill="white")
    translated = tuple(v + (label_x if i % 2 == 0 else label_y) for i, v in enumerate(body))
    details.update({"size": [width, height], "label_origin": [label_x, label_y]})
    return package, alpha, translated, details


def _absolute_placement(source_size, size, rng: random.Random, *,
                        desired_scale: float) -> tuple[np.ndarray, dict]:
    """Dedicated cardinal pristine control; never used for official scenes."""
    width, height = source_size
    points = np.asarray(((0, 0), (width, 0), (width, height), (0, height)), dtype=np.float64)
    rotated = points - (width / 2, height / 2)
    border = max(6.0, min(size) * .035)
    extent = np.ptp(rotated, axis=0)
    scale = min(desired_scale, (size[0] - 2 * border) / extent[0],
                (size[1] - 2 * border) / extent[1])
    rotated *= scale
    lower, upper = rotated.min(axis=0), rotated.max(axis=0)
    center = [rng.uniform(border - lower[i], size[i] - border - upper[i]) for i in range(2)]
    destination = rotated + center
    source = (0, 0, width, 0, width, height, 0, height)
    return _homography(source, destination), {"destination_package_corners": destination.ravel().tolist(),
                                             "scale": float(scale), "center": center,
                                             "corner_jitter_fraction": 0.0}


def _placement(source_size, size, angle: float, rng: random.Random, *,
               clean: bool, label_origin, label_size,
               requested_frame_fraction: float, corner_jitter: float = .08
               ) -> tuple[np.ndarray, dict]:
    """Fit the full logical label; the carrier is allowed to leave the frame.

    Jitter and rotation are sampled in label-local coordinates before scaling,
    so a large carrier cannot cap the requested close-up coverage.
    """
    width, height = label_size
    x, y = label_origin
    if (width <= 0 or height <= 0 or x < 0 or y < 0
            or x + width > source_size[0] or y + height > source_size[1]
            or not 0 < requested_frame_fraction <= .95):
        raise ValueError("invalid full-label placement")
    jitter = 0.0 if clean else corner_jitter
    points = np.asarray(((0, 0), (width, 0), (width, height), (0, height)), dtype=np.float64)
    if jitter:
        points += np.asarray([(rng.uniform(-jitter, jitter) * width,
                               rng.uniform(-jitter, jitter) * height) for _ in range(4)])
    radians = math.radians(angle)
    rotation = np.asarray(((math.cos(radians), -math.sin(radians)),
                           (math.sin(radians), math.cos(radians))), dtype=np.float64)
    rotated = (points - (width / 2, height / 2)) @ rotation.T
    extent = np.ptp(rotated, axis=0)
    scale = requested_frame_fraction / max(extent[0] / size[0], extent[1] / size[1])
    rotated *= scale
    lower, upper = rotated.min(axis=0), rotated.max(axis=0)
    # Keep even an endpoint random draw inside after the float64 solve.
    margin = min(size) * 1e-9
    center = [rng.uniform(margin - lower[i], size[i] - margin - upper[i]) for i in range(2)]
    destination = rotated + center
    source = (x, y, x + width, y, x + width, y + height, x, y + height)
    return _homography(source, destination), {
        "destination_label_corners": destination.ravel().tolist(),
        "scale": float(scale), "center": center, "corner_jitter_fraction": jitter}


def _effect_parameters(category: str, rng: random.Random, size, center,
                       profile: dict | None = None) -> dict:
    """Sample category-specific lighting, optics, sensor and codec settings from the degradation stream."""
    params = {"lighting": {"kind": "normal"}, "defocus_radius": 0.0,
              "motion_length": 0, "motion_angle": 0.0}
    if category == "clean":
        return params
    policy = resolve_profile(profile)["categories"][category]
    actual = {}
    for key, bounds in policy["lighting"].items():
        if key in ("highlight_center_fraction", "highlight_radius_fraction"):
            continue
        if key == "kind" or not isinstance(bounds, list):
            actual[key] = bounds
        elif key == "tint":
            actual[key] = [rng.uniform(*bounds) for _ in range(3)]
        else:
            actual[key] = rng.uniform(*bounds)
    if actual["kind"] == "overexposure":
        light = policy["lighting"]
        actual["highlight_center"] = [center[i] + rng.uniform(*light["highlight_center_fraction"]) * size[i]
                                       for i in range(2)]
        actual["highlight_radii"] = [rng.uniform(*light["highlight_radius_fraction"]) * size[i]
                                      for i in range(2)]
    params["lighting"] = actual
    params["defocus_radius"] = rng.uniform(*policy["defocus_radius"])
    # Fixed draw counts also hold when an integer range collapses at level four.
    def integer(bounds):
        """Sample inclusive integer bounds with one draw even for a collapsed range."""
        return bounds[0] + min(bounds[1] - bounds[0],
                               int(rng.random() * (bounds[1] - bounds[0] + 1)))
    params["motion_length"] = integer(policy["motion_length"])
    params["motion_angle"] = rng.uniform(-180, 180)
    grain = copy.deepcopy(policy["grain"])
    grain["read_sigma"] = rng.uniform(*grain["read_sigma"])
    grain["shot_sigma"] = rng.uniform(*grain["shot_sigma"])
    grain["phase_seed_version"] = PHASE_SEED_VERSION
    params["grain"] = grain
    params["jpeg_quality"] = integer(policy["jpeg_quality"])
    return params


def _lighting(image: Image.Image, parameters: dict) -> np.ndarray:
    """Apply recorded illumination in float32 RGB before clipping to the sensor range."""
    result = np.asarray(image, dtype=np.float32).copy()
    kind = parameters["kind"]
    if kind == "normal":
        return result
    if kind == "low-light":
        multiplier = np.asarray(parameters["tint"], dtype=np.float32) * parameters["gain"]
        if "attenuation_scale" in parameters:
            multiplier = 1 + parameters["attenuation_scale"] * (multiplier - 1)
        result *= multiplier
        return result
    height, width = result.shape[:2]
    yy, xx = np.ogrid[:height, :width]
    if kind == "overexposure":
        cx, cy = parameters["highlight_center"]
        rx, ry = parameters["highlight_radii"]
        highlight = np.exp(-2 * (((xx + .5 - cx) / rx) ** 2 + ((yy + .5 - cy) / ry) ** 2))
        result *= parameters["gain"]
        result += parameters["offset"]
        result += (highlight * parameters["highlight_strength"])[:, :, None]
    else:
        x = (xx + .5) / width - .5
        y = (yy + .5) / height - .5
        angle = math.radians(parameters["angle"])
        t = x * math.cos(angle) + y * math.sin(angle)
        field = (parameters["gain"] + parameters["linear"] * t
                 + parameters["quadratic"] * t * t
                 - parameters["vignette"] * 2 * (x * x + y * y))
        field -= parameters["shadow_strength"] * np.exp(-.5 * ((t - parameters["shadow_position"])
                                                                               / parameters["shadow_width"]) ** 2)
        field = np.clip(field, parameters["minimum_gain"], parameters["maximum_gain"])
        result *= field[:, :, None]
    return np.clip(result, 0, 255)


def _motion_blur(image: Image.Image, length: int, angle: float) -> Image.Image:
    """Centered equal-weight translation PSF with edge extension, never wrapping."""
    if length <= 1:
        return image.copy()
    padding = math.ceil(length / 2) + 2
    padded = Image.fromarray(np.pad(np.asarray(image), ((padding, padding), (padding, padding), (0, 0)), mode="edge"))
    total = np.zeros((image.height, image.width, 3), dtype=np.float32)
    radians = math.radians(angle)
    for offset in np.linspace(-(length - 1) / 2, (length - 1) / 2, length):
        dx, dy = offset * math.cos(radians), offset * math.sin(radians)
        shifted = padded.transform(image.size, Image.Transform.AFFINE,
                                   (1, 0, padding - dx, 0, 1, padding - dy),
                                   Image.Resampling.BILINEAR)
        total += np.asarray(shifted, dtype=np.float32)
    return Image.fromarray(np.clip(np.rint(total / length), 0, 255).astype(np.uint8))


def _sensor_grain(image: Image.Image, parameters: dict, degradation_seed: int) -> Image.Image:
    """Signal-dependent, shared-RGB final sensor noise, isolated from scene RNG."""
    material = json.dumps([PHASE_SEED_VERSION, degradation_seed, "sensor-grain"],
                          sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
    seed = int.from_bytes(hashlib.sha256(material.encode("utf-8")).digest(), "big")
    rng = np.random.Generator(np.random.PCG64(seed))
    pixels = np.asarray(image, dtype=np.float32)
    signal = np.asarray(image.convert("L"), dtype=np.float32) / 255
    sigma = np.sqrt(parameters["read_sigma"] ** 2 + parameters["shot_sigma"] ** 2 * signal)
    sigma *= parameters.get("codec_compensation", 1.0)
    fine = rng.standard_normal(signal.shape).astype(np.float32)
    correlation = parameters["correlation_pixels"]
    coarse = rng.standard_normal((math.ceil(image.height / correlation),
                                  math.ceil(image.width / correlation))).astype(np.float32)
    coarse = np.asarray(Image.fromarray(coarse).resize(image.size, Image.Resampling.BILINEAR),
                        dtype=np.float32).copy()
    coarse -= coarse.mean()
    deviation = float(coarse.std())
    if deviation > 0:
        coarse /= deviation
    else:
        coarse.fill(0)
    fine_weight, coarse_weight = parameters["weights"]
    pixels = pixels + (sigma * (fine_weight * fine + coarse_weight * coarse))[:, :, None]
    return Image.fromarray(np.clip(np.rint(pixels), 0, 255).astype(np.uint8))


def _apply_effects(image: Image.Image, parameters: dict, degradation_seed: int) -> Image.Image:
    # Lighting -> optics -> sensor -> final quantization. JPEG is the publisher's job.
    """Apply lighting, optical blur and sensor noise in camera order; final JPEG encoding occurs on publication."""
    pixels = _lighting(image, parameters["lighting"])
    result = Image.fromarray(np.clip(np.rint(pixels), 0, 255).astype(np.uint8))
    if parameters["defocus_radius"]:
        result = result.filter(ImageFilter.GaussianBlur(parameters["defocus_radius"]))
    if parameters["motion_length"]:
        result = _motion_blur(result, parameters["motion_length"], parameters["motion_angle"])
    if "grain" in parameters:
        result = _sensor_grain(result, parameters["grain"], degradation_seed)
    return result


def _framing_family(encoded):
    return encoded.subtype if isinstance(encoded, _ean_upc.RetailBarcode) else encoded.symbology


def _render_components(encoded: EncodedBarcode, index: int, scene_seed: int,
                       degradation_seed: int, profile: dict | None = None, *,
                       subtype_coverage: dict | None = None
                       ) -> tuple[Image.Image, tuple[float, ...], dict]:
    """Construct the pre-camera composite and fully sampled immutable recipe."""
    resolved = resolve_profile(profile)
    scene_rng, degradation_rng = random.Random(scene_seed), random.Random(degradation_seed)
    noise = np.random.Generator(np.random.PCG64(degradation_seed))
    category, size, angle, template = _schedule(index, scene_rng, resolved["input"]["resolution_lift"])
    clean = category == "clean"
    body_height = scene_rng.randint(75, 145) if clean else scene_rng.randint(65, 160)
    label, body, label_parameters = _label(encoded, body_height=body_height)
    damage = _damage.plan(body, label_parameters["pixels_per_module"],
                          _damage.seed(scene_seed), resolved.get("physical_damage"), clean=clean)
    _damage.apply(label, damage)
    requested_fraction = scene_rng.uniform(
        *_frame_fractions(resolved["geometry"], _framing_family(encoded))["clean" if clean else "camera"])
    logical_label_size = tuple(label_parameters["label_size"])
    if clean:
        background_color = scene_rng.randint(248, 255)
        background = Image.new("RGB", size, (background_color,) * 3)
        package, alpha = None, None
        package_parameters = {"size": list(logical_label_size), "label_origin": [0, 0]}
        background_parameters = {"base_color": [background_color] * 3}
    else:
        background, background_parameters = _background(size, template, scene_rng, noise)
        package, alpha, body, package_parameters = _package(
            logical_label_size, body, template, scene_rng, noise, resolved["geometry"])
    forward, placement = _placement(
        package_parameters["size"], size, angle, scene_rng, clean=clean,
        label_origin=package_parameters["label_origin"], label_size=logical_label_size,
        requested_frame_fraction=requested_fraction,
        corner_jitter=resolved["geometry"]["corner_jitter"])
    if not clean:
        # A projected package-edge shadow is behind the package, never over bars.
        shadow_matrix = forward.copy()
        shadow_matrix[0] += 5 * shadow_matrix[2]
        shadow_matrix[1] += 7 * shadow_matrix[2]
        with alpha.point(lambda v: v * 100 // 255) as shadow_alpha:
            with Image.new("RGB", package.size, (25, 22, 19)) as shadow_pixels:
                shadow_layer = _project(background, shadow_pixels, shadow_matrix, shadow_alpha)
        background.close()
        with shadow_layer:
            background = shadow_layer.filter(ImageFilter.GaussianBlur(2))
        if template == 2 and scene_rng.random() < .5:
            # Foreground is behind the independently composited full label.
            drawing = ImageDraw.Draw(background)
            side = 0 if placement["center"][0] > size[0] / 2 else size[0]
            drawing.ellipse((side - size[0] * .13, size[1] * .6,
                             side + size[0] * .13, size[1] * 1.12), fill=(186, 132, 104))
            background_parameters["hand_shape_side"] = "left" if side == 0 else "right"
        composite = _project(background, package, forward, alpha)
        background.close()
        background = composite
        package.close()
        alpha.close()
    label_x, label_y = package_parameters["label_origin"]
    label_matrix = forward @ np.asarray(((1, 0, label_x), (0, 1, label_y), (0, 0, 1)))
    image = _project_label(background, label, label_matrix)
    label.close()
    background.close()
    corners = tuple(canonical_corners(_transform_points(forward, body)))
    effects = _effect_parameters(category, degradation_rng, size, placement["center"], resolved["input"])
    if clean:
        codec = {"format": "PNG"}
    else:
        quality = effects["jpeg_quality"]
        codec = {"format": "JPEG", "quality": quality,
                 "subsampling": 2, "optimize": False, "progressive": False}
        effects["grain"]["codec_compensation"] = 1 + (95 - quality) / 75
    parameters = {"category": category, "dimensions": list(size), "angle_clockwise": angle,
                  "template": "plain-label" if clean else _TEMPLATES[template],
                  "template_index": template, "encoding": (
                      _maxicode.metadata(encoded) if isinstance(encoded, _maxicode.MaxiCodeBarcode) else
                      _databar.metadata(encoded) if isinstance(encoded, _databar.DataBarBarcode) else
                      _hanxin.metadata(encoded) if isinstance(encoded, _hanxin.HanXinBarcode) else
                      _dotcode.metadata(encoded) if isinstance(encoded, _dotcode.DotCodeBarcode) else
                      _ean_upc.metadata(encoded) if isinstance(encoded, _ean_upc.RetailBarcode) else
                      _itf.metadata(encoded) if isinstance(encoded, _itf.MixedItfBarcode) else
                      _aztec.metadata(encoded) if isinstance(encoded, _aztec.AztecBarcode) else
                      (_pdf417.metadata(encoded) if subtype_coverage is None else _pdf417.mixed_metadata(encoded))
                      if isinstance(encoded, _pdf417.StackedBarcode) else
                      _datamatrix.metadata(encoded) if isinstance(encoded, _datamatrix.MatrixBarcode) else
                      (_qr.metadata(encoded) if subtype_coverage is None else _qr.mixed_metadata(encoded))
                      if isinstance(encoded, _qr.MatrixBarcode) else {
                          "symbology": encoded.symbology, "value": encoded.value,
                          "runs": list(encoded.runs)}),
                  "label": label_parameters, "package": package_parameters,
                  "background": background_parameters, "placement": placement,
                  "requested_frame_fraction": requested_fraction,
                  "source_body_corners": list(body), "homography": forward.tolist(),
                  "generation_profile": resolved,
                  "effects": effects, "codec": codec,
                  "projected": _projected_diagnostics(
                      encoded, body, forward, size, label_parameters["pixels_per_module"],
                      label_origin=package_parameters["label_origin"], label_size=logical_label_size)}
    if resolved["input"]["profile_version"] >= 3:
        parameters["physical_damage"] = damage
    if isinstance(encoded, _qr.MatrixBarcode):
        parameters["qr_coverage"] = _qr.coverage(index) if subtype_coverage is None else subtype_coverage
    if isinstance(encoded, _datamatrix.MatrixBarcode):
        parameters["datamatrix_coverage"] = _datamatrix.coverage(index)
    if isinstance(encoded, _pdf417.StackedBarcode):
        parameters["pdf417_coverage"] = (_pdf417.coverage(index, encoded.symbology)
                                        if subtype_coverage is None else subtype_coverage)
    if isinstance(encoded, _aztec.AztecBarcode):
        parameters["aztec_coverage"] = _aztec.coverage(index)
    if isinstance(encoded, _hanxin.HanXinBarcode):
        parameters["han_xin_coverage"] = _hanxin.coverage(index)
    if isinstance(encoded, _maxicode.MaxiCodeBarcode):
        parameters["maxicode_coverage"] = _maxicode.coverage(index)
    if isinstance(encoded, _databar.DataBarBarcode):
        parameters["databar_coverage"] = _databar.coverage(index)
        parameters["databar_components"] = _databar_components(label_parameters, label_matrix)
    if isinstance(encoded, _dotcode.DotCodeBarcode):
        parameters["dotcode_coverage"] = _dotcode.coverage(index)
    if isinstance(encoded, _ean_upc.RetailBarcode):
        parameters["ean_upc_primary_corners"] = _retail_primary_corners(label_parameters, label_matrix)
    return image, corners, parameters


def _retail_primary_corners(label, label_matrix):
    return list(canonical_corners(_transform_points(label_matrix, label["primary_corners"])))


def _databar_components(label, label_matrix):
    return {name: (None if label[name] is None else
                   list(canonical_corners(_transform_points(label_matrix, label[name]))))
            for name in ("primary_corners", "secondary_corners")}


def _projected_diagnostics(encoded, body, forward, size, source_ppm, *,
                           label_origin=None, label_size=None):
    """Measure projected module/body/label geometry in frame pixels without recognition."""
    left, top, right, _, _, bottom, _, _ = body
    widths, axes = [], []
    if isinstance(encoded, _maxicode.MaxiCodeBarcode):
        # Measure along each adjacent lattice direction, not a square-cell bank.
        yy, xx = np.mgrid[:encoded.rows, :encoded.columns - 1]
        points = np.column_stack((left + (xx.ravel() + .5 + (yy.ravel() % 2) * .5) * source_ppm,
                                  (top + bottom) / 2 + (yy.ravel() - 16) * encoded.row_pitch * source_ppm / 2))
        p = np.asarray(_transform_points(forward, points)).reshape(encoded.rows, encoded.columns - 1, 2)
        horizontal = np.linalg.norm(np.diff(p, axis=1), axis=2)
        diagonal = np.linalg.norm(np.diff(p, axis=0), axis=2)
        axes = [float(horizontal.min()), float(diagonal.min())]
        widths = horizontal.ravel()
    elif isinstance(encoded, (_aztec.AztecBarcode, _qr.MatrixBarcode, _dotcode.DotCodeBarcode,
                              _datamatrix.MatrixBarcode, _pdf417.StackedBarcode, _hanxin.HanXinBarcode)):
        rows, columns = len(encoded.matrix), len(encoded.matrix[0])
        row_pitch = source_ppm * encoded.row_height if isinstance(encoded, _pdf417.StackedBarcode) else source_ppm
        yy, xx = np.mgrid[:rows + 1, :columns + 1]
        points = np.column_stack((left + xx.ravel() * source_ppm,
                                  top + yy.ravel() * row_pitch))
        projected = np.asarray(_transform_points(forward, points)).reshape(rows + 1, columns + 1, 2)
        for axis in (1, 0):  # Label x pitch, then label y pitch.
            pitches = np.linalg.norm(np.diff(projected, axis=axis), axis=2)
            axes.append(float(pitches.min()))
            if not isinstance(encoded, _pdf417.StackedBarcode) or axis == 1:
                widths.extend(pitches.ravel().tolist())
    elif isinstance(encoded, _databar.DataBarBarcode):
        x = left + np.arange(round((right - left) / source_ppm) + 1) * source_ppm
        for y in (top, (top + bottom) / 2, bottom):
            points = np.column_stack((x, np.full(len(x), y)))
            projected = np.asarray(_transform_points(forward, points)).reshape(-1, 2)
            widths.extend(np.linalg.norm(np.diff(projected, axis=0), axis=1))
    else:
        edges = np.cumsum((0.0,) + encoded.runs)
        x = left + (edges[1:-1] - encoded.runs[0]) * source_ppm
        for y in (top, (top + bottom) / 2, bottom):
            points = np.column_stack((x, np.full(len(x), y)))
            projected = np.asarray(_transform_points(forward, points)).reshape(-1, 2)
            widths.extend((np.linalg.norm(np.diff(projected, axis=0), axis=1)
                           / np.asarray(encoded.runs[1:-1])).tolist())
    p = np.asarray(_transform_points(forward, body)).reshape(4, 2)
    area = abs(float(np.dot(p[:, 0], np.roll(p[:, 1], -1))
                     - np.dot(p[:, 1], np.roll(p[:, 0], -1)))) / 2
    result = {"min_ppm": float(np.min(widths)), "median_ppm": float(np.median(widths)),
              "body_height": float(min(np.linalg.norm(p[3] - p[0]), np.linalg.norm(p[2] - p[1]))),
              "frame_area_fraction": area / (size[0] * size[1]),
              "clearance": float(min(p[:, 0].min(), p[:, 1].min(),
                                     size[0] - p[:, 0].max(), size[1] - p[:, 1].max()))}
    if isinstance(encoded, _pdf417.StackedBarcode):
        result["x_axis_min_ppm"] = axes[0]
        result["row_axis_min_pitch"] = axes[1]
    elif axes:
        result["module_axis_min_ppm"] = axes
    if label_origin is not None and label_size is not None:
        x, y = label_origin
        width, height = label_size
        label_corners = _transform_points(
            forward, (x, y, x + width, y, x + width, y + height, x, y + height))
        label = np.asarray(label_corners).reshape(4, 2)
        left, top = label.min(axis=0)
        right, bottom = label.max(axis=0)
        result.update(label_corners=list(label_corners),
                      label_aabb=[float(left), float(top), float(right), float(bottom)],
                      label_frame_fraction=max(float(right - left) / size[0],
                                               float(bottom - top) / size[1]),
                      label_clearance=float(min(left, top, size[0] - right, size[1] - bottom)))
    return result


def render(encoded: EncodedBarcode, index: int, scene_seed: int,
           degradation_seed: int, profile: dict | None = None, *,
           subtype_coverage: dict | None = None):
    """Return a new rendered image, full-body frame corners and replayable scene parameters.

The caller owns and must close the image; seeds independently control scene and camera degradation."""
    image, corners, parameters = _render_components(encoded, index, scene_seed, degradation_seed, profile,
                                                     subtype_coverage=subtype_coverage)
    if parameters["category"] != "clean":
        image = _apply_effects(image, parameters["effects"], degradation_seed)
    return image, corners, parameters


def render_diagnostic(encoded: EncodedBarcode, index: int, scene_seed: int,
                      degradation_seed: int, profile: dict | None = None, *,
                      disabled_effects: tuple[str, ...] = (),
                      geometry_enlargement: bool = False, pristine: bool = False):
    """Render diagnostic variants with selected camera effects disabled or geometry controls changed.

Returns an independent image and matching geometry/recipe; these controls do not replace ordinary generation."""
    allowed = {"grain", "motion", "defocus", "lighting", "jpeg"}
    if any(effect not in allowed for effect in disabled_effects):
        raise ValueError("unknown diagnostic effect")
    selected = resolve_profile(profile)["input"]
    if geometry_enlargement or pristine:
        selected["geometry_level"] = 4
        selected["resolution_lift"] = 4
    image, corners, parameters = _render_components(encoded, index, scene_seed, degradation_seed, selected)
    if pristine:
        # Pristine is an explicitly geometry-changing control, not an ablation:
        # isolate the full quiet-supported label on white at a cardinal angle.
        label, body, label_parameters = _label(encoded, body_height=110, show_text=False)
        logical_label_size = tuple(label_parameters["label_size"])
        size = (2048, 1536)
        forward, placement = _absolute_placement(
            logical_label_size, size, random.Random(scene_seed),
            desired_scale=4. / label_parameters["pixels_per_module"])
        image.close()
        with Image.new("RGB", size, "white") as background:
            image = _project_label(background, label, forward)
        label.close()
        corners = tuple(canonical_corners(_transform_points(forward, body)))
        parameters.pop("requested_frame_fraction")
        parameters.update(dimensions=list(size), angle_clockwise=0., template="plain-label",
                          label=label_parameters,
                          package={"size": list(logical_label_size), "label_origin": [0, 0]},
                          background={"base_color": [255, 255, 255]}, placement=placement,
                          requested_pixels_per_module=4., source_body_corners=list(body),
                          homography=forward.tolist(),
                          projected=_projected_diagnostics(encoded, body, forward, size,
                                                           label_parameters["pixels_per_module"]))
        if "physical_damage" in parameters:
            parameters["physical_damage"] = _damage.plan(
                body, label_parameters["pixels_per_module"], _damage.seed(scene_seed),
                None, clean=True)
    disabled = allowed if pristine else set(disabled_effects)
    applied = copy.deepcopy(parameters["effects"])
    if "grain" in disabled:
        applied.pop("grain", None)
    if "lighting" in disabled:
        applied["lighting"] = {"kind": "normal"}
    if "motion" in disabled:
        applied["motion_length"] = 0
    if "defocus" in disabled:
        applied["defocus_radius"] = 0
    if parameters["category"] != "clean":
        image = _apply_effects(image, applied, degradation_seed)
    if "jpeg" in disabled:
        parameters["codec"] = {"format": "PNG"}
    parameters["diagnostic"] = {"disabled_effects": sorted(disabled),
                                "geometry_enlargement": geometry_enlargement,
                                "pristine": pristine, "applied_effects": applied}
    return image, corners, parameters
