# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Named, source-defined deviations, independent of the random producer contract."""
from __future__ import annotations

from dataclasses import dataclass, replace
import errno
import hashlib
from io import BytesIO
from pathlib import Path
import platform
import re
import shutil
import tempfile

from barry import Region
from barry import geometry as _geometry
from barry import images as _images
from PIL import Image, features, _imaging
import PIL
import numpy as np

from . import (SUPPORTED_SYMBOLOGIES, SyntheticBarcode, SyntheticSample,
               _bounds, _default_output_dir, _json_bytes, _json_read, _member,
               _no_symlinks, _sha256, _datamatrix, _encoding, _scenes, _zint,
               _damage, _profiles, _qr, _pdf417, _aztec, _databar, _maxicode)
from . import _dotcode, _dotcode_named, _dotcode_vectors
from . import _ean_upc, _ean_upc_named
from . import _hanxin, _hanxin_named, _hanxin_oracle
from . import _itf, _itf_named
from . import _pdf417_named, _qr_micro, _qr_model1, _qr_named

__all__ = ["SpecialCaseSample", "case_ids", "generate_special_cases", "load_special_cases"]

# Literal truth is not inferred from the writer or any decoder result.
_DEFINITION = {
    "case_id": "dm-12x12-missing-fixed-diagonal",
    "expected": {"symbology": "DATA_MATRIX", "value": "9751220",
                 "payload_bytes_hex": "39373531323230", "encoding": "ascii",
                 "eci": None, "gs1": False, "rows": 12, "columns": 12},
    "construction": {"writer": "_datamatrix.encode", "input_hex": "39373531323230",
                     "rows": 12, "columns": 12},
    "mutations": [{"row": 9, "column": 9, "from": 1, "to": 0},
                  {"row": 10, "column": 10, "from": 1, "to": 0}],
    "provenance": {
        "photograph_sha256": "83cbdce095823943e1bdbb6231dea38ea8a8e595a77f39d60c3dd24d94dc8164",
        "description": "Observed missing fixed diagonal in the non-codeword corner of a 12x12 Data Matrix."},
    "required_metadata": {"data_matrix_info": {"rows": 12, "columns": 12,
                                                "corrected_codewords": 0}},
}
_AZTEC_DEFINITION = {
    "case_id": "aztec-compact1-single-data-bit",
    "expected": {"symbology": "AZTEC", "value": "BARRY42", "payload_bytes_hex": "42415252593432",
                 "encoding": "ascii", "variant": "compact", "compact": True, "layers": 1,
                 "rows": 15, "columns": 15, "gs1": False, "eci_controls": [],
                 "reader_initialization": False, "sequence_index": -1, "sequence_count": 0,
                 "sequence_id_bytes_hex": ""},
    "construction": {"writer": "_aztec.encode", "input_hex": "42415252593432",
                     "compact": True, "layers": 1},
    "mutations": [{"row": 1, "column": 0, "from": 0, "to": 1}],
    "provenance": {
        "description": "After the two Compact-1 alignment bits, (row 1, column 0) is the high bit "
                       "of the first six-bit data word. It changes that word from 6 to 38."},
    "required_metadata": {"aztec_info": {"corrected_codewords": 1}},
}
_MAXICODE_DEFINITION = {
    "case_id": "maxicode-mode4-single-secondary-error",
    "expected": {"symbology": "MAXICODE", "value": "BARRY42", "payload_bytes_hex": "42415252593432",
                 "encoding": "iso-8859-1", "mode": 4, "postal_code": None, "country_code": None,
                 "service_class": None, "rows": 33, "columns": 30, "eci_controls": [],
                 "sequence_index": -1, "sequence_count": 0},
    "construction": {"writer": "_maxicode.encode", "input_hex": "42415252593432", "mode": 4},
    "mutations": [{"row": 0, "column": 0, "from": 0, "to": 1}],
    "provenance": {
        "description": "ISO/IEC 16023 Figure 5 module 122 at (row 0, column 0) is the "
                       "second bit of the first secondary six-bit codeword."},
    "required_metadata": {"maxicode_info": {"primary_corrected_codewords": 0,
                                             "secondary_corrected_codewords": 1}},
}


def _databar_definition(case_id, shape, linkage, primary, secondary, value, layout,
                        primary_length, secondary_offset, dimensions=None, corners=None, description=None,
                        *, data_rows=1, extra_packets=(), change=None, read_linkage=None):
    info = _databar.DataBarTruth(layout, data_rows, read_linkage or linkage, primary_length,
                                secondary_offset, extra_packets).json()
    definition = {
        "case_id": case_id,
        "expected": {"symbology": _databar.SYMBOLOGY, "shape": shape, "value": value,
                     "payload_bytes_hex": value.encode("ascii").hex(),
                     "encoding": "ascii", "data_bar_info": info},
        "construction": {"writer": "_databar.encode", "shape": shape, "linkage": linkage,
                         "primary": primary, "secondary": secondary},
        "mutations": [], "provenance": {"description": description or "Pinned writer with fixed GS1 elements."},
        "required_metadata": {"data_bar_info": info},
    }
    if dimensions is not None:
        definition["geometry"] = {"label_size": dimensions, "corners": [float(x) for x in corners]}
    if change:
        definition["construction"]["change"] = change
    return definition


_DATABAR_GTIN = "13112345678906"
_DATABAR_PRIMARY = "01" + _DATABAR_GTIN
_DATABAR_UPPER = (("17", "010615"), ("21", "1234"))


def _databar_pairing(shape, linkage):
    expanded = shape.startswith("expanded")
    primary = (("01", _DATABAR_GTIN), ("10", "AXY")) if expanded else _DATABAR_GTIN
    text = _DATABAR_PRIMARY + ("10AXY" if expanded else "")
    join = "\x1d" if expanded and linkage != "STANDALONE" else ""
    upper = _DATABAR_UPPER if linkage != "STANDALONE" else None
    return _databar_definition(
        f"databar-{shape}-{linkage.lower().replace('_', '-')}", shape, linkage, primary, upper,
        text + join + ("17010615211234" if upper else ""), _databar._LAYOUTS[_databar.SHAPES.index(shape)],
        len(text), len(text + join) if upper else None,
        data_rows=2 if shape.startswith("stacked") or shape == "expanded-stacked" else 1)


def _databar_observed_cc_a(case_id, secondary, source_sha256, size, origin, upper_rows):
    # The screenshots have the same primary and separator. Keep the measured
    # three-pixel modules and row heights, not the surrounding UI or HRI.
    primary = "0112345678901231"
    value = primary + secondary
    x, y = origin
    separator_y = y + 6 * len(upper_rows)
    primary_y = separator_y + 3
    return {
        "case_id": case_id,
        "expected": {"symbology": _databar.SYMBOLOGY, "shape": "omnidirectional", "value": value,
                     "payload_bytes_hex": value.encode("ascii").hex(), "encoding": "ascii",
                     "data_bar_info": _databar.DataBarTruth(
                         "OMNIDIRECTIONAL_OR_TRUNCATED", 1, "CC_A", 16, 16, ()).json()},
        "construction": {"writer": "observed-module-bands", "pixels_per_module": 3,
                         "label_size": size, "origin": origin,
                         "bands": [(6, row) for row in upper_rows] + [
                             (3, "00631a804b709585e9543d620"),
                             (99, "049ce47f948f6a7a1601c29dd")]},
        "mutations": [],
        "provenance": {"source_sha256": source_sha256,
                       "description": "Measured symbol bands; CC-A bytes independently recovered from "
                                      "row addresses, parity and method-0 codewords."},
        "geometry": {"body": [x, y, x + 300, primary_y + 99],
                     "primary": [x + 15, primary_y, x + 300, primary_y + 99],
                     "secondary": [x, y, x + 297, separator_y]},
    }


_DATABAR_DEFINITIONS = (
    _databar_definition("databar-limited-iso-cc-a", "limited", "CC_A", "13112345678906",
                        (("17", "010615"), ("10", "A123456")), "01131123456789061701061510A123456",
                        "LIMITED", 16, 16, [696, 216], [40, 32, 624, 32, 624, 184, 40, 184],
                        "ISO/IEC 24723 Limited example: no separator after AI 01."),
    _databar_definition("databar-expanded-cc-b-variable-join", "expanded", "CC_B",
                        (("10", "ABC"),), (("21", "123"),), "10ABC\x1d21123",
                        "EXPANDED", 5, 6, [880, 408], [40, 32, 848, 32, 848, 376, 40, 376],
                        "Expanded primary without AI 01; the final AI 10 requires a group separator."),
    _databar_definition("databar-omni-cc-b-long", "omnidirectional", "CC_B", "01311234567894",
                        tuple((str(i), "1234567890" * 6) for i in range(91, 96)),
                        "0101311234567894" + "\x1d".join(str(i) + "1234567890" * 6 for i in range(91, 96)),
                        "OMNIDIRECTIONAL_OR_TRUNCATED", 16, 16, [864, 1040],
                        [32, 32, 832, 32, 832, 1008, 32, 1008],
                        "Leading-zero GTIN and a 44-row CC-B with 330 scanner bytes."),
    _databar_definition("databar-limited-cropped-primary", "limited", "CC_A", _DATABAR_GTIN,
                        (("17", "010615"), ("10", "A123456")), _DATABAR_PRIMARY, "LIMITED", 16, None,
                        description="The same linked Limited primary pixels, with all upper and separator rows cropped.",
                        change="crop-primary", read_linkage="LINKED_UNREAD"),
    _databar_definition("databar-limited-upper-erasures", "limited", "CC_A", _DATABAR_GTIN,
                        _DATABAR_UPPER, _DATABAR_PRIMARY, "LIMITED", 16, None,
                        description="Six erased codeword cells exceed CC-A's four parity words; RAPs are intact.",
                        change="upper-erasures", read_linkage="LINKED_UNREAD"),
    _databar_definition("databar-limited-upper-shifted", "limited", "CC_A", _DATABAR_GTIN,
                        _DATABAR_UPPER, _DATABAR_PRIMARY, "LIMITED", 16, None,
                        description="Valid CC-A rows displaced by 8X; the original linked primary stays fixed.",
                        change="upper-shifted", read_linkage="LINKED_UNREAD"),
    _databar_definition("databar-limited-upper-wrong-width", "limited", "CC_A", _DATABAR_GTIN,
                        _DATABAR_UPPER, _DATABAR_PRIMARY, "LIMITED", 16, None,
                        description="Valid four-column CC-A from an Omni label above a three-column Limited primary.",
                        change="upper-wrong-width", read_linkage="LINKED_UNREAD"),
    _databar_definition("databar-limited-cc-a-separate-packet", "limited", "CC_A", _DATABAR_GTIN,
                        (("21", "12"),), _DATABAR_PRIMARY, "LIMITED", 16, 16,
                        description="Literal CC-A modules: first supplemental segment empty, symbol separator, ]e1=2112.",
                        change="separator-packet", extra_packets=(("]e1", b"2112"),)),
    _databar_definition("databar-limited-cc-b-escape", "limited", "CC_B", _DATABAR_GTIN,
                        _DATABAR_UPPER, _DATABAR_PRIMARY, "LIMITED", 16, 16,
                        description="ISO/IEC 24723 Annex C: literal CC-B codewords, ]e1=2112 then ]e2=00ff5c.",
                        change="escape-packet", extra_packets=(("]e1", b"2112"), ("]e2", b"\x00\xff\\"))),
    *(_databar_pairing(shape, linkage) for shape in _databar.SHAPES for linkage in _databar.LINKAGES),
    _databar_definition("databar-limited-invalid-primary-check", "limited", "STANDALONE", _DATABAR_GTIN,
                        None, _DATABAR_PRIMARY, "LIMITED", 16, None,
                        description="Only the 18-module primary check character is replaced with another legal pattern.",
                        change="wrong-primary-check"),
    _databar_definition("databar-orphan-cc-b", "limited", "CC_B", _DATABAR_GTIN,
                        _DATABAR_UPPER, _DATABAR_PRIMARY, "LIMITED", 16, None,
                        description="Only the CC-B row bank remains; no DataBar primary or separator.",
                        change="orphan-upper"),
    *(_databar_definition(f"databar-stacked-{half}-half", "stacked", "STANDALONE", _DATABAR_GTIN,
                          None, _DATABAR_PRIMARY, "STACKED", 16, None, data_rows=2,
                          description=f"Only the {half} primary data row; the other half is never available in this frame.",
                          change=f"stacked-{half}")
      for half in ("top", "bottom")),
    _databar_definition("databar-stacked-disjoint-halves", "stacked", "STANDALONE", _DATABAR_GTIN,
                        None, _DATABAR_PRIMARY, "STACKED", 16, None, data_rows=2,
                        description="Matching data rows in one frame, but separated by a white label gap.",
                        change="stacked-disjoint"),
    _databar_definition("databar-stacked-unspecified", "stacked", "STANDALONE", _DATABAR_GTIN,
                        None, _DATABAR_PRIMARY, "STACKED_UNSPECIFIED", 16, None, data_rows=2,
                        description="Both independently framed data rows and real separator contact survive "
                                    "while a mid-gray erasure obscures the physical separator form.",
                        change="stacked-unspecified"),
    _databar_definition("databar-stacked-contradictory", "stacked", "STANDALONE", _DATABAR_GTIN,
                        None, _DATABAR_PRIMARY, "STACKED", 16, None, data_rows=2,
                        description="Both independently framed data rows survive, but a fully observed "
                                    "contradictory strip must not count as an ambiguous separator.",
                        change="stacked-contradictory"),
    _databar_definition("databar-blank", "limited", "STANDALONE", _DATABAR_GTIN,
                        None, _DATABAR_PRIMARY, "LIMITED", 16, None, description="White frame after a valid read.",
                        change="blank"),
    _databar_definition("databar-limited-spatial-copies", "limited", "STANDALONE", _DATABAR_GTIN,
                        None, _DATABAR_PRIMARY, "LIMITED", 16, None,
                        description="Two spatially separate copies with identical counted text and metadata.",
                        change="spatial-copies"),
    _databar_definition("databar-limited-nearby-micro", "limited", "STANDALONE", _DATABAR_GTIN,
                        None, _DATABAR_PRIMARY, "LIMITED", 16, None,
                        description="A separate standalone MicroPDF417 beside a GS1 DataBar Limited label.",
                        change="nearby-micro"),
    _databar_observed_cc_a(
        "databar-cc-a-ai-less-text", "2D-data",
        "69d3e36774f4dfb6197542e99cece1a4bb948348c29ea59d42a1ef974ad37832",
        (500, 292), (101, 75),
        ("dbb5181de689d22739c6ced8a", "db327212f8699221e5ae20c8a", "da335e1be6699b97c59eb0e8a")),
    _databar_observed_cc_a(
        "databar-cc-a-literal-parentheses", "(21)2D-data",
        "6233ff579a22114af0084457ca5bda09b2d681db1d09e449cde9d5801347b23b",
        (401, 243), (46, 48),
        ("d23d4f1136091b999d5ef0eca", "d6377c55fb890b0bcdc990cca",
         "d733c4d9e8cb0b2be14278dca", "d7a6f71418cb8bbcc54306dea")),
)


# Every supported format is deliberately registered, including empty inventories.
_CASES = {
    _ean_upc.SYMBOLOGY: _ean_upc_named.definitions(),
    _itf.SYMBOLOGY: _itf_named.definitions(),
    "CODE_39": (), "CODE_93": (), "CODE_128": (),
    "QR_CODE": _qr_named.definitions(), "DATA_MATRIX": (_DEFINITION,),
    "PDF417": _pdf417_named.definitions(),
    "AZTEC": (_AZTEC_DEFINITION,),
    "MAXICODE": (_MAXICODE_DEFINITION,),
    _databar.SYMBOLOGY: _DATABAR_DEFINITIONS,
    _dotcode.SYMBOLOGY: _dotcode_named.definitions(),
    _hanxin.SYMBOLOGY: _hanxin_named.definitions() + _hanxin_oracle.definitions(),
}
_RENDERER = {"owner": "_scenes._label", "pixels_per_module": 16.0,
             "body_height": 110, "show_text": False, "reduction": "NEAREST",
             "mode": "L", "format": "PNG", "compress_level": 9, "optimize": False,
             "label_size": [224, 224], "quiet_modules": [1, 1, 1, 1],
             "corners": [16.0, 16.0, 208.0, 16.0, 208.0, 208.0, 16.0, 208.0]}
_AZTEC_RENDERER = {**_RENDERER, "label_size": [272, 272],
                   "corners": [16.0, 16.0, 256.0, 16.0, 256.0, 256.0, 16.0, 256.0]}
_MAXICODE_RENDERER = {
    **_RENDERER, "label_size": [512, 494],
    "corners": [16.0, 16.0, 496.0, 16.0, 496.0, 477.8671875, 16.0, 477.8671875],
}


def _renderer(symbology):
    if symbology == "MAXICODE":
        return _MAXICODE_RENDERER
    if symbology == _databar.SYMBOLOGY:
        return {**_RENDERER, "pixels_per_module": 8.0, "quiet_modules": [4, 4, 4, 4]}
    if symbology == _dotcode.SYMBOLOGY:
        return {**_RENDERER, "pixels_per_module": 6.0, "quiet_modules": [4, 4, 4, 4],
                "reduction": "BOX", "label_size": None, "corners": None}
    if symbology == _hanxin.SYMBOLOGY:
        return {**_RENDERER, "owner": "_hanxin_named.frame", "pixels_per_module": 6.0,
                "quiet_modules": [3, 3, 3, 3], "label_size": None, "corners": None}
    if symbology in (_ean_upc.SYMBOLOGY, _itf.SYMBOLOGY, "QR_CODE", "PDF417"):
        return {**_RENDERER, "pixels_per_module": 6.0, "quiet_modules": None,
                "label_size": None, "corners": None}
    return _AZTEC_RENDERER if symbology == "AZTEC" else _RENDERER


@dataclass(frozen=True, slots=True)
class SpecialCaseSample:
    """One named case and its immutable, independently validated sample truth."""
    case_id: str
    sample: SyntheticSample


def case_ids(symbology: str) -> tuple[str, ...]:
    """Return source order, rejecting unknown formats rather than calling them empty."""
    if type(symbology) is not str or symbology not in SUPPORTED_SYMBOLOGIES:
        raise ValueError("invalid symbology")
    if set(_CASES) != set(SUPPORTED_SYMBOLOGIES):
        raise ValueError("incomplete special-case registry")
    ids = tuple(case["case_id"] for case in _CASES[symbology])
    if (any(type(value) is not str or re.fullmatch(r"[a-z0-9-]+", value) is None for value in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError("invalid or duplicate special-case ID")
    if (symbology == "DATA_MATRIX" and ids != ("dm-12x12-missing-fixed-diagonal",)):
        raise ValueError("missing registered Data Matrix special case")
    if (symbology == "AZTEC" and ids != ("aztec-compact1-single-data-bit",)):
        raise ValueError("missing registered Aztec special case")
    if symbology == "MAXICODE" and ids != ("maxicode-mode4-single-secondary-error",):
        raise ValueError("missing registered MaxiCode special case")
    return ids


def _contract(symbology):
    case_ids(symbology)
    # Authenticate the installed writer even for a genuinely empty inventory.
    writer = _zint.identity()
    sources = {name: _sha256(module.__file__) for name, module in (
        ("special_cases", __import__(__name__, fromlist=["__file__"])),
        ("__init__", __import__(__package__, fromlist=["__file__"])),
        ("_datamatrix", _datamatrix), ("_encoding", _encoding), ("_scenes", _scenes),
        ("_zint", _zint), ("_profiles", _profiles), ("_damage", _damage),
        ("_qr", _qr), ("_pdf417", _pdf417), ("images", _images), ("geometry", _geometry))}
    if symbology == "AZTEC":
        sources["_aztec"] = _sha256(_aztec.__file__)
    elif symbology == "MAXICODE":
        sources["_maxicode"] = _sha256(_maxicode.__file__)
    elif symbology == _databar.SYMBOLOGY:
        sources["_databar"] = _sha256(_databar.__file__)
    elif symbology == _dotcode.SYMBOLOGY:
        sources.update(_dotcode=_sha256(_dotcode.__file__),
                       _dotcode_named=_sha256(_dotcode_named.__file__),
                       _dotcode_vectors=_sha256(_dotcode_vectors.__file__))
    elif symbology == _hanxin.SYMBOLOGY:
        sources.update(_hanxin=_sha256(_hanxin.__file__), _hanxin_named=_sha256(_hanxin_named.__file__))
        sources.update(_hanxin_oracle=_sha256(_hanxin_oracle.__file__),
                       hanxin_bwipp=_sha256(_hanxin_oracle.BWIPP))
        sources.update(_hanxin_vectors=_sha256(_hanxin_oracle.FORWARD))
    elif symbology == _ean_upc.SYMBOLOGY:
        sources.update(_ean_upc=_sha256(_ean_upc.__file__),
                       _ean_upc_named=_sha256(_ean_upc_named.__file__),
                       _dotcode_named=_sha256(_dotcode_named.__file__))
    elif symbology == _itf.SYMBOLOGY:
        sources.update(_itf=_sha256(_itf.__file__),
                       _itf_named=_sha256(_itf_named.__file__),
                       _dotcode_named=_sha256(_dotcode_named.__file__))
    elif symbology == "QR_CODE":
        sources.update(_qr_named=_sha256(_qr_named.__file__), _qr_micro=_sha256(_qr_micro.__file__),
                       _qr_model1=_sha256(_qr_model1.__file__))
    elif symbology == "PDF417":
        sources["_pdf417_named"] = _sha256(_pdf417_named.__file__)
    return {
        "special_case_version": 1, "symbology": symbology,
        "case_definitions": list(_CASES[symbology]), "renderer": _renderer(symbology),
        "sources": sources,
        "environment": {"python_implementation": platform.python_implementation(),
                        "python_version": platform.python_version(),
                        "pillow_version": PIL.__version__, "numpy_version": np.__version__,
                        "imaging_sha256": _sha256(_imaging.__file__),
                        "jpeg_version": features.version("jpg"),
                        "zlib_version": features.version("zlib")},
        "writer": writer,
    }


def _construct(definition):
    """Verify the writer's unmodified layout and bytes before changing the prescribed cells."""
    construction, expected = definition["construction"], definition["expected"]
    payload = bytes.fromhex(construction["input_hex"])
    if construction["writer"] == "_aztec.encode":
        canonical = _aztec.encode(payload, compact=construction["compact"], layers=construction["layers"])
        actual = {**_aztec.byte_truth(canonical), "symbology": canonical.symbology, "value": canonical.value}
        actual = {key: actual[key] for key in expected}
        writer_input = ((payload, None),)
    elif construction["writer"] == "_maxicode.encode":
        canonical = _maxicode.encode(payload, mode=construction["mode"])
        actual = {**_maxicode.byte_truth(canonical), "symbology": canonical.symbology, "value": canonical.value}
        actual = {key: actual[key] for key in expected}
        writer_input = ((payload, None),)
    else:
        canonical = _datamatrix.encode(payload, rows=construction["rows"], columns=construction["columns"])
        actual = {key: getattr(canonical, key) for key in
                  ("symbology", "value", "encoding", "eci", "gs1", "rows", "columns")}
        actual["payload_bytes_hex"] = canonical.payload_bytes.hex()
        writer_input = payload
    if (_json_bytes(actual) != _json_bytes(expected)
            or canonical.writer_input != writer_input
            or len(canonical.matrix) != expected["rows"]
            or any(len(row) != expected["columns"] or any(bit not in (0, 1) for bit in row)
                   for row in canonical.matrix)):
        raise ValueError("special-case canonical writer truth mismatch")
    rows = [list(row) for row in canonical.matrix]
    for mutation in definition["mutations"]:
        y, x = mutation["row"], mutation["column"]
        if rows[y][x] != mutation["from"]:
            raise ValueError("special-case mutation precondition failed")
        rows[y][x] = mutation["to"]
    modified = replace(canonical, matrix=tuple(tuple(row) for row in rows))
    delta = [(y, x, before, after)
             for y, (old, new) in enumerate(zip(canonical.matrix, modified.matrix))
             for x, (before, after) in enumerate(zip(old, new)) if before != after]
    if delta != [(m["row"], m["column"], m["from"], m["to"]) for m in definition["mutations"]]:
        raise ValueError("special-case mutation delta mismatch")
    return modified


# 78-bit three-column CC-A, ISO 24723 Tables 9–11. Method 0, 0000
# Alphanumeric latch, 111111 separator (GS1 Barcode Engine cc.c procALNU),
# Numeric pairs 0011111 and 0010101, then 0000 and truncated 00100 padding.
# Base-928 (69 + 9 bits): 28 501 881 619 706 655 548 66.
# GF(929), roots 3**1..3**4: parity 138 528 866 561. The immutable PDF417
# patterns below omit their final light module, as in Zint pdf417_tabs.h.
_DATABAR_SEPARATOR_MODULES = (
    (0xf5dc, 0xf9a2, 0xc0b9), (0x9c0b, 0x8e2c, 0x9ea0),
    (0xb9f7, 0xd38f, 0xa050), (0xe273, 0xbede, 0xfddb),
)

# ISO/IEC 24723 Annex C, three-column Micro 8×3, fourteen parity words.
# Ordinary prefix [920, 901, 7, 231, 202, 129] carries 32 bits with an empty
# initial segment and ]e1=2112. The next 901 starts literal bytes 00 ff 5c.
# Independent GF(929) polynomial division (roots 3**1..3**14) yields parity
# 645,162,798,565,346,538,329,18,134,406,547,308,108,609. Cluster patterns
# omit the final light module as in the pinned Zint pdf417_tabs.h.
_DATABAR_ESCAPE_MODULES = (
    (0xefba, 0x8211, 0xea38), (0xf2c3, 0xa0f2, 0xf441),
    (0xcfd9, 0xd5f0, 0xecfd), (0xa30c, 0x84cc, 0xcb1c),
    (0xbc5e, 0xf991, 0xb23f), (0xce47, 0x8978, 0xac7c),
    (0xa082, 0xe6ce, 0x8877), (0xc9c8, 0xa788, 0x99fb),
)


def _databar_frame(definition, renderer):
    construction, expected = definition["construction"], definition["expected"]
    if construction["writer"] == "observed-module-bands":
        width, height = construction["label_size"]
        x, y = construction["origin"]
        pitch = construction["pixels_per_module"]
        raster = np.full((height, width), 255, dtype=np.uint8)
        for rows, modules in construction["bands"]:
            bits = f"{int(modules, 16):0100b}"
            line = np.repeat([0 if bit == "1" else 255 for bit in bits], pitch)
            raster[y:y + rows, x:x + len(line)] = line
            y += rows

        def quad(bounds):
            left, top, right, bottom = bounds
            return [left, top, right, top, right, bottom, left, bottom]

        geometry = definition["geometry"]
        body = quad(geometry["body"])
        return width, height, raster.tobytes(), [
            (body, quad(geometry["primary"]), quad(geometry["secondary"]))], [body], [body]
    encoded = _databar.encode(construction["shape"], construction["primary"],
                             construction["secondary"], linkage=construction["linkage"])
    change = construction.get("change")
    info = expected["data_bar_info"]
    baseline_info = encoded.info.json()
    if (encoded.shape != expected["shape"] or encoded.encoding != expected["encoding"]
            or any(info[key] != baseline_info[key] for key in ("data_rows", "primary_length"))
            or info["layout"] != baseline_info["layout"] and not (
                change == "stacked-unspecified" and
                (baseline_info["layout"], info["layout"]) == ("STACKED", "STACKED_UNSPECIFIED"))
            or (change is None and (info != baseline_info or encoded.value != expected["value"]))
            or (change is not None and encoded.primary != bytes.fromhex(expected["payload_bytes_hex"]))):
        raise ValueError("special-case DataBar writer disagrees with recipe truth")
    rows = encoded.matrix
    start, upper = encoded.primary_data_indices[0], encoded.secondary_rows
    disposition = "read"

    def keep_rows(first, end, data_rows):
        return replace(encoded, matrix=rows[first:end], row_heights=encoded.row_heights[first:end],
                       primary_data_indices=data_rows, secondary_rows=0)

    if change == "crop-primary":
        encoded = keep_rows(start, len(rows), tuple(i - start for i in encoded.primary_data_indices))
    elif change in ("upper-erasures", "separator-packet", "escape-packet"):
        expected_rows = 8 if change == "escape-packet" else 4
        if (upper, encoded.secondary_columns) != (expected_rows, 3):
            raise ValueError("wrong Composite layout for named module replacement")
        edited = [list(row) for row in rows]
        for i in range(upper):
            left, _ = _databar._extent(rows[i])
            if change == "upper-erasures":
                if i < 3:
                    edited[i][left + 27:left + 61] = [0] * 34
            else:
                if change == "escape-packet":
                    offsets, patterns = (10, 37, 54), _DATABAR_ESCAPE_MODULES[i]
                else:
                    offsets, patterns = (0, 27, 44), _DATABAR_SEPARATOR_MODULES[i]
                for offset, pattern in zip(offsets, patterns, strict=True):
                    edited[i][left + offset:left + offset + 17] = [pattern >> bit & 1 for bit in range(15, -1, -1)] + [0]
        encoded = replace(encoded, matrix=tuple(map(tuple, edited)))
    elif change in ("upper-shifted", "upper-wrong-width"):
        if change == "upper-shifted":
            upper_bank = tuple((0,) * 8 + row for row in rows[:upper])
        else:
            foreign = _databar.encode("omnidirectional", _DATABAR_GTIN, _DATABAR_UPPER, linkage="CC_A")
            upper_bank = tuple(row[slice(*_databar._extent(row))] for row in foreign.matrix[:foreign.secondary_rows])
        bank = upper_bank + rows[upper:]
        width = max(map(len, bank))
        encoded = replace(encoded, matrix=tuple(row + (0,) * (width - len(row)) for row in bank),
                          row_heights=(2,) * len(upper_bank) + encoded.row_heights[upper:],
                          primary_data_indices=(len(upper_bank) + 1,), secondary_rows=len(upper_bank))
    elif change == "wrong-primary-check":
        # Two legal ISO/IEC 24724 Limited check characters (Zint rss.h);
        # either replacement differs from the checksum actually printed.
        left, right = _databar._extent(rows[0])
        if right - left != 73:
            raise ValueError("unexpected Limited body width")
        offset = left + 27
        check = rows[0][offset:offset + 18]
        for runs in ((1,) * 10 + (3, 3, 1, 1), (1,) * 9 + (2, 3, 2, 1, 1)):
            bits = tuple(bit for i, n in enumerate(runs) for bit in [i % 2] * n)
            if bits != check:
                break
        encoded = replace(encoded, matrix=(rows[0][:offset] + bits + rows[0][offset + 18:],))
        disposition = "geometry-only"
    elif change == "orphan-upper":
        encoded = keep_rows(0, upper, (0, upper - 1))
        disposition = "no-region"
    elif change in ("stacked-top", "stacked-bottom"):
        index = encoded.primary_data_indices[change == "stacked-bottom"]
        encoded = keep_rows(index, index + 1, (0,))
        disposition = "no-region"
    elif change in ("blank", "stacked-contradictory"):
        disposition = "no-region"
    elif change not in (None, "spatial-copies", "stacked-disjoint", "stacked-unspecified", "nearby-micro"):
        raise ValueError("unknown DataBar control mutation")

    pitch = int(renderer["pixels_per_module"])
    body, geometry = _databar.label_geometry(encoded, renderer["body_height"], pitch)
    if "geometry" in definition and (body != renderer["corners"] or geometry["label_size"] != renderer["label_size"]):
        raise ValueError("special-case DataBar geometry differs from literal truth")
    modules = (1 - np.asarray(encoded.matrix, dtype=np.uint8)) * 255
    heights = np.asarray(encoded.row_heights, dtype=int) * pitch
    raster = np.repeat(np.repeat(modules, heights, axis=0), pitch, axis=1)
    if change == "blank":
        raster.fill(255)
    if change in ("stacked-unspecified", "stacked-contradictory"):
        top_row, bottom_row = encoded.primary_data_indices
        first, last = map(int, (sum(heights[:top_row + 1]), sum(heights[:bottom_row])))
        if not (first < last and bottom_row == top_row + 2):
            raise ValueError("fixed separator control needs an original narrow separator")
        strip = raster[first:last, 4 * pitch:46 * pitch]
        if change == "stacked-unspecified":
            strip[strip == 255] = 128
        else:
            np.subtract(255, strip, out=strip)
    raster = np.pad(raster, geometry["quiet_modules"][0] * pitch, constant_values=255)
    if raster.shape[::-1] != tuple(geometry["label_size"]):
        raise ValueError("named DataBar raster dimensions differ from physical rows")
    primary = geometry["primary_corners"]
    secondary = geometry["secondary_corners"]
    decoded = primary if info["linkage"] == "LINKED_UNREAD" else body
    found = decoded if change != "upper-erasures" else body
    supplied = [found]
    locations = [found] if disposition != "no-region" else []
    bodies = [(decoded, primary, secondary)] if disposition == "read" else []
    if change == "spatial-copies":
        dx = raster.shape[1] + 12 * pitch
        raster = np.hstack((raster, np.full((raster.shape[0], 12 * pitch), 255, np.uint8), raster))
        shifted = [x + (dx if i % 2 == 0 else 0) for i, x in enumerate(body)]
        supplied.append(shifted)
        locations.append(shifted)
        bodies.append((shifted, shifted, None))
    if change == "stacked-disjoint":
        quiet = geometry["quiet_modules"][0] * pitch
        y_top = quiet + int(encoded.row_heights[0]) * pitch
        y_bottom = quiet + int(sum(encoded.row_heights[:-1])) * pitch
        span = raster.shape[1]
        dx = span + 12 * pitch
        separated = np.full((raster.shape[0], dx + span), 255, np.uint8)
        separated[:y_top, :span] = raster[:y_top]
        separated[y_bottom:, dx:] = raster[y_bottom:]
        supplied = []
        for index, dx, top, bottom in ((0, 0, quiet, y_top), (-1, dx, y_bottom, y_bottom + heights[-1])):
            first, last = _databar._extent(rows[index])
            left, right = quiet + dx + first * pitch, quiet + dx + last * pitch
            supplied.append([int(v) for v in (left, top, right, top, right, bottom, left, bottom)])
        raster = separated
        bodies, locations = [], []
    return raster.shape[1], raster.shape[0], raster.tobytes(), bodies, supplied, locations


def _databar_artifact(definition, index, fingerprint, renderer):
    width, height, pixels, bodies, supplied, locations = _databar_frame(definition, renderer)
    construction = definition["construction"]
    if construction["writer"] == "observed-module-bands":
        renderer = {"owner": construction["writer"], "pixels_per_module": construction["pixels_per_module"],
                    "label_size": [width, height], "corners": supplied[0], "show_text": False,
                    "mode": "L", "format": "PNG", "compress_level": 9, "optimize": False}
    expected = definition["expected"]
    parts = [({**expected, "primary_corners": primary,
               "secondary_corners": secondary if expected["data_bar_info"]["linkage"] != "LINKED_UNREAD" else None},
              corners) for corners, primary, secondary in bodies]
    if construction.get("change") == "nearby-micro":
        # Separate, legal two-column Micro; the 12X inter-label white space is
        # in addition to the quiet zones of both independently printed bodies.
        micro = _pdf417.encode(b"BARRY-417", variant="micro", columns=2, encoding="ascii")
        pitch = int(renderer["pixels_per_module"])
        pad = 4 * pitch
        bits = (1 - np.asarray(micro.matrix, dtype=np.uint8)) * 255
        rendered = np.repeat(np.repeat(bits, int(micro.row_height * pitch), axis=0), pitch, axis=1)
        dx = width + 12 * pitch + pad
        high, wide = max(height, rendered.shape[0] + 2 * pad), dx + rendered.shape[1] + pad
        combined = np.full((high, wide), 255, np.uint8)
        combined[:height, :width] = np.frombuffer(pixels, dtype=np.uint8).reshape(height, width)
        right, bottom = dx + rendered.shape[1], pad + rendered.shape[0]
        combined[pad:bottom, dx:right] = rendered
        corners = [dx, pad, right, pad, right, bottom, dx, bottom]
        parts.append(({"symbology": "PDF417", "value": micro.value,
                       "payload_bytes_hex": micro.payload_bytes.hex(), "encoding": micro.encoding,
                       "pdf417_subtype": "MICROPDF417", "variant": "micro",
                       "rows": micro.rows, "columns": micro.columns}, corners))
        supplied.append(corners)
        locations.append(corners)
        width, height, pixels = wide, high, combined.tobytes()
    return _multi_object_artifact(definition, index, fingerprint, renderer, width, height,
                                  pixels, parts, supplied, locations, {})


def _multi_object_artifact(definition, index, fingerprint, renderer, width, height,
                           pixels, parts, supplied, locations, metadata):
    """Write independent geometry and payload expectations without conflating them."""
    case_id = definition["case_id"]
    stem = "images/" + case_id
    stream = BytesIO()
    with Image.frombytes("L", (width, height), pixels) as image:
        image.save(stream, format="PNG", compress_level=9, optimize=False)
    png = stream.getvalue()
    objects = []
    for fields, corners in parts:
        payload = bytes.fromhex(fields["payload_bytes_hex"])
        objects.append({**fields, "byte_length": len(payload), "payload_sha256": hashlib.sha256(payload).hexdigest(),
                        "presentation_text": fields["value"], "corners": corners,
                        "rect": _bounds(corners, width, height)})
    reference = {
        "schema_version": 1, "kind": "synthetic-barcode-special-case-reference",
        "source": "barry-synthetic", "coverage": "complete",
        "coordinate_system": "exif-normalized-grayscale-pixels", "geometry_policy": "full-body",
        "contract_sha256": fingerprint, "index": index, "category": "special-case", "case_id": case_id,
        "image": {"file": stem + ".png", "source_sha512": hashlib.sha512(png).hexdigest(),
                  "normalized_sha256": hashlib.sha256(pixels).hexdigest(), "width": width, "height": height},
        "recipe": {"case_id": case_id, "construction": definition["construction"],
                   "mutations": definition["mutations"], "renderer": renderer},
        "required_metadata": metadata, "decode_corners": supplied, "localization_corners": locations,
        "objects": objects,
    }
    reference_bytes = _json_bytes(reference)
    entry = {"index": index, "case_id": case_id, "category": "special-case",
             "image": stem + ".png", "image_sha256": hashlib.sha256(png).hexdigest(),
             "reference": stem + ".json", "reference_sha256": hashlib.sha256(reference_bytes).hexdigest()}
    return entry, reference, reference_bytes, png, pixels


def _artifact(definition, index, fingerprint):
    """Reconstruct the tiny complete artifact in memory; never invoke recognition."""
    expected = definition["expected"]
    renderer = _renderer(expected["symbology"])
    if expected["symbology"] == _databar.SYMBOLOGY:
        return _databar_artifact(definition, index, fingerprint, {**renderer, **definition.get("geometry", {})})
    if expected["symbology"] == _hanxin.SYMBOLOGY:
        if definition["construction"]["writer"] == "independent-v1":
            width, height, pixels, parts, locations = _hanxin_oracle.rejection_frame(definition, renderer)
            return _multi_object_artifact(definition, index, fingerprint, renderer, width, height,
                                          pixels, parts, locations, locations, {})
        frame = (_hanxin_oracle.frame if definition["construction"]["writer"] == "BWIPP"
                 else _hanxin_named.frame)
        width, height, pixels, corners = frame(definition, renderer)
        return _multi_object_artifact(definition, index, fingerprint, renderer, width, height, pixels,
                                      [(expected, corners)], [corners], [corners], {})
    if expected["symbology"] == _dotcode.SYMBOLOGY:
        image, parts, locations, metadata = _dotcode_named.frame(definition, renderer)
        with image:
            return _multi_object_artifact(definition, index, fingerprint, renderer,
                                          image.width, image.height, image.tobytes(),
                                          parts, locations, locations, metadata)
    if expected["symbology"] == _ean_upc.SYMBOLOGY:
        image, parts, locations = _ean_upc_named.frame(definition, renderer)
        with image:
            return _multi_object_artifact(definition, index, fingerprint, renderer,
                                          image.width, image.height, image.tobytes(), parts,
                                          locations, locations, {})
    if expected["symbology"] == _itf.SYMBOLOGY:
        renderer = {**renderer, **definition["geometry"]}
        image, parts, supplied, locations, metadata = _itf_named.frame(definition, renderer)
        with image:
            return _multi_object_artifact(definition, index, fingerprint, renderer,
                                          image.width, image.height, image.tobytes(),
                                          parts, supplied, locations, metadata)
    if expected["symbology"] in ("QR_CODE", "PDF417"):
        source = _qr_named if expected["symbology"] == "QR_CODE" else _pdf417_named
        image, parts, supplied, locations, metadata = source.frame(definition, renderer)
        with image:
            return _multi_object_artifact(definition, index, fingerprint, renderer,
                                          image.width, image.height, image.tobytes(),
                                          parts, supplied, locations, metadata)
    width, height = renderer["label_size"]
    pitch = int(renderer["pixels_per_module"])
    left, top, right, _, _, bottom, _, _ = renderer["corners"]
    encoded = _construct(definition)
    retained, corners, geometry = _scenes._label(
        encoded, pixels_per_module=renderer["pixels_per_module"], body_height=renderer["body_height"],
        show_text=renderer["show_text"])
    try:
        if (geometry["label_size"] != renderer["label_size"]
                or list(corners) != renderer["corners"]
                or geometry["quiet_modules"] != renderer["quiet_modules"]):
            raise ValueError("special-case renderer geometry mismatch")
        with retained.resize(tuple(geometry["label_size"]), Image.Resampling.NEAREST) as reduced:
            image = reduced.convert("L")
    finally:
        retained.close()
    try:
        # Independently verify every tile, including the one-module quiet border.
        pixels = image.tobytes()
        if isinstance(encoded, _maxicode.MaxiCodeBarcode):
            # Verify the six-sided raster across the changed cell. At this
            # height inside the bounding box, an outer corner is white.
            if [image.getpixel(p) for p in ((24, 25), (18, 19), (15, 25))] != [0, 255, 255]:
                raise ValueError("special-case hexagon or quiet pixels mismatch")
        else:
            expected_pixels = bytes(
                0 if top <= y < bottom and left <= x < right
                and encoded.matrix[y // pitch - 1][x // pitch - 1] else 255
                for y in range(height) for x in range(width))
            if pixels != expected_pixels:
                raise ValueError("special-case renderer pixels mismatch")
        if image.size != (width, height):
            raise ValueError("special-case renderer dimensions mismatch")
        stream = BytesIO()
        image.save(stream, format="PNG", compress_level=9, optimize=False)
        png = stream.getvalue()
    finally:
        image.close()
    case_id = definition["case_id"]
    stem = "images/" + case_id
    payload = bytes.fromhex(expected["payload_bytes_hex"])
    obj = dict(expected)
    obj.update(byte_length=len(payload), payload_sha256=hashlib.sha256(payload).hexdigest(),
               presentation_text=expected["value"], corners=list(corners), rect=_bounds(corners, width, height))
    reference = {
        "schema_version": 1, "kind": "synthetic-barcode-special-case-reference",
        "source": "barry-synthetic", "coverage": "complete",
        "coordinate_system": "exif-normalized-grayscale-pixels", "geometry_policy": "full-body",
        "contract_sha256": fingerprint, "index": index, "category": "special-case", "case_id": case_id,
        "image": {"file": stem + ".png", "source_sha512": hashlib.sha512(png).hexdigest(),
                  "normalized_sha256": hashlib.sha256(pixels).hexdigest(), "width": width, "height": height},
        "recipe": {"case_id": case_id, "construction": definition["construction"],
                   "mutations": definition["mutations"], "renderer": renderer},
        "required_metadata": definition["required_metadata"], "objects": [obj],
    }
    reference_bytes = _json_bytes(reference)
    entry = {"index": index, "case_id": case_id, "category": "special-case",
             "image": stem + ".png", "image_sha256": hashlib.sha256(png).hexdigest(),
             "reference": stem + ".json", "reference_sha256": hashlib.sha256(reference_bytes).hexdigest()}
    return entry, reference, reference_bytes, png, pixels


def _synthetic_barcode(obj):
    rect = obj["rect"]
    region = Region(rect["left"], rect["top"], rect["right"], rect["bottom"], tuple(obj["corners"]))
    details = {}
    if obj["symbology"] == "AZTEC":
        details = {"variant": obj["variant"], "layers": obj["layers"],
                   "eci_controls": tuple(map(tuple, obj["eci_controls"])),
                   "reader_initialization": obj["reader_initialization"],
                   "sequence_index": obj["sequence_index"], "sequence_count": obj["sequence_count"],
                   "sequence_id_bytes": bytes.fromhex(obj["sequence_id_bytes_hex"])}
    elif obj["symbology"] == "MAXICODE":
        details = {"mode": obj["mode"], "postal_code": obj["postal_code"],
                   "country_code": obj["country_code"], "service_class": obj["service_class"],
                   "eci_controls": tuple(map(tuple, obj["eci_controls"])),
                   "sequence_index": obj["sequence_index"], "sequence_count": obj["sequence_count"]}
    elif obj["symbology"] == _databar.SYMBOLOGY:
        info = obj["data_bar_info"]
        packets = tuple((p["identifier"], bytes.fromhex(p["bytes_hex"])) for p in info["extra_packets"])
        details = {"shape": obj["shape"], "data_bar_info": _databar.DataBarTruth(
            info["layout"], info["data_rows"], info["linkage"], info["primary_length"],
            info["secondary_offset"], packets), "primary_corners": tuple(obj["primary_corners"]),
            "secondary_corners": None if obj["secondary_corners"] is None else tuple(obj["secondary_corners"])}
    elif obj["symbology"] == _dotcode.SYMBOLOGY:
        details = {"dotcode_info": _dotcode.truth_from_json(obj["dotcode_info"])}
    elif obj["symbology"] == _hanxin.SYMBOLOGY:
        info = obj["han_xin_info"]
        controls = tuple(map(tuple, info["eci_controls"]))
        details = {"han_xin_info": _hanxin.HanXinTruth(info["version"], info["level"], info["mask"],
                                                     controls, info["gs1"]),
                   "eci_controls": controls}
    elif obj["symbology"] == _ean_upc.SYMBOLOGY:
        details = {"retail_subtype": obj["retail_subtype"], "retail_primary": obj["retail_primary"],
                   "retail_supplement": obj["retail_supplement"], "primary_corners": tuple(obj["primary_corners"])}
    elif obj["symbology"] == _itf.SYMBOLOGY:
        details = {"itf_subtype": obj["itf_subtype"]}
    elif obj["symbology"] == "QR_CODE" and "qr_subtype" in obj:
        details = {key: obj[key] for key in ("qr_subtype", "qr_version", "qr_error", "qr_mask")}
    elif obj["symbology"] == "PDF417":
        details = {key: obj.get(key) for key in ("pdf417_subtype", "variant", "row_height", "ecc")}
    return SyntheticBarcode(obj["symbology"], obj["value"], region,
                            bytes.fromhex(obj["payload_bytes_hex"]), obj["encoding"],
                            None if obj["symbology"] == "QR_CODE" else obj.get("eci"),
                            obj["han_xin_info"]["gs1"] if obj["symbology"] == _hanxin.SYMBOLOGY else obj.get("gs1"),
                            rows=obj.get("rows"),
                            columns=obj.get("columns"), **details)


def _validate(root, manifest, contract):
    fingerprint = hashlib.sha256(_json_bytes(contract)).hexdigest()
    if type(manifest) is not dict:
        raise ValueError("invalid special-case manifest")
    artifacts = [_artifact(case, index, fingerprint)
                 for index, case in enumerate(_CASES[contract["symbology"]])]
    expected = {"schema_version": 1, "kind": "synthetic-barcode-special-case-dataset",
                "status": "complete", "contract": contract, "contract_sha256": fingerprint,
                "entries": [artifact[0] for artifact in artifacts]}
    if _json_bytes(manifest) != _json_bytes(expected):
        raise ValueError("special-case manifest differs from source registry or artifact identity")
    _no_symlinks(root / "manifest.json")
    _no_symlinks(root / "images")
    owned = {"manifest.json"}
    samples = []
    for entry, reference, reference_bytes, png, pixels in artifacts:
        image_path = _member(root, entry["image"])
        reference_path = _member(root, entry["reference"])
        if (_json_bytes(_json_read(reference_path)) != reference_bytes
                or reference_path.read_bytes() != reference_bytes):
            raise ValueError("special-case reference differs from literal source truth")
        if image_path.read_bytes() != png:
            raise ValueError("special-case PNG differs from source recipe")
        width, height = reference["image"]["width"], reference["image"]["height"]
        with _images.load_gray(image_path) as image:
            if image.size != (width, height) or image.tobytes() != pixels:
                raise ValueError("special-case normalized pixels differ from source recipe")
        barcodes = tuple(_synthetic_barcode(obj) for obj in reference["objects"])
        samples.append(SpecialCaseSample(entry["case_id"], SyntheticSample(
            image_path, reference_path, width, height, "special-case", barcodes)))
        owned.update((entry["image"], entry["reference"]))
    actual = set()
    for path in root.rglob("*"):
        _no_symlinks(path)
        relative = path.relative_to(root).as_posix()
        if path.is_dir():
            if relative != "images":
                raise ValueError("unowned special-case directory")
        else:
            actual.add(relative)
    if actual != owned or not (root / "images").is_dir():
        raise ValueError("missing or unowned special-case members")
    return tuple(samples)


def load_special_cases(dataset_dir: str | Path) -> tuple[SpecialCaseSample, ...]:
    """Authenticate complete membership, literal truth, recipe, files and rendered pixels."""
    root = Path(dataset_dir)
    _no_symlinks(root)
    _no_symlinks(root / "manifest.json")
    try:
        manifest = _json_read(root / "manifest.json")
        if type(manifest) is not dict or type(manifest.get("contract")) is not dict:
            raise ValueError("invalid special-case manifest contract")
        return _validate(root, manifest, _contract(manifest["contract"]["symbology"]))
    except (KeyError, TypeError, IndexError, OverflowError, RecursionError) as error:
        raise ValueError(f"malformed special-case dataset: {root}") from error


def generate_special_cases(symbology: str, *, output_dir: str | Path | None = None) -> Path:
    """Publish or strictly reuse a separate, source-bound named corpus atomically."""
    case_ids(symbology)
    if output_dir is None:
        output_dir = _default_output_dir()
    contract = _contract(symbology)
    fingerprint = hashlib.sha256(_json_bytes(contract)).hexdigest()
    output = Path(output_dir)
    parent = output / "special-cases" / symbology.lower()
    destination = parent / fingerprint
    for path in (output, output / "special-cases", parent, destination):
        _no_symlinks(path)
    if destination.exists():
        load_special_cases(destination)
        if _json_bytes(_json_read(destination / "manifest.json")["contract"]) != _json_bytes(contract):
            raise ValueError("incompatible special-case dataset contract")
        return destination
    parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{fingerprint}-", dir=parent))
    try:
        (staging / "images").mkdir()
        entries = []
        for index, definition in enumerate(_CASES[symbology]):
            entry, _, reference, png, _ = _artifact(definition, index, fingerprint)
            (staging / entry["image"]).write_bytes(png)
            (staging / entry["reference"]).write_bytes(reference)
            entries.append(entry)
        manifest = {"schema_version": 1, "kind": "synthetic-barcode-special-case-dataset",
                    "status": "complete", "contract": contract,
                    "contract_sha256": fingerprint, "entries": entries}
        (staging / "manifest.json").write_bytes(_json_bytes(manifest))
        load_special_cases(staging)
        try:
            staging.rename(destination)
        except OSError as error:
            if error.errno not in (errno.EEXIST, errno.ENOTEMPTY):
                raise
            load_special_cases(destination)
            if _json_bytes(_json_read(destination / "manifest.json")["contract"]) != _json_bytes(contract):
                raise ValueError("special-case publication conflict") from error
        return destination
    finally:
        if staging.exists():
            shutil.rmtree(staging)
