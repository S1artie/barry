# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Fixed ITF prints and literal IATA run evidence; no scanner-derived truth."""
from dataclasses import replace
from math import ceil, cos, radians, sin

from PIL import Image, ImageOps

from barry.geometry import canonical_corners

from . import _itf, _qr, _scenes
from ._dotcode_named import _matrix_label


_IATA = "IATA_2_OF_5"
_GTIN = "10012345000017"
_QR_TEXT = "ITF-NEARBY-QR"

# Zint 2.15.0 backend/2of5.c, IATA start/stop and the 0–9 width cycle.
# Each digit has five bars and five narrow spaces. Include the exterior quiet
# runs: at 79/80/81 digits the native scanner must admit 799/809/819 runs.
_CYCLE = tuple(map(int, (
    "1111313111" "3111111131" "1131111131" "3131111111" "1111311131"
    "3111311111" "1131311111" "1111113131" "3111113111" "1131113111")))
_START = (10, 1, 1, 1, 1)
_STOP = (3, 1, 1, 10)
IATA_RUN_WITNESSES = (
    ("0123456789" * 7 + "012345678", (*_START, *(_CYCLE * 7), *_CYCLE[:90], *_STOP)),
    ("0123456789" * 8, (*_START, *(_CYCLE * 8), *_STOP)),
    ("0123456789" * 8 + "0", (*_START, *(_CYCLE * 8), *_CYCLE[:10], *_STOP)),
)

_BAD_WIDTHS = {"bad-guard": (1, 3), "wide-space": (6, 3), "bad-bar-count": (9, 1)}
_INVALID_RASTERS = {*_BAD_WIDTHS, "cropped-quiet", "single-row"}


def _case(name, subtype, value, scene="plain", *, printed_value=None, **geometry):
    return {"case_id": "itf-" + name,
            "expected": {"symbology": _itf.SYMBOLOGY, "itf_subtype": subtype,
                         "value": None if scene in _INVALID_RASTERS else printed_value or value},
            "construction": {"subtype": subtype, "value": value, "scene": scene,
                             "print_check_digit": printed_value is not None},
            "geometry": geometry, "mutations": [] if scene == "plain" else [scene]}


def definitions():
    return (
        _case("iata-00123", _IATA, "00123"),
        _case("iata-reversed", _IATA, "00123", "reversed"),
        _case("iata-oblique", _IATA, "00123", "oblique"),
        _case("iata-single-digit", _IATA, "7", body_height=72),
        _case("iata-even-length", _IATA, "0012"),
        _case("iata-gtin-lookalike", _IATA, _GTIN, pixels_per_module=5.0),
        _case("standard-bad-check14", "STANDARD", "10012345000018"),
        _case("valid-itf14", "ITF_14", _GTIN),
        _case("iata-printed-check", _IATA, "00123", printed_value="001236"),
        *(_case("iata-" + scene, _IATA, "00123", scene) for scene in
          ("bad-guard", "wide-space", "bad-bar-count", "cropped-quiet", "single-row")),
        _case("nearby-qr", _IATA, "00123", "mixed"),
        _case("independent-bodies", "ITF_14", _GTIN, "independent-bodies"),
    )


def _fields(subtype, value):
    return {"symbology": _itf.SYMBOLOGY, "itf_subtype": subtype, "value": value,
            "payload_bytes_hex": value.encode("ascii").hex(), "encoding": "ascii"}


def _map(quad, point):
    return list(canonical_corners([v for i in range(0, 8, 2) for v in point(*quad[i:i + 2])]))


def _oblique(image, corners):
    width, height = image.size
    angle = radians(-14)
    c, s = cos(angle), sin(angle)
    dx, dy = 16 + height * max(0, s), 16 - width * s
    # Rotate the actual print and its nominal bar edges by the same affine map.
    def point(x, y):
        return c*x - s*y + dx, s*x + c*y + dy

    source = (0, 0, width, 0, width, height, 0, height)
    rotated = [point(*source[i:i+2]) for i in range(0, 8, 2)]
    target = [coordinate for pair in rotated for coordinate in pair]
    # Keep paper on every side, including the original quiet zones.
    size = (ceil(max(x for x, _ in rotated)) + 16, ceil(max(y for _, y in rotated)) + 16)
    transform = _scenes._homography(source, target)
    with image, image.convert("RGB") as rgb, Image.new("RGB", size, "white") as paper:
        with _scenes._project(paper, rgb, transform) as warped:
            return warped.convert("L"), _map(corners, point)


def _label(subtype, value, scene, renderer, expected, *, print_check_digit=False):
    encoded = _itf.encode(subtype, value, print_check_digit=print_check_digit)
    if expected is not None and encoded.value != expected:
        raise ValueError("ITF writer disagrees with the literal control digits")
    writer = _itf.metadata(encoded)
    if scene in _BAD_WIDTHS:
        index, width = _BAD_WIDTHS[scene]
        runs = (*encoded.runs[:index], width, *encoded.runs[index + 1:])
        encoded = replace(encoded, runs=runs)
        writer["printed_runs"] = list(runs)
    retained, corners, geometry = _scenes._label(encoded, pixels_per_module=renderer["pixels_per_module"],
                                                 body_height=renderer["body_height"], show_text=False)
    with retained, retained.resize(tuple(geometry["label_size"]), Image.Resampling.NEAREST) as small:
        image = small.convert("L")
    corners = list(corners)
    if scene == "reversed":
        width = image.width
        with image as horizontal:
            image = ImageOps.mirror(horizontal)
        corners = _map(corners, lambda x, y: (width - x, y))
    elif scene == "oblique":
        image, corners = _oblique(image, corners)
    elif scene == "cropped-quiet":
        # Keep the entire last dark bar, but no observed light pixel beyond it.
        with image as whole:
            image = whole.crop((0, 0, round(corners[4]), whole.height))
    elif scene == "single-row":
        # One agreeing physical row cannot supply two separated observations.
        y = round((corners[1] + corners[5]) * .5)
        with image as whole, whole.crop((0, y, whole.width, y + 1)) as row:
            image = Image.new("L", whole.size, 255)
            image.paste(row, (0, y))
    return image, corners, writer


def _join(first, first_quad, second, second_quad, gap):
    offset = first.width + gap
    height = max(first.height, second.height)
    top = (height - first.height) // 2
    second_top = (height - second.height) // 2
    with first, second:
        image = Image.new("L", (offset + second.width, height), 255)
        image.paste(first, (0, top))
        image.paste(second, (offset, second_top))
    return (image, _map(first_quad, lambda x, y: (x, y + top)),
            _map(second_quad, lambda x, y: (x + offset, y + second_top)))


def frame(definition, renderer):
    """Return independent decoded truth, supplied quads and visible-body witnesses."""
    recipe, expected = definition["construction"], definition["expected"]
    subtype, value, scene = (recipe[k] for k in ("subtype", "value", "scene"))
    image, corners, writer = _label(subtype, value, scene, renderer, expected["value"],
                                    print_check_digit=recipe["print_check_digit"])
    writers = [writer]
    fields = None if expected["value"] is None else _fields(subtype, expected["value"])
    parts = [] if fields is None else [(fields, corners)]
    supplied = [corners]
    locations = [] if scene == "single-row" else [corners]
    if scene in {"mixed", "independent-bodies"}:
        pitch = int(renderer["pixels_per_module"])
        if scene == "mixed":
            second, other_corners = _matrix_label(_qr.encode(_QR_TEXT, version=2), pitch)
            other = {"symbology": "QR_CODE", "value": _QR_TEXT, "encoding": "utf-8",
                     "payload_bytes_hex": _QR_TEXT.encode("ascii").hex()}
        else:
            # A clean, disallowed 14-digit print precedes an independent eligible
            # 5-digit print when the same frame is decoded with a maximum of 5.
            second, other_corners, other_writer = _label(_IATA, "00123", "oblique", renderer, "00123")
            writers.append(other_writer)
            other = _fields(_IATA, "00123")
        image, corners, other_corners = _join(image, corners, second, other_corners, 16 * pitch)
        parts = [(fields, corners), (other, other_corners)]
        supplied = locations = [corners, other_corners]
    return image, parts, supplied, locations, {"itf_prints": writers}
