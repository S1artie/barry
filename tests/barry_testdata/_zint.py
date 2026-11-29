# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Developer-only, byte-exact construction with the pinned bundled Zint binding."""
from __future__ import annotations

import hashlib
import importlib
from importlib import metadata
from pathlib import Path, PurePosixPath
import re

VERSION = "1.2.2"
UPSTREAM_VERSION = "2.15.0"
SOURCE_COMMIT = "4896136bdbebb1a0908a5cc419513efa5bf4bf70"
_REQUIREMENT = "Barcode generation requires zint-bindings==1.2.2; install '.[dev]' in the repository .venv"
_NATIVE = re.compile(r"(?:\.so(?:\.[0-9]+)*|\.pyd|\.dll|\.dylib)\Z", re.IGNORECASE)
_HASH = re.compile(r"[0-9a-f]{64}\Z")


def _binding():
    """Load only for generation; ordinary Barry imports need no writer package."""
    try:
        distribution = metadata.distribution("zint-bindings")
        module = importlib.import_module("zint")
        if (distribution.version != VERSION or module.__version__ != VERSION
                or module.__upstream_version__ != UPSTREAM_VERSION):
            raise ValueError(_REQUIREMENT)
    except (ImportError, OSError, AttributeError) as error:
        raise ValueError(_REQUIREMENT) from error
    return module, distribution


def _safe_name(name):
    return (type(name) is str and bool(name) and all(ord(c) >= 32 and ord(c) != 127 for c in name)
            and "\\" not in name and ":" not in name and not name.startswith("/")
            and all(part not in ("", ".", "..") for part in name.split("/"))
            and PurePosixPath(name).as_posix() == name)


def validate_identity(record):
    """Validate portable native-byte provenance without loading the installed writer."""
    if (type(record) is not dict or set(record) != {"schema_version", "name", "version",
            "upstream_version", "source_commit", "native_files"}
            or type(record["schema_version"]) is not int or record["schema_version"] != 2
            or record["name"] != "zint-bindings" or record["version"] != VERSION
            or record["upstream_version"] != UPSTREAM_VERSION or record["source_commit"] != SOURCE_COMMIT
            or type(record["native_files"]) is not dict or not record["native_files"]):
        raise ValueError("invalid pinned Zint binding identity")
    for name, digest in record["native_files"].items():
        if (not _safe_name(name) or not _NATIVE.search(name)
                or type(digest) is not str or not _HASH.fullmatch(digest)):
            raise ValueError("invalid Zint native-file identity")


def identity() -> dict:
    """Hash installed extension and bundled libraries, never RECORD's claimed hashes."""
    module, distribution = _binding()
    try:
        root = Path(distribution.locate_file("")).resolve(strict=True)
        executing = Path(module.__file__).resolve(strict=True)
        native_files = {}
        paths = set()
        for entry in distribution.files or ():
            name = str(entry)
            if not _NATIVE.search(name):
                continue
            if not _safe_name(name):
                raise ValueError(_REQUIREMENT + ": unsafe native-file path")
            path = Path(distribution.locate_file(entry)).resolve(strict=True)
            if not path.is_relative_to(root) or not path.is_file():
                raise ValueError(_REQUIREMENT + ": invalid native-file path")
            with path.open("rb") as stream:
                native_files[name] = hashlib.file_digest(stream, "sha256").hexdigest()
            paths.add(path)
        if executing not in paths:
            raise ValueError(_REQUIREMENT + ": executing extension missing from native-file inventory")
    except (OSError, TypeError, AttributeError) as error:
        raise ValueError(_REQUIREMENT) from error
    record = {"schema_version": 2, "name": "zint-bindings", "version": VERSION,
              "upstream_version": UPSTREAM_VERSION, "source_commit": SOURCE_COMMIT,
              "native_files": dict(sorted(native_files.items()))}
    validate_identity(record)
    return record


def _symbol(payload, *, symbology, option_1=None, option_2=None, option_3=None,
            input_mode=0, height=None, eci=None, segments=None, structapp=None,
            reader_initialization=False, primary=None):
    """Encode once into a fresh native owner, keeping HRT and modules together."""
    if segments is None:
        if type(payload) is not bytes or not payload:
            raise ValueError("Zint payload must be nonempty exact bytes")
    elif (payload is not None or eci is not None or not segments
          or any(type(data) is not bytes or not data or type(assignment) is not int
                 or not 1 <= assignment <= 999999 for data, assignment in segments)):
        raise ValueError("invalid Zint ECI segments")
    module, _ = _binding()
    symbol = module.Symbol()
    symbol.symbology = module.Symbology(symbology)
    symbol.input_mode = module.InputMode(input_mode)
    symbol.warn_level = module.WarningLevel.FAIL_ALL
    for name, value in (("option_1", option_1), ("option_2", option_2), ("option_3", option_3),
                        ("height", height), ("eci", eci)):
        if value is not None:
            setattr(symbol, name, value)
    if primary is not None:
        symbol.primary = primary
    if structapp is not None:
        symbol.structapp = module.StructApp(*structapp)
    if reader_initialization:
        symbol.output_options |= module.OutputOptions.READER_INIT
    if segments is None:
        symbol.encode(payload)
    else:
        symbol.encode_segs([module.Seg(data, assignment) for data, assignment in segments])
    return symbol


def encode(payload: bytes | None, *, symbology: int, option_1=None, option_2=None, option_3=None,
           input_mode: int = 0, height=None, eci=None, expected_text: str | None = None,
           segments=None, structapp=None, reader_initialization=False,
           primary=None) -> tuple[tuple[int, ...], ...]:
    """Return independent logical modules, unpacked LSB-first from the native bank."""
    symbol = _symbol(payload, symbology=symbology, option_1=option_1, option_2=option_2,
                     option_3=option_3, input_mode=input_mode, height=height, eci=eci,
                     segments=segments, structapp=structapp, reader_initialization=reader_initialization,
                     primary=primary)
    if expected_text is not None and symbol.text != expected_text:
        raise ValueError("writer changed supplied barcode value")
    return modules(symbol)


def modules(symbol) -> tuple[tuple[int, ...], ...]:
    """Copy the logical module bank, without assuming a square raster."""
    rows, width, data = symbol.rows, symbol.width, symbol.encoded_data
    if (type(rows) is not int or type(width) is not int or data.ndim != 2
            or rows > 200 or width > 1152
            or not 0 < rows <= data.shape[0] or not 0 < width <= data.shape[1] * 8):
        raise ValueError("invalid Zint module dimensions")
    return tuple(tuple((data[y, x >> 3] >> (x & 7)) & 1 for x in range(width))
                 for y in range(rows))


def complete_gtin(symbology: int, data: str) -> str:
    """Delegate numeric check completion (including UPC-E expansion) to native HRT."""
    lengths = {13: (7, 12), 34: (11,), 37: (7,), 89: (13,)}
    if (type(symbology) is not int or symbology not in lengths or type(data) is not str
            or len(data) not in lengths[symbology] or not data.isascii() or not data.isdigit()
            or (symbology == 37 and data[0] not in "01")):
        raise ValueError("invalid GTIN completion input")
    text = _symbol(data.encode("ascii"), symbology=symbology).text
    if (len(text) != len(data) + 1 or not text.startswith(data)
            or not text[-1].isascii() or not text[-1].isdigit()):
        raise ValueError("writer changed supplied barcode value")
    return text
