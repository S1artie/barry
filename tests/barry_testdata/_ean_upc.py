# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Independent retail construction; recognition never imports this module."""
from dataclasses import dataclass
import hashlib
import math
import random

from . import _encoding, _zint

SYMBOLOGY = "EAN_UPC"
SUBTYPES = ("EAN_8", "EAN_13", "UPC_A", "UPC_E")
PRIMARY_MODULES = dict(zip(SUBTYPES, (67, 95, 95, 51)))
COUNT = 2000
PRODUCER = 15


@dataclass(frozen=True, slots=True)
class RetailBarcode:
    symbology: str
    subtype: str
    primary: str
    supplement: str | None
    runs: tuple[float, ...]
    primary_modules: int
    gap_modules: int

    @property
    def value(self) -> str:
        return self.primary if self.supplement is None else self.primary + self.supplement


def coverage(index: int) -> tuple[str, int]:
    block, offset = divmod(index, 16)
    slot = (block + offset) % 16
    return SUBTYPES[slot % 4], (0, 2, 0, 5)[slot // 4]


def encode(subtype: str, primary: str, supplement: str | None) -> RetailBarcode:
    if subtype not in PRIMARY_MODULES or type(primary) is not str:
        raise ValueError("invalid retail subtype or primary")
    if supplement is not None:
        if type(supplement) is not str or len(supplement) not in (2, 5):
            raise ValueError("retail supplement requires two or five digits")
        _encoding._digits(supplement)
    bare = _encoding.encode(subtype, primary)
    primary_modules = PRIMARY_MODULES[subtype]
    if math.fsum(bare.runs[1:-1]) != primary_modules:
        raise ValueError("unexpected retail primary width")
    if supplement is None:
        return RetailBarcode(SYMBOLOGY, subtype, primary, None, bare.runs, primary_modules, 0)
    native_id, option_2, _ = _encoding._NATIVE[subtype]
    written = primary + "+" + supplement
    rows = _zint.encode(written.encode("ascii"), symbology=native_id, option_2=option_2,
                        expected_text=written)
    gap = 9 if subtype == "UPC_A" else 7
    extension_start = primary_modules + gap
    extension_width = 20 if len(supplement) == 2 else 47
    if (len(rows) != 1 or len(rows[0]) != extension_start + extension_width
            or rows[0][primary_modules:extension_start] != (0,) * gap
            or rows[0][extension_start:extension_start + 4] != (1, 0, 1, 1)
            or rows[0][-1] != 1 or _encoding._bit_runs(rows[0][:primary_modules]) != bare.runs[1:-1]):
        raise ValueError("writer changed primary runs, attachment gap or supplement structure")
    runs = (bare.runs[0], *_encoding._bit_runs(rows[0]), 5.0)
    return RetailBarcode(SYMBOLOGY, subtype, primary, supplement, runs, primary_modules, gap)


def scheduled(index: int, content_seed: int) -> RetailBarcode:
    subtype, length = coverage(index)
    primary = _encoding.make_payload(subtype, index, content_seed)
    suffix_seed = hashlib.sha256(f"retail-supplement-1:{content_seed}".encode("ascii")).digest()
    supplement = (format(random.Random(suffix_seed).randrange(10 ** length), f"0{length}d")
                  if length else None)
    return encode(subtype, primary, supplement)


def metadata(encoded: RetailBarcode) -> dict:
    return {"symbology": SYMBOLOGY, "subtype": encoded.subtype, "primary": encoded.primary,
            "supplement": encoded.supplement, "value": encoded.value, "runs": list(encoded.runs),
            "primary_modules": encoded.primary_modules, "gap_modules": encoded.gap_modules}


def label_geometry(encoded: RetailBarcode, body_height: int, pitch: float = 3.0,
                   *, show_text: bool = True) -> tuple[list[float], dict]:
    modules = math.fsum(encoded.runs)
    width = math.ceil(modules * pitch)
    pitch = width / modules
    left = encoded.runs[0] * pitch
    top = 12.0
    bottom = top + body_height
    primary_right = left + encoded.primary_modules * pitch
    right = width - encoded.runs[-1] * pitch
    primary = [left, top, primary_right, top, primary_right, bottom, left, bottom]
    combined = [left, top, right, top, right, bottom, left, bottom]
    addon = None
    if encoded.supplement is not None:
        start = primary_right + encoded.gap_modules * pitch
        addon_top = top + body_height // 8
        addon_bottom = top + 3 * body_height // 4
        addon = [start, addon_top, right, addon_top, right, addon_bottom, start, addon_bottom]
    else:
        primary = combined.copy()
    return combined, {"pixels_per_module": pitch, "body_height": body_height, "supersampling": 8,
                      "label_size": [width, int(bottom) + (36 if show_text else 12)],
                      "quiet_modules": [encoded.runs[0], encoded.runs[-1]],
                      "horizontal_padding": 0, "display_text": encoded.value, "bearer_bars": False,
                      "primary_corners": primary, "supplement_corners": addon}
