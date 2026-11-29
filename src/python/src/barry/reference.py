# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Positive-only SDK references aligned to normalized image pixels.

An empty sidecar means unknown: the SDK observations are never exhaustive truth.
This module validates recorded payloads/geometry only; it never invokes an SDK.
Identity checks bind records to caller-supplied source/normalized hashes and
dimensions; they are consistency checks, not publisher signatures. Informational
source strings confer no trust and never choose a file or override these checks.
"""
from __future__ import annotations

from dataclasses import dataclass
import base64
import binascii
import codecs
import hashlib
import json
import math
from pathlib import Path
import re
from typing import Callable

from barry import Region


@dataclass(frozen=True, slots=True)
class _ReferenceValidation:
    """Optional validation supplied by an embedding application, never by a sidecar."""
    validate_library: Callable[[str], None]
    validate_pdf417_observation: Callable[[dict, dict], bool]


__all__ = ["ReferenceBarcode", "load_reference_sidecar", "symbology_for_sdk",
           "reference_metadata_for_row", "reference_geometry_policy",
           "DATAMATRIX_PAYLOAD_POLICY", "counted_datamatrix_payload", "reference_payload_display",
           "PDF417_PAYLOAD_POLICY", "counted_pdf417_payload", "validate_pdf417_metadata"]


def reference_metadata_for_row(metadata: dict, row: dict | None = None, *,
                               validation: _ReferenceValidation | None = None) -> dict:
    """Resolve mixed-run provenance without relabeling untouched baseline rows."""
    if not isinstance(metadata, dict):
        raise ValueError("invalid annotation metadata")
    if row is not None and not isinstance(row, dict):
        raise ValueError("annotation image must be an object")
    selected = metadata if row is None else row.get("reference_metadata", metadata)
    if not isinstance(selected, dict):
        raise ValueError("invalid per-row reference metadata")
    if validation is not None:
        for candidate in (metadata, selected):
            library = candidate.get("library_sha256")
            if isinstance(library, str):
                validation.validate_library(library)
            sdk = candidate.get("sdk")
            if isinstance(sdk, dict) and isinstance(sdk.get("library_sha256"), str):
                validation.validate_library(sdk["library_sha256"])
    if row is not None and "recovery_stage" in row and "reference_metadata" not in row:
        raise ValueError("recovered annotation lacks per-row reference metadata")
    return selected


def reference_geometry_policy(metadata: dict, row: dict | None = None, *,
                              validation: _ReferenceValidation | None = None) -> str:
    """Return full-body/support-only policy from explicit row metadata overrides.

    Recovered rows require their own calibrated coordinate policy. No SDK is loaded.
    """
    selected = reference_metadata_for_row(metadata, row, validation=validation)
    if row is not None and "recovery_stage" in row:
        coordinate = selected.get("coordinate_policy")
        if (not isinstance(coordinate, dict)
                or coordinate.get("units") not in ("pixels", "percentage")
                or coordinate.get("geometry_policy") not in ("full-body", "support-only")):
            raise ValueError("recovered annotation lacks calibrated per-row coordinate policy")
    policy = selected.get("geometry_policy", "full-body")
    coordinate = selected.get("coordinate_policy", {})
    if not isinstance(coordinate, dict):
        raise ValueError("invalid annotation coordinate policy")
    policy = coordinate.get("geometry_policy", policy)
    if policy not in ("full-body", "support-only"):
        raise ValueError("invalid annotation geometry policy")
    return policy


@dataclass(frozen=True, slots=True)
class ReferenceBarcode:
    """Immutable positive observation, not exhaustive ground truth.

    Optional fields default to None (unavailable), never inferred from payloads.
    Coordinates refer to EXIF-normalized grayscale pixels unless raw_corners is
    explicitly retained in its recorded calibrated SDK units.

    Attributes:
        symbology: SDK display name, or None if unavailable.
        value: Strict decoded text, or None for unavailable/binary interpretation.
        region: Canonical polygon with clipped half-open pixel bounds.
        payload_bytes: Exact counted bytes, independent of SDK text.
        payload_byte_length: Count of payload bytes, not Unicode characters.
        payload_sha256: Lowercase hexadecimal SHA256 of those bytes.
        declared_encoding: Recorded charset label; not a guessed codec.
        sdk_text: Separate SDK presentation string; not byte authority.
        sdk_type: Recorded SDK result enum integer.
        sdk_subtype: Independent signed 32-bit SDK subtype, not an enable mask.
        gs1: Recorded GS1 flag when available.
        modules_count_x: Positive horizontal module count when recorded.
        modules_count_y: Positive vertical module count when recorded.
        raw_corners: Eight raw SDK coordinates before calibrated conversion.
        calibration_id: Recorded calibration SHA256.
        configuration_sha256: Recorded decoder-configuration digest.
        source_identity_sha256: Recorded source-identity digest.
        pdf_variant: full/compact/micro, or unknown for an unqualified observation.
        pdf_rows: Observed PDF rows, subject to variant layout validation.
        pdf_columns: Observed data columns, subject to variant layout validation.
        pdf_truncated: Observed standard-PDF truncated flag.
        pdf_ecc: Observed ECC value, interpreted by pdf_ecc_semantics.
        pdf_ecc_semantics: Full level, size-dependent observation or unavailable.
        pdf_codewords: Copied raw codeword-field bytes, not decoded payload.
        pdf_raw_fields: Sorted (wire field ID, base64 value) pairs.
        pdf_variant_source: SDK type or recorded image-structure attribution.
        pdf_image_evidence_json: Canonical recorded classifier evidence JSON.
        pdf_image_evidence_sha256: SHA256 of that UTF-8 canonical JSON.
        pdf_geometry_source: SDK polygon or source-pixel attribution.
        pdf_geometry_policy: Recorded extent/refinement policy.
        pdf_geometry_evidence_json: Canonical recorded refiner evidence JSON.
        pdf_geometry_evidence_sha256: SHA256 of geometry evidence UTF-8.
        source: Informational source label only; no trust or path authority.
        geometry_status: Recorded valid/unverified status, not inferred quality.
    """
    symbology: str | None
    value: str | None
    region: Region
    payload_bytes: bytes | None = None
    payload_byte_length: int | None = None
    payload_sha256: str | None = None
    declared_encoding: str | None = None
    sdk_text: str | None = None
    sdk_type: int | None = None
    sdk_subtype: int | None = None
    gs1: bool | None = None
    modules_count_x: int | None = None
    modules_count_y: int | None = None
    raw_corners: tuple[float, ...] | None = None
    calibration_id: str | None = None
    configuration_sha256: str | None = None
    source_identity_sha256: str | None = None
    pdf_variant: str | None = None
    pdf_rows: int | None = None
    pdf_columns: int | None = None
    pdf_truncated: bool | None = None
    pdf_ecc: int | None = None
    pdf_ecc_semantics: str | None = None
    pdf_codewords: bytes | None = None
    pdf_raw_fields: tuple[tuple[str, str], ...] | None = None
    pdf_variant_source: str | None = None
    pdf_image_evidence_json: str | None = None
    pdf_image_evidence_sha256: str | None = None
    pdf_geometry_source: str | None = None
    pdf_geometry_policy: str | None = None
    pdf_geometry_evidence_json: str | None = None
    pdf_geometry_evidence_sha256: str | None = None
    source: str | None = None
    geometry_status: str | None = None


# Structured sidecar result types, not format-selection masks.
_SDK_SYMBOLOGIES = {
    1: "Data Matrix", 2: "Code 39", 3: "GS1 DataBar Omnidirectional",
    4: "GS1 DataBar Stacked", 5: "GS1 DataBar Limited", 6: "GS1 DataBar Expanded",
    7: "EAN-13", 8: "EAN-8", 9: "UPC-A", 10: "UPC-E", 11: "Code 128",
    12: "PDF417", 13: "QR Code", 14: "Aztec", 15: "Interleaved 2 of 5",
    16: "Standard 2 of 5", 17: "Code 93", 18: "Codabar", 19: "DotCode",
    20: "GS1-128", 21: "ITF-14", 22: "Code 11", 23: "MSI",
    24: "IATA 2 of 5", 25: "Matrix 2 of 5", 26: "Coop 2 of 5",
    27: "Inverted 2 of 5", 28: "Micro QR Code", 29: "MaxiCode",
    30: "POSTNET", 31: "PLANET", 32: "Intelligent Mail", 33: "Royal Mail",
    34: "MicroPDF417", 35: "Code 32", 36: "Australian Post", 37: "Telepen",
}


def symbology_for_sdk(code_type: int, subtype: int | None) -> str:
    """Translate the supplied SDK result enum without guessing from payloads.

    Subtype is retained in sidecars, but does not override a decoded result type.
    In particular, recorded EAN-13 objects have type 7 and may also have subtype 7;
    subtype is not the EAN/UPC activation bit mask.
    """
    if (type(code_type) is not int or code_type not in _SDK_SYMBOLOGIES
            or (subtype is not None and (type(subtype) is not int
                                        or not -(2**31) <= subtype < 2**31))):
        raise ValueError("invalid or unsupported SDK symbology")
    return _SDK_SYMBOLOGIES[code_type]

DATAMATRIX_PAYLOAD_POLICY = "counted-bytes-strict-declared-encoding-or-binary-v1"
PDF417_PAYLOAD_POLICY = "pdf417-counted-bytes-strict-declared-encoding-or-binary-v1"


def counted_datamatrix_payload(encoded, encoding):
    """Return (copied bytes, optional strict text) from canonical base64.

    Unknown/absent encodings remain binary. Known supported encodings decode
    strictly; invalid base64, empty payload or contradictory text raises ValueError.
    """
    return _counted_payload(encoded, encoding, "Data Matrix")


def counted_pdf417_payload(encoded, encoding):
    """Return PDF (copied bytes, optional text) under the Data Matrix byte rules.

    Encoding labels are declarations, not detection hints; unsupported labels
    preserve bytes with None text. Malformed/contradictory input raises ValueError.
    """
    return _counted_payload(encoded, encoding, "PDF417")


def _counted_payload(encoded, encoding, family):
    """Share strict counted-byte mechanics without guessing a charset."""
    if not isinstance(encoded, str) or (encoding is not None and not isinstance(encoding, str)):
        raise ValueError(f"invalid {family} counted bytes or declared encoding")
    try:
        payload = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as error:
        raise ValueError(f"invalid {family} payload base64") from error
    if not payload or base64.b64encode(payload).decode("ascii") != encoded:
        raise ValueError(f"nonempty canonical {family} counted bytes required")
    if not encoding:
        return payload, None
    try:
        codec = codecs.lookup("iso8859-1" if encoding == "ISO88591_1" else encoding)
    except LookupError:
        return payload, None
    if codec.name not in ("ascii", "utf-8", "iso8859-1", "shift_jis", "gb18030", "gb2312", "big5"):
        return payload, None
    try:
        return payload, payload.decode(codec.name, errors="strict")
    except UnicodeError as error:
        raise ValueError(f"{family} bytes contradict declared encoding") from error


def validate_pdf417_metadata(record, *, require_complete=True):
    """Validate observed wire fields and, by default, recorded variant provenance.

    Missing SDK layout/ECC fields are unavailable, never inferred from pixels.
    ``require_complete=False`` admits raw parsed MWR before pixel classification;
    it does not relax consistency of any fields that were actually observed.
    """
    kind = record.get("sdk_type", record.get("type"))
    if type(kind) is not int or kind not in (12, 34):
        raise ValueError("PDF SDK type required")
    limits = {"pdf_rows": (4, 44) if kind == 34 else (3, 90),
              "pdf_columns": (1, 4) if kind == 34 else (1, 30),
              "pdf_ecc": (0, 928) if kind == 34 else (0, 8)}
    for name, (low, high) in limits.items():
        if name in record and (type(record[name]) is not int or not low <= record[name] <= high):
            raise ValueError("invalid " + name)
    if "pdf_rows" in record and "pdf_columns" in record:
        rows, columns = record["pdf_rows"], record["pdf_columns"]
        if kind == 34:
            legal_rows = {1: (11, 14, 17, 20, 24, 28), 2: (8, 11, 14, 17, 20, 23, 26),
                          3: (6, 8, 10, 12, 15, 20, 26, 32, 38, 44),
                          4: (4, 6, 8, 10, 12, 15, 20, 26, 32, 38, 44)}
            if rows not in legal_rows[columns]:
                raise ValueError("illegal MicroPDF417 observed size")
        elif (rows * columns > 928 or ("pdf_ecc" in record
                and rows * columns < 2 ** (record["pdf_ecc"] + 1) + 2)):
            raise ValueError("PDF observed layout violates codeword capacity")
    if "pdf_truncated" in record:
        if type(record["pdf_truncated"]) is not bool or (kind == 34 and record["pdf_truncated"]):
            raise ValueError("invalid pdf_truncated")
    raw = record.get("pdf_raw_fields")
    names = {"pdf_rows": "20", "pdf_columns": "21", "pdf_truncated": "22",
             "pdf_ecc": "23", "pdf_codewords_base64": "24"}
    if raw is None:
        if require_complete or any(name in record for name in names) or "pdf_raw_fields" in record:
            raise ValueError("PDF raw metadata required")
    else:
        if not isinstance(raw, dict) or not set(raw) <= set(names.values()):
            raise ValueError("invalid PDF raw metadata")
        import struct
        for name, key in names.items():
            if (name in record) != (key in raw):
                raise ValueError("unbound PDF metadata")
            if key not in raw:
                continue
            encoded = raw[key]
            try:
                content = base64.b64decode(encoded, validate=True)
            except (ValueError, TypeError) as error:
                raise ValueError("invalid PDF raw field") from error
            if len(content) > 65535 or base64.b64encode(content).decode("ascii") != encoded:
                raise ValueError("noncanonical PDF raw field")
            expected = (encoded if key == "24" else
                        struct.unpack("<i", content)[0] if len(content) == 4 else None)
            if expected is None or record[name] != expected:
                raise ValueError("PDF raw and typed fields disagree")
    semantics = ("unavailable" if "pdf_ecc" not in record else
                 "size-dependent-observed" if kind == 34 else "full-pdf-level")
    if ("pdf_ecc_semantics" in record or require_complete) and record.get("pdf_ecc_semantics") != semantics:
        raise ValueError("inconsistent PDF ECC semantics")
    provenance_fields = ("pdf_variant", "pdf_variant_source", "pdf_image_evidence",
                         "pdf_image_evidence_sha256", "pdf_geometry_source", "pdf_geometry_policy",
                         "pdf_geometry_evidence", "pdf_geometry_evidence_sha256")
    if not require_complete and not any(name in record for name in provenance_fields):
        return
    if kind == 34:
        if record.get("pdf_variant") != "micro" or record.get("pdf_variant_source") != "sdk-type":
            raise ValueError("inconsistent MicroPDF417 variant provenance")
        if "pdf_image_evidence" in record or "pdf_image_evidence_sha256" in record:
            raise ValueError("MicroPDF417 variant must use SDK type, not image evidence")
    else:
        variant = record.get("pdf_variant")
        if variant not in ("full", "compact") or record.get("pdf_variant_source") != "image-structure":
            raise ValueError("PDF image-derived variant provenance required")
        sdk_variant = ("compact" if record["pdf_truncated"] else "full") if "pdf_truncated" in record else None
        if sdk_variant is not None and variant != sdk_variant:
            raise ValueError("PDF image and SDK variant disagree")
        _validate_pdf417_image_evidence(record, variant, sdk_variant)
    _validate_pdf417_geometry_evidence(record, kind)


def _canonical_pdf417_json(value):
    """Canonical evidence bytes shared with the public host-side writer."""
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError("invalid PDF image evidence JSON") from error


def _validate_pdf417_image_evidence(record, variant, sdk_variant):
    """Validate bounded recorded evidence without importing a classifier or ML."""
    evidence = record.get("pdf_image_evidence")
    keys = {"schema", "width", "height", "normalized_sha256", "corners", "classifier_result"}
    if not isinstance(evidence, dict) or set(evidence) != keys or type(evidence["schema"]) is not int or evidence["schema"] != 1:
        raise ValueError("invalid PDF image evidence schema")
    width, height = evidence["width"], evidence["height"]
    _dimensions(width, height)
    if width > 65535 or height > 65535 or width * height > 100_000_000:
        raise ValueError("PDF evidence dimensions exceed classifier limits")
    _hash(evidence["normalized_sha256"], 64, "PDF evidence normalized_sha256")
    _clipped_bounds(evidence["corners"], width, height)
    _clipped_bounds(record.get("corners"), width, height)
    if tuple(evidence["corners"]) != tuple(record["corners"]):
        raise ValueError("PDF image evidence corners disagree")
    provenance = record.get("provenance")
    if provenance is not None:
        if not isinstance(provenance, dict):
            raise ValueError("invalid PDF evidence provenance")
        for name in ("width", "height", "normalized_sha256"):
            if name in provenance and provenance[name] != evidence[name]:
                raise ValueError("PDF image evidence provenance disagrees")
    result = evidence["classifier_result"]
    result_keys = {"variant", "reason", "observations", "policy_sha256", "source_sha256",
                   "sdk_variant", "sdk_agrees", "sample_count"}
    if not isinstance(result, dict) or set(result) != result_keys:
        raise ValueError("invalid PDF classifier result schema")
    if (result["variant"] != variant or result["reason"] != "positive_" + variant + "_structure"
            or result["sdk_variant"] != sdk_variant
            or result["sdk_agrees"] is not (True if sdk_variant is not None else None)):
        raise ValueError("inconsistent PDF classifier decision")
    for name in ("policy_sha256", "source_sha256"):
        _hash(result[name], 64, "PDF classifier " + name)
    if type(result["sample_count"]) is not int or not 1 <= result["sample_count"] <= 4 * 32 * 4096:
        raise ValueError("invalid PDF classifier sample count")
    observations = result["observations"]
    if not isinstance(observations, (list, tuple)) or len(observations) != 4 * 32 * 2:
        raise ValueError("invalid PDF classifier observation count")
    observation_keys = {"orientation", "polarity", "band", "longitudinal", "status", "variant",
                        "contrast", "start_residual", "grid_residual", "edge_residual",
                        "source_pitch", "grid_cells", "row_cluster", "full_stop_observed"}
    statuses = ("insufficient_source_context", "insufficient_contrast", "nonunique_start",
                "incomplete_grid_or_edge", "missing_start_context", "no_start",
                "nonunique_structure", "supported", "insufficient_resolution")
    groups = {}
    for index, observation in enumerate(observations):
        if not isinstance(observation, dict) or set(observation) != observation_keys:
            raise ValueError("invalid PDF classifier observation schema")
        orientation, profile, polarity = index // 64, (index % 64) // 2, "dark" if index % 2 == 0 else "light"
        if (type(observation["orientation"]) is not int or observation["orientation"] != orientation
                or observation["polarity"] != polarity or type(observation["band"]) is not int
                or observation["band"] != profile // 4
                or type(observation["longitudinal"]) not in (int, float)
                or observation["longitudinal"] != 0.04 + 0.92 * (profile + 0.5) / 32
                or observation["status"] not in statuses
                or observation["variant"] not in (None, "full", "compact")
                or type(observation["full_stop_observed"]) is not bool
                or type(observation["grid_cells"]) is not int or not 0 <= observation["grid_cells"] <= 32
                or (observation["row_cluster"] is not None and
                    (type(observation["row_cluster"]) is not int or observation["row_cluster"] not in (0, 3, 6)))):
            raise ValueError("invalid PDF classifier observation")
        for name in ("contrast", "start_residual", "grid_residual", "edge_residual", "source_pitch"):
            value = observation[name]
            if value is None and name != "contrast":
                continue
            if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 1e12:
                raise ValueError("invalid PDF classifier measurement")
        if observation["contrast"] > 255:
            raise ValueError("invalid PDF classifier contrast")
        if observation["status"] == "supported":
            if (observation["variant"] != variant or observation["row_cluster"] is None
                    or any(observation[name] is None for name in
                           ("start_residual", "grid_residual", "edge_residual", "source_pitch"))
                    or observation["contrast"] < 64 or observation["source_pitch"] < 1.75
                    or observation["start_residual"] > 0.24 or observation["grid_residual"] > 0.24
                    or observation["edge_residual"] > (0.24 if variant == "full" else 0.45)
                    or not (3 <= observation["grid_cells"] <= 32 if variant == "full"
                            else 2 <= observation["grid_cells"] <= 31)
                    or (variant == "full" and not observation["full_stop_observed"])):
                raise ValueError("invalid supported PDF classifier observation")
            groups.setdefault((orientation, polarity), []).append(observation)
        elif observation["variant"] is not None:
            raise ValueError("unsupported PDF classifier variant claim")
    admitted = [key for key, group in groups.items() if len(group) >= 8
                and len({item["band"] for item in group}) >= 3
                and max(item["longitudinal"] for item in group) - min(item["longitudinal"] for item in group) >= 0.45
                and {item["row_cluster"] for item in group} == {0, 3, 6}]
    if len(admitted) != 1:
        raise ValueError("PDF classifier lacks unique supported consensus")
    relevant = [item for item in observations if (item["orientation"], item["polarity"]) == admitted[0]]
    if (any(item["status"] in ("nonunique_start", "nonunique_structure") for item in relevant)
            or len(groups[admitted[0]]) < 0.8 * sum(item["start_residual"] is not None for item in relevant)
            or (variant == "compact" and any(item["full_stop_observed"] and item["start_residual"] is not None
                                             for item in observations))):
        raise ValueError("PDF classifier has conflicting or incomplete support")
    expected = _hash(record.get("pdf_image_evidence_sha256"), 64, "pdf_image_evidence_sha256")
    if hashlib.sha256(_canonical_pdf417_json(evidence).encode("utf-8")).hexdigest() != expected:
        raise ValueError("PDF image evidence hash disagrees")


def _validate_pdf417_geometry_evidence(record, kind):
    """Authenticate recorded source-body JSON without loading developer modules."""
    names = {"pdf_geometry_source", "pdf_geometry_policy", "pdf_geometry_evidence",
             "pdf_geometry_evidence_sha256"}
    present = names.intersection(record)
    provenance = record.get("provenance", {})
    if not isinstance(provenance, dict):
        raise ValueError("invalid PDF geometry provenance")
    declared = provenance.get("pdf417_reference_policy")
    if "pdf417_reference_policy" in provenance and (type(declared) is not str or declared not in
                                                    ("sdk-polygon-v1", "pdf417-source-body-v1")):
        raise ValueError("unsupported PDF417 reference policy")
    if not present:
        if declared == "pdf417-source-body-v1":
            raise ValueError("source-body PDF provenance requires geometry evidence")
        return
    if declared == "sdk-polygon-v1":
        raise ValueError("legacy PDF provenance cannot claim source-body geometry")
    if kind == 34:
        if (present != {"pdf_geometry_source", "pdf_geometry_policy"}
                or record["pdf_geometry_source"] != "sdk-polygon"
                or record["pdf_geometry_policy"] != "sdk-polygon-v1"):
            raise ValueError("MicroPDF417 must retain explicitly attributed SDK geometry")
        return
    if (present != names or record["pdf_geometry_source"] != "source-pixels"
            or record["pdf_geometry_policy"] != "pdf417-source-body-v1"):
        raise ValueError("invalid PDF source-body geometry policy")
    evidence = record["pdf_geometry_evidence"]
    keys = {"schema", "width", "height", "normalized_sha256", "sdk_corners", "refiner_result"}
    if (not isinstance(evidence, dict) or set(evidence) != keys
            or type(evidence["schema"]) is not int or evidence["schema"] != 1):
        raise ValueError("invalid PDF geometry evidence schema")
    image = record["pdf_image_evidence"]
    if any(evidence[name] != image[name] for name in ("width", "height", "normalized_sha256")):
        raise ValueError("PDF geometry and classifier image identity disagree")
    _clipped_bounds(evidence["sdk_corners"], evidence["width"], evidence["height"])
    result = evidence["refiner_result"]
    required = {"status", "corners", "variant", "reason", "policy_sha256", "source_sha256",
                "sample_count", "observations"}
    if (not isinstance(result, dict) or set(result) != required
            or result["status"] != "refined" or result["variant"] != record["pdf_variant"]
            or result["reason"] != "source_guard_edges_and_structural_consensus"):
        raise ValueError("invalid PDF refiner result")
    _clipped_bounds(result["corners"], evidence["width"], evidence["height"])
    if tuple(result["corners"]) != tuple(record["corners"]):
        raise ValueError("PDF refiner corners disagree with source body")
    for name in ("policy_sha256", "source_sha256"):
        _hash(result[name], 64, "PDF refiner " + name)
    if type(result["sample_count"]) is not int or not 1 <= result["sample_count"] <= 7_000_000:
        raise ValueError("invalid PDF refiner sample count")
    observations = result["observations"]
    observation_keys = {"orientation", "polarity", "profiles", "validated_profiles",
                        "guard_tracks", "edge_residual_modules", "status"}
    if not isinstance(observations, list) or not 1 <= len(observations) <= 512:
        raise ValueError("invalid PDF refiner observations")
    for observation in observations:
        if not isinstance(observation, dict) or set(observation) != observation_keys:
            raise ValueError("invalid PDF refiner observation schema")
        if (type(observation["orientation"]) is not int or not 0 <= observation["orientation"] <= 3
                or observation["polarity"] not in ("dark", "light")
                or type(observation["profiles"]) is not int or not 1 <= observation["profiles"] <= 64
                or type(observation["validated_profiles"]) is not int
                or not 0 <= observation["validated_profiles"] <= observation["profiles"]
                or type(observation["guard_tracks"]) is not int or not 0 <= observation["guard_tracks"] <= 7
                or type(observation["edge_residual_modules"]) not in (int, float)
                or not math.isfinite(observation["edge_residual_modules"])
                or observation["edge_residual_modules"] < 0
                or not isinstance(observation["status"], str) or not 1 <= len(observation["status"]) <= 1024):
            raise ValueError("invalid PDF refiner observation")
    canonical = _canonical_pdf417_json(evidence)
    if len(canonical) > 2_000_000:
        raise ValueError("PDF refiner evidence exceeds bound")
    expected = _hash(record["pdf_geometry_evidence_sha256"], 64, "pdf_geometry_evidence_sha256")
    if hashlib.sha256(canonical.encode("utf-8")).hexdigest() != expected:
        raise ValueError("PDF geometry evidence hash disagrees")


def reference_payload_display(barcode: ReferenceBarcode) -> str:
    """Reference-only presentation; binary is explicit, never invented text."""
    if barcode.value is not None:
        return barcode.value
    if barcode.payload_bytes is not None:
        return f"(binary, {len(barcode.payload_bytes)} bytes) hex:{barcode.payload_bytes.hex()}"
    return "(value unavailable)"


def _hash(value, length: int, name: str) -> str:
    """Require a fixed-width lowercase hexadecimal identity without coercion."""
    if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{%d}" % length, value) is None:
        raise ValueError(f"invalid {name}")
    return value


def _dimensions(width, height) -> None:
    """Require positive built-in pixel dimensions, excluding boolean sentinels."""
    if type(width) is not int or type(height) is not int or width <= 0 or height <= 0:
        raise ValueError("invalid reference image dimensions")


def _area(points) -> float:
    """Compute translated signed polygon area in squared pixel units."""
    if len(points) < 3:
        return 0.0
    x, y = points[0]
    return sum((a[0] - x) * (b[1] - y) - (a[1] - y) * (b[0] - x)
               for a, b in zip(points[1:-1], points[2:])) / 2


def _clipped_bounds(corners, width: int, height: int) -> tuple[int, int, int, int]:
    """Validate canonical SDK polygons and derive clipped exclusive bounds."""
    _dimensions(width, height)
    if (not isinstance(corners, (list, tuple)) or len(corners) != 8
            or any(type(v) not in (int, float) for v in corners)):
        raise ValueError("eight finite numeric reference corners required")
    try:
        if not all(math.isfinite(v) for v in corners):
            raise ValueError("eight finite numeric reference corners required")
        points = list(zip(corners[::2], corners[1::2]))
        crosses = [(b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
                   for a, b, c in zip(points, points[1:] + points[:1], points[2:] + points[:2])]
        area = _area(points)
        if (not math.isfinite(area) or area <= 1e-9
                or not all(math.isfinite(c) and c > 0 for c in crosses)
                or points[0] != min(points, key=lambda p: (p[1], p[0]))):
            raise ValueError("canonical clockwise nondegenerate reference polygon required")
        # Clip the actual polygon, not merely its AABB: a diagonal polygon can
        # have intersecting bounds while missing every in-image pixel.
        clipped = points
        for axis, edge, sign in ((0, 0, 1), (0, width, -1), (1, 0, 1), (1, height, -1)):
            output = []
            if not clipped:
                break
            previous = clipped[-1]
            pd = sign * (previous[axis] - edge)
            for current in clipped:
                cd = sign * (current[axis] - edge)
                if (pd < 0 < cd) or (cd < 0 < pd):
                    t = pd / (pd - cd)
                    output.append((previous[0] + t * (current[0] - previous[0]),
                                   previous[1] + t * (current[1] - previous[1])))
                if cd >= 0:
                    output.append(current)
                previous, pd = current, cd
            clipped = output
        if not math.isfinite(_area(clipped)) or _area(clipped) <= 1e-9:
            raise ValueError("reference polygon has no in-image area")
        xs, ys = corners[::2], corners[1::2]
        return (max(0, min(width, math.floor(min(xs)))),
                max(0, min(height, math.floor(min(ys)))),
                max(0, min(width, math.ceil(max(xs)))),
                max(0, min(height, math.ceil(max(ys)))))
    except (OverflowError, TypeError) as exc:
        raise ValueError("invalid reference polygon") from exc


def _unique_object(pairs):
    """Reject duplicate JSON keys rather than silently accepting a last override."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON field: {key}")
        result[key] = value
    return result


def _read_json(path: str | Path):
    """Read explicit UTF-8 JSON, rejecting duplicate keys and malformed text."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid reference JSON: {path}") from exc


def _parse_records(records, *, source_sha512: str, normalized_sha256: str,
                   width: int, height: int,
                   validation: _ReferenceValidation | None = None) -> tuple[ReferenceBarcode, ...]:
    """Validate positive-only records, including independently proven counted Data Matrix bytes."""
    _hash(source_sha512, 128, "source_sha512")
    _hash(normalized_sha256, 64, "normalized_sha256")
    _dimensions(width, height)
    if not isinstance(records, list):
        raise ValueError("reference sidecar must be a top-level array")
    result = []
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("reference barcode must be an object")
        if (type(record.get("sdk_type")) is not int
                or record["sdk_type"] not in (1, 2, 7, 8, 9, 10, 11, 12, 13, 15, 17, 20, 21, 22, 34)):
            raise ValueError("reference barcode has an unsupported SDK result type")
        if "sdk_subtype" not in record:
            raise ValueError("missing SDK subtype")
        symbology = symbology_for_sdk(record["sdk_type"], record["sdk_subtype"])
        if record.get("symbology") != symbology:
            raise ValueError("reference symbology does not match SDK type")
        if "value" not in record or (record["value"] is not None and not isinstance(record["value"], str)):
            raise ValueError("reference value must be SDK text or null")
        if record["sdk_type"] == 13 and not record["value"]:
            raise ValueError("QR reference requires nonempty verbatim SDK text")
        provenance = record.get("provenance")
        if not isinstance(provenance, dict):
            raise ValueError("missing reference provenance")
        observation = (validation is not None
                       and validation.validate_pdf417_observation(record, provenance))
        if not observation and "geometry_status" in record and record["geometry_status"] != "valid":
            raise ValueError("reference geometry status must be valid")
        if "source" in provenance and not isinstance(provenance["source"], str):
            raise ValueError("reference source must be an informative string")
        if (provenance.get("coverage") != "positive-only"
                or provenance.get("coordinate_system") != "exif-normalized-grayscale-pixels"
                or provenance.get("geometry_policy") not in (
                    "full-body", "support-only", "sdk-reported-unverified-extent")):
            raise ValueError("invalid reference coordinate policy or provenance")
        if (provenance["geometry_policy"] == "sdk-reported-unverified-extent"
                and record["sdk_type"] not in (15, 21) and not observation):
            raise ValueError("unverified reference extent is unsupported for this record")
        if (record["sdk_type"] in (1, 12, 13, 34)
                and provenance["geometry_policy"] != "full-body" and not observation):
            raise ValueError("matrix reference requires independently calibrated full matrix extent")
        _dimensions(provenance.get("width"), provenance.get("height"))
        # A supplied source label is merely presentation. Only the explicit
        # image identities and dimensions below bind this record to the frame.
        if (provenance.get("source_sha512") != source_sha512
                or provenance.get("normalized_sha256") != normalized_sha256
                or provenance["width"] != width or provenance["height"] != height):
            raise ValueError("reference hashes or dimensions do not match this image")
        library_hash = _hash(provenance.get("sdk_library_sha256"), 64, "sdk_library_sha256")
        if validation is not None:
            validation.validate_library(library_hash)
        _hash(provenance.get("calibration_id"), 64, "calibration_id")
        if not isinstance(provenance.get("sdk_version"), str) or not provenance["sdk_version"]:
            raise ValueError("missing SDK version")
        corners = record.get("corners")
        bounds = _clipped_bounds(corners, width, height)
        rect = record.get("rect")
        keys = ("left", "top", "right", "bottom")
        if (not isinstance(rect, dict) or set(rect) != set(keys)
                or any(type(rect[k]) is not int for k in keys)
                or tuple(rect[k] for k in keys) != bounds):
            raise ValueError("reference rect does not match clipped exclusive corner bounds")
        extra = dict(source=provenance.get("source"), geometry_status=record.get("geometry_status"))
        if record["sdk_type"] in (1, 12, 34):
            family = "datamatrix" if record["sdk_type"] == 1 else "pdf417"
            payload_policy = DATAMATRIX_PAYLOAD_POLICY if family == "datamatrix" else PDF417_PAYLOAD_POLICY
            payload_reader = counted_datamatrix_payload if family == "datamatrix" else counted_pdf417_payload
            if not (25 <= width <= 5000 and 25 <= height <= 5000):
                raise ValueError("unsupported counted-byte reference dimensions; no resizing")
            payload, value = payload_reader(record.get("payload_bytes_base64"), record.get("sdk_text_encoding"))
            if (record["value"] != value or type(record.get("payload_byte_length")) is not int
                    or record["payload_byte_length"] != len(payload)
                    or record.get("payload_sha256") != hashlib.sha256(payload).hexdigest()
                    or record.get("payload_policy") != payload_policy
                    or provenance.get("payload_policy") != payload_policy):
                raise ValueError("inconsistent Data Matrix byte/text policy")
            if record.get("sdk_text") is not None and not isinstance(record["sdk_text"], str):
                raise ValueError("invalid Data Matrix SDK presentation text")
            for name in ("configuration_sha256", "source_identity_sha256"):
                _hash(provenance.get(name), 64, name)
            if provenance.get("linear_profile") != family:
                raise ValueError("counted-byte family profile provenance required")
            if family == "pdf417" and not observation:
                validate_pdf417_metadata(record)
            raw = record.get("raw_corners")
            if (not isinstance(raw, list) or len(raw) != 8
                    or any(type(v) not in (int, float) or not math.isfinite(v) for v in raw)):
                raise ValueError("Data Matrix raw SDK corners required")
            units = provenance.get("coordinate_units")
            if units not in ("pixels", "percentage"):
                raise ValueError("Data Matrix calibrated raw coordinate units required")
            points = [(float(raw[i]) * (width / 100 if units == "percentage" else 1),
                       float(raw[i + 1]) * (height / 100 if units == "percentage" else 1))
                      for i in range(0, 8, 2)]
            if _area(points) < 0:
                points.reverse()
            start = min(range(4), key=lambda i: (points[i][1], points[i][0]))
            points = points[start:] + points[:start]
            sdk_corners = tuple(value for point in points for value in point)
            expected_corners = (record["pdf_geometry_evidence"]["sdk_corners"]
                                if family == "pdf417" and record.get("pdf_geometry_source") == "source-pixels"
                                else corners)
            if sdk_corners != tuple(expected_corners):
                raise ValueError("raw SDK and canonical seed corners disagree")
            if record.get("gs1") is not None and type(record["gs1"]) is not bool:
                raise ValueError("invalid Data Matrix GS1 metadata")
            for name in ("modules_count_x", "modules_count_y"):
                if record.get(name) is not None and (type(record[name]) is not int or record[name] <= 0):
                    raise ValueError("invalid Data Matrix module count")
            extra.update(payload_bytes=payload, declared_encoding=record.get("sdk_text_encoding"),
                         payload_byte_length=len(payload), payload_sha256=record["payload_sha256"],
                         calibration_id=provenance["calibration_id"],
                         configuration_sha256=provenance["configuration_sha256"],
                         source_identity_sha256=provenance["source_identity_sha256"],
                         sdk_text=record.get("sdk_text"), sdk_type=record["sdk_type"], sdk_subtype=record["sdk_subtype"],
                         gs1=record.get("gs1"), modules_count_x=record.get("modules_count_x"),
                         modules_count_y=record.get("modules_count_y"), raw_corners=tuple(raw))
            if family == "pdf417":
                if "pdf_variant" not in record:
                    raise ValueError("PDF variant metadata required")
                extra.update({name: record.get(name) for name in
                              ("pdf_variant", "pdf_variant_source", "pdf_rows", "pdf_columns",
                               "pdf_truncated", "pdf_ecc", "pdf_ecc_semantics", "pdf_image_evidence_sha256",
                               "pdf_geometry_source", "pdf_geometry_policy", "pdf_geometry_evidence_sha256")})
                extra["pdf_raw_fields"] = tuple(sorted(record["pdf_raw_fields"].items()))
                extra["pdf_codewords"] = (base64.b64decode(record["pdf_codewords_base64"], validate=True)
                                          if "pdf_codewords_base64" in record else None)
                extra["pdf_image_evidence_json"] = (
                    _canonical_pdf417_json(record["pdf_image_evidence"])
                    if "pdf_image_evidence" in record else None)
                extra["pdf_geometry_evidence_json"] = (
                    _canonical_pdf417_json(record["pdf_geometry_evidence"])
                    if "pdf_geometry_evidence" in record else None)
        result.append(ReferenceBarcode(symbology, record["value"], Region(*bounds, tuple(corners)), **extra))
    return tuple(result)


def load_reference_sidecar(path: str | Path, *, source_sha512: str,
                           normalized_sha256: str, width: int,
                           height: int) -> tuple[ReferenceBarcode, ...]:
    """Load immutable supported SDK positives, refusing malformed geometry.

    ``[]`` returns ``()`` and means no usable recorded positives, not absence of
    barcodes. I/O failures raise OSError; invalid JSON/geometry/identity raises
    ValueError. No image pixels or mutable JSON objects are retained.
    Data Matrix owns counted bytes, length/hash, the declared encoding and raw SDK
    presentation Text separately. Its strict optional value may be absent for binary
    data. Full-body calibration/configuration/source provenance and raw/canonical
    coordinate agreement are mandatory; no shipping decoder or result ID is added.
    EAN/UPC, Code 128, GS1-128, Code 39, Code 93, Code 11, Interleaved 2 of 5
    QR Code and ITF-14 retain their actual SDK symbology and verbatim payload, including controls
    and whitespace. ITF-14 is not relabeled as Interleaved 2 of 5; GS1-128 is not
    reformatted into application identifiers. No checksum validation, UPC expansion
    or leading-zero normalization is performed. An explicit geometry status must
    be ``"valid"``; sidecars without that optional field remain supported.
    ITF sidecars may retain SDK-reported unverified extent for manual review.
    PDF417 and MicroPDF417 require full-body extent and complete variant provenance.
    The path is explicit: no adjacent-file search or workspace root is consulted.
    source_sha512 hashes encoded source bytes; normalized_sha256 hashes the
    caller's normalized raster. width/height describe that same raster. Callers
    may select another sidecar explicitly, but cannot bypass identity validation
    through its informational ``source`` label or metadata overrides.
    """
    return _parse_records(_read_json(path), source_sha512=source_sha512,
                          normalized_sha256=normalized_sha256, width=width, height=height)
