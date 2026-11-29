# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Fixed EAN/UPC treatments on independently encoded pixels."""
from PIL import Image, ImageDraw, ImageOps

from barry.geometry import canonical_corners

from . import _ean_upc, _qr, _scenes
from ._dotcode_named import _matrix_label


_PRIMARIES = (("EAN_13", "4006381333931"), ("EAN_8", "96385074"),
              ("UPC_A", "036000291452"), ("UPC_E", "04252614"), ("UPC_E", "14252611"))


def _case(name, subtype, primary, suffix=None, scene="plain", *, attach=True):
    return {"case_id": "ean-upc-" + name, "expected": {"symbology": _ean_upc.SYMBOLOGY,
             "retail_subtype": subtype, "retail_primary": primary,
             "retail_supplement": suffix if attach else None},
            "construction": {"subtype": subtype, "primary": primary, "printed_supplement": suffix,
                             "scene": scene}, "mutations": [] if scene == "plain" else [scene]}


def definitions():
    return (
        *(_case(f"{subtype.lower().replace('_', '-')}-{primary[0]}-{suffix or 'bare'}",
                subtype, primary, suffix)
          for subtype, primary in _PRIMARIES for suffix in (None, "05", "00003")),
        *(_case(scene, *_PRIMARIES[0], "05", scene, attach=False) for scene in
          ("bad-parity", "bad-separator", "bad-primary", "cropped-quiet", "detached",
           "single-row", "conflicting-rows")),
        _case("inverted", *_PRIMARIES[0], "05", "inverted"),
        _case("rotated-upc-e", *_PRIMARIES[-1], "00003", "rotated"),
        _case("projected", *_PRIMARIES[0], "00003", "projected"),
        _case("two-copies", *_PRIMARIES[0], "05", "copies"),
        _case("nearby-qr", *_PRIMARIES[0], "05", "mixed"),
    )


def _label(subtype, primary, suffix, pitch, height):
    encoded = _ean_upc.encode(subtype, primary, suffix)
    label, body, geometry = _scenes._label(encoded, pixels_per_module=pitch,
                                           body_height=height, show_text=False)
    with label, label.resize(tuple(geometry["label_size"]), Image.Resampling.NEAREST) as small:
        image = small.convert("L")
    return image, list(body), geometry["primary_corners"], geometry["supplement_corners"]


def _fields(subtype, primary, suffix, primary_corners):
    value = primary if suffix is None else primary + suffix
    return {"symbology": _ean_upc.SYMBOLOGY, "value": value, "payload_bytes_hex": value.encode("ascii").hex(),
            "encoding": "ascii", "retail_subtype": subtype, "retail_primary": primary,
            "retail_supplement": suffix, "primary_corners": primary_corners}


def _canonical(quad, map_point):
    return list(canonical_corners([v for i in range(0, 8, 2) for v in map_point(*quad[i:i + 2])]))


def frame(definition, renderer):
    recipe, expected = definition["construction"], definition["expected"]
    subtype, primary, suffix, scene = (recipe[k] for k in ("subtype", "primary", "printed_supplement", "scene"))
    attached = expected["retail_supplement"]
    pitch, height = int(renderer["pixels_per_module"]), renderer["body_height"]
    image, combined, primary_quad, addon = _label(subtype, primary, suffix, pitch, height)
    if scene in {"bad-parity", "bad-separator", "bad-primary", "cropped-quiet", "detached",
                 "single-row", "conflicting-rows"}:
        x0, y0, x1, y1 = (int(addon[i]) for i in (0, 1, 4, 5))
        draw = ImageDraw.Draw(image)
        if scene == "bad-parity":
            # Digit 5 in the second position of 05 must use G. Replace it
            # with the independent L pattern 0110001, retaining its width.
            for i, bit in enumerate("0110001"):
                left = x0 + (13 + i) * pitch
                draw.rectangle((left, y0, left + pitch - 1, y1 - 1), fill=0 if bit == "1" else 255)
        elif scene == "bad-separator":
            draw.rectangle((x0 + 12*pitch, y0, x0 + 13*pitch - 1, y1 - 1), fill=255)
        elif scene == "bad-primary":
            x = int(primary_quad[0]); y = int(primary_quad[1]); bottom = int(primary_quad[5])
            draw.rectangle((x, y, x + pitch - 1, bottom - 1), fill=255)
        elif scene == "cropped-quiet":
            with image as whole:
                image = whole.crop((0, 0, x1 + 2*pitch, whole.height))
        elif scene == "detached":
            with image as close, close.crop((x0, y0, x1, y1)) as bars, \
                    close.crop((0, 0, x0, close.height)) as base:
                image = Image.new("L", (close.width + 9*pitch, close.height), 255)
                image.paste(base, (0, 0))
                image.paste(bars, (x0 + 9*pitch, y0))
        elif scene == "single-row":
            middle = (y0 + y1) // 2
            draw.rectangle((x0, y0, x1 - 1, middle - 1), fill=255)
            draw.rectangle((x0, middle + 1, x1 - 1, y1 - 1), fill=255)
        elif scene == "conflicting-rows":
            other, _, _, _ = _label(subtype, primary, "61", pitch, height)
            with other, other.crop((x0, (y0 + y1) // 2, x1, y1)) as bottom:
                image.paste(bottom, (x0, (y0 + y1) // 2))
    if scene == "inverted":
        with image as normal:
            image = ImageOps.invert(normal)
    elif scene == "rotated":
        width = image.width
        with image as horizontal:
            image = horizontal.transpose(Image.Transpose.ROTATE_90)
        primary_quad, combined = (_canonical(quad, lambda x, y: (y, width - x)) for quad in
                                  (primary_quad, combined))
    elif scene == "projected":
        width, height = image.size
        transform = _scenes._homography((0, 0, width, 0, width, height, 0, height),
                                        (36, 110, width + 5, 25, width + 36, height + 20, 48, height + 130))
        with image as planar, planar.convert("RGB") as color, Image.new("RGB", (width + 70, height + 150), "white") as paper:
            with _scenes._project(paper, color, transform) as warped:
                image = warped.convert("L")
        primary_quad, combined = [list(canonical_corners(_scenes._transform_points(transform, quad)))
                                  for quad in (primary_quad, combined)]

    parts = [] if scene == "bad-primary" else [(_fields(subtype, primary, attached, primary_quad),
                                                primary_quad if attached is None else combined)]
    locations = [primary_quad]
    if scene in {"copies", "mixed"}:
        if scene == "copies":
            other, body, sub, _ = _label(subtype, primary, "00003", pitch, renderer["body_height"])
        else:
            qr = _qr.encode("NEARBY-QR42", version=2)
            other, body = _matrix_label(qr, pitch)
            sub = body
        offset = image.width + 16*pitch
        with image as first, other:
            image = Image.new("L", (offset + other.width, max(first.height, other.height)), 255)
            image.paste(first, (0, 0)); image.paste(other, (offset, 0))
        extra_quad = _canonical(body, lambda x, y: (x + offset, y))
        extra_primary = _canonical(sub, lambda x, y: (x + offset, y))
        locations.append(extra_primary)
        if scene == "copies":
            extra = _fields(subtype, primary, "00003", extra_primary)
        else:
            extra = {"symbology": "QR_CODE", "value": "NEARBY-QR42", "encoding": "utf-8",
                     "payload_bytes_hex": "NEARBY-QR42".encode("ascii").hex()}
        parts.append((extra, extra_quad))
    return image, parts, locations
