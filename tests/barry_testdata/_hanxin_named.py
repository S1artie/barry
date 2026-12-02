# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Named ordinary and ECI witnesses from the pinned Zint Han Xin writer."""
from __future__ import annotations

import numpy as np

from . import _hanxin

# Packed as one byte (0 or 1) per row-major module; digests observed from
# Zint 4896136bdbebb1a0908a5cc419513efa5bf4bf70 via zint-bindings 1.2.2.
# Writer provenance is also authenticated in the named-corpus manifest.
_WITNESSES = (
    ("numeric-leading-zero", "3030303132333435", "00012345", "ascii", (1, 1, 0), {},
     "87c3187bf02f6dc98ce665421fc2b02d7cfceb6d8e54c49bee9cff3bca43379d"),
    ("mixed-text", "48616e2058696e3a20732d39", "Han Xin: s-9", "ascii", (2, 2, 1), {},
     "62d91e3b60977c49b378c4a53d033884b81fc994117d555270adf80a58249c94"),
    ("opaque-binary", "00ff1d", None, None, (3, 3, 2), {"inverted": True},
     "1cb94ae2ad94e64457a8f4df7b076530e6fa3109e4fb28b714f94d728559afdf"),
    ("utf8-eci", "e6b189c3a9", "汉é", "utf-8", (4, 4, 3), {"eci": 26},
     "96484a5d659ebbc0bffd013f0b1be623c358b575e6a0ddfdccb9c6746996c6ab"),
    ("native-gb18030", "babad7d6", "汉字", "gb18030", (7, 2, 3), {"full_multibyte": True},
     "15bce026bf8eedd7cc89b53b4990020b7e572fb76d31debc39020e8841c5cc24"),
    ("max-version", "3834", "84", "ascii", (84, 4, 1), {},
     "a5fc08b83e55c6935aa22da3273c703b2edeb30f913f7ef4dbdcb4a8ae2147cd"),
)


def definitions() -> tuple[dict, ...]:
    result = []
    for name, payload, value, codec, (version, level, mask), flags, digest in _WITNESSES:
        physical = {"version": version, "level": level, "mask": mask}
        controls = [[0, flags["eci"]]] if "eci" in flags else []
        result.append({"case_id": "hanxin-" + name,
                       "construction": {"writer": "_hanxin.encode", "input_hex": payload,
                                        "options": {**physical, **flags}, "modules_sha256": digest},
                       "expected": {"symbology": _hanxin.SYMBOLOGY, "value": value,
                                    "payload_bytes_hex": payload, "encoding": codec,
                                    "han_xin_info": {**physical, "eci_controls": controls, "gs1": False}},
                       "mutations": []})
    return tuple(result)


def frame(definition, renderer):
    construction, expected = definition["construction"], definition["expected"]
    encoded = _hanxin.encode(bytes.fromhex(construction["input_hex"]), **construction["options"])
    observed = _hanxin.metadata(encoded)
    if (observed["modules_sha256"] != construction["modules_sha256"]
            or encoded.value != expected["value"]
            or any(observed[key] != expected[key] for key in ("payload_bytes_hex", "encoding", "han_xin_info"))):
        raise ValueError("Zint Han Xin matrix or exact byte witness differs from named source")
    return frame_matrix(encoded.matrix, pitch=int(renderer["pixels_per_module"]), inverted=encoded.inverted)


def frame_matrix(matrix, *, pitch, inverted=False):
    """Render an already authenticated, canonical square module matrix."""
    # Zint 4896136: backend/output.c out_quiet_zones. Tile the body at
    # integral pitch, declaring only module cells (not their three-module halo).
    quiet = _hanxin.QUIET_MODULES
    modules = np.pad(np.asarray(matrix, dtype=np.uint8), quiet)
    if not inverted:
        modules = 1 - modules
    modules *= 255
    pixels = modules.repeat(pitch, axis=0).repeat(pitch, axis=1)
    near, far = quiet * pitch, (quiet + len(matrix)) * pitch
    corners = [near, near, far, near, far, far, near, far]
    return pixels.shape[1], pixels.shape[0], pixels.tobytes(), corners
