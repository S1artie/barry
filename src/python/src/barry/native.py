# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Stdlib-only, borrowed-pixel consumer of Barry's version-15 C ABI."""
from __future__ import annotations

import ctypes as c
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from importlib import resources
import math
import os
from pathlib import Path
import platform
import sys
import sysconfig
import time
from types import TracebackType
from typing import Self

import barry
from barry.errors import BackendError, BackendResponseError, OwnerError, RequestError, RequestTypeError
from barry.frames import validate_gray
from barry.geometry import canonical_corners


class _QRInfo(c.Structure):
    """ABI-layout mirror; field order and signed absent sentinels match C."""
    _fields_ = [(name, c.c_int32) for name in (
        "version", "level", "mask", "corrected_codewords", "fnc1",
        "application_indicator", "sequence_index", "sequence_count", "sequence_parity", "subtype")]


class _DataMatrixInfo(c.Structure):
    """ECC200 ABI header mirror; payload storage lives in the parent record."""
    _fields_ = [(name, c.c_int32) for name in (
        "has_text", "rows", "columns", "eci", "gs1", "corrected_codewords", "macro",
        "sequence_index", "sequence_count", "sequence_file_id",
        "reader_programming", "fnc1_position", "application_indicator")]


class _Pdf417ECI(c.Structure):
    """Counted byte offset and unsigned PDF ECI control/assignment."""
    _fields_ = [(name, c.c_uint32) for name in ("offset", "control", "assignment")]


class _Pdf417Info(c.Structure):
    """Fixed-capacity PDF ABI storage; counts, not terminators, bound payloads."""
    _fields_ = [(name, c.c_int32) for name in (
        "has_text", "variant", "rows", "columns", "error_correction_level",
        "error_correction_codewords", "corrected_codewords", "eci",
        "reader_initialization")] + [
        ("payload", c.c_uint8 * 4096), ("payload_length", c.c_uint32),
        ("eci_controls", _Pdf417ECI * 928), ("eci_control_count", c.c_uint32),
        ("macro_segment_index", c.c_int32), ("macro_last_segment", c.c_int32),
        ("macro_file_id", c.c_char * 2785), ("macro_file_id_length", c.c_uint32),
        ("macro_optional_fields", c.c_uint16 * 928), ("macro_optional_count", c.c_uint32)]


class _AztecECI(c.Structure):
    _fields_ = [(name, c.c_uint32) for name in ("offset", "assignment")]


class _AztecInfo(c.Structure):
    _fields_ = [("payload", c.c_uint8 * 8192)] + [
        (name, c.c_uint32) for name in (
            "payload_length", "sequence_id_length", "has_text", "compact", "layers",
            "data_codewords", "corrected_codewords", "mode_corrected_codewords",
            "eci_count", "gs1", "reader_initialization")] + [
        ("sequence_index", c.c_int32), ("sequence_count", c.c_uint32),
        ("eci_controls", _AztecECI * 1664)]


_MAXICODE_CAPACITY = 144


class _MaxiCodeECI(c.Structure):
    _fields_ = [(name, c.c_uint32) for name in ("offset", "assignment")]


class _MaxiCodeInfo(c.Structure):
    _fields_ = [("payload", c.c_uint8 * _MAXICODE_CAPACITY)] + [
        (name, c.c_uint32) for name in ("payload_length", "has_text", "mode", "postal_code_length")] + [
        ("postal_code", c.c_uint8 * 9), ("country_code", c.c_uint8 * 3),
        ("service_class", c.c_uint8 * 3),
        ("primary_corrected_codewords", c.c_uint32), ("secondary_corrected_codewords", c.c_uint32),
        ("sequence_index", c.c_int32), ("sequence_count", c.c_uint32), ("eci_count", c.c_uint32),
        ("eci_controls", _MaxiCodeECI * _MAXICODE_CAPACITY)]


class _DataBarPacketSpan(c.Structure):
    _fields_ = [("offset", c.c_uint16), ("length", c.c_uint16),
                ("identifier", c.c_uint8), ("reserved", c.c_uint8)]


class _DataBarInfo(c.Structure):
    _fields_ = [(name, c.c_uint8) for name in ("layout", "data_rows", "linkage", "packet_count")] + [
        (name, c.c_uint16) for name in ("primary_length", "secondary_offset", "packet_bytes_length", "reserved")] + [
        ("packets", _DataBarPacketSpan * barry._DATABAR_MAX_PACKETS),
        ("packet_bytes", c.c_uint8 * barry._DATABAR_MAX_PACKET_BYTES)]


class _DotCodeECI(c.Structure):
    _fields_ = [(name, c.c_uint32) for name in ("offset", "assignment")]


class _DotCodeInfo(c.Structure):
    _fields_ = [("payload", c.c_uint8 * barry._DOTCODE_MAX_BYTES),
                ("macro_format", c.c_uint8 * 2)] + [
        (name, c.c_uint32) for name in (
            "payload_length", "has_text", "rows", "columns", "mask", "corrected_codewords",
            "gs1", "reader_programming", "sequence_index", "sequence_count", "eci_count")] + [
        ("eci_controls", _DotCodeECI * barry._DOTCODE_MAX_ECI)]


class _EanUpcInfo(c.Structure):
    _fields_ = [("subtype", c.c_uint8), ("supplement_length", c.c_uint8)]


class _ItfInfo(c.Structure):
    _fields_ = [("subtype", c.c_uint8)]


class _HanXinECI(c.Structure):
    _fields_ = [("offset", c.c_uint16), ("assignment", c.c_uint32)]


class _HanXinInfo(c.Structure):
    _fields_ = [("payload", c.c_uint8 * barry._HAN_XIN_MAX_BYTES)] + [
        (name, c.c_uint32) for name in (
            "payload_length", "has_text", "version", "level", "mask", "corrected_codewords",
            "gs1", "eci_count")] + [("eci_controls", _HanXinECI * barry._HAN_XIN_MAX_ECI)]


class _FormatInfo(c.Union):
    _fields_ = [("pdf417_info", _Pdf417Info), ("aztec_info", _AztecInfo),
                ("maxicode_info", _MaxiCodeInfo), ("data_bar_info", _DataBarInfo),
                ("dotcode_info", _DotCodeInfo), ("ean_upc_info", _EanUpcInfo), ("itf_info", _ItfInfo),
                ("han_xin_info", _HanXinInfo)]


class _Record(c.Structure):
    """Reusable native output slot; never expose its borrowed ctypes views."""
    _anonymous_ = ("format_info",)
    _fields_ = [("text", c.c_char * (barry._HAN_XIN_MAX_TEXT + 1)), ("text_length", c.c_uint32),
                ("symbology", c.c_uint32),
                ("left", c.c_uint32), ("top", c.c_uint32),
                ("right", c.c_uint32), ("bottom", c.c_uint32),
                ("corners", c.c_double * 8), ("votes", c.c_uint32),
                ("scanlines", c.c_uint32), ("fit_error", c.c_double),
                ("qr_info", _QRInfo), ("dm_payload", c.c_uint8 * 4096),
                ("dm_payload_length", c.c_uint32), ("dm_info", _DataMatrixInfo),
                ("format_info", _FormatInfo)]


class _ExecutionInfo(c.Structure):
    """Caller-inclusive execution counters copied from one native operation."""
    _fields_ = [(name, c.c_uint32) for name in (
        "available_cpus", "participant_limit", "pool_helpers",
        "participants_used", "peak_participants")]


def _execution_info(record):
    """Reject inconsistent allocation counters before constructing an independent value."""
    available, limit, helpers, used, peak = (
        getattr(record, name) for name, _ in _ExecutionInfo._fields_)
    if not (1 <= limit <= available and helpers < available
            and 0 <= peak <= used <= limit and (used == 0) == (peak == 0)):
        raise RuntimeError("invalid native execution metadata")
    return barry.ExecutionInfo(available, limit, helpers, used, peak)


class _RegionRecord(c.Structure):
    """ABI candidate slot with clipped bounds and an unclipped quadrilateral."""
    _fields_ = [("left", c.c_uint32), ("top", c.c_uint32),
                ("right", c.c_uint32), ("bottom", c.c_uint32),
                ("corners", c.c_double * 8)]


class _SymbologySelection(c.Structure):
    """Exact ten-word native aggregate, passed by value in all image calls."""
    _fields_ = [(name, c.c_uint32) for name in (
        "enabled", "ean_upc_subtypes", "supplement_policy", "itf_subtypes")] + [
        ("itf_min_length", c.c_int32), ("itf_max_length", c.c_int32)] + [
        (name, c.c_uint32) for name in ("qr_subtypes", "pdf417_subtypes", "databar_subtypes",
                                        "databar_read_linked_component")]


_SYMBOLS = ("barry_scanner_new", "barry_scanner_free", "barry_scan_gray",
            "barry_find_regions_gray", "barry_decode_regions_gray",
            "barry_clock_now", "barry_scanner_execution_info")
_SYMBOLOGIES = {wire_id: name for name, wire_id in barry._SYMBOLOGY_IDS.items()}
_SUPPORTED_MASK = sum(1 << (wire_id - 1) for wire_id in _SYMBOLOGIES)
_DEFAULT_SELECTION = barry.SymbologySelection(barry.SUPPORTED_SYMBOLOGIES)
_ABI_VERSION = 16
_OPTIONS_CONTRACT_VERSION = 6
_QR_LEVELS = ("L", "M", "Q", "H", "DETECTION_ONLY")
# Indexed by observed layout ID minus one, not by physical subtype ID.
_DATABAR_LAYOUT_SUBTYPE_MASKS = (3, 4, 8, 16, 32, 64, 12)
_REMEDY = ("install the matching Barry native product for this process and select its shared library "
           "with path= or BARRY_NATIVE_LIBRARY")


_RESOURCE_LIFETIME = ExitStack()


@dataclass(frozen=True, slots=True)
class BackendInfo:
    """Identity observed from a loaded library, without allocating a scanner."""

    path: Path
    platform_key: str
    abi_version: int
    options_contract: int
    capability_mask: int


def platform_key(system: str | None = None, machine: str | None = None,
                 pointer_bits: int | None = None) -> str:
    """Return the 64-bit process platform key, not the physical host identity.

    Optional overrides describe a process for selection/testing. Unsupported
    systems, architectures and pointer widths raise RuntimeError.
    """
    system = sys.platform if system is None else system
    if machine is None:
        if system in ("win32", "windows"):
            # platform.machine()/host environment can describe ARM64 hardware
            # while this interpreter is an emulated x86_64 process.
            machine = {"win-amd64": "x86_64", "win-arm64": "arm64",
                       "win32": "x86"}.get(sysconfig.get_platform().lower(), "")
        elif system == "linux" and getattr(sys.implementation, "_multiarch", ""):
            machine = sys.implementation._multiarch.split("-", 1)[0]
        else:
            machine = platform.machine()
    pointer_bits = c.sizeof(c.c_void_p) * 8 if pointer_bits is None else pointer_bits
    systems = {"darwin": "macos", "linux": "linux", "win32": "windows",
               "macos": "macos", "windows": "windows", "android": "android"}
    architectures = {"x86_64": "x86_64", "amd64": "x86_64",
                     "arm64": "arm64", "aarch64": "arm64"}
    os_name = systems.get(system.lower())
    architecture = architectures.get(machine.lower())
    if pointer_bits != 64 or os_name is None or architecture is None:
        identity = f"{system}/{machine}/{pointer_bits}-bit"
        raise BackendError(f"Unsupported Barry process platform: {identity}; use a supported 64-bit interpreter",
                           operation="platform_key", code="unsupported_platform", field="platform_key",
                           expected="supported 64-bit process", observed=identity, platform_key=identity)
    if os_name == "android" or (system == "linux" and hasattr(sys, "getandroidapilevel")):
        return f"android-{architecture}"
    return f"{os_name}-{architecture}"


def library_path() -> Path:
    """Resolve a process-compatible packaged library or project-local release.

    BARRY_NATIVE_LIBRARY explicitly overrides discovery and is returned even
    if absent; loading performs the existence/ABI checks. No parent-workspace
    search or automatic build/download occurs.
    """
    if explicit := os.environ.get("BARRY_NATIVE_LIBRARY"):
        return Path(explicit).expanduser().resolve()
    return _discover(platform_key())


def _discover(key: str) -> Path:
    name = ("libbarry.dylib" if key.startswith("macos-") else
            "barry.dll" if key.startswith("windows-") else "libbarry.so")
    # Wheels and zip importers may need materializing a package resource. Keep
    # its extraction alive for the entire process, including scanner teardown.
    for package, directory in (("barry", "_native"), ("barry_gui", "native")):
        try:
            resource = resources.files(package).joinpath(directory, key, name)
            if resource.is_file():
                return _RESOURCE_LIFETIME.enter_context(resources.as_file(resource))
        except (ModuleNotFoundError, FileNotFoundError):
            pass
    executable = Path(sys.executable).resolve()
    module = Path(__file__).resolve()
    root = module.parents[2]
    if len(module.parents) > 4:
        checkout = module.parents[4]
        if (module == (checkout / "src/python/src/barry/native.py").resolve()
                and (checkout / "pyproject.toml").is_file()):
            root = checkout
    candidates = [
        executable.parent.parent / "Resources" / "native" / key / name,
        Path(getattr(sys, "_MEIPASS", executable.parent)) / "barry_gui" / "native" / key / name,
        root / "dist" / "native" / key / name,
    ]
    return next((path for path in candidates if path.is_file()), candidates[2])


def _load_library(path: str | Path | None, *, operation: str) -> tuple[c.CDLL, BackendInfo]:
    """Probe each contract once, in ABI order, without constructing an owner."""
    selected = path if path is not None else os.environ.get("BARRY_NATIVE_LIBRARY") or None
    try:
        artifact = Path(selected) if selected is not None else None
    except TypeError as error:
        raise RequestTypeError("library path must be a string or path", operation=operation,
                               field="path", expected="str or Path") from error
    try:
        key = platform_key()
    except BackendError as error:
        raise BackendError(str(error), operation=operation, code=error.code, field=error.field,
                           expected=error.expected, observed=error.observed,
                           path=artifact.absolute() if artifact is not None else None,
                           platform_key=error.platform_key) from error
    try:
        if artifact is None:
            artifact = _discover(key)
        artifact = artifact.expanduser().resolve()
        exists = artifact.is_file()
    except (OSError, RuntimeError, ValueError) as error:
        raise BackendError(f"Cannot resolve Rust backend: {artifact} ({key}): {error}; {_REMEDY}",
                           operation=operation, code="load_failed", field="path",
                           expected="accessible shared library", path=artifact.absolute() if artifact else None,
                           platform_key=key) from error

    def failure(code: str, message: str, field: str, expected: object, observed: object = None) -> BackendError:
        return BackendError(f"{message}; {artifact} ({key}); {_REMEDY}", operation=operation,
                            code=code, field=field, expected=expected, observed=observed,
                            path=artifact, platform_key=key)

    if not exists:
        raise failure("not_found", "Rust backend unavailable", "path", "existing shared library")
    try:
        library = c.CDLL(str(artifact))
    except OSError as error:
        raise failure("load_failed", f"Rust backend could not be loaded: {error}", "path",
                      "loadable shared library") from error

    def probe(symbol: str, field: str, code: str, label: str, expected: int) -> int:
        function = getattr(library, symbol)
        function.argtypes = []
        function.restype = c.c_uint32
        observed: int = function()
        if observed != expected:
            raise failure(code, f"Rust backend requires {label} {expected}, found {observed}",
                          field, expected, observed)
        return observed

    try:
        abi = probe("barry_abi_version", "abi_version", "abi_mismatch", "C ABI", _ABI_VERSION)
        options = probe("barry_options_contract_version", "options_contract", "options_mismatch",
                        "options contract", _OPTIONS_CONTRACT_VERSION)
        mask = probe("barry_supported_symbologies", "capability_mask", "capability_mismatch",
                     "the thirteen-family C capability mask", _SUPPORTED_MASK)
        for symbol in _SYMBOLS:
            getattr(library, symbol)
        library.barry_barcode_data_bar.argtypes = [c.POINTER(_Record)]
        library.barry_barcode_data_bar.restype = c.POINTER(_DataBarInfo)
        library.barry_barcode_dotcode.argtypes = [c.POINTER(_Record)]
        library.barry_barcode_dotcode.restype = c.POINTER(_DotCodeInfo)
        library.barry_barcode_ean_upc.argtypes = [c.POINTER(_Record)]
        library.barry_barcode_ean_upc.restype = c.POINTER(_EanUpcInfo)
        library.barry_barcode_itf.argtypes = [c.POINTER(_Record)]
        library.barry_barcode_itf.restype = c.POINTER(_ItfInfo)
        library.barry_barcode_han_xin.argtypes = [c.POINTER(_Record)]
        library.barry_barcode_han_xin.restype = c.POINTER(_HanXinInfo)
    except AttributeError as error:
        raise failure("missing_export", f"Rust backend requires C ABI {_ABI_VERSION} and all selected-pipeline "
                      f"exports: {error}", "export", error.name) from error
    return library, BackendInfo(artifact, key, abi, options, mask)


def inspect_backend(path: str | Path | None = None) -> BackendInfo:
    """Check the same artifact and exports as NativeScanner, without creating an owner.

    An explicit path takes precedence over BARRY_NATIVE_LIBRARY and discovery.
    A selected but unusable artifact raises BackendError; there is no fallback.
    """
    return _load_library(path, operation="inspect_backend")[1]


@contextmanager
def _reading_response(operation: str) -> Iterator[None]:
    """A rejected output record is a backend fault, never a bad caller request."""
    try:
        yield
    except (ValueError, RuntimeError, ArithmeticError, LookupError, TypeError) as error:
        raise BackendResponseError(str(error), operation=operation) from error


def _geometry(record, width, height):
    """Check canonical convex corners and exact floor/ceil clipped pixel bounds."""
    corners = tuple(record.corners)
    try:
        if tuple(canonical_corners(corners)) != corners:
            raise ValueError
    except (ValueError, OverflowError) as error:
        raise RuntimeError("invalid native region geometry") from error
    bounds = (record.left, record.top, record.right, record.bottom)
    expected = (max(0, min(width, math.floor(min(corners[::2])))),
                max(0, min(height, math.floor(min(corners[1::2])))),
                max(0, min(width, math.ceil(max(corners[::2])))),
                max(0, min(height, math.ceil(max(corners[1::2])))))
    if bounds != expected or not (0 <= bounds[0] < bounds[2] <= width
                                  and 0 <= bounds[1] < bounds[3] <= height):
        raise RuntimeError("invalid native region geometry")
    return corners


def _qr_info(record, selection):
    """Validate QR evidence (including subtype admission) before owning metadata."""
    qr = record.qr_info
    if record.symbology != 10:
        if tuple(getattr(qr, name) for name, _ in _QRInfo._fields_) != (0, -1, -1, 0, 0, -1, -1, 0, -1, 0):
            raise RuntimeError("invalid native absent QR metadata")
        return None
    if not (1 <= qr.subtype <= len(barry.QR_SUBTYPES) and 0 <= qr.level < len(_QR_LEVELS)):
        raise RuntimeError("invalid native QR metadata")
    try:
        info = barry.QRInfo(qr.version, _QR_LEVELS[qr.level], qr.mask, qr.corrected_codewords,
            qr.fnc1, qr.application_indicator, qr.sequence_index, qr.sequence_count, qr.sequence_parity,
            barry.QR_SUBTYPES[qr.subtype - 1])
    except ValueError as error:
        raise RuntimeError("invalid native QR metadata") from error
    if not selection.qr_subtypes & (1 << (qr.subtype - 1)):
        raise RuntimeError("native QR barcode is outside the requested subtype")
    return info


_DM_SIZES = frozenset([(size, size) for size in
    (10, 12, 14, 16, 18, 20, 22, 24, 26, 32, 36, 40, 44, 48, 52, 64, 72, 80, 88, 96, 104, 120, 132, 144)]
    + [(8, 18), (8, 32), (12, 26), (12, 36), (16, 36), (16, 48)])


def _data_matrix_info(record):
    """Validate ECC200 layout, counted bytes, zero tails and header consistency."""
    dm = record.dm_info
    length = record.dm_payload_length
    metadata = tuple(getattr(dm, name) for name, _ in _DataMatrixInfo._fields_)
    if record.symbology != 11:
        if length != 0 or any(record.dm_payload) or metadata != (0, 0, 0, -1, 0, 0, 0, -1, 0, -1, 0, 0, -1):
            raise RuntimeError("invalid native absent Data Matrix metadata")
        return None
    if (length > 4096 or any(record.dm_payload[length:])
            or dm.has_text not in (0, 1) or dm.gs1 not in (0, 1)
            or dm.reader_programming not in (0, 1)
            or (dm.rows, dm.columns) not in _DM_SIZES
            or not -1 <= dm.eci <= 999999 or not 0 <= dm.corrected_codewords <= 2178
            or dm.macro not in (0, 5, 6) or dm.fnc1_position not in (0, 1, 2)
            or bool(dm.gs1) != (dm.fnc1_position == 1)
            or (not (66 <= dm.application_indicator <= 91 or 98 <= dm.application_indicator <= 123
                     or 130 <= dm.application_indicator <= 229) if dm.fnc1_position == 2
                else dm.application_indicator != -1)
            or not ((dm.sequence_count == 0 and dm.sequence_index == -1 and dm.sequence_file_id == -1)
                    or (2 <= dm.sequence_count <= 16 and 0 <= dm.sequence_index < dm.sequence_count
                        and 1 <= dm.sequence_file_id <= 64516))
            or (not dm.has_text and record.text_length != 0)):
        raise RuntimeError("invalid native Data Matrix metadata")
    return barry.DataMatrixInfo(bytes(record.dm_payload[:length]), bool(dm.has_text),
        dm.rows, dm.columns, dm.eci, bool(dm.gs1), dm.corrected_codewords, dm.macro,
        dm.sequence_index, dm.sequence_count, dm.sequence_file_id, bool(dm.reader_programming),
        dm.fnc1_position, dm.application_indicator)


_MICROPDF417_LAYOUTS = frozenset((
    (11, 1, 7), (14, 1, 7), (17, 1, 7), (20, 1, 8), (24, 1, 8), (28, 1, 8),
    (8, 2, 8), (11, 2, 9), (14, 2, 9), (17, 2, 10), (20, 2, 11),
    (23, 2, 13), (26, 2, 15), (6, 3, 12), (8, 3, 14), (10, 3, 16),
    (12, 3, 18), (15, 3, 21), (20, 3, 26), (26, 3, 32), (32, 3, 38),
    (38, 3, 44), (44, 3, 50), (4, 4, 8), (6, 4, 12), (8, 4, 14),
    (10, 4, 16), (12, 4, 18), (15, 4, 21), (20, 4, 26), (26, 4, 32),
    (32, 4, 38), (38, 4, 44), (44, 4, 50)))


def _pdf417_info(record):
    """Validate PDF layout and all counted tails, then own payload and headers.

    Text is checked against byte segments using supported declared ECIs; binary
    payloads remain bytes. Macro triplets retain leading zeroes rather than
    being parsed as a numeric file identifier.
    """
    if record.symbology in (14, 15, 16, 17, 18, 19, 20):
        return None
    pdf = record.pdf417_info
    length, count = pdf.payload_length, pdf.eci_control_count
    file_length, optional_count = pdf.macro_file_id_length, pdf.macro_optional_count
    file_id = c.string_at(c.addressof(pdf) + _Pdf417Info.macro_file_id.offset, 2785)
    scalars = tuple(getattr(pdf, name) for name, _ in _Pdf417Info._fields_[:9])
    if record.symbology != 12:
        if (scalars != (0, 0, 0, 0, -1, 0, 0, -1, 0)
                or length or count or file_length or optional_count
                or pdf.macro_segment_index != -1 or pdf.macro_last_segment
                or any(pdf.payload) or any(file_id) or any(pdf.macro_optional_fields)
                or any(item.offset or item.control or item.assignment for item in pdf.eci_controls)):
            raise RuntimeError("invalid native absent PDF417 metadata")
        return None
    if (length > 4096 or count > 928 or file_length > 2784 or optional_count > 928
            or any(pdf.payload[length:]) or any(file_id[file_length:])
            or any(pdf.macro_optional_fields[optional_count:])
            or any(item.offset or item.control or item.assignment for item in pdf.eci_controls[count:])
            or pdf.has_text not in (0, 1) or pdf.reader_initialization not in (0, 1)
            or pdf.macro_last_segment not in (0, 1)
            or (not pdf.has_text and record.text_length != 0)
            or not 0 <= pdf.corrected_codewords <= pdf.error_correction_codewords):
        raise RuntimeError("invalid native PDF417 metadata")
    if pdf.variant == 3:
        valid_layout = (pdf.error_correction_level == -1
                        and (pdf.rows, pdf.columns, pdf.error_correction_codewords) in _MICROPDF417_LAYOUTS)
    else:
        total = pdf.rows * pdf.columns
        valid_layout = (pdf.variant in (1, 2) and 3 <= pdf.rows <= 90 and 1 <= pdf.columns <= 30
                        and 0 <= pdf.error_correction_level <= 8
                        and pdf.error_correction_codewords == 1 << (pdf.error_correction_level + 1)
                        and pdf.error_correction_codewords + 2 <= total <= 928)
    if not valid_layout:
        raise RuntimeError("invalid native PDF417 layout")
    controls = []
    last_offset, charset = 0, -1
    for item in pdf.eci_controls[:count]:
        assignment_valid = (
            item.control == 927 and item.assignment <= 899
            or item.control == 926 and 900 <= item.assignment <= 810899
            or item.control == 925 and 810900 <= item.assignment <= 811799)
        if not assignment_valid or not last_offset <= item.offset <= length:
            raise RuntimeError("invalid native PDF417 ECI metadata")
        controls.append(barry.Pdf417ECI(item.offset, item.control, item.assignment))
        last_offset = item.offset
        if item.control == 927:
            charset = item.assignment
    if pdf.eci != charset:
        raise RuntimeError("invalid native PDF417 ECI metadata")
    payload = bytes(pdf.payload[:length])
    if pdf.has_text:
        offset, charset, segments = 0, -1, []
        codecs = {-1: "ascii", 3: "iso-8859-1", 26: "utf-8"}
        try:
            for item in controls:
                segments.append(payload[offset:item.offset].decode(codecs[charset]))
                if item.control != 927 or item.assignment not in codecs:
                    raise ValueError("unsupported text interpretation")
                offset, charset = item.offset, item.assignment
            segments.append(payload[offset:].decode(codecs[charset]))
            text = c.string_at(c.addressof(record) + _Record.text.offset, record.text_length).decode("utf-8")
            if text != "".join(segments):
                raise ValueError("text differs from counted payload")
        except (KeyError, ValueError) as error:
            raise RuntimeError("invalid native PDF417 text metadata") from error
    macro = None
    if pdf.macro_segment_index == -1:
        if file_length or optional_count or pdf.macro_last_segment:
            raise RuntimeError("invalid native absent PDF417 Macro metadata")
    elif (not 0 <= pdf.macro_segment_index <= 99998 or file_length == 0 or file_length % 3
            or any(value < 48 or value > 57 for value in file_id[:file_length])
            or any(file_id[index] > 56 for index in range(0, file_length, 3))
            or any(value > 928 for value in pdf.macro_optional_fields[:optional_count])):
        raise RuntimeError("invalid native PDF417 Macro metadata")
    else:
        macro = barry.Pdf417MacroInfo(pdf.macro_segment_index, file_id[:file_length].decode("ascii"),
            bool(pdf.macro_last_segment), tuple(pdf.macro_optional_fields[:optional_count]))
    return barry.Pdf417Info(payload, bool(pdf.has_text),
        ("full", "compact", "micro")[pdf.variant - 1], pdf.rows, pdf.columns,
        None if pdf.error_correction_level == -1 else pdf.error_correction_level,
        pdf.error_correction_codewords, pdf.corrected_codewords,
        None if pdf.eci == -1 else pdf.eci, tuple(controls), bool(pdf.reader_initialization), macro)


def _aztec_info(record, text):
    """Validate the active Aztec arm before creating detached byte and ECI snapshots."""
    if record.symbology != 14:
        return None
    a = record.aztec_info
    length, id_length, count = a.payload_length, a.sequence_id_length, a.eci_count
    end = length + id_length
    if (end > 8192 or count > 1664 or a.has_text not in (0, 1) or a.compact not in (0, 1)
            or a.gs1 not in (0, 1) or a.reader_initialization not in (0, 1)
            or not 1 <= a.layers <= (4 if a.compact else 32)
            or (not a.has_text and text)
            or not ((a.sequence_index == -1 and a.sequence_count == 0 and not id_length)
                    or (2 <= a.sequence_count <= 26 and 0 <= a.sequence_index < a.sequence_count))
            or any(a.payload[end:])
            or any(item.offset or item.assignment for item in a.eci_controls[count:])):
        raise RuntimeError("invalid native Aztec metadata")
    layers = a.layers
    word_bits = 6 if layers <= 2 else 8 if layers <= 8 else 10 if layers <= 22 else 12
    words = ((88 if a.compact else 112) + 16 * layers) * layers // word_bits
    parity = words - a.data_codewords
    if (not 1 <= a.data_codewords <= (64 if a.compact else 2048) or parity < 3
            or a.corrected_codewords > parity or a.mode_corrected_codewords > (5 if a.compact else 6)
            or (a.reader_initialization and (layers > (1 if a.compact else 22)
                or a.data_codewords + (32 if a.compact else 1024) <= words))):
        raise RuntimeError("invalid native Aztec layout")
    controls = []
    last = 0
    for item in a.eci_controls[:count]:
        if not last <= item.offset <= length or item.assignment > 999999:
            raise RuntimeError("invalid native Aztec ECI metadata")
        controls.append((item.offset, item.assignment))
        last = item.offset
    payload = bytes(a.payload[:length])
    if a.has_text:
        codecs = {None: "ascii", 3: "iso-8859-1", 26: "utf-8"}
        offset, assignment, parts = 0, None, []
        try:
            for boundary, next_assignment in controls:
                parts.append(payload[offset:boundary].decode(codecs[assignment]))
                offset, assignment = boundary, next_assignment
            parts.append(payload[offset:].decode(codecs[assignment]))
            if "".join(parts) != text:
                raise ValueError("text differs from counted payload")
        except (KeyError, ValueError) as error:
            raise RuntimeError("invalid native Aztec text metadata") from error
    return barry.AztecInfo(payload, bool(a.has_text), bool(a.compact), layers, a.data_codewords,
        a.corrected_codewords, a.mode_corrected_codewords, tuple(controls), bool(a.gs1),
        bool(a.reader_initialization), a.sequence_index, a.sequence_count,
        bytes(a.payload[length:end]))


def _maxicode_info(record, text):
    """Validate the active MaxiCode arm and own its counted bytes and controls."""
    if record.symbology != 15:
        return None
    info = record.maxicode_info
    length, count, mode = info.payload_length, info.eci_count, info.mode
    postal_length = info.postal_code_length
    if (length > _MAXICODE_CAPACITY or count > _MAXICODE_CAPACITY
            or info.has_text not in (0, 1) or not 2 <= mode <= 6
            or info.primary_corrected_codewords > 10
            or info.secondary_corrected_codewords > (56 if mode == 5 else 40)
            or not ((info.sequence_index == -1 and info.sequence_count == 0)
                    or (2 <= info.sequence_count <= 8 and 0 <= info.sequence_index < info.sequence_count))
            or not (1 <= postal_length <= 9 if mode == 2 else postal_length == (6 if mode == 3 else 0))):
        raise RuntimeError("invalid native MaxiCode metadata")
    if (any(info.payload[index] for index in range(length, _MAXICODE_CAPACITY))
            or any(info.postal_code[index] for index in range(postal_length, 9))):
        raise RuntimeError("invalid native MaxiCode padding")

    postal_code = country_code = service_class = None
    if mode in (2, 3):
        postal = bytes(info.postal_code[:postal_length])
        country, service = bytes(info.country_code), bytes(info.service_class)
        valid_postal = (postal.isdigit() if mode == 2 else
                        all(value == 32 or 34 <= value <= 58 or 65 <= value <= 90 for value in postal))
        if not (valid_postal and country.isdigit() and service.isdigit()):
            raise RuntimeError("invalid native MaxiCode carrier metadata")
        postal_code, country_code, service_class = (
            value.decode("ascii") for value in (postal, country, service))
    elif any(info.country_code) or any(info.service_class):
        raise RuntimeError("invalid native absent MaxiCode carrier metadata")

    controls = []
    last = 0
    for index in range(_MAXICODE_CAPACITY):
        item = info.eci_controls[index]
        if index >= count:
            if item.offset or item.assignment:
                raise RuntimeError("invalid native MaxiCode ECI padding")
        else:
            if not last <= item.offset <= length or item.assignment > 999999:
                raise RuntimeError("invalid native MaxiCode ECI metadata")
            controls.append((item.offset, item.assignment))
            last = item.offset
    payload = bytes(info.payload[:length])
    codecs = {3: "iso-8859-1", 26: "utf-8"}
    offset, assignment, parts = 0, 3, []
    try:
        for boundary, next_assignment in controls:
            parts.append(payload[offset:boundary].decode(codecs[assignment]))
            offset, assignment = boundary, next_assignment
        parts.append(payload[offset:].decode(codecs[assignment]))
    except (KeyError, UnicodeDecodeError):
        interpreted = None
    else:
        interpreted = "".join(parts)
    if (info.has_text != (interpreted is not None)
            or text != (interpreted if interpreted is not None else "")):
        raise RuntimeError("invalid native MaxiCode text metadata")
    return barry.MaxiCodeInfo(payload, bool(info.has_text), mode, postal_code, country_code,
        service_class, info.primary_corrected_codewords, info.secondary_corrected_codewords,
        tuple(controls), info.sequence_index, info.sequence_count)


def _data_bar_info(record, checked_accessor):
    """Snapshot only the live, validated arm; never interpret foreign union bytes."""
    pointer = checked_accessor(c.byref(record))
    if not pointer:
        raise RuntimeError("invalid native DataBar metadata")
    info = pointer.contents
    base = c.addressof(info) + _DataBarInfo.packet_bytes.offset
    packets = tuple(
        barry.DataBarPacket(barry._DATABAR_PACKET_IDS[span.identifier - 1],
                            c.string_at(base + span.offset, span.length))
        for span in info.packets[:info.packet_count])
    return barry.DataBarInfo(barry._DATABAR_LAYOUTS[info.layout - 1], info.data_rows,
        barry._DATABAR_LINKAGES[info.linkage], info.primary_length, info.secondary_offset or None, packets)


def _dotcode_info(record, checked_accessor):
    """Own counted bytes and controls only after native validation of the active arm."""
    pointer = checked_accessor(c.byref(record))
    if not pointer:
        raise RuntimeError("invalid native DotCode metadata")
    info = pointer.contents
    base = c.addressof(info) + _DotCodeInfo.payload.offset
    payload = c.string_at(base, info.payload_length)
    macro = bytes(info.macro_format)
    controls = tuple((item.offset, item.assignment) for item in info.eci_controls[:info.eci_count])
    return barry.DotCodeInfo(payload, bool(info.has_text), info.rows, info.columns, info.mask,
        info.corrected_codewords, bool(info.gs1), bool(info.reader_programming),
        macro.decode("ascii") if macro != b"\0\0" else None, controls,
        info.sequence_index or None, info.sequence_count or None)


def _han_xin_info(record, checked_accessor):
    """Check the tagged arm before copying its counted banks."""
    pointer = checked_accessor(c.byref(record))
    if not pointer:
        raise RuntimeError("invalid native Han Xin metadata")
    info = pointer.contents
    payload = c.string_at(c.addressof(info) + _HanXinInfo.payload.offset, info.payload_length)
    controls = tuple((item.offset, item.assignment) for item in info.eci_controls[:info.eci_count])
    return barry.HanXinInfo(payload, bool(info.has_text), info.version, info.level, info.mask,
                           info.corrected_codewords, bool(info.gs1), controls)


def _ean_upc_info(record, text, checked_accessor):
    """Copy the counted suffix only after validating the live retail arm."""
    pointer = checked_accessor(c.byref(record))
    if not pointer:
        raise RuntimeError("invalid native EAN/UPC metadata")
    info = pointer.contents
    if not 1 <= info.subtype <= len(barry.EAN_UPC_SUBTYPES):
        raise RuntimeError("invalid native EAN/UPC subtype")
    subtype = barry.EAN_UPC_SUBTYPES[info.subtype - 1]
    suffix_length = info.supplement_length
    if not barry._valid_retail_text(subtype, suffix_length, text):
        raise RuntimeError("invalid native EAN/UPC counted text")
    return barry.EanUpcInfo(subtype, text[-suffix_length:] if suffix_length else None)


def _itf_info(record, text, checked_accessor, selection):
    """Own only the checked active arm and verify complete digits against the request."""
    pointer = checked_accessor(c.byref(record))
    if not pointer:
        raise RuntimeError("invalid native ITF metadata")
    subtype_id = pointer.contents.subtype
    if not 1 <= subtype_id <= len(barry.ITF_SUBTYPES):
        raise RuntimeError("invalid native ITF subtype")
    subtype = barry.ITF_SUBTYPES[subtype_id - 1]
    if not barry._valid_itf_text(subtype, text):
        raise RuntimeError("invalid native ITF counted text")
    if (not selection.itf_subtypes & (1 << (subtype_id - 1))
            or len(text) < selection.itf_min_length
            or (selection.itf_max_length != -1 and len(text) > selection.itf_max_length)):
        raise RuntimeError("native ITF barcode is outside the requested subtype or digit bounds")
    return barry.ItfInfo(subtype)


def _subtype_mask(selected, supported):
    return sum(1 << index for index, name in enumerate(supported) if name in selected)


def _native_selection(selection, *, operation="scan_gray"):
    """Validate before FFI, preserving nested options even when their family is off."""
    barry._validate_selection(selection, operation=operation)
    if selection is None:
        selection = _DEFAULT_SELECTION
    enabled = sum(1 << (barry._SYMBOLOGY_IDS[name] - 1) for name in selection.enabled)
    retail = selection.ean_upc
    itf = selection.itf
    return _SymbologySelection(
        enabled, _subtype_mask(retail.subtypes, barry.EAN_UPC_SUBTYPES),
        barry.SUPPLEMENT_POLICIES.index(retail.supplement), _subtype_mask(itf.subtypes, barry.ITF_SUBTYPES),
        itf.min_length or 0, -1 if itf.max_length is None else itf.max_length,
        _subtype_mask(selection.qr_subtypes, barry.QR_SUBTYPES),
        _subtype_mask(selection.pdf417_subtypes, barry.PDF417_SUBTYPES),
        _subtype_mask(selection.databar_subtypes, barry.DATABAR_SUBTYPES),
        int(selection.databar_read_linked_component))


class NativeScanner:
    """Persistent synchronous native owner with fixed scratch and independent results.

    Confine each instance to one calling thread and never overlap operations,
    queries or close: its reusable buffers and handle are not synchronized here.
    Use separate scanners for concurrent callers. Owners register with one
    process-wide persistent helper pool; close unregisters this owner without
    invalidating other owners. The last owner retires the pool. Returned
    immutable snapshots do not borrow scratch and survive another call or close.

    Images are immutable 8-bit grayscale bytes borrowed only during the call.
    Stride counts bytes between row starts; final-row padding is optional.
    Coordinates refer to these supplied pixels, with no EXIF transformation.
    """

    def __init__(self, path: str | Path | None = None, *, max_participants: int = 0) -> None:
        """Load ABI16/options6 and allocate a scanner, or raise RuntimeError.

        path explicitly selects a shared library; None uses library_path().
        max_participants is a built-in integer 0..4294967295: 0 selects Auto
        (min(2, available CPUs)); explicit limits include the caller and cannot
        exceed available CPUs. Invalid Python options raise ValueError.
        """
        self._handle = None
        self._invalidated = False
        barry._execution_options(max_participants, operation="NativeScanner")
        library, self._backend_info = _load_library(path, operation="NativeScanner")
        self._library = library
        self._supported_symbologies = frozenset(barry.SUPPORTED_SYMBOLOGIES)
        library.barry_scanner_new.argtypes = [c.c_uint32]
        library.barry_scanner_new.restype = c.c_void_p
        library.barry_scanner_free.argtypes = [c.c_void_p]
        library.barry_scanner_free.restype = None
        library.barry_clock_now.argtypes = []
        library.barry_clock_now.restype = c.c_double
        # Establish the native clock origin before any submission can be made.
        library.barry_clock_now()
        library.barry_scanner_execution_info.argtypes = [c.c_void_p, c.POINTER(_ExecutionInfo)]
        library.barry_scanner_execution_info.restype = c.c_int32
        image = [c.c_void_p, c.c_void_p, c.c_size_t, c.c_uint32, c.c_uint32, c.c_size_t]
        outputs = [c.POINTER(_Record), c.c_size_t, c.POINTER(c.c_size_t),
                   c.POINTER(c.c_uint8), c.POINTER(c.c_uint32),
                   c.POINTER(c.c_double), c.POINTER(c.c_double), c.POINTER(_ExecutionInfo)]
        options = [c.c_uint64, _SymbologySelection, c.c_double]
        library.barry_scan_gray.argtypes = image + options + [c.c_uint32] + outputs
        library.barry_scan_gray.restype = c.c_int32
        library.barry_find_regions_gray.argtypes = image + [
            *options, c.c_uint32, c.POINTER(_RegionRecord), c.c_size_t,
            c.POINTER(c.c_size_t), c.POINTER(c.c_uint8), c.POINTER(c.c_uint32),
            c.POINTER(c.c_double), c.POINTER(_ExecutionInfo)]
        library.barry_find_regions_gray.restype = c.c_int32
        library.barry_decode_regions_gray.argtypes = image + [
            c.POINTER(_RegionRecord), c.c_size_t, *options] + outputs
        library.barry_decode_regions_gray.restype = c.c_int32
        # One bounded allocation per buffer, outside every public call clock.
        self._records = (_Record * 128)()
        self._region_records = (_RegionRecord * 128)()
        self._input_regions = (_RegionRecord * 128)()
        self._handle = library.barry_scanner_new(max_participants)
        if not self._handle:
            raise BackendError("Rust scanner construction failed; max_participants must not exceed available "
                               f"CPUs; check worker resources ({self._backend_info.path}, "
                               f"{self._backend_info.platform_key})", operation="NativeScanner",
                               code="initialization_failed", path=self._backend_info.path,
                               platform_key=self._backend_info.platform_key)
        self._ready_at = time.perf_counter()

    def close(self) -> None:
        """Idempotently unregister this owner; the last owner retires helpers.

        Subsequent image operations and execution queries raise RuntimeError.
        Existing independent results remain valid. Prefer a with block over finalizers.
        """
        handle = getattr(self, "_handle", None)
        if handle:
            self._handle = None
            self._library.barry_scanner_free(handle)

    def __enter__(self) -> Self:
        """Return this owner for deterministic context-managed cleanup."""
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None,
                 traceback: TracebackType | None) -> None:
        """Close on normal or exceptional exit without suppressing exceptions."""
        self.close()

    def __del__(self) -> None:
        """Best-effort fallback cleanup; explicit close controls release timing."""
        self.close()

    def _open(self, operation: str) -> None:
        """Reject use after close before touching native state or scratch."""
        if self._handle is None:
            if self._invalidated:
                raise OwnerError("scanner handle invalidated", operation=operation, code="invalidated")
            raise OwnerError("scanner is closed", operation=operation, code="closed")

    @property
    def backend_info(self) -> BackendInfo:
        """The checked deployment identity, retained after close without reprobing."""
        return self._backend_info

    @property
    def execution_info(self) -> barry.ExecutionInfo:
        """Query actual initialized allocation/current metrics without image work."""
        self._open("execution_info")
        execution = _ExecutionInfo()
        status = self._library.barry_scanner_execution_info(self._handle, c.byref(execution))
        self._check_status(status, "execution_info")
        with _reading_response("execution_info"):
            return _execution_info(execution)

    @property
    def supported_symbologies(self) -> frozenset[barry.SymbologyName]:
        """The immutable formats actually supported by this C/Python deployment."""
        return self._supported_symbologies

    def _start(self, now: float, submitted_at: float | None, operation: str) -> float:
        self._open(operation)
        if submitted_at is None:
            return now
        if (type(submitted_at) not in (float, int)
                or not self._ready_at <= submitted_at <= now):
            raise RequestError("submitted_at requires a finite perf_counter sample from owner readiness "
                               "through call entry", operation=operation, field="submitted_at",
                               expected="owner readiness <= submitted_at <= call entry")
        return float(submitted_at)

    def _original_entry(self, started: float, operation: str) -> float:
        """Map perf_counter entry seconds onto the native monotonic clock.

        Subtract wrapper time already consumed instead of starting a fresh
        budget at the C boundary. Reject an unrepresentable native entry.
        """
        native_now = self._library.barry_clock_now()
        entry = native_now - (time.perf_counter() - started)
        if not math.isfinite(entry) or entry <= 0:
            raise BackendResponseError("native clock cannot represent the original Python entry",
                                       operation=operation, field="original_entry")
        return entry

    def _check_status(self, status: int, operation: str) -> None:
        if status == 0:
            return
        if status == 3:
            self._invalidated = True
            self.close()
            raise OwnerError("native operation failed; scanner handle invalidated",
                             operation=operation, code="invalidated")
        if status == 1:
            raise RequestError("native operation rejected arguments", operation=operation, code="invalid_argument")
        if status == 4:
            raise RequestError("native deployment does not support the requested symbology set",
                               operation=operation, code="unsupported_selection", field="symbologies")
        raise BackendResponseError(f"invalid native response: status={status}", operation=operation)

    def _response(self, operation, status, count, complete, stop, elapsed, capacity):
        self._check_status(status, operation)
        # Capacity was reserved before the call. Never grow and rescan.
        if (count.value > capacity or complete.value > 1 or stop.value > 3
                or bool(complete.value) != (stop.value == 0)
                or not math.isfinite(elapsed.value) or elapsed.value < 0):
            raise BackendResponseError(f"invalid native response: status={status}, count={count.value}",
                                       operation=operation)

    def _decoding_result(self, status, count, complete, stop, elapsed, localization,
                         capacity, width, height, started, budget_ms, execution, supplied, selection):
        """Validate ABI records and copy nested values before scratch can be reused.

        Python conversion stays inside the original call duration. A deadline
        reached during conversion marks the retained snapshot partial rather
        than restarting a budget or rescanning.
        """
        operation = "decode_regions_gray" if supplied else "scan_gray"
        self._response(operation, status, count, complete, stop, elapsed, capacity)
        with _reading_response(operation):
            return self._copy_decoding(count, complete, stop, elapsed, localization, width, height,
                                       started, budget_ms, execution, supplied, selection)

    def _copy_decoding(self, count, complete, stop, elapsed, localization, width, height,
                       started, budget_ms, execution, supplied, selection):
        if (not math.isfinite(localization.value) or localization.value < 0
                or localization.value > elapsed.value + 1e-6
                or (supplied and localization.value != 0)):
            raise RuntimeError("invalid native localization timing")
        records = []
        for index in range(count.value):
            record = self._records[index]
            symbology = _SYMBOLOGIES.get(record.symbology)
            if symbology is None:
                raise RuntimeError("invalid native barcode symbology")
            if not selection.enabled & (1 << (record.symbology - 1)):
                raise RuntimeError("native barcode has a symbology outside the request")
            length = record.text_length
            is_matrix = record.symbology in (10, 11, 12, 14, 15, 17, 20)
            han_xin_info = (_han_xin_info(record, self._library.barry_barcode_han_xin)
                            if symbology == "HAN_XIN" else None)
            text_capacity = (barry._DATABAR_MAX_TEXT if record.symbology == 16 else
                             2 * _MAXICODE_CAPACITY if record.symbology == 15 else
                             barry._DOTCODE_MAX_TEXT if record.symbology == 17 else
                             barry._HAN_XIN_MAX_TEXT if han_xin_info is not None else
                             8192 if is_matrix else 256)
            if length > text_capacity or (not is_matrix and length == 0):
                raise RuntimeError("invalid native barcode record")
            raw = c.string_at(c.addressof(record) + _Record.text.offset, barry._HAN_XIN_MAX_TEXT + 1)
            if (any(raw[length:])
                    or (record.votes != 1 or record.scanlines != 0 if is_matrix
                        else not 2 <= record.votes <= record.scanlines <= 21)
                    or not math.isfinite(record.fit_error) or record.fit_error < 0):
                raise RuntimeError("invalid native barcode record")
            try:
                text = raw[:length].decode("utf-8")
            except UnicodeDecodeError as error:
                raise RuntimeError("invalid native barcode UTF-8") from error
            if symbology == "CODE_128" and any(ord(value) > 255 for value in text):
                raise RuntimeError("invalid native Code128 text")
            if symbology == "CODE_39":
                valid_text = (1 <= length <= 64 and all(value in
                    "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-. $/+%" for value in text))
            elif symbology == "CODE_93":
                valid_text = 1 <= length <= 120 and text.isascii()
            else:
                valid_text = True
            if not valid_text:
                raise RuntimeError("invalid native barcode text")
            qr_info = _qr_info(record, selection)
            data_matrix_info = _data_matrix_info(record)
            pdf417_info = _pdf417_info(record)
            if pdf417_info is not None:
                subtype_bit = 1 << barry.PDF417_SUBTYPES.index(pdf417_info.subtype)
                if not selection.pdf417_subtypes & subtype_bit:
                    raise RuntimeError("native PDF417 barcode is outside the requested subtype")
            aztec_info = _aztec_info(record, text)
            maxicode_info = _maxicode_info(record, text)
            data_bar_info = (_data_bar_info(record, self._library.barry_barcode_data_bar)
                             if record.symbology == 16 else None)
            if data_bar_info is not None:
                compatible = _DATABAR_LAYOUT_SUBTYPE_MASKS[barry._DATABAR_LAYOUTS.index(data_bar_info.layout)]
                if not selection.databar_subtypes & compatible:
                    raise RuntimeError("native DataBar barcode is outside the requested subtype")
                if not selection.databar_read_linked_component and data_bar_info.linkage in ("CC_A", "CC_B"):
                    raise RuntimeError("native DataBar barcode includes a linked component that was disabled")
            dotcode_info = (_dotcode_info(record, self._library.barry_barcode_dotcode)
                            if record.symbology == 17 else None)
            ean_upc_info = (_ean_upc_info(record, text, self._library.barry_barcode_ean_upc)
                            if symbology == "EAN_UPC" else None)
            if ean_upc_info is not None:
                subtype_bit = 1 << barry.EAN_UPC_SUBTYPES.index(ean_upc_info.subtype)
                suffix_length = len(ean_upc_info.supplement or "")
                allowed_lengths = ((0,), (0, 2, 5), (2,), (5,), (2, 5))[selection.supplement_policy]
                if not selection.ean_upc_subtypes & subtype_bit or suffix_length not in allowed_lengths:
                    raise RuntimeError("native EAN/UPC barcode is outside the requested subtype or supplement policy")
            itf_info = (_itf_info(record, text, self._library.barry_barcode_itf, selection)
                        if symbology == "ITF" else None)
            corners = _geometry(record, width, height)
            records.append(barry.DecodedBarcode(text, symbology,
                record.left, record.top, record.right, record.bottom, corners,
                record.votes, record.scanlines, record.fit_error, qr_info, data_matrix_info,
                pdf417_info, aztec_info, maxicode_info, data_bar_info, dotcode_info,
                ean_upc_info, itf_info, han_xin_info))
        result = barry.DecodingResult(tuple(records), bool(complete.value),
            barry._LOCALIZATION_STOPS[stop.value], 0.,
            0. if supplied else localization.value, _execution_info(execution))
        wall = (time.perf_counter() - started) * 1000
        if budget_ms is not None and wall >= budget_ms:
            object.__setattr__(result, "complete", False)
            object.__setattr__(result, "stop_reason", "deadline")
        object.__setattr__(result, "elapsed_ms", wall)
        return result

    def scan_gray(self, data: bytes, width: int, height: int, stride: int, *,
                  budget_ms: int | None = None, max_regions: int = 32,
                  symbologies: barry.SymbologySelection | None = None,
                  submitted_at: float | None = None) -> barry.DecodingResult:
        """Localize and decode grayscale pixels into an independent DecodingResult.

        width/height are 1..65535, with at most 100 million pixels. stride is
        at least width; len(data) must cover (height-1)*stride+width. Only bytes
        are accepted, kept alive without a frame copy for the synchronous call.
        budget_ms is None (unlimited) or 1..2**64-1 milliseconds measured from
        Python entry, including validation/conversion. Supply a same-process
        perf_counter() timestamp taken since owner readiness as submitted_at
        to include queue time even for unlimited work. This is not a hard
        realtime guarantee. max_regions is 1..128 (default 32). symbologies=None requests
        all families and subtypes, ignores retail supplements and does not
        restrict ITF digit counts. An explicit SymbologySelection can select
        no families or configure subtype options.
        Early stops retain partial results. Bad inputs raise ValueError/TypeError;
        ABI failures raise RuntimeError, and native poisoning closes the handle.
        """
        started = self._start(time.perf_counter(), submitted_at, "scan_gray")
        barry._decoding_options(budget_ms, max_regions, operation="scan_gray")
        selection = _native_selection(symbologies, operation="scan_gray")
        validate_gray(data, width, height, stride, operation="scan_gray")
        borrowed = c.c_char_p(data)  # Borrows immutable bytes; no frame copy.
        count, complete, stop = c.c_size_t(), c.c_uint8(), c.c_uint32()
        elapsed, localization, execution = c.c_double(), c.c_double(), _ExecutionInfo()
        entry = self._original_entry(started, "scan_gray")
        status = self._library.barry_scan_gray(
            self._handle, borrowed, bytes.__len__(data), width, height, stride,
            0 if budget_ms is None else budget_ms, selection, entry, max_regions,
            self._records, max_regions, c.byref(count), c.byref(complete),
            c.byref(stop), c.byref(elapsed), c.byref(localization), c.byref(execution))
        return self._decoding_result(status, count, complete, stop, elapsed, localization,
            max_regions, width, height, started, budget_ms, execution, False, selection)

    def decode_regions_gray(self, data: bytes, width: int, height: int, stride: int,
                            regions: list[barry.Region] | tuple[barry.Region, ...], *, budget_ms: int | None = None,
                            symbologies: barry.SymbologySelection | None = None,
                            submitted_at: float | None = None) -> barry.DecodingResult:
        """Decode at most 128 supplied Region quadrilaterals without localization.

        Image, duration, format and error contracts match scan_gray. regions
        must be a list/tuple of Region values with eight finite perimeter
        coordinates forming a strictly convex polygon of absolute area greater
        than 1e-9 square pixels. Either winding is accepted and canonicalized to
        clockwise, starting at the topmost then leftmost vertex; supplied bounds
        are ignored, not used as inference hints. Corners may lie outside the image.
        Empty regions yield no decodes. localization_ms is zero; outputs own
        their data independently of both supplied regions and native scratch.
        """
        started = self._start(time.perf_counter(), submitted_at, "decode_regions_gray")
        barry._decoding_options(budget_ms, 128, operation="decode_regions_gray")
        selection = _native_selection(symbologies, operation="decode_regions_gray")
        validate_gray(data, width, height, stride, operation="decode_regions_gray")
        quads = barry._decoding_regions(regions)
        for index, corners in enumerate(quads):
            for coordinate, value in enumerate(corners):
                self._input_regions[index].corners[coordinate] = value
        borrowed = c.c_char_p(data)
        count, complete, stop = c.c_size_t(), c.c_uint8(), c.c_uint32()
        elapsed, localization, execution = c.c_double(), c.c_double(), _ExecutionInfo()
        capacity = len(quads)
        entry = self._original_entry(started, "decode_regions_gray")
        status = self._library.barry_decode_regions_gray(
            self._handle, borrowed, bytes.__len__(data), width, height, stride,
            self._input_regions if capacity else None, capacity,
            0 if budget_ms is None else budget_ms, selection, entry,
            self._records if capacity else None, capacity, c.byref(count), c.byref(complete),
            c.byref(stop), c.byref(elapsed), c.byref(localization), c.byref(execution))
        return self._decoding_result(status, count, complete, stop, elapsed, localization,
            capacity, width, height, started, budget_ms, execution, True, selection)

    def find_regions_gray(self, data: bytes, width: int, height: int, stride: int, *,
                          budget_ms: int | None = None, max_regions: int = 32,
                          symbologies: barry.SymbologySelection | None = None,
                          submitted_at: float | None = None) -> barry.LocalizationResult:
        """Return candidate geometry without asserting payload or barcode truth.

        Image, budget_ms, max_regions, symbologies and errors follow scan_gray.
        For a family with subtype options, work requires a nonempty subtype selection.
        Retail supplement policy and ITF digit bounds affect decoding only.
        Bounds are clipped half-open pixels; corners can extend outside the
        image. Deadline/region/work limits can return an incomplete result tuple.
        """
        started = self._start(time.perf_counter(), submitted_at, "find_regions_gray")
        barry._localization_options(budget_ms, max_regions, operation="find_regions_gray")
        selection = _native_selection(symbologies, operation="find_regions_gray")
        validate_gray(data, width, height, stride, operation="find_regions_gray")
        borrowed = c.c_char_p(data)
        count, complete, stop, elapsed = c.c_size_t(), c.c_uint8(), c.c_uint32(), c.c_double()
        execution = _ExecutionInfo()
        entry = self._original_entry(started, "find_regions_gray")
        status = self._library.barry_find_regions_gray(
            self._handle, borrowed, bytes.__len__(data), width, height, stride,
            0 if budget_ms is None else budget_ms, selection, entry, max_regions,
            self._region_records, max_regions, c.byref(count), c.byref(complete),
            c.byref(stop), c.byref(elapsed), c.byref(execution))
        self._response("find_regions_gray", status, count, complete, stop, elapsed, max_regions)
        with _reading_response("find_regions_gray"):
            records = tuple(barry.Region(record.left, record.top, record.right, record.bottom,
                            _geometry(record, width, height)) for record in self._region_records[:count.value])
            result = barry.LocalizationResult(records, bool(complete.value),
                barry._LOCALIZATION_STOPS[stop.value], 0., _execution_info(execution))
        wall = (time.perf_counter() - started) * 1000
        if budget_ms is not None and wall >= budget_ms:
            object.__setattr__(result, "complete", False)
            object.__setattr__(result, "stop_reason", "deadline")
        object.__setattr__(result, "elapsed_ms", wall)
        return result
