# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Codec-independent synchronous grayscale scanning interface."""
from __future__ import annotations
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
import math
from typing import Literal, Self, TypeVar

from .errors import RequestError
from .frames import GrayFrame, validate_dimensions
from .geometry import canonical_corners

__all__ = ["QRInfo", "DataMatrixInfo", "Pdf417ECI", "Pdf417MacroInfo", "Pdf417Info", "AztecInfo",
           "MaxiCodeInfo", "DataBarInfo", "DataBarPacket", "DotCodeInfo", "HanXinInfo",
           "DecodedBarcode", "DecodingResult",
           "Region", "LocalizationResult", "GrayFrame",
           "SymbologyName", "EanUpcSubtype", "ItfSubtype", "QRSubtype", "Pdf417Subtype",
           "DataBarSubtype", "StopReason", "SupplementPolicy",
           "ExecutionInfo", "SUPPORTED_SYMBOLOGIES", "EAN_UPC_SUBTYPES", "SUPPLEMENT_POLICIES",
           "SymbologySelection", "EanUpcOptions", "EanUpcInfo", "ITF_SUBTYPES", "ItfOptions", "ItfInfo",
           "QR_SUBTYPES", "PDF417_SUBTYPES", "DATABAR_SUBTYPES"]


SymbologyName = Literal["CODE_128", "CODE_39", "CODE_93", "QR_CODE", "DATA_MATRIX", "PDF417",
                        "AZTEC", "MAXICODE", "GS1_DATABAR", "DOTCODE", "EAN_UPC", "ITF", "HAN_XIN"]
EanUpcSubtype = Literal["EAN_13", "EAN_8", "UPC_A", "UPC_E"]
ItfSubtype = Literal["STANDARD", "IATA_2_OF_5", "ITF_14"]
QRSubtype = Literal["MODEL_1", "MODEL_2", "MICRO_QR"]
Pdf417Subtype = Literal["STANDARD", "MICROPDF417"]
DataBarSubtype = Literal["OMNIDIRECTIONAL", "TRUNCATED", "STACKED", "STACKED_OMNIDIRECTIONAL",
                         "LIMITED", "EXPANDED", "EXPANDED_STACKED"]
SupplementPolicy = Literal["IGNORE", "READ_IF_FOUND", "REQUIRE_2", "REQUIRE_5", "REQUIRE_2_OR_5"]
StopReason = Literal["complete", "deadline", "region_limit", "work_limit"]


_MICRO_QR_PARITY = ({"DETECTION_ONLY": 0}, {"L": 5, "M": 6}, {"L": 6, "M": 8},
                    {"L": 8, "M": 10, "Q": 14})


@dataclass(frozen=True, slots=True)
class QRInfo:
    """Integrity-checked QR headers, independent of scanner storage.

    Attributes:
        version: Symbol version, 1..14 for Model 1, 1..40 for Model 2, 1..4 for Micro QR.
        error_correction: ``L``, ``M``, ``Q``, ``H`` or ``DETECTION_ONLY`` (Micro QR M1).
        mask: Applied mask, 0..7 (0..3 for Micro QR).
        corrected_codewords: Number corrected, 0..3706.
        fnc1: 0 absent, 1 first-position, 2 second-position.
        application_indicator: Second-position indicator, 0..99, 165..190 or
            197..222; -1 unless fnc1 is 2.
        sequence_index: Zero-based structured-append index; -1 absent.
        sequence_count: Structured-append count, 1..16; 0 absent.
        sequence_parity: Structured-append parity byte, 0..255; -1 absent.
        subtype: ``MODEL_1``, ``MODEL_2`` or ``MICRO_QR``.
    """
    version: int
    error_correction: str
    mask: int
    corrected_codewords: int
    fnc1: int
    application_indicator: int
    sequence_index: int
    sequence_count: int
    sequence_parity: int
    subtype: QRSubtype

    def __post_init__(self):
        if (type(self.subtype) is not str or self.subtype not in QR_SUBTYPES
                or type(self.error_correction) is not str
                or any(type(value) is not int for value in (
                    self.version, self.mask, self.corrected_codewords, self.fnc1,
                    self.application_indicator, self.sequence_index, self.sequence_count, self.sequence_parity))
                or not 0 <= self.corrected_codewords <= 3706
                or not 0 <= self.fnc1 <= 2):
            raise ValueError("invalid QR metadata")
        append = (self.sequence_index, self.sequence_count, self.sequence_parity)
        if (append != (-1, 0, -1)
                and not (1 <= self.sequence_count <= 16
                         and 0 <= self.sequence_index < self.sequence_count
                         and 0 <= self.sequence_parity <= 255)):
            raise ValueError("invalid QR Structured Append")
        indicator = self.application_indicator
        if (not (0 <= indicator <= 99 or 165 <= indicator <= 190 or 197 <= indicator <= 222)
                if self.fnc1 == 2 else indicator != -1):
            raise ValueError("invalid QR application indicator")
        if self.subtype == "MICRO_QR":
            if (not 1 <= self.version <= 4 or not 0 <= self.mask <= 3 or self.fnc1 != 0
                    or append != (-1, 0, -1)):
                raise ValueError("invalid Micro QR format or controls")
            parity = _MICRO_QR_PARITY[self.version - 1].get(self.error_correction, -1)
            if self.corrected_codewords > parity:
                raise ValueError("invalid Micro QR correction evidence")
        else:
            model_1 = self.subtype == "MODEL_1"
            if (not 1 <= self.version <= (14 if model_1 else 40) or not 0 <= self.mask <= 7
                    or self.error_correction not in ("L", "M", "Q", "H")
                    or (model_1 and (self.fnc1 != 0 or self.corrected_codewords > 396))):
                raise ValueError("invalid QR model format or controls")


@dataclass(frozen=True, slots=True)
class DataMatrixInfo:
    """ECC200 payload and headers, not a guessed text interpretation.

    Supported (rows, columns) are squares with side 10, 12, 14, 16, 18, 20,
    22, 24, 26, 32, 36, 40, 44, 48, 52, 64, 72, 80, 88, 96, 104, 120, 132
    or 144, and rectangles (8,18), (8,32), (12,26), (12,36), (16,36), (16,48).
    Exact bytes remain authoritative independently of text availability.

    Attributes:
        payload_bytes: Exact counted bytes, at most 4096; survives reuse/close.
        has_text: Whether a supported strict interpretation is available;
            otherwise DecodedBarcode.text is empty, not a lossy replacement.
        rows: Symbol height in modules (including finder border).
        columns: Symbol width in modules; only supported ECC200 sizes occur.
        eci: Declared ECI, 0..999999; -1 absent.
        gs1: Whether FNC1 occupies the first position.
        corrected_codewords: Corrected codewords, 0..2178.
        macro: 0 absent, 5 or 6 for Macro 05/06.
        sequence_index: Zero-based append index; -1 absent.
        sequence_count: Append count, 2..16; 0 absent.
        sequence_file_id: Append file identifier, 1..64516; -1 absent.
        reader_programming: Reader-programming header present.
        fnc1_position: 0 absent, 1 first, 2 second.
        application_indicator: Second-position indicator, 66..91, 98..123 or
            130..229; -1 unless fnc1_position is 2.
    """
    payload_bytes: bytes
    has_text: bool
    rows: int
    columns: int
    eci: int
    gs1: bool
    corrected_codewords: int
    macro: int
    sequence_index: int
    sequence_count: int
    sequence_file_id: int
    reader_programming: bool
    fnc1_position: int
    application_indicator: int


@dataclass(frozen=True, slots=True)
class Pdf417ECI:
    """One ECI control in payload order.

    Attributes:
        offset: Counted byte offset, 0..payload length, not a text index.
        control: PDF417 control codeword, 925, 926 or 927.
        assignment: 0..899 for control 927, 900..810899 for 926, or
            810900..811799 for 925.
    """
    offset: int
    control: int
    assignment: int


@dataclass(frozen=True, slots=True)
class Pdf417MacroInfo:
    """Macro PDF417 headers; no cross-symbol assembly is performed.

    Attributes:
        segment_index: Zero-based segment number, 0..99998.
        file_id: Nonempty ASCII decimal triplets, each 000..899, retaining
            leading zeroes; at most 2784 characters.
        last_segment: Whether the terminating segment marker was present.
        optional_fields: At most 928 raw optional-field codewords, each 0..928.
    """
    segment_index: int
    file_id: str
    last_segment: bool
    optional_fields: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class Pdf417Info:
    """PDF-family bytes, optional text and validated structural metadata.

    Text uses strict ASCII until a character-set ECI is declared, ISO-8859-1
    for ECI 3, and UTF-8 for ECI 26. Unsupported ECI controls/assignments or
    invalid encoded segments make text unavailable, never replace invalid bytes;
    the exact payload remains available and DecodedBarcode.text is then empty.
    ECI controls are ordered by nondecreasing byte offset, including equal offsets.

    Full/compact symbols have error_correction_codewords = 2**(level+1) and
    error_correction_codewords + 2 <= rows*columns <= 928. Micro layouts below
    give columns: (rows, error_correction_codewords), with no level value:
    1: (11,7), (14,7), (17,7), (20,8), (24,8), (28,8);
    2: (8,8), (11,9), (14,9), (17,10), (20,11), (23,13), (26,15);
    3: (6,12), (8,14), (10,16), (12,18), (15,21), (20,26), (26,32),
       (32,38), (38,44), (44,50);
    4: (4,8), (6,12), (8,14), (10,16), (12,18), (15,21), (20,26),
       (26,32), (32,38), (38,44), (44,50).

    Attributes:
        payload_bytes: Exact counted bytes, at most 4096, including binary data.
        has_text: Whether a supported strict interpretation produced text.
        variant: ``full``, ``compact`` or ``micro``.
        rows: Symbol rows; full/compact 3..90, Micro layout-dependent.
        columns: Data columns; full/compact 1..30, Micro 1..4.
        error_correction_level: Full/compact level 0..8; None for Micro.
        error_correction_codewords: Layout's error-correction capacity.
        corrected_codewords: Corrected count, no greater than that capacity.
        eci: Last control-927 character-set assignment, 0..899; None if absent.
        eci_controls: At most 928 ordered controls at counted byte offsets.
        reader_initialization: Reader-initialization marker present.
        macro_info: Macro header, or None when absent.
    """
    payload_bytes: bytes
    has_text: bool
    variant: str
    rows: int
    columns: int
    error_correction_level: int | None
    error_correction_codewords: int
    corrected_codewords: int
    eci: int | None
    eci_controls: tuple[Pdf417ECI, ...]
    reader_initialization: bool
    macro_info: Pdf417MacroInfo | None

    def __post_init__(self):
        if type(self.variant) is not str or self.variant not in ("full", "compact", "micro"):
            raise ValueError("invalid PDF417 variant")

    @property
    def subtype(self) -> Pdf417Subtype:
        """The selection subtype derived from the physical variant."""
        return "MICROPDF417" if self.variant == "micro" else "STANDARD"


@dataclass(frozen=True, slots=True)
class AztecInfo:
    """Exact ordinary Aztec payload and mode, independent of text availability.

    ECI controls are ordered (payload byte offset, assignment) pairs. Text
    uses ASCII until an ECI is declared, then strict Latin-1 (3) or UTF-8
    (26). Unsupported/invalid segments keep the bytes and make text unavailable.
    The payload and sequence identifier may contain NUL. An absent structured
    append header uses index -1, count 0 and an empty identifier. No assembly
    is performed. The correction counts distinguish payload from mode words.
    """
    payload_bytes: bytes
    has_text: bool
    compact: bool
    layers: int
    data_codewords: int
    corrected_codewords: int
    mode_corrected_codewords: int
    eci_controls: tuple[tuple[int, int], ...]
    gs1: bool
    reader_initialization: bool
    sequence_index: int
    sequence_count: int
    sequence_id_bytes: bytes


@dataclass(frozen=True, slots=True)
class MaxiCodeInfo:
    """Exact MaxiCode bytes, carrier fields and correction evidence.

    Modes 2/3 return only the secondary message in ``payload_bytes``. Their
    postal, country and service codes retain encoded leading zeros and postcode
    padding. Modes 4–6 return the primary and secondary message data without
    carrier fields. Mode 6 is scanner-programming data, never executed.

    Ordered ECI controls are (payload byte offset, assignment) pairs. Text is
    Latin-1 by default or with ECI 3, strict UTF-8 with ECI 26, and unavailable
    for unsupported or invalid segments. Empty available text is distinct from
    unavailable text. Correction counts are changed codewords, not bit errors.
    Structured append reports a zero-based part index and count, or -1/0 when
    absent; parts are not assembled.
    """
    payload_bytes: bytes
    has_text: bool
    mode: int
    postal_code: str | None
    country_code: str | None
    service_class: str | None
    primary_corrected_codewords: int
    secondary_corrected_codewords: int
    eci_controls: tuple[tuple[int, int], ...]
    sequence_index: int
    sequence_count: int


_DATABAR_LAYOUTS = (
    "OMNIDIRECTIONAL_OR_TRUNCATED", "STACKED", "STACKED_OMNIDIRECTIONAL", "LIMITED",
    "EXPANDED", "EXPANDED_STACKED", "STACKED_UNSPECIFIED",
)
_DATABAR_LINKAGES = ("STANDALONE", "LINKED_UNREAD", "CC_A", "CC_B")
_DATABAR_PACKET_IDS = ("]e1", "]e2")
_DATABAR_MAX_TEXT = 512
_DATABAR_MAX_PACKETS = 54
_DATABAR_MAX_PACKET_BYTES = 384


def _data_bar_text(data: bytes) -> bool:
    return (bool(data) and not (data.startswith(b"\x1d") or data.endswith(b"\x1d"))
            and b"\x1d\x1d" not in data
            and all(value == 0x1d or 32 <= value <= 126 for value in data))


def _data_bar_element_data(data: bytes) -> bool:
    return data[:1].isdigit() and _data_bar_text(data)


@dataclass(frozen=True, slots=True)
class DataBarPacket:
    """Additional GS1 transmission: GS-delimited ``]e1`` or opaque ``]e2`` bytes."""

    identifier: str
    bytes: bytes

    def __post_init__(self):
        if (type(self.identifier) is not str or self.identifier not in _DATABAR_PACKET_IDS
                or type(self.bytes) is not bytes or len(self.bytes) > _DATABAR_MAX_PACKET_BYTES
                or (self.identifier == "]e1" and (len(self.bytes) < 3
                    or not self.bytes[:2].isdigit() or not _data_bar_element_data(self.bytes)))):
            raise ValueError("invalid DataBar packet")


@dataclass(frozen=True, slots=True)
class DataBarInfo:
    """Physical primary layout and verified linkage for a GS1 DataBar decode.

    ``data_rows`` counts primary rows only. ``primary_length`` and optional
    ``secondary_offset`` are byte positions in the barcode's common ASCII
    scanner text. The offset skips any join GS; an offset at the text end
    denotes a verified empty first secondary segment. ``extra_packets`` are
    separate transmissions in order, not appended to the common text.
    """

    layout: str
    data_rows: int
    linkage: str
    primary_length: int
    secondary_offset: int | None
    extra_packets: tuple[DataBarPacket, ...]

    def __post_init__(self):
        if (type(self.layout) is not str or self.layout not in _DATABAR_LAYOUTS
                or type(self.linkage) is not str or self.linkage not in _DATABAR_LINKAGES
                or type(self.data_rows) is not int or type(self.primary_length) is not int
                or not 1 <= self.primary_length <= _DATABAR_MAX_TEXT):
            raise ValueError("invalid DataBar primary metadata")
        rows = (range(2, 12) if self.layout == "EXPANDED_STACKED"
                else (2,) if "STACKED" in self.layout else (1,))
        if self.data_rows not in rows:
            raise ValueError("invalid DataBar layout row count")
        if self.layout not in ("EXPANDED", "EXPANDED_STACKED") and self.primary_length != 16:
            raise ValueError("invalid fixed DataBar primary length")
        packets = self.extra_packets
        if (type(packets) is not tuple or len(packets) > _DATABAR_MAX_PACKETS
                or any(type(packet) is not DataBarPacket for packet in packets)
                or sum(len(packet.bytes) for packet in packets) > _DATABAR_MAX_PACKET_BYTES
                or any(packet.identifier == "]e2" and (self.linkage != "CC_B" or i != len(packets) - 1)
                       for i, packet in enumerate(packets))):
            raise ValueError("invalid DataBar transmission list")
        offset = self.secondary_offset
        if self.linkage in ("CC_A", "CC_B"):
            if (type(offset) is not int or offset > _DATABAR_MAX_TEXT
                    or offset not in (self.primary_length, self.primary_length + 1)):
                raise ValueError("invalid DataBar secondary offset")
        elif offset is not None or packets:
            raise ValueError("unverified DataBar secondary data")


_DOTCODE_MAX_BYTES = 3685
_DOTCODE_MAX_ECI = 735
_DOTCODE_MAX_TEXT = 2 * _DOTCODE_MAX_BYTES
_DOTCODE_MAX_ASSIGNMENT = 811799
_DOTCODE_CODECS = {None: "ascii", 3: "latin-1", 26: "utf-8"}


@dataclass(frozen=True, slots=True)
class DotCodeInfo:
    """Exact DotCode payload and message controls, independent of scanner storage.

    Scanner results orient the grid as odd rows and even columns.
    ECI entries are ordered ``(byte offset, assignment)`` pairs; equal offsets
    are permitted. Text uses strict ASCII by default, Latin-1 with ECI 3, or
    UTF-8 with ECI 26. Unknown ECIs affect only nonempty segments. Macro format
    retains both ASCII digits; append numbering is one-based, or both fields are
    None. No assembly is performed. Reader programming is reported, not executed.
    """
    payload_bytes: bytes
    has_text: bool
    rows: int
    columns: int
    mask: int
    corrected_codewords: int
    gs1: bool
    reader_programming: bool
    macro_format: str | None
    eci_controls: tuple[tuple[int, int], ...]
    sequence_index: int | None
    sequence_count: int | None

    def __post_init__(self):
        if (type(self.payload_bytes) is not bytes or len(self.payload_bytes) > _DOTCODE_MAX_BYTES
                or any(type(value) is not bool for value in (self.has_text, self.gs1, self.reader_programming))
                or any(type(value) is not int for value in
                       (self.rows, self.columns, self.mask, self.corrected_codewords))
                or not (5 <= self.rows <= 200 and 5 <= self.columns <= 200)
                or (self.rows + self.columns) % 2 != 1 or not 0 <= self.mask <= 3):
            raise ValueError("invalid DotCode metadata")
        available = (self.rows * self.columns // 2 - 2) // 9
        data_words = (2 * max(available - 3, 0) + 1) // 3
        if data_words == 0 or not 0 <= self.corrected_codewords <= 3 + data_words // 2:
            raise ValueError("invalid DotCode correction capacity")
        macro = self.macro_format
        if macro is not None and (type(macro) is not str or len(macro) != 2
                                  or not macro.isascii() or not macro.isdigit()):
            raise ValueError("invalid DotCode macro format")
        if ((self.gs1 and self.reader_programming)
                or (macro is not None and (self.gs1 or self.reader_programming))):
            raise ValueError("conflicting DotCode lead controls")
        index, count = self.sequence_index, self.sequence_count
        if not ((index is None and count is None) or
                (type(index) is int and type(count) is int and 2 <= count <= 35 and 1 <= index <= count)):
            raise ValueError("invalid DotCode append metadata")
        controls = self.eci_controls
        if type(controls) is not tuple or len(controls) > _DOTCODE_MAX_ECI:
            raise ValueError("invalid DotCode ECI list")
        previous = 0
        for entry in controls:
            if (type(entry) is not tuple or len(entry) != 2
                    or type(entry[0]) is not int or type(entry[1]) is not int
                    or not previous <= entry[0] <= len(self.payload_bytes)
                    or not 0 <= entry[1] <= _DOTCODE_MAX_ASSIGNMENT):
                raise ValueError("invalid DotCode ECI control")
            previous = entry[0]


def _dotcode_text(info: DotCodeInfo) -> str | None:
    payload = memoryview(info.payload_bytes)
    offset, assignment, parts = 0, None, []
    try:
        for boundary, next_assignment in (*info.eci_controls, (len(payload), None)):
            if boundary != offset:
                parts.append(str(payload[offset:boundary], _DOTCODE_CODECS[assignment]))
            offset, assignment = boundary, next_assignment
    except (KeyError, UnicodeDecodeError):
        return None
    return "".join(parts)


_HAN_XIN_MAX_BYTES = 7827
_HAN_XIN_MAX_ECI = 2176
_HAN_XIN_MAX_TEXT = 13056


@dataclass(frozen=True, slots=True)
class HanXinInfo:
    """Verified octets and control evidence for the Han Xin interoperability profile."""

    payload_bytes: bytes
    has_text: bool
    version: int
    level: int
    mask: int
    corrected_codewords: int
    gs1: bool
    eci_controls: tuple[tuple[int, int], ...] = ()

    def __post_init__(self):
        size = len(self.payload_bytes) if type(self.payload_bytes) is bytes else -1
        if (not 0 <= size <= _HAN_XIN_MAX_BYTES
                or type(self.has_text) is not bool or type(self.gs1) is not bool
                or not all(type(value) is int and low <= value <= high for value, low, high in (
                    (self.version, 1, 84), (self.level, 1, 4), (self.mask, 0, 3),
                    (self.corrected_codewords, 0, 65535)))
                or type(self.eci_controls) is not tuple
                or len(self.eci_controls) > _HAN_XIN_MAX_ECI
                or (self.gs1 and self.eci_controls)):
            raise ValueError("invalid Han Xin metadata")
        previous = 0
        for control in self.eci_controls:
            if (type(control) is not tuple or len(control) != 2 or type(control[0]) is not int
                    or type(control[1]) is not int or not previous <= control[0] <= size
                    or not 0 <= control[1] <= 999999):
                raise ValueError("invalid Han Xin ECI control")
            previous = control[0]


EAN_UPC_SUBTYPES: tuple[EanUpcSubtype, ...] = ("EAN_13", "EAN_8", "UPC_A", "UPC_E")
_EAN_UPC_PRIMARY_LENGTHS = dict(zip(EAN_UPC_SUBTYPES, (13, 8, 12, 8), strict=True))


@dataclass(frozen=True, slots=True)
class EanUpcInfo:
    """Physical retail subtype and exact attached digits, or None if absent."""

    subtype: EanUpcSubtype
    supplement: str | None = None

    def __post_init__(self):
        if type(self.subtype) is not str or self.subtype not in EAN_UPC_SUBTYPES:
            raise ValueError("invalid EAN/UPC subtype")
        suffix = self.supplement
        if suffix is not None and (type(suffix) is not str or len(suffix) not in (2, 5)
                                   or not suffix.isascii() or not suffix.isdigit()):
            raise ValueError("invalid EAN/UPC supplement")


def _valid_retail_text(subtype, supplement_length, text):
    return (subtype in _EAN_UPC_PRIMARY_LENGTHS and supplement_length in (0, 2, 5)
            and type(text) is str and len(text) == _EAN_UPC_PRIMARY_LENGTHS[subtype] + supplement_length
            and text.isascii() and text.isdigit())


ITF_SUBTYPES: tuple[ItfSubtype, ...] = ("STANDARD", "IATA_2_OF_5", "ITF_14")


@dataclass(frozen=True, slots=True)
class ItfInfo:
    """Physical ITF subtype, independent of the exact digits in barcode text."""

    subtype: ItfSubtype

    def __post_init__(self):
        if type(self.subtype) is not str or self.subtype not in ITF_SUBTYPES:
            raise ValueError("invalid ITF subtype")


def _valid_itf_text(subtype, text):
    if type(text) is not str or not text.isascii() or not text.isdigit():
        return False
    length = len(text)
    if subtype == "IATA_2_OF_5":
        return 1 <= length <= 81
    gtin = length == 14 and sum((ord(value) - 48) * (3 if index % 2 == 0 else 1)
                                for index, value in enumerate(text)) % 10 == 0
    if subtype == "ITF_14":
        return gtin
    return subtype == "STANDARD" and 2 <= length <= 128 and length % 2 == 0 and not gtin


@dataclass(frozen=True, slots=True)
class DecodedBarcode:
    """One independent decode in the supplied grayscale image coordinate system.

    Attributes:
        text: Decoded Unicode presentation; may be empty for binary payloads.
        symbology: Canonical name from SUPPORTED_SYMBOLOGIES.
        left: Clipped inclusive left pixel bound.
        top: Clipped inclusive top pixel bound.
        right: Clipped exclusive right pixel bound.
        bottom: Clipped exclusive bottom pixel bound.
        corners: Eight finite x/y pixel coordinates, strictly convex clockwise
            in x-right/y-down coordinates, starting at the topmost then leftmost
            vertex; may extend outside the image. Bounds are floor(minimum) /
            ceil(maximum) corner extents clipped to the image.
        votes: Supporting votes; matrix records use 1.
        scanlines: Tested linear scanlines, at most 21; matrix records use 0.
        fit_error: Finite nonnegative dimensionless recognition residual,
            format-dependent; not pixel distance or calibrated confidence.
        qr_info: QR headers, or None for other formats.
        data_matrix_info: ECC200 bytes/headers, or None for other formats.
        pdf417_info: PDF-family bytes/headers, or None for other formats.
        aztec_info: Ordinary Aztec bytes/headers, or None for other formats.
        maxicode_info: MaxiCode bytes/headers, or None for other formats.
        data_bar_info: DataBar layout, linkage and extra packets, or None for other formats.
        dotcode_info: DotCode bytes/headers, or None for other formats.
        ean_upc_info: Retail subtype and optional exact suffix, or None for other formats.
        itf_info: Physical ITF subtype, or None for other formats.
        han_xin_info: Han Xin profile bytes and controls, or None for other formats.
    """
    text: str
    symbology: SymbologyName
    left: int
    top: int
    right: int
    bottom: int
    corners: tuple[float, ...]
    votes: int
    scanlines: int
    fit_error: float
    qr_info: QRInfo | None = None
    data_matrix_info: DataMatrixInfo | None = None
    pdf417_info: Pdf417Info | None = None
    aztec_info: AztecInfo | None = None
    maxicode_info: MaxiCodeInfo | None = None
    data_bar_info: DataBarInfo | None = None
    dotcode_info: DotCodeInfo | None = None
    ean_upc_info: EanUpcInfo | None = None
    itf_info: ItfInfo | None = None
    han_xin_info: HanXinInfo | None = None

    def __post_init__(self):
        if type(self.symbology) is not str or self.symbology not in _SYMBOLOGY_IDS:
            raise ValueError("invalid barcode symbology")
        if (type(self.qr_info) is not QRInfo if self.symbology == "QR_CODE" else self.qr_info is not None):
            raise ValueError("invalid QR barcode evidence")
        if (type(self.pdf417_info) is not Pdf417Info if self.symbology == "PDF417" else self.pdf417_info is not None):
            raise ValueError("invalid PDF417 barcode evidence")
        han = self.han_xin_info
        if self.symbology == "HAN_XIN":
            if (type(han) is not HanXinInfo or type(self.text) is not str
                    or len(self.text.encode("utf-8")) > _HAN_XIN_MAX_TEXT
                    or (not han.has_text and self.text != "")
                    or type(self.votes) is not int or self.votes != 1
                    or type(self.scanlines) is not int or self.scanlines != 0
                    or any(value is not None for value in (self.data_matrix_info, self.aztec_info,
                           self.maxicode_info, self.data_bar_info, self.dotcode_info,
                           self.ean_upc_info, self.itf_info))):
                raise ValueError("invalid Han Xin barcode evidence")
            return
        if han is not None:
            raise ValueError("unexpected Han Xin metadata")
        itf = self.itf_info
        if self.symbology == "ITF":
            if (type(itf) is not ItfInfo or type(self.votes) is not int
                    or type(self.scanlines) is not int or not 2 <= self.votes <= self.scanlines <= 21
                    or not _valid_itf_text(itf.subtype, self.text)
                    or any(value is not None for value in (self.qr_info, self.data_matrix_info,
                           self.pdf417_info, self.aztec_info, self.maxicode_info, self.data_bar_info,
                           self.dotcode_info, self.ean_upc_info))):
                raise ValueError("invalid ITF barcode evidence")
            return
        if itf is not None:
            raise ValueError("unexpected ITF metadata")
        retail = self.ean_upc_info
        if self.symbology == "EAN_UPC":
            if (type(retail) is not EanUpcInfo or type(self.votes) is not int
                    or type(self.scanlines) is not int or not 2 <= self.votes <= self.scanlines <= 21
                    or not _valid_retail_text(retail.subtype, len(retail.supplement or ""), self.text)
                    or (retail.supplement is not None and not self.text.endswith(retail.supplement))
                    or any(value is not None for value in (self.qr_info, self.data_matrix_info,
                           self.pdf417_info, self.aztec_info, self.maxicode_info, self.data_bar_info,
                           self.dotcode_info))):
                raise ValueError("invalid EAN/UPC barcode evidence")
            return
        if retail is not None:
            raise ValueError("unexpected EAN/UPC metadata")
        dotcode = self.dotcode_info
        if self.symbology == "DOTCODE":
            if (type(dotcode) is not DotCodeInfo or type(self.votes) is not int
                    or type(self.scanlines) is not int or (self.votes, self.scanlines) != (1, 0)
                    or type(self.text) is not str or len(self.text) > _DOTCODE_MAX_TEXT
                    or any(value is not None for value in (self.qr_info, self.data_matrix_info,
                           self.pdf417_info, self.aztec_info, self.maxicode_info, self.data_bar_info))):
                raise ValueError("invalid DotCode barcode evidence")
            interpreted = _dotcode_text(dotcode)
            if dotcode.has_text != (interpreted is not None) or self.text != (interpreted or ""):
                raise ValueError("invalid DotCode text evidence")
            return
        if dotcode is not None:
            raise ValueError("unexpected DotCode metadata")
        info = self.data_bar_info
        if self.symbology != "GS1_DATABAR":
            if info is not None:
                raise ValueError("unexpected DataBar metadata")
            return
        if (type(info) is not DataBarInfo or type(self.votes) is not int or type(self.scanlines) is not int
                or not 2 <= self.votes <= self.scanlines <= 21
                or type(self.text) is not str or len(self.text) > _DATABAR_MAX_TEXT or not self.text.isascii()
                or any(value is not None for value in
                       (self.qr_info, self.data_matrix_info, self.pdf417_info, self.aztec_info, self.maxicode_info))):
            raise ValueError("invalid DataBar barcode evidence")
        text = self.text.encode("ascii")
        size, offset = info.primary_length, info.secondary_offset
        primary = text[:size]
        if size > len(text) or not _data_bar_element_data(primary):
            raise ValueError("invalid DataBar primary text range")
        if info.layout not in ("EXPANDED", "EXPANDED_STACKED"):
            if (not primary.startswith(b"01") or not primary.isdigit()
                    or (info.layout == "LIMITED" and primary[2] > ord("1"))
                    or sum((value - 48) * (3 if i % 2 == 0 else 1)
                           for i, value in enumerate(primary[2:])) % 10 != 0
                    or (offset is not None and offset != size)):
                raise ValueError("invalid fixed DataBar primary or join")
        if offset is None:
            if size != len(text):
                raise ValueError("unverified DataBar secondary text")
        elif (offset > len(text) or (offset != size and text[size:offset] != b"\x1d")
                or (offset < len(text) and not _data_bar_text(text[offset:]))
                or (offset == len(text) and (offset != size or not info.extra_packets))):
            raise ValueError("invalid DataBar secondary text range")

    def _payload_info(self) -> DataMatrixInfo | Pdf417Info | AztecInfo | MaxiCodeInfo | DotCodeInfo | HanXinInfo | None:
        match self.symbology:
            case "DATA_MATRIX": return self.data_matrix_info
            case "PDF417": return self.pdf417_info
            case "AZTEC": return self.aztec_info
            case "MAXICODE": return self.maxicode_info
            case "DOTCODE": return self.dotcode_info
            case "HAN_XIN": return self.han_xin_info
        return None

    @property
    def text_or_none(self) -> str | None:
        """Return available text verbatim (including empty text and literal GS)."""
        if self.symbology in ("DATA_MATRIX", "PDF417", "AZTEC", "MAXICODE", "DOTCODE", "HAN_XIN"):
            info = self._payload_info()
            return self.text if info is not None and info.has_text else None
        return self.text if self.symbology in _SYMBOLOGY_IDS else None

    @property
    def payload_bytes_or_none(self) -> bytes | None:
        """Exact counted bytes of the active family, never synthesized from text."""
        info = self._payload_info()
        return info.payload_bytes if info is not None else None


@dataclass(frozen=True, slots=True)
class ExecutionInfo:
    """Caller-inclusive allocation and actual computation participation.

    Attributes:
        available_cpus: Observed available logical CPU capacity, at least one.
        participant_limit: Allocated caller-inclusive limit, 1..available_cpus.
        pool_helpers: Initialized process-wide helper capacity, excluding callers;
            shared among owners and possibly greater than participant_limit - 1.
        participants_used: Distinct participants in the latest call, 0..participant_limit.
        peak_participants: Latest call's peak simultaneous participants; zero iff none used.
    """
    available_cpus: int
    participant_limit: int
    pool_helpers: int
    participants_used: int
    peak_participants: int


@dataclass(frozen=True, slots=True)
class DecodingResult:
    """Independent scan snapshot that remains valid after scanner reuse or close.

    Attributes:
        barcodes: Decodes retained before completion or an early stop.
        complete: Configured passes finished (stop_reason ``complete``), not exhaustive coverage.
        stop_reason: ``complete``, ``deadline``, ``region_limit`` or ``work_limit``.
        elapsed_ms: End-to-end Python call duration in monotonic milliseconds.
        localization_ms: Milliseconds in the union of active native localization
            intervals, not public-entry time or summed worker time; zero for
            supplied regions.
        execution: Participation snapshot, or None when unavailable.
    """
    barcodes: tuple[DecodedBarcode, ...]
    complete: bool
    stop_reason: StopReason
    elapsed_ms: float
    localization_ms: float
    execution: ExecutionInfo | None = None


@dataclass(frozen=True, slots=True)
class Region:
    """Independent candidate geometry, not a decoded or verified barcode.

    Attributes:
        left: Inclusive clipped left pixel bound.
        top: Inclusive clipped top pixel bound.
        right: Exclusive clipped right pixel bound.
        bottom: Exclusive clipped bottom pixel bound.
        corners: Eight finite strictly convex clockwise x/y pixel coordinates
            in x-right/y-down coordinates, starting at the topmost then leftmost
            vertex; may extend beyond the image. Integer bounds are floor/ceil
            corner extents clipped to the image. Supplied decoding ignores these
            bounds and requires absolute polygon area > 1e-9 square pixels.
    """
    left: int
    top: int
    right: int
    bottom: int
    corners: tuple[float, ...]

    @classmethod
    def from_quad(cls, corners: Sequence[float], *, width: int, height: int) -> Self:
        """Make drawable geometry; empty clipped bounds raise RequestError.

        Corners are in submitted-frame pixels, in perimeter order. Either winding
        is accepted. Only the half-open bounds are clipped, not the polygon.
        """
        validate_dimensions(width, height, operation="Region.from_quad")
        quad = _checked_quad(corners, operation="Region.from_quad")
        return cls._drawable(quad, width, height, operation="Region.from_quad")

    @classmethod
    def from_rect(cls, left: float, top: float, right: float, bottom: float, *,
                  width: int, height: int) -> Self:
        """Make a drawable quad from increasing, half-open rectangle edges."""
        operation = "Region.from_rect"
        validate_dimensions(width, height, operation=operation)
        if (any(type(v) not in (int, float) for v in (left, top, right, bottom))
                or not (left < right and top < bottom)):
            raise RequestError("invalid rectangle edges", operation=operation, field="edges",
                               expected="increasing finite rectangle edges")
        quad = _checked_quad((left, top, right, top, right, bottom, left, bottom), operation=operation)
        return cls._drawable(quad, width, height, operation=operation)

    @classmethod
    def _drawable(cls, quad: tuple[float, ...], width: int, height: int, *, operation: str) -> Self:
        xs, ys = quad[::2], quad[1::2]
        left, right = max(0, math.floor(min(xs))), min(width, math.ceil(max(xs)))
        top, bottom = max(0, math.floor(min(ys))), min(height, math.ceil(max(ys)))
        if left >= right or top >= bottom:
            raise RequestError("empty clipped region bounds", operation=operation, field="corners",
                               expected="nonempty clipped extent")
        return cls(left, top, right, bottom, quad)


@dataclass(frozen=True, slots=True)
class LocalizationResult:
    """Independent candidate snapshot; early stops may retain useful partial output.

    Attributes:
        regions: Candidate regions in the input image coordinate system.
        complete: Configured passes finished, not exhaustive barcode coverage.
        stop_reason: ``complete``, ``deadline``, ``region_limit`` or ``work_limit``.
        elapsed_ms: End-to-end monotonic Python call duration in milliseconds.
        execution: Participation snapshot, or None when unavailable.
    """
    regions: tuple[Region, ...]
    complete: bool
    stop_reason: StopReason
    elapsed_ms: float
    execution: ExecutionInfo | None = None


_LOCALIZATION_STOPS: tuple[StopReason, ...] = ("complete", "deadline", "region_limit", "work_limit")
_SYMBOLOGY_IDS: dict[SymbologyName, int] = {
    "CODE_128": 5, "CODE_39": 6, "CODE_93": 7,
    "QR_CODE": 10, "DATA_MATRIX": 11, "PDF417": 12,
    "AZTEC": 14, "MAXICODE": 15, "GS1_DATABAR": 16, "DOTCODE": 17, "EAN_UPC": 18,
    "ITF": 19, "HAN_XIN": 20,
}
SUPPORTED_SYMBOLOGIES = tuple(_SYMBOLOGY_IDS)
QR_SUBTYPES: tuple[QRSubtype, ...] = ("MODEL_1", "MODEL_2", "MICRO_QR")
PDF417_SUBTYPES: tuple[Pdf417Subtype, ...] = ("STANDARD", "MICROPDF417")
DATABAR_SUBTYPES: tuple[DataBarSubtype, ...] = (
    "OMNIDIRECTIONAL", "TRUNCATED", "STACKED", "STACKED_OMNIDIRECTIONAL", "LIMITED", "EXPANDED", "EXPANDED_STACKED")
SUPPLEMENT_POLICIES: tuple[SupplementPolicy, ...] = ("IGNORE", "READ_IF_FOUND", "REQUIRE_2", "REQUIRE_5", "REQUIRE_2_OR_5")
_U64_MAX = (1 << 64) - 1


_Name = TypeVar("_Name", bound=str)


def _canonical_names(values: Iterable[str], supported: tuple[_Name, ...], label: str, *,
                     operation: str, field: str) -> tuple[_Name, ...]:
    """Snapshot an iterable, rejecting unknown names before canonical ordering."""
    if isinstance(values, (str, bytes)):
        raise RequestError(f"{label} must be an iterable of canonical names, not a string",
                           operation=operation, field=field, expected=supported)
    try:
        snapshot = tuple(values)
    except TypeError as error:
        raise RequestError(f"{label} must be an iterable of canonical names",
                           operation=operation, field=field, expected=supported) from error
    for name in snapshot:
        if type(name) is not str or name not in supported:
            detail = f" {name!r}" if type(name) is str else ""
            raise RequestError(f"unsupported {label}{detail}; supported: {', '.join(supported)}",
                               operation=operation, field=field, expected=supported)
    return tuple(name for name in supported if name in snapshot)


@dataclass(frozen=True, slots=True, init=False)
class EanUpcOptions:
    """Retail subtype set and decode-only supplement policy; zero subtypes is valid."""

    subtypes: tuple[EanUpcSubtype, ...] = EAN_UPC_SUBTYPES
    supplement: SupplementPolicy = "IGNORE"

    def __init__(self, subtypes: Iterable[str] = EAN_UPC_SUBTYPES, supplement: str = "IGNORE") -> None:
        operation = "EanUpcOptions"
        object.__setattr__(self, "subtypes", _canonical_names(subtypes, EAN_UPC_SUBTYPES, "EAN/UPC subtype",
                                                             operation=operation, field="subtypes"))
        if type(supplement) is not str or supplement not in SUPPLEMENT_POLICIES:
            detail = f" {supplement!r}" if type(supplement) is str else ""
            raise RequestError(f"unsupported EAN/UPC supplement policy{detail}; supported: {', '.join(SUPPLEMENT_POLICIES)}",
                               operation=operation, field="supplement", expected=SUPPLEMENT_POLICIES)
        object.__setattr__(self, "supplement", supplement)


@dataclass(frozen=True, slots=True, init=False)
class ItfOptions:
    """ITF subtypes and optional inclusive digit bounds for decoding only."""

    subtypes: tuple[ItfSubtype, ...] = ITF_SUBTYPES
    min_length: int | None = None
    max_length: int | None = None

    def __init__(self, subtypes: Iterable[str] = ITF_SUBTYPES, min_length: int | None = None,
                 max_length: int | None = None) -> None:
        operation = "ItfOptions"
        object.__setattr__(self, "subtypes", _canonical_names(subtypes, ITF_SUBTYPES, "ITF subtype",
                                                             operation=operation, field="subtypes"))
        for field, label, value in (("min_length", "minimum", min_length), ("max_length", "maximum", max_length)):
            if value is not None and (type(value) is not int or not 0 <= value <= (1 << 31) - 1):
                raise RequestError(f"ITF {label} digits must be a built-in integer in 0..2147483647 or None",
                                   operation=operation, field=field, expected="0..2147483647 or None")
        if max_length is not None and max_length < (min_length or 0):
            raise RequestError("ITF maximum digits must be at least the minimum digits",
                               operation=operation, field="max_length", expected=f">= {min_length}")
        object.__setattr__(self, "min_length", min_length)
        object.__setattr__(self, "max_length", max_length)


@dataclass(frozen=True, slots=True, init=False)
class SymbologySelection:
    """Independent family, subtype and linked-component options; no families means no search."""

    enabled: tuple[SymbologyName, ...]
    ean_upc: EanUpcOptions = EanUpcOptions()
    itf: ItfOptions = ItfOptions()
    qr_subtypes: tuple[QRSubtype, ...] = QR_SUBTYPES
    pdf417_subtypes: tuple[Pdf417Subtype, ...] = PDF417_SUBTYPES
    databar_subtypes: tuple[DataBarSubtype, ...] = DATABAR_SUBTYPES
    databar_read_linked_component: bool = True

    def __init__(self, enabled: Iterable[str], ean_upc: EanUpcOptions = EanUpcOptions(),
                 itf: ItfOptions = ItfOptions(), qr_subtypes: Iterable[str] = QR_SUBTYPES,
                 pdf417_subtypes: Iterable[str] = PDF417_SUBTYPES, databar_subtypes: Iterable[str] = DATABAR_SUBTYPES,
                 databar_read_linked_component: bool = True) -> None:
        operation = "SymbologySelection"
        object.__setattr__(self, "enabled", _canonical_names(enabled, SUPPORTED_SYMBOLOGIES, "symbology",
                                                             operation=operation, field="enabled"))
        if type(ean_upc) is not EanUpcOptions:
            raise RequestError("ean_upc must be an EanUpcOptions value", operation=operation,
                               field="ean_upc", expected="EanUpcOptions")
        if type(itf) is not ItfOptions:
            raise RequestError("itf must be an ItfOptions value", operation=operation,
                               field="itf", expected="ItfOptions")
        object.__setattr__(self, "ean_upc", ean_upc)
        object.__setattr__(self, "itf", itf)
        for field, values, supported, label in (
                ("qr_subtypes", qr_subtypes, QR_SUBTYPES, "QR subtype"),
                ("pdf417_subtypes", pdf417_subtypes, PDF417_SUBTYPES, "PDF417 subtype"),
                ("databar_subtypes", databar_subtypes, DATABAR_SUBTYPES, "DataBar subtype")):
            object.__setattr__(self, field, _canonical_names(values, supported, label, operation=operation, field=field))
        if type(databar_read_linked_component) is not bool:
            raise RequestError("databar_read_linked_component must be a bool", operation=operation,
                               field="databar_read_linked_component", expected="bool")
        object.__setattr__(self, "databar_read_linked_component", databar_read_linked_component)


def _validate_selection(selection: SymbologySelection | None, *, operation: str = "scan_gray") -> None:
    if selection is not None and type(selection) is not SymbologySelection:
        raise RequestError("symbologies must be a SymbologySelection or None", operation=operation,
                           field="symbologies", expected="SymbologySelection or None")


def _execution_options(max_participants: int, *, operation: str = "NativeScanner") -> None:
    """Reject booleans/non-integers; zero selects native Auto allocation."""
    if type(max_participants) is not int or not 0 <= max_participants <= (1 << 32) - 1:
        raise RequestError("max_participants must be a built-in integer in 0..4294967295 (0 means Auto)",
                           operation=operation, field="max_participants", expected="0..4294967295")


def _operation_options(budget_ms: int | None, max_regions: int, operation: str, message: str) -> None:
    if budget_ms is not None and (type(budget_ms) is not int or not 1 <= budget_ms <= _U64_MAX):
        raise RequestError(message, operation=operation, field="budget_ms", expected=f"1..{_U64_MAX} or None")
    if type(max_regions) is not int or not 1 <= max_regions <= 128:
        raise RequestError(message, operation=operation, field="max_regions", expected="1..128")


def _localization_options(budget_ms: int | None, max_regions: int, *, operation: str = "find_regions_gray") -> None:
    _operation_options(budget_ms, max_regions, operation, "invalid localization options")


def _decoding_options(budget_ms: int | None, max_regions: int, *, operation: str = "scan_gray") -> None:
    _operation_options(budget_ms, max_regions, operation, "invalid decoding options")


def _checked_quad(corners: Sequence[float], *, operation: str) -> tuple[float, ...]:
    try:
        if len(corners) != 8 or isinstance(corners, (bytes, bytearray, str)):
            raise ValueError
        values = tuple(corners)
        if len(values) != 8 or any(type(value) not in (int, float) for value in values):
            raise ValueError
        return tuple(canonical_corners(tuple(map(float, values))))
    except (TypeError, ValueError, OverflowError) as error:
        raise RequestError("invalid decoding region", operation=operation, field="corners",
                           expected="eight finite strictly convex perimeter coordinates; area > 1e-9") from error


def _decoding_regions(regions: list[Region] | tuple[Region, ...], *, operation: str = "decode_regions_gray"
                      ) -> tuple[tuple[float, ...], ...]:
    """Snapshot at most 128 supplied polygons without accepting lazy iterators."""
    if not isinstance(regions, (tuple, list)) or len(regions) > 128:
        raise RequestError("at most 128 decoding regions required", operation=operation, field="regions",
                           expected="list or tuple of up to 128 regions")
    polygons = []
    for region in regions:
        if not isinstance(region, Region):
            raise RequestError("invalid decoding region", operation=operation, field="regions", expected="Region")
        polygons.append(_checked_quad(region.corners, operation=operation))
    return tuple(polygons)


