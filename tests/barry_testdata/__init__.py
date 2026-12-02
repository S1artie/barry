# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Deterministic synthetic barcode datasets; requires ``.[dev]``.

No recognition, SDK, corpus or training code participates in generation.
Determinism is scoped to the authenticated source and imaging environment.
"""
from __future__ import annotations

from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from dataclasses import dataclass
import errno
import hashlib
from io import BytesIO
import json
import math
import multiprocessing
import os
from pathlib import Path, PurePosixPath
import platform
import random
import re
import shutil
import tempfile

from barry import Region
from barry import geometry as _geometry
from barry import images as _images

try:
    import numpy as np
    import PIL
    from PIL import Image, features, _imaging
except ImportError as error:
    raise ImportError("Synthetic test data requires Pillow and NumPy; install '.[dev]' in the repository .venv") from error

from . import _aztec, _damage, _databar, _datamatrix, _dotcode, _ean_upc, _encoding
from . import _family_mix, _hanxin, _itf, _maxicode, _pdf417, _profiles, _qr, _scenes, _zint
from ._profiles import PHASE_SEED_VERSION, resolve_profile

__all__ = ["SUPPORTED_SYMBOLOGIES", "SyntheticBarcode", "SyntheticSample", "default_count", "generate", "load"]
SUPPORTED_SYMBOLOGIES = (_ean_upc.SYMBOLOGY, *(name for name in _encoding.SUPPORTED_SYMBOLOGIES
                                              if name not in (*_ean_upc.SUBTYPES, "ITF_14", "MICROPDF417")),
                         _hanxin.SYMBOLOGY)
GENERATOR_VERSION = _hanxin.PRODUCER
_NONRETAIL_PRODUCER = 14
_HEX = re.compile(r"[0-9a-f]+\Z")


@dataclass(frozen=True, slots=True)
class SyntheticBarcode:
    """Immutable truth for one intended object, independent of decoder success.

    Attributes:
        symbology: Canonical supported format name.
        value: Exact text truth, or None when bytes have no supported text view.
        region: Full barcode body in normalized image-pixel coordinates.
        payload_bytes: Exact byte truth, or None for text-only records.
        encoding: Byte-to-text encoding name, or None when absent/unknown.
        eci: Explicit ECI assignment, or None when not specified.
        gs1: GS1 intent; None for families without this recorded property.
        variant: Stacked variant (full, compact, micro), otherwise None.
        rows: Symbol module/stacked row count, otherwise None.
        columns: Matrix module or stacked data-column count, otherwise None.
        row_height: Stacked row height in modules, otherwise None.
        ecc: Stacked ECC parameter; None when absent or family-derived.
        layers: Aztec layer count, otherwise None.
        eci_controls: Ordered byte-offset ECI transitions for Aztec, MaxiCode and DotCode.
        reader_initialization: Aztec reader initialization intent, otherwise False.
        sequence_index: Aztec/MaxiCode append index, or -1.
        sequence_count: Aztec/MaxiCode append count, or zero.
        sequence_id_bytes: Exact optional Aztec append identifier.
        mode: MaxiCode mode, otherwise None.
        postal_code: Exact encoded MaxiCode postcode for modes 2 and 3.
        country_code: Three-digit MaxiCode country code for modes 2 and 3.
        service_class: Three-digit MaxiCode service class for modes 2 and 3.
        shape: Physical DataBar recipe shape; distinct from decoded layout.
        data_bar_info: Immutable DataBar byte boundaries, layout and linkage truth.
        primary_corners: Independently projected DataBar primary envelope.
        secondary_corners: Independently projected upper envelope, if present.
        dotcode_info: Immutable DotCode dimensions, mask and control truth.
        han_xin_info: Immutable Han Xin physical metadata and ordered controls.
    """
    symbology: str
    value: str | None
    region: Region
    payload_bytes: bytes | None = None
    encoding: str | None = None
    eci: int | None = None
    gs1: bool | None = None
    variant: str | None = None
    rows: int | None = None
    columns: int | None = None
    row_height: int | None = None
    ecc: int | None = None
    layers: int | None = None
    eci_controls: tuple[tuple[int, int], ...] = ()
    reader_initialization: bool = False
    sequence_index: int = -1
    sequence_count: int = 0
    sequence_id_bytes: bytes = b""
    mode: int | None = None
    postal_code: str | None = None
    country_code: str | None = None
    service_class: str | None = None
    shape: str | None = None
    data_bar_info: _databar.DataBarTruth | None = None
    primary_corners: tuple[float, ...] | None = None
    secondary_corners: tuple[float, ...] | None = None
    dotcode_info: _dotcode.DotCodeTruth | None = None
    retail_subtype: str | None = None
    retail_primary: str | None = None
    retail_supplement: str | None = None
    itf_subtype: str | None = None
    qr_subtype: str | None = None
    qr_version: int | None = None
    qr_error: str | None = None
    qr_mask: int | None = None
    pdf417_subtype: str | None = None
    han_xin_info: _hanxin.HanXinTruth | None = None


@dataclass(frozen=True, slots=True)
class SyntheticSample:
    """Immutable validated sample metadata; no image file is held open.

    Attributes:
        image_path: Dataset saved image path.
        reference_path: Dataset JSON truth sidecar path.
        width: Normalized grayscale image width in pixels.
        height: Normalized grayscale image height in pixels.
        category: Scheduled clean/camera-effect category.
        barcodes: Immutable tuple of intended object truth.
    """
    image_path: Path
    reference_path: Path
    width: int
    height: int
    category: str
    barcodes: tuple[SyntheticBarcode, ...]


def _json_bytes(value):
    """Canonical UTF-8 serialization used by contracts and sidecars; reject nonfinite numbers."""
    return (json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False,
                       separators=(",", ":")) + "\n").encode("utf-8")


def _sha256(path):
    """Hash file bytes without interpreting their format."""
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _image_hashes(path):
    """Stream both publication digests in one pass over the saved image."""
    short, long = hashlib.sha256(), hashlib.sha512()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            short.update(chunk)
            long.update(chunk)
    return short.hexdigest(), long.hexdigest()


def _family_sources(symbology):
    modules = {"_family_mix": _family_mix}
    if symbology == "QR_CODE":
        from . import _qr_micro, _qr_model1

        modules.update(_qr_micro=_qr_micro, _qr_model1=_qr_model1)
    return modules


def _family_weights(symbology):
    return [list(pair) for pair in _family_mix.WEIGHTS[symbology]]


def _codec_environment():
    return {"python_implementation": platform.python_implementation(),
            "python_version": platform.python_version(),
            "pillow_version": PIL.__version__, "numpy_version": np.__version__,
            "imaging_sha256": _sha256(_imaging.__file__),
            "jpeg_version": features.version("jpg"),
            "zlib_version": features.version("zlib")}


def _contract(symbology, count, seed, profile=None):
    """Bind requested content to source bytes, profile, imaging environment and real writer identity.

Worker count and filesystem destination are deliberately absent: scheduling is not content."""
    mixed = symbology in _family_mix.WEIGHTS
    contract = {
        "generator_version": (_family_mix.PRODUCER if mixed else
                              {_ean_upc.SYMBOLOGY: _ean_upc.PRODUCER,
                               _hanxin.SYMBOLOGY: _hanxin.PRODUCER,
                               _itf.SYMBOLOGY: _itf.PRODUCER}.get(symbology, _NONRETAIL_PRODUCER)),
        "symbology": symbology, "count": count, "seed": seed,
        "category_policy_version": 2, "phase_seed_version": PHASE_SEED_VERSION,
        "payload_policy_version": _encoding.PAYLOAD_POLICY_VERSION,
        "generation_profile": resolve_profile(profile),
        "sources": {name: _sha256(module.__file__) for name, module in (
            ("__init__", __import__(__name__, fromlist=["__file__"])),
            ("_encoding", _encoding), ("_scenes", _scenes), ("_profiles", _profiles),
            ("images", _images), ("geometry", _geometry))},
        "physical_damage_policy_version": 1,
        "environment": _codec_environment(),
    }
    contract["sources"].update(_qr=_sha256(_qr.__file__), _damage=_sha256(_damage.__file__))
    contract["sources"]["_datamatrix"] = _sha256(_datamatrix.__file__)
    contract["sources"]["_pdf417"] = _sha256(_pdf417.__file__)
    contract["sources"]["_zint"] = _sha256(_zint.__file__)
    if mixed:
        contract["subtype_weights"] = _family_weights(symbology)
        contract["sources"].update({name: _sha256(module.__file__)
                                    for name, module in _family_sources(symbology).items()})
    if symbology in _encoding.LINEAR_SYMBOLOGIES:
        contract["linear_encoder"] = _zint.identity()
    if symbology == _ean_upc.SYMBOLOGY:
        contract["linear_encoder"] = _zint.identity()
        contract["sources"]["_ean_upc"] = _sha256(_ean_upc.__file__)
    if symbology == _itf.SYMBOLOGY:
        contract["sources"]["_itf"] = _sha256(_itf.__file__)
    if symbology in _pdf417.SYMBOLOGIES:
        contract.update(pdf417_encoder=_pdf417.identity(),
                        pdf417_coverage_version=(_pdf417.PDF417_COVERAGE_VERSION
                                                 if symbology == "PDF417" else _pdf417.COVERAGE_VERSION))
        if symbology == "MICROPDF417" or mixed:
            contract["micropdf417_witness_catalog"] = _pdf417.witness_catalog()
    if symbology == "DATA_MATRIX":
        contract.update(datamatrix_encoder=_datamatrix.identity(),
                        datamatrix_coverage_version=_datamatrix.COVERAGE_VERSION)
    if symbology == "QR_CODE":
        contract.update(qr_encoder=_qr.identity(), qr_coverage_version=_qr.COVERAGE_VERSION)
    if symbology == "AZTEC":
        contract["sources"]["_aztec"] = _sha256(_aztec.__file__)
        contract.update(aztec_encoder=_zint.identity(), aztec_coverage_version=_aztec.COVERAGE_VERSION)
    if symbology == "MAXICODE":
        contract["sources"]["_maxicode"] = _sha256(_maxicode.__file__)
        contract.update(maxicode_encoder=_zint.identity(), maxicode_coverage_version=_maxicode.COVERAGE_VERSION)
        # Refuse an incompatible writer before allocating scenes or staging output.
        _maxicode.encode(b"MAXICODE", mode=4)
    if symbology == _databar.SYMBOLOGY:
        contract["sources"]["_databar"] = _sha256(_databar.__file__)
        contract.update(databar_encoder=_zint.identity(), databar_coverage_version=_databar.COVERAGE_VERSION)
        for index in range(21):
            _databar.scheduled(index, 0)
    if symbology == _dotcode.SYMBOLOGY:
        contract["sources"]["_dotcode"] = _sha256(_dotcode.__file__)
        contract.update(dotcode_encoder=_zint.identity(), dotcode_coverage_version=_dotcode.COVERAGE_VERSION)
    if symbology == _hanxin.SYMBOLOGY:
        contract["sources"]["_hanxin"] = _sha256(_hanxin.__file__)
        contract.update(han_xin_encoder=_zint.identity(), han_xin_coverage_version=_hanxin.COVERAGE_VERSION)
    return contract


def _integer(value, name, minimum=None):
    """Reject booleans and nonintegers before applying the optional inclusive lower bound."""
    if type(value) is not int or (minimum is not None and value < minimum):
        raise ValueError(f"invalid {name}")
    return value


def _digest(value, length):
    """Require a lowercase hexadecimal digest of the exact expected length."""
    if type(value) is not str or len(value) != length or not _HEX.fullmatch(value):
        raise ValueError("invalid dataset hash")
    return value


def _no_symlinks(path):
    # Host aliases such as macOS /var are outside dataset ownership. Refuse
    # the dataset root and member components, not unrelated ancestor aliases.
    """Reject a dataset path alias without prohibiting unrelated host ancestor aliases."""
    if path.is_symlink():
        raise ValueError(f"symlink is not a dataset member: {path}")


def _json_read(path):
    """Read strict JSON, rejecting duplicate keys and invalid numeric values."""
    def unique(pairs):
        """Reject duplicate object fields before a later value can hide the first."""
        value = {}
        for key, item in pairs:
            if key in value:
                raise ValueError(f"duplicate JSON key: {key}")
            value[key] = item
        return value

    def nonfinite(value):
        """Reject JSON NaN/Infinity spellings before dataset validation."""
        raise ValueError(f"nonfinite JSON number: {value}")

    def finite_float(value):
        """Reject exponent overflow as well as explicit JSON nonfinite constants."""
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("nonfinite JSON number")
        return number

    try:
        return json.loads(path.read_bytes(), object_pairs_hook=unique,
                          parse_constant=nonfinite, parse_float=finite_float)
    except FileNotFoundError as error:
        raise ValueError(f"missing dataset member: {path}") from error
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError(f"malformed dataset JSON: {path}") from error


def _member(root, relative):
    """Resolve a relative dataset member while refusing traversal and symlink components."""
    if type(relative) is not str:
        raise ValueError("invalid dataset member path")
    pure = PurePosixPath(relative)
    if (pure.is_absolute() or str(pure) != relative or len(pure.parts) != 2
            or pure.parts[0] != "images" or any(p in (".", "..") for p in pure.parts)
            or "\\" in relative or any(ord(c) < 32 for c in relative)):
        raise ValueError(f"unconfined dataset member: {relative}")
    path = root.joinpath(*pure.parts)
    _no_symlinks(root / "images")
    _no_symlinks(path)
    if not path.is_file():
        raise ValueError(f"missing dataset member: {path}")
    return path


def _bounds(corners, width, height):
    """Enclose floating full-body corners with floor/ceil bounds clipped to image pixels."""
    return {"left": max(0, math.floor(min(corners[::2]))),
            "top": max(0, math.floor(min(corners[1::2]))),
            "right": min(width, math.ceil(max(corners[::2]))),
            "bottom": min(height, math.ceil(max(corners[1::2])))}


def _validate_contract(contract):
    """Reject obsolete producers before writer calls, recipes or pixel access."""
    if type(contract) is not dict:
        raise ValueError("invalid dataset contract")
    version = _integer(contract["generator_version"], "generator_version", 1)
    if not 11 <= version <= GENERATOR_VERSION:
        raise ValueError("obsolete generator version; regenerate with the current generator into a new output directory")
    required = {"generator_version", "symbology", "count", "seed",
                "category_policy_version", "sources", "environment",
                "phase_seed_version", "generation_profile", "payload_policy_version",
                "physical_damage_policy_version"}
    source_names = {"__init__", "_encoding", "_scenes", "images", "geometry",
                    "_profiles", "_qr", "_damage", "_datamatrix", "_pdf417", "_zint"}
    symbology = contract["symbology"]
    retail = symbology == _ean_upc.SYMBOLOGY
    mixed_itf = symbology == _itf.SYMBOLOGY and version == _itf.PRODUCER
    mixed_family = version == _family_mix.PRODUCER
    han_xin = symbology == _hanxin.SYMBOLOGY
    if (symbology not in _encoding.SUPPORTED_SYMBOLOGIES and not retail and not han_xin
            or han_xin != (version == _hanxin.PRODUCER)
            or retail != (version == _ean_upc.PRODUCER)
            or mixed_itf != (version == _itf.PRODUCER)
            or (mixed_family and symbology not in _family_mix.WEIGHTS)):
        raise ValueError("invalid contract symbology")
    if retail:
        source_names.add("_ean_upc")
    if mixed_itf:
        source_names.add("_itf")
    if mixed_family:
        required.add("subtype_weights")
        source_names.update(_family_sources(symbology))
    if version == 11 and symbology == "MAXICODE":
        raise ValueError("producer11 did not support MaxiCode")
    if version < 13 and symbology == _databar.SYMBOLOGY:
        raise ValueError(f"producer{version} did not support GS1 DataBar")
    if version < 14 and symbology == _dotcode.SYMBOLOGY:
        raise ValueError(f"producer{version} did not support DotCode")
    if symbology in _pdf417.SYMBOLOGIES:
        writer_field = "pdf417_encoder"
        required.update((writer_field, "pdf417_coverage_version"))
        if symbology == "MICROPDF417" or mixed_family:
            required.add("micropdf417_witness_catalog")
    elif symbology == "DATA_MATRIX":
        writer_field = "datamatrix_encoder"
        required.update((writer_field, "datamatrix_coverage_version"))
    elif symbology == "QR_CODE":
        writer_field = "qr_encoder"
        required.update((writer_field, "qr_coverage_version"))
    elif symbology == "AZTEC":
        writer_field = "aztec_encoder"
        required.update((writer_field, "aztec_coverage_version"))
        source_names.add("_aztec")
    elif symbology == "MAXICODE":
        writer_field = "maxicode_encoder"
        required.update((writer_field, "maxicode_coverage_version"))
        source_names.add("_maxicode")
    elif symbology == _databar.SYMBOLOGY:
        writer_field = "databar_encoder"
        required.update((writer_field, "databar_coverage_version"))
        source_names.add("_databar")
    elif symbology == _dotcode.SYMBOLOGY:
        writer_field = "dotcode_encoder"
        required.update((writer_field, "dotcode_coverage_version"))
        source_names.add("_dotcode")
    elif han_xin:
        writer_field = "han_xin_encoder"
        required.update((writer_field, "han_xin_coverage_version"))
        source_names.add("_hanxin")
    else:
        writer_field = "linear_encoder"
        required.add(writer_field)
    if set(contract) != required:
        raise ValueError("invalid dataset contract keys")
    if mixed_family and (
            _json_bytes(contract["subtype_weights"]) != _json_bytes(_family_weights(symbology))
            or any(contract["sources"].get(name) != _sha256(module.__file__)
                   for name, module in _family_sources(symbology).items())):
        raise ValueError("incompatible independent family schedule/writer")
    _zint.validate_identity(contract[writer_field])
    if not han_xin and contract[writer_field] != _zint.identity():
        raise ValueError("replay writer identity differs from contract")
    if symbology in _pdf417.SYMBOLOGIES:
        expected = (_pdf417.PDF417_COVERAGE_VERSION if symbology == "PDF417"
                    else _pdf417.COVERAGE_VERSION)
        if (type(contract["pdf417_coverage_version"]) is not int
                or contract["pdf417_coverage_version"] != expected):
            raise ValueError("incompatible PDF417 coverage")
        if ((symbology == "MICROPDF417" or mixed_family)
                and _json_bytes(contract["micropdf417_witness_catalog"]) != _json_bytes(_pdf417.witness_catalog())):
            raise ValueError("incompatible authenticated MicroPDF417 witnesses")
    if symbology == "DATA_MATRIX":
        if (type(contract["datamatrix_coverage_version"]) is not int
                or contract["datamatrix_coverage_version"] != _datamatrix.COVERAGE_VERSION):
            raise ValueError("incompatible Data Matrix coverage")
    if symbology == "QR_CODE":
        if (type(contract["qr_coverage_version"]) is not int
                or contract["qr_coverage_version"] != _qr.COVERAGE_VERSION):
            raise ValueError("incompatible QR coverage")
    if symbology == "AZTEC":
        if (_integer(contract["aztec_coverage_version"], "Aztec coverage version")
                != _aztec.COVERAGE_VERSION):
            raise ValueError("incompatible Aztec coverage")
    if symbology == "MAXICODE":
        if (_integer(contract["maxicode_coverage_version"], "MaxiCode coverage version")
                != _maxicode.COVERAGE_VERSION):
            raise ValueError("incompatible MaxiCode coverage")
    if symbology == _databar.SYMBOLOGY:
        if (_integer(contract["databar_coverage_version"], "DataBar coverage version")
                != _databar.COVERAGE_VERSION):
            raise ValueError("incompatible DataBar coverage")
    if symbology == _dotcode.SYMBOLOGY:
        if (_integer(contract["dotcode_coverage_version"], "DotCode coverage version")
                != _dotcode.COVERAGE_VERSION):
            raise ValueError("incompatible DotCode coverage")
    if (han_xin and _integer(contract["han_xin_coverage_version"], "Han Xin coverage version")
            != _hanxin.COVERAGE_VERSION):
        raise ValueError("incompatible Han Xin coverage")
    if _integer(contract["physical_damage_policy_version"], "physical_damage_policy_version") != 1:
        raise ValueError("incompatible physical damage policy")
    _integer(contract["count"], "count", 0)
    _integer(contract["seed"], "seed")
    if _integer(contract["category_policy_version"], "category_policy_version") != 2:
        raise ValueError("incompatible category policy")
    if _integer(contract["payload_policy_version"], "payload_policy_version") != _encoding.PAYLOAD_POLICY_VERSION:
        raise ValueError("incompatible payload policy")
    if _integer(contract["phase_seed_version"], "phase_seed_version") != PHASE_SEED_VERSION:
        raise ValueError("incompatible phase seed version")
    profile = contract["generation_profile"]
    if type(profile) is not dict or set(profile) != {"input", "geometry", "categories", "physical_damage"}:
        raise ValueError("invalid resolved generation profile")
    expected_profile = resolve_profile(profile["input"])
    if expected_profile["input"]["profile_version"] != 5:
        raise ValueError("incompatible producer profile version")
    if _json_bytes(profile) != _json_bytes(expected_profile):
        raise ValueError("invalid resolved generation profile")
    if type(contract["sources"]) is not dict or set(contract["sources"]) != source_names:
        raise ValueError("invalid source inventory")
    for digest in contract["sources"].values():
        _digest(digest, 64)
    environment = contract["environment"]
    if type(environment) is not dict or set(environment) != {
            "python_implementation", "python_version", "pillow_version",
            "numpy_version", "imaging_sha256", "jpeg_version", "zlib_version"}:
        raise ValueError("invalid codec environment")
    for value in environment.values():
        if type(value) is not str or not value:
            raise ValueError("invalid codec environment value")
    _digest(environment["imaging_sha256"], 64)
    if han_xin:
        active = _contract(symbology, contract["count"], contract["seed"], profile["input"])
        if contract[writer_field] != active[writer_field]:
            raise ValueError("replay writer identity differs from contract")
        if contract["sources"] != active["sources"] or environment != active["environment"]:
            raise ValueError("Han Xin recipe sources or codec identity differ from contract")


def _sampled(value, bounds, name, *, integer=False):
    """Check a recorded finite draw against its inclusive policy bounds."""
    if (type(value) not in ((int,) if integer else (int, float))
            or not math.isfinite(value) or not bounds[0] <= value <= bounds[1]):
        raise ValueError(f"invalid recipe {name}")
    return value


def _validate_v4_label(parameters, encoded, geometry, *, clean):
    """Authenticate retained-raster metadata in logical, not eightfold pixels."""
    label = parameters["label"]
    if type(label) is not dict:
        raise ValueError("invalid retained label metadata")
    body_height = _sampled(label["body_height"], [75, 145] if clean else [65, 160],
                           "label body height", integer=True)
    if isinstance(encoded, _ean_upc.RetailBarcode):
        expected_body, expected_label = _ean_upc.label_geometry(encoded, body_height)
        logical_width, logical_height = expected_label["label_size"]
    elif isinstance(encoded, (_databar.DataBarBarcode, _maxicode.MaxiCodeBarcode, _aztec.AztecBarcode,
                            _dotcode.DotCodeBarcode, _hanxin.HanXinBarcode, _qr.MatrixBarcode, _datamatrix.MatrixBarcode,
                            _pdf417.StackedBarcode)):
        family = (_databar if isinstance(encoded, _databar.DataBarBarcode) else
                  _dotcode if isinstance(encoded, _dotcode.DotCodeBarcode) else
                  _hanxin if isinstance(encoded, _hanxin.HanXinBarcode) else
                  _maxicode if isinstance(encoded, _maxicode.MaxiCodeBarcode) else
                  _aztec if isinstance(encoded, _aztec.AztecBarcode) else
                  _pdf417 if isinstance(encoded, _pdf417.StackedBarcode) else
                  _datamatrix if isinstance(encoded, _datamatrix.MatrixBarcode) else _qr)
        expected_body, expected_label = family.label_geometry(encoded, body_height)
        logical_width, logical_height = expected_label["label_size"]
    else:
        modules = math.fsum(encoded.runs)
        content_width = math.ceil(modules * 3.0)
        padding = 6 if encoded.symbology == "ITF_14" else 0
        logical_width, logical_height = content_width + 2 * padding, body_height + 48
        source_ppm = content_width / modules
        expected_label = {
            "pixels_per_module": source_ppm, "body_height": body_height,
            "supersampling": 8, "label_size": [logical_width, logical_height],
            "quiet_modules": [encoded.runs[0], encoded.runs[-1]],
            "horizontal_padding": padding, "display_text": _scenes._display(encoded.value),
            "bearer_bars": encoded.symbology == "ITF_14",
        }
        left = padding + encoded.runs[0] * source_ppm
        right = logical_width - padding - encoded.runs[-1] * source_ppm
        expected_body = [left, 12.0, right, 12.0, right, 12.0 + body_height, left, 12.0 + body_height]
    if _json_bytes(label) != _json_bytes(expected_label):
        raise ValueError("inconsistent retained label metadata")
    if clean:
        package_size, origin = [logical_width, logical_height], [0, 0]
    else:
        package_width = math.ceil(max(logical_width + geometry["package_padding"],
                                      geometry["package_min_width"]))
        package_height = math.ceil(max(logical_height + geometry["package_vertical_padding"],
                                       package_width * geometry["package_height_ratio"]))
        package_size = [package_width, package_height]
        origin = [(package_width - logical_width) // 2,
                  package_height - logical_height - max(25, package_height // 14)]
    package = parameters["package"]
    if (_json_bytes(package["size"]) != _json_bytes(package_size)
            or _json_bytes(package["label_origin"]) != _json_bytes(origin)):
        raise ValueError("inconsistent logical label placement")
    local_body = expected_body
    expected_body = [value + origin[i % 2] for i, value in enumerate(expected_body)]
    if _json_bytes(parameters["source_body_corners"]) != _json_bytes(expected_body):
        raise ValueError("inconsistent logical label body")
    return local_body


def _validate_v5_placement(parameters, encoded, index, seeds):
    """Replay lightweight scene draws, never pixels, to authenticate framing."""
    expected_keys = {
        "category", "dimensions", "angle_clockwise", "template", "template_index",
        "encoding", "label", "package", "background", "placement",
        "requested_frame_fraction", "source_body_corners", "homography",
        "generation_profile", "effects", "codec", "projected", "physical_damage"}
    if isinstance(encoded, _qr.MatrixBarcode):
        expected_keys.add("qr_coverage")
    if isinstance(encoded, _datamatrix.MatrixBarcode):
        expected_keys.add("datamatrix_coverage")
    if isinstance(encoded, _pdf417.StackedBarcode):
        expected_keys.add("pdf417_coverage")
    if isinstance(encoded, _aztec.AztecBarcode):
        expected_keys.add("aztec_coverage")
    if isinstance(encoded, _maxicode.MaxiCodeBarcode):
        expected_keys.add("maxicode_coverage")
    if isinstance(encoded, _databar.DataBarBarcode):
        expected_keys.update(("databar_coverage", "databar_components"))
    if isinstance(encoded, _dotcode.DotCodeBarcode):
        expected_keys.add("dotcode_coverage")
    if isinstance(encoded, _hanxin.HanXinBarcode):
        expected_keys.add("han_xin_coverage")
    if isinstance(encoded, _ean_upc.RetailBarcode):
        expected_keys.add("ean_upc_primary_corners")
    if set(parameters) != expected_keys:
        raise ValueError("invalid image-relative recipe inventory")
    resolved = parameters["generation_profile"]
    rng = random.Random(seeds[1])
    category, size, angle, template = _scenes._schedule(
        index, rng, resolved["input"]["resolution_lift"])
    clean = category == "clean"
    body_height = rng.randint(75, 145) if clean else rng.randint(65, 160)
    fraction_range = _scenes._frame_fractions(resolved["geometry"], _scenes._framing_family(encoded))[
        "clean" if clean else "camera"]
    requested = rng.uniform(*fraction_range)
    if (_json_bytes(parameters["requested_frame_fraction"]) != _json_bytes(requested)
            or _json_bytes(parameters["angle_clockwise"]) != _json_bytes(angle)
            or parameters["dimensions"] != list(size)
            or type(parameters["template_index"]) is not int
            or parameters["template_index"] != template
            or parameters["template"] != ("plain-label" if clean else _scenes._TEMPLATES[template])
            or parameters["label"]["body_height"] != body_height):
        raise ValueError("inconsistent image-relative scene draws")
    package = parameters["package"]
    if clean:
        color = rng.randint(248, 255)
        background = {"base_color": [color] * 3}
        expected_package = {"size": package["size"], "label_origin": [0, 0]}
    else:
        if template == 2:
            for _ in _scenes._background_products(size, rng):
                pass
        background_colors = ((139, 143, 146), (182, 178, 165), (91, 104, 109), (147, 111, 78))
        background = {"base_color": list(background_colors[template]),
                      "texture_sigma": (4.5, 7.0, 2.0, 2.5)[template],
                      "depth_blur": max(2, size[0] / 130) if template == 2 else 0}
        accent, brand, print_rng = _scenes._package_style(rng)
        rows, font_size, width_fraction = ((3, 12, .33), (4, 11, .53),
                                           (2, 12, .7), (5, 11, .72))[template]
        expected_package = {
            "base_color": list(((175, 125, 76), (238, 232, 207),
                                (67, 128, 142), (189, 54, 83))[template]),
            "accent_color": list(accent), "brand": brand,
            "print_rows": _scenes._print_rows(
                print_rng, rows, font_size, round(package["size"][0] * width_fraction)),
            "size": package["size"], "label_origin": package["label_origin"]}
    if _json_bytes(package) != _json_bytes(expected_package):
        raise ValueError("inconsistent image-relative package metadata")
    forward, placement = _scenes._placement(
        package["size"], size, angle, rng, clean=clean,
        label_origin=package["label_origin"], label_size=parameters["label"]["label_size"],
        requested_frame_fraction=requested,
        corner_jitter=resolved["geometry"]["corner_jitter"])
    if (_json_bytes(parameters["placement"]) != _json_bytes(placement)
            or _json_bytes(parameters["homography"]) != _json_bytes(forward.tolist())):
        raise ValueError("inconsistent image-relative placement")
    if isinstance(encoded, _databar.DataBarBarcode):
        x, y = package["label_origin"]
        label_matrix = forward @ np.asarray(((1, 0, x), (0, 1, y), (0, 0, 1)))
        expected_components = _scenes._databar_components(parameters["label"], label_matrix)
        if _json_bytes(parameters["databar_components"]) != _json_bytes(expected_components):
            raise ValueError("inconsistent projected DataBar component geometry")
    if not clean and template == 2 and rng.random() < .5:
        background["hand_shape_side"] = "left" if placement["center"][0] > size[0] / 2 else "right"
    if _json_bytes(parameters["background"]) != _json_bytes(background):
        raise ValueError("inconsistent image-relative background metadata")
    effects = _scenes._effect_parameters(
        category, random.Random(seeds[2]), size, placement["center"], resolved["input"])
    if not clean:
        effects["grain"]["codec_compensation"] = 1 + (95 - effects["jpeg_quality"]) / 75
    if _json_bytes(parameters["effects"]) != _json_bytes(effects):
        raise ValueError("inconsistent image-relative effect draws")


def _validate_v2_recipe(reference, contract, encoded, seeds, subtype_coverage=None):
    """Check authenticated recipe semantics without rendering or decoding pixels."""
    recipe, identity = reference["recipe"], reference["image"]
    parameters = recipe["parameters"]
    width, height = identity["width"], identity["height"]
    if not (768 <= min(width, height) <= 1536 and 1024 <= max(width, height) <= 2048):
        raise ValueError("invalid version-2 image bounds")
    if tuple(recipe[name] for name in ("content_seed", "scene_seed", "degradation_seed")) != seeds:
        raise ValueError("invalid frozen phase seeds")
    if (subtype_coverage is None and not isinstance(encoded, (_aztec.AztecBarcode, _maxicode.MaxiCodeBarcode,
                                 _databar.DataBarBarcode, _dotcode.DotCodeBarcode, _hanxin.HanXinBarcode,
                                 _ean_upc.RetailBarcode, _itf.MixedItfBarcode,
                                 _datamatrix.MatrixBarcode, _pdf417.StackedBarcode))
            and encoded.value != _encoding.make_payload(contract["symbology"], reference["index"], seeds[0])):
        raise ValueError("invalid frozen payload")
    profile = contract["generation_profile"]
    if _json_bytes(parameters["generation_profile"]) != _json_bytes(profile):
        raise ValueError("inconsistent recipe generation profile")
    category = reference["category"]
    if (parameters["category"] != category or parameters["dimensions"] != [width, height]
            or "diagnostic" in parameters):
        raise ValueError("inconsistent recipe dimensions or category")
    expected_encoding = (_maxicode.metadata(encoded) if isinstance(encoded, _maxicode.MaxiCodeBarcode) else
                         _databar.metadata(encoded) if isinstance(encoded, _databar.DataBarBarcode) else
                         _dotcode.metadata(encoded) if isinstance(encoded, _dotcode.DotCodeBarcode) else
                         _hanxin.metadata(encoded) if isinstance(encoded, _hanxin.HanXinBarcode) else
                         _ean_upc.metadata(encoded) if isinstance(encoded, _ean_upc.RetailBarcode) else
                         _itf.metadata(encoded) if isinstance(encoded, _itf.MixedItfBarcode) else
                         _aztec.metadata(encoded) if isinstance(encoded, _aztec.AztecBarcode) else
                         (_pdf417.metadata(encoded) if subtype_coverage is None else _pdf417.mixed_metadata(encoded))
                         if isinstance(encoded, _pdf417.StackedBarcode) else
                         _datamatrix.metadata(encoded) if isinstance(encoded, _datamatrix.MatrixBarcode) else
                         (_qr.metadata(encoded) if subtype_coverage is None else _qr.mixed_metadata(encoded))
                         if isinstance(encoded, _qr.MatrixBarcode) else {
        "symbology": encoded.symbology, "value": encoded.value, "runs": list(encoded.runs)})
    if _json_bytes(parameters["encoding"]) != _json_bytes(expected_encoding):
        raise ValueError("inconsistent recipe encoding")
    clean = category == "clean"
    geometry = profile["geometry"]
    fraction_range = _scenes._frame_fractions(geometry, _scenes._framing_family(encoded))["clean" if clean else "camera"]
    _sampled(parameters["requested_frame_fraction"], fraction_range, "requested frame fraction")
    local_body = _validate_v4_label(parameters, encoded, geometry, clean=clean)
    _validate_v5_placement(parameters, encoded, reference["index"], seeds)
    damage_seed = _damage.seed(seeds[1])
    if type(recipe["physical_damage_seed"]) is not int or recipe["physical_damage_seed"] != damage_seed:
        raise ValueError("invalid physical damage seed")
    expected_damage = _damage.plan(local_body, parameters["label"]["pixels_per_module"],
                                   damage_seed, profile["physical_damage"], clean=clean)
    if _json_bytes(parameters["physical_damage"]) != _json_bytes(expected_damage):
        raise ValueError("inconsistent physical damage recipe")
    if isinstance(encoded, _qr.MatrixBarcode):
        expected = _qr.coverage(reference["index"]) if subtype_coverage is None else subtype_coverage
        if _json_bytes(parameters["qr_coverage"]) != _json_bytes(expected):
            raise ValueError("inconsistent QR coverage recipe")
    if (isinstance(encoded, _datamatrix.MatrixBarcode)
            and _json_bytes(parameters["datamatrix_coverage"]) != _json_bytes(_datamatrix.coverage(reference["index"]))):
        raise ValueError("inconsistent Data Matrix coverage recipe")
    if isinstance(encoded, _pdf417.StackedBarcode):
        expected = (_pdf417.coverage(reference["index"], encoded.symbology,
                                     policy_version=contract["pdf417_coverage_version"])
                    if subtype_coverage is None else subtype_coverage)
        if _json_bytes(parameters["pdf417_coverage"]) != _json_bytes(expected):
            raise ValueError("inconsistent PDF417 coverage recipe")
    if (isinstance(encoded, _aztec.AztecBarcode)
            and _json_bytes(parameters["aztec_coverage"]) != _json_bytes(_aztec.coverage(reference["index"]))):
        raise ValueError("inconsistent Aztec coverage recipe")
    if (isinstance(encoded, _maxicode.MaxiCodeBarcode)
            and _json_bytes(parameters["maxicode_coverage"]) != _json_bytes(_maxicode.coverage(reference["index"]))):
        raise ValueError("inconsistent MaxiCode coverage recipe")
    if (isinstance(encoded, _databar.DataBarBarcode)
            and _json_bytes(parameters["databar_coverage"]) != _json_bytes(_databar.coverage(reference["index"]))):
        raise ValueError("inconsistent DataBar coverage recipe")
    if (isinstance(encoded, _dotcode.DotCodeBarcode)
            and _json_bytes(parameters["dotcode_coverage"]) != _json_bytes(_dotcode.coverage(reference["index"]))):
        raise ValueError("inconsistent DotCode coverage recipe")
    if (isinstance(encoded, _hanxin.HanXinBarcode)
            and _json_bytes(parameters["han_xin_coverage"]) != _json_bytes(_hanxin.coverage(reference["index"]))):
        raise ValueError("inconsistent Han Xin coverage recipe")
    if parameters["placement"]["corner_jitter_fraction"] != (0.0 if clean else geometry["corner_jitter"]):
        raise ValueError("inconsistent recipe corner jitter")
    effects, codec = parameters["effects"], parameters["codec"]
    if clean:
        expected_effects = {"lighting": {"kind": "normal"}, "defocus_radius": 0.0,
                            "motion_length": 0, "motion_angle": 0.0}
        if _json_bytes(effects) != _json_bytes(expected_effects) or codec != {"format": "PNG"}:
            raise ValueError("clean recipe contains camera effects")
    else:
        policy = profile["categories"][category]
        if set(effects) != {"lighting", "defocus_radius", "motion_length", "motion_angle", "grain", "jpeg_quality"}:
            raise ValueError("invalid camera effect inventory")
        _sampled(effects["motion_length"], policy["motion_length"], "motion length", integer=True)
        _sampled(effects["motion_angle"], [-180, 180], "motion angle")
        _sampled(effects["defocus_radius"], policy["defocus_radius"], "defocus radius")
        quality = _sampled(codec["quality"], policy["jpeg_quality"], "JPEG quality", integer=True)
        if (_json_bytes(codec) != _json_bytes({"format": "JPEG", "quality": quality, "subsampling": 2,
                                             "optimize": False, "progressive": False})
                or type(effects["jpeg_quality"]) is not int or effects["jpeg_quality"] != quality):
            raise ValueError("inconsistent recipe JPEG codec")
        grain, grain_policy = effects["grain"], policy["grain"]
        fixed = {key: value for key, value in grain_policy.items()
                 if key not in ("read_sigma", "shot_sigma")}
        fixed.update(phase_seed_version=PHASE_SEED_VERSION,
                     codec_compensation=1 + (95 - quality) / 75)
        if set(grain) != set(fixed) | {"read_sigma", "shot_sigma"}:
            raise ValueError("invalid recipe grain inventory")
        for key, value in fixed.items():
            if _json_bytes(grain[key]) != _json_bytes(value):
                raise ValueError("inconsistent recipe grain policy")
        for key in ("read_sigma", "shot_sigma"):
            _sampled(grain[key], grain_policy[key], f"grain {key}")
        lighting, light_policy = effects["lighting"], policy["lighting"]
        if lighting["kind"] != light_policy["kind"]:
            raise ValueError("inconsistent recipe lighting kind")
        expected_keys = set(light_policy) - {"highlight_center_fraction", "highlight_radius_fraction"}
        if light_policy["kind"] == "overexposure":
            expected_keys.update(("highlight_center", "highlight_radii"))
        if set(lighting) != expected_keys:
            raise ValueError("invalid recipe lighting inventory")
        for key, bounds in light_policy.items():
            if key in ("kind", "highlight_center_fraction", "highlight_radius_fraction"):
                continue
            if key in ("minimum_gain", "maximum_gain", "attenuation_scale"):
                if type(lighting[key]) not in (int, float) or lighting[key] != bounds:
                    raise ValueError(f"inconsistent recipe lighting {key}")
            elif key == "tint":
                if type(lighting[key]) is not list or len(lighting[key]) != 3:
                    raise ValueError("invalid recipe lighting tint")
                for value in lighting[key]:
                    _sampled(value, bounds, "lighting tint")
            else:
                _sampled(lighting[key], bounds, f"lighting {key}")
        if light_policy["kind"] == "overexposure":
            center = parameters["placement"]["center"]
            for key in ("highlight_center", "highlight_radii"):
                if type(lighting[key]) is not list or len(lighting[key]) != 2:
                    raise ValueError(f"invalid recipe {key}")
            for axis, size in enumerate((width, height)):
                bounds = light_policy["highlight_center_fraction"]
                _sampled(lighting["highlight_center"][axis],
                         [center[axis] + bounds[0] * size, center[axis] + bounds[1] * size],
                         "highlight center")
                bounds = light_policy["highlight_radius_fraction"]
                _sampled(lighting["highlight_radii"][axis],
                         [bound * size for bound in bounds], "highlight radius")
    source, matrix = parameters["source_body_corners"], parameters["homography"]
    if (type(source) is not list or len(source) != 8
            or any(type(v) not in (int, float) or not math.isfinite(v) for v in source)
            or type(matrix) is not list or len(matrix) != 3
            or any(type(row) is not list or len(row) != 3 for row in matrix)
            or any(type(v) not in (int, float) or not math.isfinite(v) for row in matrix for v in row)):
        raise ValueError("invalid recipe construction geometry")
    forward = np.asarray(matrix, dtype=np.float64)
    transformed = _scenes._transform_points(forward, source)
    if any(not math.isfinite(v) for v in transformed):
        raise ValueError("invalid projected body geometry")
    expected_corners = _geometry.canonical_corners(transformed)
    if any(not math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-7)
           for a, b in zip(reference["objects"][0]["corners"], expected_corners)):
        raise ValueError("inconsistent recipe homography")
    if isinstance(encoded, _ean_upc.RetailBarcode):
        x, y = parameters["package"]["label_origin"]
        label_matrix = forward @ np.asarray(((1, 0, x), (0, 1, y), (0, 0, 1)))
        primary = _scenes._retail_primary_corners(parameters["label"], label_matrix)
        if (_json_bytes(primary) != _json_bytes(parameters["ean_upc_primary_corners"])
                or _json_bytes(primary) != _json_bytes(reference["objects"][0]["primary_corners"])):
            raise ValueError("inconsistent retail primary geometry")
    projected = parameters["projected"]
    projected_keys = {"min_ppm", "median_ppm", "body_height", "frame_area_fraction", "clearance",
                      "label_corners", "label_aabb", "label_frame_fraction", "label_clearance"}
    if isinstance(encoded, (_maxicode.MaxiCodeBarcode, _aztec.AztecBarcode,
                            _dotcode.DotCodeBarcode, _hanxin.HanXinBarcode, _qr.MatrixBarcode, _datamatrix.MatrixBarcode)):
        projected_keys.add("module_axis_min_ppm")
    if isinstance(encoded, _pdf417.StackedBarcode):
        projected_keys.update(("x_axis_min_ppm", "row_axis_min_pitch"))
    if type(projected) is not dict or set(projected) != projected_keys:
        raise ValueError("invalid projected diagnostic inventory")
    for name in ("min_ppm", "median_ppm", "body_height"):
        _sampled(projected[name], [1e-12, 100000], f"projected {name}")
    _sampled(projected["frame_area_fraction"], [1e-12, 1], "frame area fraction")
    _sampled(projected["clearance"], [0, max(width, height)], "clearance")
    if projected["min_ppm"] > projected["median_ppm"]:
        raise ValueError("inconsistent projected module widths")
    source_ppm = _sampled(parameters["label"]["pixels_per_module"], [1e-12, 100000],
                          "source pixels per module")
    label_geometry = {"label_origin": parameters["package"]["label_origin"],
                      "label_size": parameters["label"]["label_size"]}
    expected_projected = _scenes._projected_diagnostics(
        encoded, source, forward, (width, height), source_ppm, **label_geometry)
    for key, value in expected_projected.items():
        actual = projected[key]
        if isinstance(value, list):
            if (type(actual) is not list or len(actual) != len(value)
                    or any(type(a) not in (int, float) or not math.isfinite(a)
                           or not math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-9)
                           for a, b in zip(actual, value))):
                raise ValueError("inconsistent projected label geometry")
        elif (type(actual) not in (int, float) or not math.isfinite(actual)
              or not math.isclose(actual, value, rel_tol=1e-12, abs_tol=1e-9)):
            raise ValueError("inconsistent projected diagnostics")
    coverage = projected["label_frame_fraction"]
    if (not math.isclose(coverage, parameters["requested_frame_fraction"],
                         rel_tol=1e-12, abs_tol=1e-9)
            or not fraction_range[0] - 1e-12 <= coverage <= fraction_range[1] + 1e-12
            or projected["label_clearance"] < 0):
        raise ValueError("invalid full-label image-relative framing")


def _member_schedule(entry, index, count):
    if type(entry) is not dict or type(entry["index"]) is not int or entry["index"] != index:
        raise ValueError("invalid dataset entry order")
    category = _scenes.CATEGORIES[index % 10]
    if entry["category"] != category:
        raise ValueError("invalid dataset category")
    stem = f"images/{index:0{max(6, len(str(max(0, count - 1))))}d}"
    extension = ".png" if category == "clean" else ".jpg"
    if entry["image"] != stem + extension or entry["reference"] != stem + ".json":
        raise ValueError("invalid dataset member name")
    return category


def _subtype_cohort(contract):
    return (contract["symbology"] == _ean_upc.SYMBOLOGY
            or contract["generator_version"] in (_itf.PRODUCER, _family_mix.PRODUCER, _hanxin.PRODUCER))


def _validate_member(entry, reference, contract, fingerprint, index, seeds, image_sha512, normalized_identity):
    """Authenticate the same recipe, geometry and normalized pixels in either storage mode."""
    category = entry["category"]
    constants = {"schema_version": 1, "kind": "synthetic-barcode-reference",
                 "source": "barry-synthetic", "coverage": "complete",
                 "coordinate_system": "exif-normalized-grayscale-pixels",
                 "geometry_policy": "full-body", "contract_sha256": fingerprint,
                 "index": index, "category": category}
    if type(reference) is not dict or any(reference[k] != v for k, v in constants.items()):
        raise ValueError("invalid synthetic reference envelope")
    _integer(reference["schema_version"], "schema_version", 1)
    _integer(reference["index"], "index", 0)
    identity = reference["image"]
    width = _integer(identity["width"], "width", 1)
    height = _integer(identity["height"], "height", 1)
    if width > 65535 or height > 65535 or width * height > 100000000:
        raise ValueError("invalid image dimensions")
    if identity["file"] != entry["image"] or identity["source_sha512"] != image_sha512:
        raise ValueError("synthetic image identity mismatch")
    if normalized_identity != ((width, height), _digest(identity["normalized_sha256"], 64)):
        raise ValueError("synthetic normalized image identity mismatch")
    recipe = reference["recipe"]
    if type(recipe) is not dict or set(recipe) != {
            "content_seed", "scene_seed", "degradation_seed", "physical_damage_seed", "parameters"}:
        raise ValueError("invalid current recipe inventory")
    for phase in ("content_seed", "scene_seed", "degradation_seed"):
        _integer(recipe[phase], phase, 0)
        if recipe[phase] >= 2 ** 128:
            raise ValueError("invalid recipe seed")
    if type(recipe["parameters"]) is not dict:
        raise ValueError("invalid recipe parameters")
    objects = reference["objects"]
    if type(objects) is not list or len(objects) != 1:
        raise ValueError("synthetic truth must contain one object")
    obj = objects[0]
    if (obj["symbology"] != contract["symbology"]
            or (type(obj["value"]) is not str and not (
                obj["symbology"] in ("AZTEC", "MAXICODE", "DATA_MATRIX", _dotcode.SYMBOLOGY,
                                     _hanxin.SYMBOLOGY, *_pdf417.SYMBOLOGIES)
                and obj["value"] is None))):
        raise ValueError("invalid object symbology or value")
    # Grammar validation uses the independent encoder, never recognition.
    subtype_coverage = None
    family_details = {}
    if contract["generator_version"] == _family_mix.PRODUCER:
        schedule = _family_mix.schedule(contract["symbology"], contract["count"])
        encoded, subtype_coverage = _mixed_construction(obj["symbology"], schedule[index],
                                                        recipe["content_seed"],
                                                        contract.get("micropdf417_witness_catalog"))
        family_details = _family_truth(encoded)
        expected = (family_details if isinstance(encoded, _qr.MatrixBarcode)
                    else {**_byte_truth(encoded), **family_details})
        if (set(obj) != {"symbology", "value", "corners", "rect", *expected}
                or obj["value"] != encoded.value
                or _json_bytes({key: obj[key] for key in expected}) != _json_bytes(expected)):
            raise ValueError("invalid independently scheduled family subtype or payload")
    elif obj["symbology"] == "QR_CODE":
        encoded = _qr.scheduled(index, recipe["content_seed"])
        if encoded.value != obj["value"]:
            raise ValueError("invalid scheduled QR payload")
    elif obj["symbology"] == "DATA_MATRIX":
        encoded = _datamatrix.scheduled(index, recipe["content_seed"])
        expected_bytes = _byte_truth(encoded)
        if (obj["value"] != encoded.value
                or _json_bytes({key: obj[key] for key in expected_bytes}) != _json_bytes(expected_bytes)):
            raise ValueError("invalid scheduled Data Matrix byte truth")
    elif obj["symbology"] in _pdf417.SYMBOLOGIES:
        encoded = _pdf417.scheduled(index, recipe["content_seed"], obj["symbology"],
                                   catalog=contract.get("micropdf417_witness_catalog"),
                                   policy_version=contract["pdf417_coverage_version"])
        expected_bytes = _byte_truth(encoded)
        if (obj["value"] != encoded.value
                or _json_bytes({key: obj[key] for key in expected_bytes}) != _json_bytes(expected_bytes)):
            raise ValueError("invalid scheduled PDF417 byte/layout truth")
    elif obj["symbology"] in ("AZTEC", "MAXICODE", _databar.SYMBOLOGY, _dotcode.SYMBOLOGY, _hanxin.SYMBOLOGY):
        family = {"AZTEC": _aztec, "MAXICODE": _maxicode, _databar.SYMBOLOGY: _databar,
                  _dotcode.SYMBOLOGY: _dotcode, _hanxin.SYMBOLOGY: _hanxin}[obj["symbology"]]
        encoded = family.scheduled(index, recipe["content_seed"])
        expected_bytes = family.byte_truth(encoded)
        if (set(obj) != {"symbology", "value", "corners", "rect", *expected_bytes}
                or obj["value"] != encoded.value
                or _json_bytes({key: obj[key] for key in expected_bytes}) != _json_bytes(expected_bytes)):
            raise ValueError(f"invalid scheduled {obj['symbology']} byte/layout truth")
    elif obj["symbology"] == _ean_upc.SYMBOLOGY:
        encoded = _ean_upc.scheduled(index, recipe["content_seed"])
        if (set(obj) != {"symbology", "value", "corners", "rect", "retail_subtype",
                         "retail_primary", "retail_supplement", "primary_corners"}
                or (obj["value"], obj["retail_subtype"], obj["retail_primary"], obj["retail_supplement"])
                != (encoded.value, encoded.subtype, encoded.primary, encoded.supplement)):
            raise ValueError("invalid scheduled retail digits or subtype")
    elif contract["generator_version"] == _itf.PRODUCER:
        encoded = _itf.scheduled(index, recipe["content_seed"])
        if (set(obj) != {"symbology", "value", "corners", "rect", "itf_subtype"}
                or (obj["value"], obj["itf_subtype"]) != (encoded.value, encoded.subtype)):
            raise ValueError("invalid scheduled ITF digits or subtype")
    else:
        encoded = _encoding.encode(obj["symbology"], obj["value"])
    corners = obj["corners"]
    if (type(corners) is not list or len(corners) != 8
            or any(type(v) not in (int, float) or not math.isfinite(v) for v in corners)
            or _geometry.canonical_corners(corners) != corners
            or any(not 0 <= x <= width for x in corners[::2])
            or any(not 0 <= y <= height for y in corners[1::2])):
        raise ValueError("invalid canonical synthetic corners")
    rect = obj["rect"]
    if (type(rect) is not dict or set(rect) != {"left", "top", "right", "bottom"}
            or any(type(v) is not int for v in rect.values())
            or rect != _bounds(corners, width, height)):
        raise ValueError("invalid exclusive synthetic bounds")
    _validate_v2_recipe(reference, contract, encoded, seeds, subtype_coverage)
    return encoded, family_details


def _validate_artifact(artifact, contract, fingerprint, index, seeds):
    entry, reference_bytes, image, pixels = artifact
    _member_schedule(entry, index, contract["count"])
    if hashlib.sha256(image).hexdigest() != _digest(entry["image_sha256"], 64):
        raise ValueError("modified encoded artifact")
    if hashlib.sha256(reference_bytes).hexdigest() != _digest(entry["reference_sha256"], 64):
        raise ValueError("modified reference artifact")
    reference = json.loads(reference_bytes)
    if _json_bytes(reference) != reference_bytes:
        raise ValueError("noncanonical reference artifact")
    with BytesIO(image) as stream, _images.load_gray(stream) as normalized:
        if normalized.tobytes() != pixels:
            raise ValueError("synthetic artifact plane differs from encoded pixels")
        normalized_identity = normalized.size, hashlib.sha256(pixels).hexdigest()
    _validate_member(entry, reference, contract, fingerprint, index, seeds,
                     hashlib.sha512(image).hexdigest(), normalized_identity)
    return reference


def _manifest(contract, fingerprint, entries):
    return {"schema_version": 1, "kind": "synthetic-barcode-dataset", "status": "complete",
            "contract": contract, "contract_sha256": fingerprint, "entries": entries}


def _validate(root, manifest, *, manifest_present=True):
    """Authenticate indexed files and recipe semantics without rendering or workers."""
    if (type(manifest) is not dict or manifest["schema_version"] != 1
            or type(manifest["schema_version"]) is not int
            or manifest["kind"] != "synthetic-barcode-dataset"
            or manifest["status"] != "complete"):
        raise ValueError("incompatible or incomplete synthetic dataset")
    contract = manifest["contract"]
    _validate_contract(contract)
    fingerprint = _digest(manifest["contract_sha256"], 64)
    if hashlib.sha256(_json_bytes(contract)).hexdigest() != fingerprint:
        raise ValueError("dataset contract hash mismatch")
    entries = manifest["entries"]
    if type(entries) is not list or len(entries) != contract["count"]:
        raise ValueError("dataset count mismatch")
    owned = {"manifest.json"} if manifest_present else set()
    samples = []
    normalized_hashes = set()
    mixed_itf = contract["generator_version"] == _itf.PRODUCER
    check_duplicates = _subtype_cohort(contract)
    recipes = iter(_recipes(contract["symbology"], contract["count"], contract["seed"]))
    for index, entry in enumerate(entries):
        category = _member_schedule(entry, index, contract["count"])
        for name in ("image", "reference"):
            if entry[name] in owned:
                raise ValueError("duplicate dataset member")
            owned.add(entry[name])
        image_path = _member(root, entry["image"])
        reference_path = _member(root, entry["reference"])
        image_sha256, image_sha512 = _image_hashes(image_path)
        if image_sha256 != _digest(entry["image_sha256"], 64):
            raise ValueError(f"modified image: {image_path}")
        if _sha256(reference_path) != _digest(entry["reference_sha256"], 64):
            raise ValueError(f"modified reference: {reference_path}")
        reference = _json_read(reference_path)
        # Authenticate final saved pixels, including lossy JPEG normalization.
        with _images.load_gray(image_path) as normalized:
            normalized_identity = normalized.size, hashlib.sha256(normalized.tobytes()).hexdigest()
        _, seeds = next(recipes)
        encoded, family_details = _validate_member(entry, reference, contract, fingerprint, index, seeds,
                                                   image_sha512, normalized_identity)
        (width, height), normalized_hash = normalized_identity
        if check_duplicates:
            if normalized_hash in normalized_hashes:
                raise ValueError("duplicate normalized subtype-cohort image")
            normalized_hashes.add(normalized_hash)
        obj, = reference["objects"]
        rect, corners = obj["rect"], obj["corners"]
        recipe = reference["recipe"]
        region = Region(rect["left"], rect["top"], rect["right"], rect["bottom"], tuple(corners))
        details = {key: value for key, value in family_details.items()
                   if key not in ("payload_bytes_hex", "byte_length")}
        controls = encoded
        if isinstance(encoded, _databar.DataBarBarcode):
            components = recipe["parameters"]["databar_components"]
            details = {"shape": encoded.shape, "data_bar_info": encoded.info,
                       "primary_corners": tuple(components["primary_corners"]),
                       "secondary_corners": None if components["secondary_corners"] is None else
                       tuple(components["secondary_corners"])}
        elif isinstance(encoded, _dotcode.DotCodeBarcode):
            controls = encoded.dotcode_info
            details = {"dotcode_info": controls}
        elif isinstance(encoded, _hanxin.HanXinBarcode):
            controls = encoded.han_xin_info
            details = {"han_xin_info": controls}
        elif isinstance(encoded, _ean_upc.RetailBarcode):
            details = {"retail_subtype": encoded.subtype, "retail_primary": encoded.primary,
                       "retail_supplement": encoded.supplement, "primary_corners": tuple(obj["primary_corners"])}
        elif mixed_itf:
            details = {"itf_subtype": encoded.subtype}
        samples.append(SyntheticSample(image_path, reference_path, width, height, category,
            (SyntheticBarcode(obj["symbology"], obj["value"], region,
                getattr(encoded, "payload_bytes", None), getattr(encoded, "encoding", None),
                getattr(encoded, "eci", None) if obj["symbology"] in ("DATA_MATRIX", *_pdf417.SYMBOLOGIES) else None,
                getattr(controls, "gs1", None), getattr(encoded, "variant", None),
                getattr(encoded, "rows", None), getattr(encoded, "columns", None),
                getattr(encoded, "row_height", None), getattr(encoded, "ecc", None),
                getattr(encoded, "layers", None), getattr(controls, "eci_controls", ()),
                getattr(encoded, "reader_initialization", False), getattr(encoded, "sequence_index", -1),
                getattr(encoded, "sequence_count", 0), getattr(encoded, "sequence_id_bytes", b""),
                mode=getattr(encoded, "mode", None), postal_code=getattr(encoded, "postal_code", None),
                country_code=getattr(encoded, "country_code", None),
                service_class=getattr(encoded, "service_class", None), **details),)))
    actual = set()
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"symlink dataset member: {path}")
        relative = path.relative_to(root).as_posix()
        if path.is_dir():
            if relative != "images":
                raise ValueError(f"unowned dataset directory: {path}")
        else:
            actual.add(relative)
    if actual != owned or not (root / "images").is_dir():
        raise ValueError("missing or unowned synthetic dataset members")
    return tuple(samples)


def load(dataset_dir: str | Path) -> tuple[SyntheticSample, ...]:
    """Validate an existing schema-1 dataset and return immutable independent metadata.

    Supports producers 11–18. Earlier producers are rejected before writer calls
    or pixel loading. Every family authenticates its independent writer
    identity and reconstructs recipe modules/runs. Verifies final
    saved grayscale pixels without rendering, inference or worker startup.

    dataset_dir identifies a completed dataset, not a generation-output parent.
    Returns index-ordered samples with independent metadata, leaving no image open.
    Malformed contracts, recipes, digests, members and writer identities raise
    ValueError; filesystem access errors may propagate. No repair is attempted.
    """
    root = Path(dataset_dir)
    _no_symlinks(root)
    if root.exists() and not root.is_dir():
        raise ValueError(f"dataset is not a directory: {root}")
    try:
        return _validate(root, _json_read(root / "manifest.json"))
    except (KeyError, TypeError, IndexError, OverflowError) as error:
        raise ValueError(f"malformed synthetic dataset: {root}") from error


def _recipes(symbology, count, seed):
    """Derive separate content, scene and degradation PRNG streams from canonical identity.

Each index receives three 128-bit seeds before worker dispatch, so completion order cannot affect draws."""
    rngs = [random.Random(int.from_bytes(hashlib.sha256(_json_bytes(
        [PHASE_SEED_VERSION, seed, symbology, count, phase])).digest(), "big"))
        for phase in ("content", "scene", "degradation")]
    for index in range(count):
        yield index, tuple(rng.getrandbits(128) for rng in rngs)


def _byte_truth(encoded):
    """Copy byte-oriented truth separately from optional presentation text and family layout."""
    if isinstance(encoded, _aztec.AztecBarcode):
        return _aztec.byte_truth(encoded)
    if isinstance(encoded, _maxicode.MaxiCodeBarcode):
        return _maxicode.byte_truth(encoded)
    if isinstance(encoded, _databar.DataBarBarcode):
        return _databar.byte_truth(encoded)
    if isinstance(encoded, _hanxin.HanXinBarcode):
        return _hanxin.byte_truth(encoded)
    if isinstance(encoded, _dotcode.DotCodeBarcode):
        return _dotcode.byte_truth(encoded)
    if isinstance(encoded, _pdf417.StackedBarcode):
        metadata = _pdf417.metadata(encoded)
        return {key: metadata[key] for key in (
            "payload_bytes_hex", "byte_length", "payload_sha256", "encoding", "eci", "presentation_text",
            "variant", "rows", "columns", "bit_width", "row_height", "ecc", "ecc_codewords", "ecc_semantics")}
    metadata = _datamatrix.metadata(encoded)
    return {key: metadata[key] for key in (
        "payload_bytes_hex", "byte_length", "payload_sha256", "encoding", "eci", "gs1", "presentation_text")}


def _mixed_construction(symbology, assigned, content_seed, catalog):
    subtype, rank = assigned
    if symbology == "QR_CODE":
        return _qr.mixed_scheduled(rank, content_seed, subtype), _qr.mixed_coverage(rank, subtype)
    return (_pdf417.mixed_scheduled(rank, content_seed, subtype, catalog=catalog),
            _pdf417.mixed_coverage(rank, subtype, catalog=catalog))


def _family_truth(encoded):
    if isinstance(encoded, _qr.MatrixBarcode):
        return {"qr_subtype": encoded.subtype, "qr_version": encoded.version,
                "qr_error": encoded.error, "qr_mask": encoded.mask,
                "payload_bytes_hex": encoded.payload_bytes.hex(), "byte_length": len(encoded.payload_bytes)}
    return {"pdf417_subtype": encoded.subtype}


def _render_artifact(symbology, count, fingerprint, index, seeds, profile=None, catalog=None):
    """Produce canonical truth, encoded image and its normalized packed grayscale plane."""
    content_seed, scene_seed, degradation_seed = seeds
    if symbology in _family_mix.WEIGHTS:
        encoded, subtype_coverage = _mixed_construction(
            symbology, _family_mix.schedule(symbology, count)[index], content_seed, catalog)
    else:
        subtype_coverage = None
        encoded = (_datamatrix.scheduled(index, content_seed) if symbology == "DATA_MATRIX" else
                   _aztec.scheduled(index, content_seed) if symbology == "AZTEC" else
                   _maxicode.scheduled(index, content_seed) if symbology == "MAXICODE" else
                   _databar.scheduled(index, content_seed) if symbology == _databar.SYMBOLOGY else
                   _hanxin.scheduled(index, content_seed) if symbology == _hanxin.SYMBOLOGY else
                   _dotcode.scheduled(index, content_seed) if symbology == _dotcode.SYMBOLOGY else
                   _ean_upc.scheduled(index, content_seed) if symbology == _ean_upc.SYMBOLOGY else
                   _itf.scheduled(index, content_seed) if symbology == _itf.SYMBOLOGY else
                   _encoding.encode(symbology, _encoding.make_payload(symbology, index, content_seed)))
    image, corners, parameters = _scenes.render(encoded, index, scene_seed, degradation_seed, profile,
                                                subtype_coverage=subtype_coverage)
    category = _scenes.CATEGORIES[index % 10]
    codec = parameters["codec"]
    extension = ".png" if codec["format"] == "PNG" else ".jpg"
    stem = f"images/{index:0{max(6, len(str(max(0, count - 1))))}d}"
    with BytesIO() as stream:
        try:
            image.save(stream, **codec)
        finally:
            image.close()
        stream.seek(0)
        with _images.load_gray(stream) as normalized:
            width, height = normalized.size
            pixels = normalized.tobytes()
        encoded_image = stream.getvalue()
    normalized_sha256 = hashlib.sha256(pixels).hexdigest()
    image_sha512 = hashlib.sha512(encoded_image).hexdigest()
    corners = list(corners)
    reference = {
        "schema_version": 1, "kind": "synthetic-barcode-reference", "source": "barry-synthetic",
        "coverage": "complete", "coordinate_system": "exif-normalized-grayscale-pixels",
        "geometry_policy": "full-body", "contract_sha256": fingerprint,
        "index": index, "category": category,
        "image": {"file": stem + extension, "source_sha512": image_sha512,
                  "normalized_sha256": normalized_sha256, "width": width, "height": height},
        "recipe": {"content_seed": content_seed, "scene_seed": scene_seed,
                   "degradation_seed": degradation_seed, "parameters": parameters},
        "objects": [{"symbology": symbology, "value": encoded.value, "corners": corners,
                     "rect": _bounds(corners, width, height)}],
    }
    if symbology in ("AZTEC", "MAXICODE", _databar.SYMBOLOGY, _dotcode.SYMBOLOGY, _hanxin.SYMBOLOGY,
                     "DATA_MATRIX", *_pdf417.SYMBOLOGIES):
        reference["objects"][0].update(_byte_truth(encoded))
    if subtype_coverage is not None:
        reference["objects"][0].update(_family_truth(encoded))
    if isinstance(encoded, _ean_upc.RetailBarcode):
        reference["objects"][0].update(
            retail_subtype=encoded.subtype, retail_primary=encoded.primary,
            retail_supplement=encoded.supplement, primary_corners=parameters["ean_upc_primary_corners"])
    if isinstance(encoded, _itf.MixedItfBarcode):
        reference["objects"][0]["itf_subtype"] = encoded.subtype
    reference["recipe"]["physical_damage_seed"] = _damage.seed(scene_seed)
    reference_bytes = _json_bytes(reference)
    entry = {"index": index, "image": stem + extension,
             "image_sha256": hashlib.sha256(encoded_image).hexdigest(),
             "reference": stem + ".json", "reference_sha256": hashlib.sha256(reference_bytes).hexdigest(),
             "category": category}
    return entry, reference_bytes, encoded_image, pixels


def _render_one(staging, symbology, count, fingerprint, index, seeds, profile=None, catalog=None):
    """Write one encoded image and its canonical full-body truth."""
    entry, reference, image, _ = _render_artifact(symbology, count, fingerprint, index, seeds, profile, catalog)
    root = Path(staging)
    (root / entry["image"]).write_bytes(image)
    (root / entry["reference"]).write_bytes(reference)
    return entry


def _execute(staging, symbology, count, seed, fingerprint, workers, profile=None, catalog=None):
    """Execute preassigned recipes serially or with bounded spawn-process submissions.

At most twice the worker count is pending; results are sorted by index. Exceptions cancel pending work and pool shutdown drains active writes before staging removal."""
    recipes = iter(_recipes(symbology, count, seed))
    if workers <= 1:
        return [_render_one(staging, symbology, count, fingerprint, index, seeds, profile, catalog)
                for index, seeds in recipes]
    results = []
    initialization = ({"initializer": _pdf417.install_witness_catalog, "initargs": (catalog,)}
                      if catalog is not None else {})
    with ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn"),
                             **initialization) as pool:
        pending = set()
        try:
            while True:
                while len(pending) < 2 * workers:
                    item = next(recipes, None)
                    if item is None:
                        break
                    pending.add(pool.submit(_render_one, staging, symbology, count,
                                            fingerprint, *item, profile))
                if not pending:
                    break
                completed, pending = wait(pending, return_when=FIRST_COMPLETED)
                for future in completed:
                    results.append(future.result())
        except BaseException:
            for future in pending:
                future.cancel()
            # Context shutdown drains all running writes before staging cleanup.
            raise
    return sorted(results, key=lambda entry: entry["index"])


def _default_output_dir() -> Path:
    """Resolve only this module's source checkout, never the caller's directory."""
    module = Path(__file__).resolve()
    root = module.parents[2]
    if ((root / "tests/barry_testdata/__init__.py").resolve() == module
            and (root / "pyproject.toml").is_file()):
        return root / "build/testdata"
    raise ValueError("output_dir is required outside a Barry source checkout")


def default_count(symbology: str) -> int:
    """Return the number of ordinary images in the specified live family."""
    if symbology not in SUPPORTED_SYMBOLOGIES:
        raise ValueError("invalid symbology")
    return _ean_upc.COUNT if symbology == _ean_upc.SYMBOLOGY else 1000


def generate(symbology: str, count: int | None = None, *, seed: int = 0,
             output_dir: str | Path | None = None, workers: int | None = None,
             profile: dict | None = None) -> Path:
    """Generate or strictly reuse one completed per-type dataset.

    Counts are per type. Worker topology and output location do not enter content
    identity. Profiles change camera parameters, never phase seeds or payloads.
    Existing malformed destinations are never repaired or overwritten.
    ITF rotates 14 Standard, three IATA and three ITF-14 prints every 20 indices.
    AZTEC alternates Compact and Full-Range by each ten-image scene cycle.
    MAXICODE cycles modes 2–6 by each ten-image scene cycle.
    GS1_DATABAR schedules seven physical shapes by three linkages every 21 indices.
    DOTCODE crosses eight mask choices, both folds, three lengths and two shapes
    within each scene slot, rotating text, numeric, digit-leading, GS1, binary and ECI.
    QR_CODE mixes Model 1, Model 2 and Micro QR; PDF417 mixes full, Compact
    and Micro, including all 34 size witnesses within the first 34 Micro members.

    Args:
        symbology: One exact name from SUPPORTED_SYMBOLOGIES.
        count: Nonnegative total image count, or None for the family default.
        seed: Integer identity seed, default 0; negative integers are accepted.
        output_dir: Output parent, or None for this source checkout's
            build/testdata. Required outside a Barry source checkout.
        workers: Positive process count, or None for available CPUs, capped by
            count. Worker count is not a source of content randomness.
        profile: Explicit finite profile-5 policy, or None for packaged defaults.

    Returns:
        Completed fingerprint directory under type/count/seed parents.

    Raises:
        ValueError: Invalid arguments, unauthenticated writers, corrupt existing
            data or incompatible publication collisions.

    Publication uses a sibling temporary directory, validates the entire
    dataset, then renames it. A concurrent winner is reusable only after strict
    validation and exact contract equality. Failed staging is removed after
    workers have drained; existing destinations are never repaired in place.
    """
    if type(symbology) is not str or symbology not in SUPPORTED_SYMBOLOGIES:
        raise ValueError("invalid symbology")
    if count is None:
        count = default_count(symbology)
    _integer(count, "count", 0)
    _integer(seed, "seed")
    if workers is not None:
        _integer(workers, "workers", 1)
    if output_dir is None:
        output_dir = _default_output_dir()
    contract = _contract(symbology, count, seed, profile)
    if contract["generation_profile"]["input"]["profile_version"] != 5:
        raise ValueError("generation requires current profile_version 5")
    fingerprint = hashlib.sha256(_json_bytes(contract)).hexdigest()
    parent = Path(output_dir) / symbology.lower() / f"count-{count}-seed-{seed}"
    destination = parent / fingerprint
    for component in (Path(output_dir), parent.parent, parent):
        _no_symlinks(component)
    _no_symlinks(destination)
    if destination.exists():
        load(destination)
        if _json_read(destination / "manifest.json")["contract"] != contract:
            raise ValueError(f"incompatible dataset contract: {destination}")
        return destination
    parent.mkdir(parents=True, exist_ok=True)
    resolved = workers if workers is not None else (
        getattr(os, "process_cpu_count", os.cpu_count)() or 1)
    resolved = min(resolved, count)
    staging = Path(tempfile.mkdtemp(prefix=f".{fingerprint}-", dir=parent))
    try:
        (staging / "images").mkdir()
        entries = _execute(str(staging), symbology, count, seed, fingerprint, resolved,
                           contract["generation_profile"]["input"],
                           contract.get("micropdf417_witness_catalog"))
        manifest = _manifest(contract, fingerprint, entries)
        _validate(staging, manifest, manifest_present=False)
        (staging / "manifest.json").write_bytes(_json_bytes(manifest))
        try:
            staging.rename(destination)
        except OSError as error:
            if error.errno not in (errno.EEXIST, errno.ENOTEMPTY):
                raise
            load(destination)
            if _json_read(destination / "manifest.json")["contract"] != contract:
                raise ValueError(f"publication conflict: {destination}") from error
        return destination
    finally:
        if staging.exists():
            shutil.rmtree(staging)
