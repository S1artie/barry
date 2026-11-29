# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Independent named DotCode raster recipes. No Barry decoder or measured pose."""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

from barry.geometry import canonical_corners
from . import _datamatrix, _dotcode, _dotcode_vectors, _qr, _scenes


def _writer(case_id, data, *, width, mask, value, gs1_input=None, segments=(), append=None,
            programming=False, macro=None, eci=(), scene="plain"):
    return {"case_id": "dotcode-" + case_id, "expected": {"symbology": _dotcode.SYMBOLOGY,
            "value": value, "payload_bytes_hex": data.hex(), "gs1": gs1_input is not None,
            "reader_programming": programming, "macro_format": macro,
            "eci_controls": [list(control) for control in eci],
            "sequence_index": append[0] if append else None, "sequence_count": append[1] if append else None},
            "construction": {"source": "writer", "width": width, "mask_index": mask, "scene": scene,
                             "gs1_input_hex": gs1_input.hex() if gs1_input is not None else None,
                             "segments": [(payload.hex(), assignment) for payload, assignment in segments]},
            "mutations": []}


def _literal(case_id, matrix, payload, gs1, mask, corrected):
    return {"case_id": case_id, "expected": {"symbology": _dotcode.SYMBOLOGY,
            "value": payload.decode("ascii") if corrected is not None else None,
            "payload_bytes_hex": payload.hex(), "gs1": gs1, "reader_programming": False,
            "macro_format": None, "eci_controls": [], "sequence_index": None, "sequence_count": None},
            "construction": {"source": "literal", "rows": len(matrix), "columns": len(matrix[0]),
                             "mask": mask, "scene": "plain", "corrected": corrected,
                             "matrix": ["".join(map(str, row)) for row in matrix]}, "mutations": []}


def _blank(scene):
    return {"case_id": "dotcode-" + scene, "expected": {"symbology": _dotcode.SYMBOLOGY},
            "construction": {"source": "unsupported", "scene": scene}, "mutations": []}


def definitions():
    return (
        *(_literal(case_id, bank, data, gs1, mask, 0)
          for case_id, bank, data, gs1, mask in _dotcode_vectors.PUBLISHED),
        *(_literal(*case) for case in _dotcode_vectors.single_word_witnesses()),
        _literal(*_dotcode_vectors.multi_block_witness()),
        _writer("barry42", b"BARRY42", width=13, mask=1, value="BARRY42"),
        _writer("digit-leading", b"17261231BARRY", width=14, mask=6, value="17261231BARRY"),
        _writer("gs1-separator", b"10ABC\x1d21123", width=19, mask=1,
                value="10ABC\x1d21123", gs1_input=b"[10]ABC[21]123"),
        _writer("binary-opaque", b"\x00\xffA\x00", width=17, mask=3, value=None,
                segments=((b"\x00\xffA\x00", 899),), eci=((0, 899),)),
        _writer("latin1", b"Caf\xe9", width=15, mask=0, value="Caf\u00e9",
                segments=((b"Caf\xe9", 3),), eci=((0, 3),)),
        _writer("utf8", "Café雪".encode(), width=15, mask=4, value="Café雪",
                segments=(("Café雪".encode(), 26),), eci=((0, 26),)),
        _writer("ordered-eci", b"\xff\x00\xfe\xc3\xa9", width=18, mask=2, value=None,
                segments=((b"\xff\x00\xfe", 811799), (b"\xc3\xa9", 26)), eci=((0, 811799), (3, 26))),
        _writer("append", b"PART17", width=17, mask=1, value="PART17", append=(17, 35)),
        _writer("reader-programming", b"CONFIG42", width=15, mask=4, value="CONFIG42", programming=True),
        *(_writer("macro-" + format_, packet, width=17, mask=2, value=packet.decode("ascii"), macro=format_)
          for format_, packet in (("05", b"[)>\x1e05\x1dHELLO\x1e\x04"),
                                 ("06", b"[)>\x1e06\x1dHELLO\x1e\x04"),
                                 ("12", b"[)>\x1e12\x1dHELLO\x1e\x04"),
                                 ("01", b"[)>\x1e01\x1dHELLO\x04"))),
        _writer("macro-lookalike", b"[)>\x1e05\x1dHELLO\x04", width=17, mask=3,
                value="[)>\x1e05\x1dHELLO\x04"),
        _writer("projected-uneven", b"BARRY42", width=14, mask=7, value="BARRY42", scene="projected"),
        _writer("inverted", b"BARRY42", width=14, mask=5, value="BARRY42", scene="inverted"),
        _writer("spatial-copies", b"BARRY42", width=13, mask=0, value="BARRY42", scene="copies"),
        _writer("nearby-qr-dm", b"BARRY42", width=13, mask=5, value="BARRY42", scene="mixed"),
        _blank("blank"), _blank("off-lattice"),
    )


def _render_dots(matrix, pitch, quiet):
    rows, columns = len(matrix), len(matrix[0])
    pad = quiet * pitch
    width, height = (columns + 2 * quiet) * pitch, (rows + 2 * quiet) * pitch
    image = Image.new("RGB", (8 * width, 8 * height), "white")
    draw = ImageDraw.Draw(image)
    radius = 3.2 * pitch  # diameter .8 module in the 8x raster.
    for row, line in enumerate(matrix):
        for column, printed in enumerate(line):
            if printed:
                if (row + column) % 2:
                    image.close()
                    raise ValueError("printed forbidden site in named DotCode matrix")
                x, y = (pad + (column + .5) * pitch) * 8, (pad + (row + .5) * pitch) * 8
                draw.ellipse((x - radius, y - radius, x + radius - 1, y + radius - 1), fill="black")
    return image, (pad, pad, width - pad, pad, width - pad, height - pad, pad, height - pad)


def _reduce(image):
    with image.resize((image.width // 8, image.height // 8), Image.Resampling.BOX) as reduced:
        return reduced.convert("L")


def _project(label, body):
    w, h = label.width // 8, label.height // 8
    source = (0, 0, w, 0, w, h, 0, h)
    goal = (.23*w, .20*h+.22*w, 1.10*w, .16*h, 1.19*w, .98*h, .40*w, 1.20*h+.14*w)
    transform = _scenes._homography(source, goal)
    size = (int(1.36*w), int(1.37*h+.22*w))
    with Image.new("RGB", size, "white") as background:
        with _scenes._project_label(background, label, transform) as render:
            with render.convert("L") as gray:
                pixels = np.asarray(gray, dtype=np.float32)
                pixels = (pixels * np.linspace(.64, .96, size[0], dtype=np.float32) + 10).clip(0, 255)
    with Image.fromarray(pixels.astype(np.uint8)) as uneven:
        return uneven.filter(ImageFilter.GaussianBlur(.56)), list(canonical_corners(_scenes._transform_points(transform, body)))


def _translate(body, x, y):
    return [coordinate + (x, y)[i % 2] for i, coordinate in enumerate(body)]


def _matrix_label(encoded, pitch):
    matrix = (1 - np.asarray(encoded.matrix, dtype=np.uint8)) * 255
    height, width = matrix.shape
    with Image.fromarray(np.repeat(np.repeat(matrix, pitch, axis=0), pitch, axis=1)) as symbol:
        pad = 4 * pitch
        image = Image.new("L", (width*pitch + 2*pad, height*pitch + 2*pad), 255)
        image.paste(symbol, (pad, pad))
    right, bottom = image.width - pad, image.height - pad
    return image, [pad, pad, right, pad, right, bottom, pad, bottom]


def _unsupported(scene):
    image = Image.new("L", (260, 168), 255)
    if scene == "off-lattice":
        draw = ImageDraw.Draw(image)
        for y in range(8):
            for x in range(12):
                if (x * 7 + y * 3) % 13 < 10:
                    cx = 24 + x * 18 + (x * 51 + y * 13) % 12
                    cy = 12 + y * 19 + (y * 59 + x * 43) % 13
                    draw.ellipse((cx-3, cy-3, cx+3, cy+3), fill=0)
    return image, [], [], {}


def frame(definition, renderer):
    """Return the raster, exact decoded objects with body corners, and independent quads."""
    recipe, expected = definition["construction"], definition["expected"]
    source, scene = recipe["source"], recipe["scene"]
    if source == "unsupported":
        return _unsupported(scene)
    payload = bytes.fromhex(expected["payload_bytes_hex"])
    if source == "literal":
        matrix = tuple(tuple(map(int, row)) for row in recipe["matrix"])
        corrected = recipe["corrected"]
        mask = recipe["mask"]
        if (len(matrix), len(matrix[0])) != (recipe["rows"], recipe["columns"]):
            raise ValueError("literal DotCode matrix dimensions differ from recipe")
    else:
        assert source == "writer"
        gs1 = recipe["gs1_input_hex"]
        segments = tuple((bytes.fromhex(data), assignment) for data, assignment in recipe["segments"])
        append = None if expected["sequence_index"] is None else (expected["sequence_index"], expected["sequence_count"])
        encoded = _dotcode.encode(None if segments or gs1 is not None else payload,
                                  width=recipe["width"], mask=recipe["mask_index"],
                                  gs1_payload=None if gs1 is None else bytes.fromhex(gs1), segments=segments or None,
                                  append=append, reader_programming=expected["reader_programming"],
                                  macro_format=expected["macro_format"])
        if encoded.payload_bytes != payload or encoded.value != expected["value"]:
            raise ValueError("DotCode writer recipe truth differs from the independent literal")
        matrix, corrected, mask = encoded.matrix, 0, recipe["mask_index"] % 4
    pitch = int(renderer["pixels_per_module"])
    retained, body = _render_dots(matrix, pitch, renderer["quiet_modules"][0])
    with retained:
        if scene == "projected":
            image, corners = _project(retained, body)
        else:
            image, corners = _reduce(retained), list(body)
    if scene == "inverted":
        with image as normal:
            image = ImageOps.invert(normal)
    info = {key: expected[key] for key in (
        "gs1", "reader_programming", "macro_format", "eci_controls", "sequence_index", "sequence_count")}
    rows, columns = len(matrix), len(matrix[0])
    info.update(rows=rows, columns=columns, mask=mask)
    fields = {"symbology": _dotcode.SYMBOLOGY, "value": expected["value"], "payload_bytes_hex": payload.hex(),
              "encoding": (None if expected["value"] is None else "iso-8859-1"
                           if info["eci_controls"] == [[0, 3]] else "utf-8"), "eci": None,
              "gs1": info["gs1"], "rows": rows, "columns": columns, "dotcode_info": info}
    locations = [corners]
    objects = [(fields, corners)] if corrected is not None else []
    if scene == "copies":
        x = image.width + 12 * pitch
        with image as single:
            image = Image.new("L", (x + single.width, single.height), 255)
            image.paste(single, (0, 0))
            image.paste(single, (x, 0))
        second = _translate(corners, x, 0)
        objects.append((fields, second))
        locations.append(second)
    elif scene == "mixed":
        qr = _qr.encode("NEARBY-QR42", version=2)
        dm = _datamatrix.encode(b"NEARBY-DM42", rows=16, columns=16)
        with image as first:
            qr_image, qr_body = _matrix_label(qr, pitch)
            dm_image, dm_body = _matrix_label(dm, pitch)
            with qr_image, dm_image:
                qr_x = first.width + 8*pitch
                dm_x = qr_x + qr_image.width + 8*pitch
                image = Image.new("L", (dm_x + dm_image.width, max(first.height, qr_image.height, dm_image.height)), 255)
                for ink, x in ((first, 0), (qr_image, qr_x), (dm_image, dm_x)):
                    image.paste(ink, (x, 0))
                for other, quad in ((qr, _translate(qr_body, qr_x, 0)), (dm, _translate(dm_body, dm_x, 0))):
                    objects.append(({"symbology": other.symbology, "value": other.value,
                                     "payload_bytes_hex": other.payload_bytes.hex(), "encoding": other.encoding,
                                     "rows": len(other.matrix), "columns": len(other.matrix[0])}, quad))
                    locations.append(quad)
    metadata = {} if corrected is None else {"dotcode_info": {"corrected_codewords": corrected}}
    return image, objects, locations, metadata
