# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Independent mandatory truth, ownership and replay for named generated cases.

Generator and imaging imports are deliberately confined to input preparation and
reauthentication: importing the functional checker never starts a writer.
"""
from __future__ import annotations
import hashlib
import json
import math
import sys
from contextlib import nullcontext
from io import BytesIO
from pathlib import Path
from threading import Lock
from time import monotonic_ns

MARKER = "predetermined-special-cases-v1"
_AZTEC_CONTROL_FIELDS = ("compact", "layers", "gs1", "reader_initialization", "eci_controls",
                         "sequence_index", "sequence_count")
MAXICODE_CONTROL_FIELDS = ("mode", "postal_code", "country_code", "service_class",
                           "eci_controls", "sequence_index", "sequence_count")
_MAXICODE_CORRECTION_FIELDS = ("primary_corrected_codewords", "secondary_corrected_codewords")
DOTCODE_CONTROL_FIELDS = ("rows", "columns", "mask", "gs1", "reader_programming", "macro_format",
                          "eci_controls", "sequence_index", "sequence_count")

HAN_XIN_CONTROL_FIELDS = ("version", "level", "mask", "gs1", "eci_controls")


def han_xin_reference_info(info, text, payload):
    """Project independent printed-message truth, not a decoder observation."""
    from raw_protocol import validate_han_xin_info

    physical = {field: info[field] for field in HAN_XIN_CONTROL_FIELDS}
    expected = {**physical, "payload_bytes": list(payload), "has_text": text is not None,
                "corrected_codewords": 0}
    validate_han_xin_info({"symbology": "HAN_XIN", "text": "" if text is None else text,
                          "votes": 1, "scanlines": 0, "han_xin_info": expected})
    del expected["corrected_codewords"]  # Scene effects can require payload RS repairs.
    return expected


def han_xin_control(reference):
    from raw_protocol import symbology_id

    image = reference["image"]
    family = symbology_id("HAN_XIN")
    bodies = [{"symbology": family, "text": obj["value"], "payloadHex": obj["payload_bytes_hex"],
               "corners": obj["corners"], "han_xin_info": obj["han_xin_info"]}
              for obj in reference["objects"]]
    return {"symbology": family, "width": image["width"], "height": image["height"],
            "stride": image["width"], "sha256": image["normalized_sha256"], "bodies": bodies,
            "decode_corners": reference["decode_corners"],
            "localization_corners": reference["localization_corners"]}

# The completed EAN/UPC reports are raw7/options3, with two separate ITF bits.
# This vocabulary is for retained evidence only, never for a live request.
RETAINED_EAN_TYPES = ("CODE_128", "CODE_39", "CODE_93", "ITF", "ITF_14", "QR_CODE",
                      "DATA_MATRIX", "PDF417", "MICROPDF417", "AZTEC", "MAXICODE",
                      "GS1_DATABAR", "DOTCODE", "EAN_UPC")
RETAINED_EAN_ALL = 0x3fff0
RETAINED_ITF_TYPES = ("CODE_128", "CODE_39", "CODE_93", "QR_CODE", "DATA_MATRIX",
                      "PDF417", "MICROPDF417", "AZTEC", "MAXICODE", "GS1_DATABAR",
                      "DOTCODE", "EAN_UPC", "ITF")
RETAINED_ITF_ALL = 0x7fe70
_REFINED_FAMILIES = ("QR_CODE", "PDF417", "GS1_DATABAR")
_REFINED_IDS = (10, 12, 16)
RETAINED_EAN_ONLY = 0x20000
_RETAINED_EAN_POLICIES = ("IGNORE", "READ_IF_FOUND", "REQUIRE_2", "REQUIRE_5", "REQUIRE_2_OR_5")


def comparison_error(message, assertion, expected, observed):
    """Keep the original assertion type and message in durable evidence."""
    error = AssertionError(message)
    error.mismatch = {"assertion": assertion, "expected": expected, "observed": observed}
    return error


def retained_ean_options(budget_ms, mask, policy, cap):
    return {"protocol_version": 7, "options_contract": 3, "budget_ms": budget_ms,
            "enabled_mask": mask, "ean_upc_subtypes": 15, "supplement_policy": policy,
            "max_regions": cap}


def data_bar_reference_info(info, text, payload):
    """Translate recipe hex octets without modifying the source-bound sidecar."""
    from raw_protocol import validate_data_bar_info
    if (type(text) is not str or text.encode("ascii") != payload or type(info) is not dict
            or type(info.get("extra_packets")) is not list):
        raise ValueError("invalid DataBar reference payload")
    packets = []
    for packet in info["extra_packets"]:
        if type(packet) is not dict or set(packet) != {"identifier", "bytes_hex"}:
            raise ValueError("invalid DataBar reference packet")
        raw = bytes.fromhex(packet["bytes_hex"])
        if raw.hex() != packet["bytes_hex"]:
            raise ValueError("noncanonical DataBar reference packet")
        packets.append({"identifier": packet["identifier"], "bytes": list(raw)})
    wire = {**info, "extra_packets": packets}
    validate_data_bar_info({"symbology": "GS1_DATABAR", "text": text, "data_bar_info": wire,
                            "votes": 2, "scanlines": 2})
    return wire


def databar_control(reference):
    """Project a named pixel artifact to the public functional control schema."""
    from raw_protocol import symbology_id

    image = reference["image"]
    common = {"symbology": 16, "width": image["width"], "height": image["height"],
              "stride": image["width"], "sha256": image["normalized_sha256"],
              "decode_corners": reference["decode_corners"],
              "localization_corners": reference["localization_corners"]}
    bodies = []
    for obj in reference["objects"]:
        body = {"symbology": symbology_id(obj["symbology"]), "corners": obj["corners"],
                "text": obj["value"], "payloadHex": obj["payload_bytes_hex"]}
        fields = ("shape", "data_bar_info") if obj["symbology"] == "GS1_DATABAR" else ("variant", "rows", "columns")
        body.update({field: obj[field] for field in fields})
        if obj["symbology"] == "GS1_DATABAR":
            body["primary_corners"] = obj["primary_corners"]
        bodies.append(body)
    return {**common, **(bodies[0] if len(bodies) == 1 else {"bodies": bodies})}


def dotcode_expected_info(info):
    """Project source dimensions to the odd-row wire orientation.

    A quarter turn maps both checkerboard folds onto the same transmitted stream.
    The source recipe keeps the writer dimensions; recognition cannot distinguish them.
    """
    if (type(info) is not dict or set(info) != set(DOTCODE_CONTROL_FIELDS)
            or any(type(info[key]) is not int for key in ("rows", "columns"))):
        raise ValueError("invalid DotCode reference metadata")
    rows, columns = info["rows"], info["columns"]
    return {**info, "rows": columns, "columns": rows} if rows % 2 == 0 else dict(info)


def dotcode_reference_info(info, text, payload):
    """Turn stable recipe truth into a typed result without assuming correction evidence."""
    from raw_protocol import validate_dotcode_info

    wire = {**dotcode_expected_info(info), "payload_bytes": list(payload), "has_text": text is not None,
            "corrected_codewords": 0}
    validate_dotcode_info({"symbology": "DOTCODE", "text": "" if text is None else text,
                           "votes": 1, "scanlines": 0, "dotcode_info": wire})
    return wire


def dotcode_control(reference):
    """Keep recognized bodies, independent supplied quads, and localization truth separate."""
    from raw_protocol import symbology_id

    image = reference["image"]
    common = {"symbology": 17, "width": image["width"], "height": image["height"],
              "stride": image["width"], "sha256": image["normalized_sha256"],
              "decode_corners": reference["decode_corners"],
              "localization_corners": reference["localization_corners"]}
    bodies = []
    for obj in reference["objects"]:
        body = {"symbology": symbology_id(obj["symbology"]), "corners": obj["corners"],
                "text": obj["value"], "payloadHex": obj["payload_bytes_hex"]}
        if obj["symbology"] == "DOTCODE":
            body["dotcode_info"] = dotcode_expected_info(obj["dotcode_info"])
            body.update(reference["required_metadata"]["dotcode_info"])
        bodies.append(body)
    return {**common, **(bodies[0] if len(bodies) == 1 else {"bodies": bodies})}


def ean_upc_fields(obj):
    """Project authenticated sidecar truth to the shared fixture properties."""
    return {"retailSubtype": obj["retail_subtype"], "retailPrimary": obj["retail_primary"],
            "retailSupplement": obj["retail_supplement"], "primaryCorners": obj["primary_corners"]}


def ean_upc_control(reference):
    """Keep supplied primary-only quads distinct from optional-policy results."""
    from raw_protocol import symbology_id

    image = reference["image"]
    common = {"symbology": symbology_id("EAN_UPC"), "width": image["width"], "height": image["height"],
              "stride": image["width"], "sha256": image["normalized_sha256"],
              "decode_corners": reference["decode_corners"],
              "localization_corners": reference["localization_corners"]}
    bodies = []
    for obj in reference["objects"]:
        body = {"symbology": symbology_id(obj["symbology"]), "corners": obj["corners"],
                "text": obj["value"], "payloadHex": obj["payload_bytes_hex"]}
        if obj["symbology"] == "EAN_UPC":
            body.update(ean_upc_fields(obj))
        bodies.append(body)
    return {**common, **(bodies[0] if len(bodies) == 1 else {"bodies": bodies})}


def itf_control(reference):
    """Project independent ITF bodies without conflating them with supplied quads."""
    from raw_protocol import symbology_id

    image = reference["image"]
    common = {"symbology": symbology_id("ITF"), "width": image["width"], "height": image["height"],
              "stride": image["width"], "sha256": image["normalized_sha256"],
              "decode_corners": reference["decode_corners"],
              "localization_corners": reference["localization_corners"]}
    bodies = [{"symbology": symbology_id(obj["symbology"]), "corners": obj["corners"],
               "text": obj["value"], "payloadHex": obj["payload_bytes_hex"],
               **({"itfSubtype": obj["itf_subtype"]} if obj["symbology"] == "ITF" else {})}
              for obj in reference["objects"]]
    return {**common, **(bodies[0] if len(bodies) == 1 else {"bodies": bodies})}

def family_control(reference, symbology):
    """Project independent physical truth, supplied quads and localization evidence."""
    from raw_protocol import symbology_id

    image = reference["image"]
    family = symbology_id(symbology)
    common = {"symbology": family, "width": image["width"], "height": image["height"],
              "stride": image["width"], "sha256": image["normalized_sha256"],
              "decode_corners": reference["decode_corners"],
              "localization_corners": reference["localization_corners"]}
    bodies = []
    for obj in reference["objects"]:
        body = {"symbology": symbology_id(obj["symbology"]), "corners": obj["corners"],
                "text": obj["value"], "payloadHex": obj["payload_bytes_hex"]}
        keys = ("qr_subtype", "qr_version", "qr_error", "qr_mask", "encoding") if family == 10 else (
            "pdf417_subtype", "variant", "rows", "columns", "eci", "macro_info", "reader_initialization")
        body.update({key: obj[key] for key in keys if key in obj})
        for typed in ("qr_info", "pdf417_info"):
            if typed in obj:
                body[typed] = obj[typed]
        bodies.append(body)
    locations = common["localization_corners"]
    local_qr = reference["required_metadata"].get("qr_localization_subtypes")
    if local_qr is not None:
        if len(local_qr) != len(locations):
            raise ValueError("inconsistent independently observed QR geometry")
        common["localization_bodies"] = [{"symbology": family, "qr_subtype": subtype} for subtype in local_qr]
    elif len(locations) == len(bodies):
        common["localization_bodies"] = bodies
    else:
        raise ValueError("missing independently observed stack geometry")
    return {**common, **(bodies[0] if len(bodies) == 1 else {"bodies": bodies})}


def _body_enabled(body, mask, qr, pdf417, databar):
    from raw_protocol import DATABAR_SUBTYPES, PDF417_SUBTYPES, QR_SUBTYPES

    family = body["symbology"]
    if not mask & (1 << (family - 1)):
        return False
    if family == 10 and "qr_subtype" in body:
        return bool(qr & (1 << QR_SUBTYPES.index(body["qr_subtype"])))
    if family == 12 and ("pdf417_subtype" in body or "variant" in body):
        subtype = body.get("pdf417_subtype")
        if subtype is None:
            subtype = "MICROPDF417" if body["variant"] == "micro" else "STANDARD"
        return bool(pdf417 & (1 << PDF417_SUBTYPES.index(subtype)))
    if family == 16 and "data_bar_info" in body:
        layout = body["data_bar_info"]["layout"]
        if layout == "OMNIDIRECTIONAL_OR_TRUNCATED":
            return bool(databar & 3)
        if layout == "STACKED_UNSPECIFIED":
            return bool(databar & 12)
        return bool(databar & (1 << DATABAR_SUBTYPES.index(layout)))
    return True


def _itf_bodies(bodies, subtypes, minimum, maximum):
    from raw_protocol import ITF_SUBTYPES

    for body in bodies:
        if "itfSubtype" not in body:
            yield body
        elif (subtypes & (1 << ITF_SUBTYPES.index(body["itfSubtype"]))
              and len(body["text"]) >= minimum and (maximum == -1 or len(body["text"]) <= maximum)):
            yield body


def _ean_upc_bodies(bodies, subtypes, policy):
    from raw_protocol import RETAIL_SUBTYPES

    for body in bodies:
        if "retailSubtype" not in body:
            yield body
            continue
        if not subtypes & (1 << RETAIL_SUBTYPES.index(body["retailSubtype"])):
            continue
        suffix = body["retailSupplement"]
        length = len(suffix) if suffix is not None else 0
        if (policy == 2 and length != 2 or policy == 3 and length != 5
                or policy == 4 and not length):
            continue
        if policy == 0:
            text = body["retailPrimary"]
            yield {**body, "text": text, "payloadHex": text.encode("ascii").hex(),
                   "retailSupplement": None, "corners": body["primaryCorners"]}
        else:
            yield body


def _databar_primary_body(body):
    """Project independent primary truth without changing the composite fixture."""
    info = body.get("data_bar_info")
    if info is None or info["linkage"] not in ("CC_A", "CC_B"):
        return body
    payload = bytes.fromhex(body["payloadHex"])[:info["primary_length"]]
    return {**body, "text": payload.decode("ascii"), "payloadHex": payload.hex(),
            "corners": body["primary_corners"],
            "data_bar_info": {**info, "linkage": "LINKED_UNREAD", "secondary_offset": None,
                              "extra_packets": []}}


def check_databar_result(result, control, operation, *, budget_ms=None, symbology_mask=None):
    from raw_protocol import ALL_FAMILIES
    if symbology_mask is None:
        symbology_mask = ALL_FAMILIES
    check_body_result(result, control, operation, budget_ms=budget_ms, symbology_mask=symbology_mask)


def check_body_result(result, control, operation, *, symbology_mask, budget_ms=None,
                      ean_upc_subtypes=15, supplement_policy=0, itf_subtypes=7,
                      itf_min_length=0, itf_max_length=-1,
                      qr_subtypes=7, pdf417_subtypes=3, databar_subtypes=127,
                      databar_read_linked_component=1):
    from barry.geometry import canonical_corners, polygon_iou
    from test_support import maximum_matching
    from raw_protocol import request_options, validate_dotcode_info, validate_ean_upc_info, validate_itf_info

    dotcode = control["symbology"] == 17
    retail = control["symbology"] == 18
    itf = control["symbology"] == 19
    han_xin = control["symbology"] == 20
    candidate_proposals = (retail or itf) and operation == "find_regions"
    refined = control["symbology"] in _REFINED_IDS
    label = {10: "QR", 12: "PDF417", 16: "DataBar", 17: "DotCode",
             18: "EAN/UPC", 19: "ITF", 20: "Han Xin"}[control["symbology"]]

    def eligible(body):
        return _body_enabled(body, symbology_mask, qr_subtypes, pdf417_subtypes, databar_subtypes)

    if (type(result.get("complete")) is not bool
            or result.get("stop_reason") not in ("complete", "region_limit", "work_limit")
            or result["complete"] != (result["stop_reason"] == "complete")):
        raise AssertionError(f"{label} operation missed its entry deadline or has invalid completion metadata")
    if (control["symbology"] in (10, 12) or dotcode or retail or itf or han_xin or budget_ms is not None) and any(
            type(result.get(key)) not in (int, float) or not math.isfinite(result[key])
            or result[key] < 0 or budget_ms is not None and result[key] > budget_ms
            for key in ("elapsed_ms", "outer_elapsed_ms")):
        raise AssertionError(f"{label} operation exceeded its API or caller-side clock budget")
    bodies = control["bodies"] if "bodies" in control else [control]
    request = request_options(budget_ms or 0, symbology_mask, ean_upc_subtypes, supplement_policy, 32,
                              itf_subtypes=itf_subtypes, itf_min_length=itf_min_length,
                              itf_max_length=itf_max_length) if retail or itf else None
    if operation == "find_regions":
        records = result.get("regions")
        locations = control["localization_corners"]
        if retail or itf:
            # Geometry need not decode; do not apply physical result subtype,
            # digit bounds or attachment policy to localization candidates.
            nested_subtypes = ean_upc_subtypes if retail else itf_subtypes
            family = control["symbology"]
            if not bodies:
                locations = locations if symbology_mask & (1 << (family - 1)) and nested_subtypes else []
            else:
                locations = [corners for body, corners in zip(bodies, locations, strict=True)
                             if symbology_mask & (1 << (body["symbology"] - 1))
                             and (body["symbology"] != family or nested_subtypes)]
        elif han_xin:
            locations = locations if symbology_mask & (1 << 19) else []
        elif any(body["symbology"] != control["symbology"] for body in bodies):
            locations = [corners for body, corners in zip(bodies, locations, strict=True) if eligible(body)]
        elif "localization_bodies" in control:
            locations = [corners for body, corners in zip(control["localization_bodies"], locations, strict=True)
                         if eligible(body)]
        elif refined and bodies and len(bodies) == len(locations):
            locations = [corners for body, corners in zip(bodies, locations, strict=True) if eligible(body)]
        bodies = [{"corners": corners} for corners in locations]
        if "barcodes" in result or any(
                "text" in r or any(key.endswith("_info") for key in r) for r in (records or ())):
            raise comparison_error("Find Regions returned decoded data", "Find Regions result shape",
                                   "Geometry only", "Contains decoded data")
    else:
        records = result.get("barcodes")
        bodies = [body for body in bodies if eligible(body)]
        if not databar_read_linked_component:
            bodies = [_databar_primary_body(body) for body in bodies]
        if retail:
            bodies = list(_ean_upc_bodies(bodies, ean_upc_subtypes, supplement_policy))
        if itf:
            bodies = list(_itf_bodies(bodies, itf_subtypes, itf_min_length, itf_max_length))
        if operation == "decode_regions" and result.get("localization_ms") != 0:
            raise comparison_error("supplied-region decode unexpectedly localized",
                                   "Localization time (ms)", 0, result.get("localization_ms"))
    if not isinstance(records, (list, tuple)):
        raise AssertionError(f"{label} did not return a counted record list")
    if candidate_proposals:
        # Ordinary linear localization returns candidates, not decoded bodies.
        # Verify candidate visibility and policy independence separately from
        # the exact decoded multiplicity and fitted footprint below.
        effective_mask = symbology_mask
        if not ean_upc_subtypes:
            effective_mask &= ~(1 << 17)
        if not itf_subtypes:
            effective_mask &= ~(1 << 18)
        if len(records) > 32 or (not effective_mask and records):
            raise AssertionError(f"{label} localization did not honor the selection or region cap")
    elif len(records) != len(bodies):
        raise comparison_error(f"wrong number of {label} bodies: expected {len(bodies)}",
                               "Body count", len(bodies), len(records))
    edges = []
    for record in records:
        if dotcode and operation != "find_regions":
            try:
                validate_dotcode_info(record)
            except ValueError as error:
                raise AssertionError("invalid typed metadata in DotCode control result") from error
        if retail and operation != "find_regions":
            try:
                validate_ean_upc_info(record, request)
            except ValueError as error:
                raise AssertionError("invalid typed metadata in retail control result") from error
        if itf and operation != "find_regions":
            try:
                validate_itf_info(record, request)
            except ValueError as error:
                raise AssertionError("invalid typed metadata in ITF control result") from error
        corners = canonical_corners(record["corners"])
        if retail or itf:
            if not (0 <= record["left"] < record["right"] <= control["width"]
                    and 0 <= record["top"] < record["bottom"] <= control["height"]):
                raise AssertionError(f"{label} control returned out-of-frame bounds")
        matches = []
        for index, body in enumerate(bodies):
            overlap = polygon_iou(corners, body["corners"])
            if (candidate_proposals and overlap <= 0.) or (not candidate_proposals and overlap < .80):
                continue
            if operation != "find_regions":
                try:
                    check_control_record(record, body)
                except AssertionError:
                    continue
            matches.append(index)
        edges.append(matches)
    if len(maximum_matching(edges, len(bodies))) != len(bodies):
        if candidate_proposals:
            raise AssertionError(f"{label} localization lost a distinct geometry proposal over an enabled body")
        raise AssertionError(f"{label} bodies did not jointly match exact bytes, metadata and IoU ≥ .80")


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(",", ":"))


def _hash(path, algorithm="sha256"):
    return hashlib.new(algorithm, Path(path).read_bytes()).hexdigest()


def _loads(text):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result
    def invalid(value):
        raise ValueError("nonfinite JSON number: " + value)
    def finite(value):
        number = float(value)
        if not math.isfinite(number):
            invalid(value)
        return number
    return json.loads(text, object_pairs_hook=pairs, parse_constant=invalid, parse_float=finite)


def _read(path):
    return _loads(Path(path).read_text(encoding="utf-8"))


def _member(root, name):
    if type(name) is not str or not name or "\\" in name:
        raise ValueError("invalid special evidence member")
    relative = Path(name)
    if relative.is_absolute() or any(part in (".", "..") for part in name.split("/")):
        raise ValueError("escaping special evidence member")
    path = root / relative
    for component in (root, *(root / Path(*relative.parts[:i]) for i in range(1, len(relative.parts) + 1))):
        if component.is_symlink():
            raise ValueError("symlink special evidence member")
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("escaping special evidence member")
    return path


def select_types(symbologies=None):
    """Canonical, deduplicated selection without importing the image producer."""
    from raw_protocol import SYMBOLOGY_NAMES
    if symbologies is None:
        return list(SYMBOLOGY_NAMES)
    values = list(symbologies)
    if values == ["all"]:
        return list(SYMBOLOGY_NAMES)
    if not values or any(type(name) is not str or name not in SYMBOLOGY_NAMES for name in values):
        raise ValueError("symbology must contain canonical names, or all alone")
    return list(dict.fromkeys(values))


def check_control_result(result, control, operation):
    """Require exact type/text/counted bytes and multiplicity, including partials."""
    if control["symbology"] in (16, 17, 18):
        from raw_protocol import ALL_FAMILIES
        check_body_result(result, control, operation, symbology_mask=ALL_FAMILIES)
        return
    records = result.get("barcodes")
    if not isinstance(records, (list, tuple)) or len(records) != 1:
        count = len(records) if isinstance(records, (list, tuple)) else None
        raise comparison_error(
            f"expected exactly one barcode, received {len(records) if isinstance(records, list) else records}",
            "Barcode count", 1, count)
    check_control_record(records[0], control)
    if operation == "decode_regions" and result.get("localization_ms") != 0:
        raise comparison_error("supplied-region decode unexpectedly localized",
                               "Localization time (ms)", 0, result.get("localization_ms"))


def check_control_record(record, control):
    """Match one record to its independent truth after multiplicity is established."""
    from raw_protocol import SYMBOLOGY_IDS, validate_aztec_info, validate_maxicode_info, validate_qr_info
    name = SYMBOLOGY_IDS[control["symbology"]]
    expected_text = control["text"]
    if record.get("symbology") != name:
        raise comparison_error("decoded family differs from independent truth",
                               "Decoded family", name, record.get("symbology"))
    if record.get("text") != ("" if expected_text is None else expected_text):
        raise comparison_error("decoded text differs from independent truth",
                               "Decoded text", "" if expected_text is None else expected_text, record.get("text"))
    if name == "AZTEC":
        try:
            validate_aztec_info(record)
        except ValueError as error:
            raise AssertionError("invalid typed Aztec result: " + str(error)) from error
        metadata = record["aztec_info"]
        if (metadata["has_text"] is not (expected_text is not None)
                or bytes(metadata["payload_bytes"]).hex() != control["payloadHex"]):
            raise AssertionError("counted Aztec payload/text-presence differs from independent truth")
        if ("compact" if metadata["compact"] else "full") != control["variant"]:
            raise AssertionError("Aztec variant differs from independent truth")
        for field in _AZTEC_CONTROL_FIELDS:
            if metadata[field] != control[field]:
                raise AssertionError("wrong Aztec control metadata: " + field)
        if bytes(metadata["sequence_id_bytes"]).hex() != control["sequence_id_bytes_hex"]:
            raise AssertionError("Aztec append identifier differs from independent truth")
    elif name == "MAXICODE":
        try:
            validate_maxicode_info(record)
        except ValueError as error:
            raise AssertionError("invalid typed MaxiCode result: " + str(error)) from error
        metadata = record["maxicode_info"]
        if (metadata["has_text"] is not (expected_text is not None)
                or bytes(metadata["payload_bytes"]).hex() != control["payloadHex"]):
            raise AssertionError("counted MaxiCode payload/text-presence differs from independent truth")
        for field in MAXICODE_CONTROL_FIELDS:
            if metadata[field] != control[field]:
                raise AssertionError("wrong MaxiCode control metadata: " + field)
        for field in _MAXICODE_CORRECTION_FIELDS:
            if field in control and metadata[field] != control[field]:
                raise AssertionError("wrong MaxiCode control metadata: " + field)
    elif name == "GS1_DATABAR":
        from raw_protocol import validate_data_bar_info
        try:
            validate_data_bar_info(record)
            reference = data_bar_reference_info(control["data_bar_info"], expected_text,
                                                bytes.fromhex(control["payloadHex"]))
        except ValueError as error:
            raise AssertionError("invalid typed DataBar result or reference: " + str(error)) from error
        if record["data_bar_info"] != reference:
            raise AssertionError("wrong DataBar layout, component boundary or additional packet")
    elif name == "DOTCODE":
        from raw_protocol import validate_dotcode_info
        try:
            validate_dotcode_info(record)
            reference = dotcode_reference_info(control["dotcode_info"], expected_text,
                                               bytes.fromhex(control["payloadHex"]))
        except ValueError as error:
            raise AssertionError("invalid typed DotCode result or reference: " + str(error)) from error
        metadata = record["dotcode_info"]
        correction = "corrected_codewords"
        if (any(metadata[field] != reference[field] for field in reference if field != correction)
                or correction in control and metadata[correction] != control[correction]):
            raise AssertionError("wrong DotCode bytes, controls, layout, or required correction evidence")
    elif name == "HAN_XIN":
        from raw_protocol import validate_han_xin_info

        try:
            reference = han_xin_reference_info(control["han_xin_info"], expected_text,
                                                bytes.fromhex(control["payloadHex"]))
            validate_han_xin_info(record)
        except (ValueError, KeyError, TypeError) as error:
            raise AssertionError("invalid typed Han Xin result or reference: " + str(error)) from error
        metadata = record["han_xin_info"]
        if (any(metadata[field] != value for field, value in reference.items())
                or "corrected_codewords" in control["han_xin_info"] and
                metadata["corrected_codewords"] != control["han_xin_info"]["corrected_codewords"]):
            raise AssertionError("wrong Han Xin bytes, encoding controls, or physical layout")
    elif name == "QR_CODE" and "qr_subtype" in control:
        try:
            validate_qr_info(record)
        except ValueError as error:
            raise AssertionError("invalid typed QR result: " + str(error)) from error
        metadata = record["qr_info"]
        for source, field in (("qr_subtype", "subtype"), ("qr_version", "version"),
                              ("qr_error", "error_correction"), ("qr_mask", "mask")):
            if metadata.get(field) != control[source]:
                raise AssertionError("QR physical layout differs from independent truth: " + field)
        if record["text"].encode(control["encoding"]).hex() != control["payloadHex"]:
            raise AssertionError("QR text differs from independently transcribed bytes")
        if "qr_info" in control:
            _check_required_metadata(record, {"qr_info": control["qr_info"]})
    elif name in ("DATA_MATRIX", "PDF417"):
        metadata = record.get("data_matrix_info") if name == "DATA_MATRIX" else record.get("pdf417_info")
        if (not isinstance(metadata, dict) or metadata.get("has_text") is not (expected_text is not None)
                or bytes(metadata.get("payload_bytes", ())).hex() != control["payloadHex"]):
            raise AssertionError("counted payload/text-presence differs from independent truth")
        if "variant" in control and metadata.get("variant") != control["variant"]:
            raise AssertionError("PDF variant differs from requested full/Compact/Micro witness")
        if any(metadata.get(field) != control[field] for field in ("rows", "columns") if field in control):
            raise AssertionError("PDF dimensions differ from independent truth")
        for field in ("eci", "macro_info", "reader_initialization"):
            if field in control and metadata.get(field) != control[field]:
                raise AssertionError("PDF control metadata differs from independent truth: " + field)
        if "pdf417_info" in control:
            _check_required_metadata(record, {"pdf417_info": control["pdf417_info"]})
    elif name == "EAN_UPC":
        if (record.get("ean_upc_info") != {"subtype": control["retailSubtype"],
                                         "supplement": control["retailSupplement"]}
                or expected_text != control["retailPrimary"] + (control["retailSupplement"] or "")
                or record["text"].encode("ascii").hex() != control["payloadHex"]):
            raise AssertionError("retail subtype, primary or counted supplement differs from independent truth")
    elif name == "ITF":
        if (record.get("itf_info") != {"subtype": control["itfSubtype"]}
                or record["text"].encode("ascii").hex() != control["payloadHex"]):
            raise AssertionError("ITF subtype or exact digits differ from independent truth")
    elif record["text"].encode("utf-8").hex() != control["payloadHex"]:
        raise comparison_error("decoded UTF-8 payload differs from independent truth",
                               "UTF-8 payload (hex)", control["payloadHex"], record["text"].encode("utf-8").hex())


def control_regions(control, *, primary_only=False):
    """Supply independent pixel-edge truth, never expected recognition hints."""
    from barry import Region
    if primary_only:
        corners_list = [control["primary_corners"]]
    else:
        corners_list = control["decode_corners"] if "decode_corners" in control else [control["corners"]]
    regions = []
    for values in corners_list:
        corners = tuple(values)
        xs, ys = corners[::2], corners[1::2]
        regions.append(Region(max(0, math.floor(min(xs))), max(0, math.floor(min(ys))),
                              min(control["width"], math.ceil(max(xs))), min(control["height"], math.ceil(max(ys))), corners))
    return regions


def check_special_result(result, case, operation, *, symbology_mask=None, supplement_policy=0, **nested):
    if case["control"]["symbology"] in (*_REFINED_IDS, 17, 18, 19, 20):
        from raw_protocol import ALL_FAMILIES
        if symbology_mask is None:
            symbology_mask = ALL_FAMILIES
        check_body_result(result, case["control"], operation, symbology_mask=symbology_mask,
                          supplement_policy=supplement_policy, **nested)
        if operation != "find_regions" and len(result["barcodes"]) == 1:
            _check_required_metadata(result["barcodes"][0], case["required_metadata"])
        return
    check_control_result(result, case["control"], operation)
    record = result["barcodes"][0]
    if record["symbology"] in ("AZTEC", "MAXICODE"):
        from barry.geometry import canonical_corners, polygon_iou
        label = "Aztec" if record["symbology"] == "AZTEC" else "MaxiCode"
        corners = record.get("corners")
        if type(corners) is not list or len(corners) != 8 or any(type(v) not in (int, float) for v in corners):
            raise AssertionError(f"{label} result requires a numeric body quadrilateral")
        if polygon_iou(canonical_corners(corners), case["control"]["corners"]) < .80:
            raise AssertionError(f"{label} body polygon IoU below .80")
    _check_required_metadata(record, case["required_metadata"])


def _check_required_metadata(record, metadata):
    for field, expected in metadata.items():
        # Authenticated fixture construction and localization facts have no result fields.
        if field in ("itf_prints", "qr_localization_subtypes"):
            continue
        actual = record.get(field)
        if type(actual) is not dict:
            raise AssertionError("missing required special metadata: " + field)
        for name, value in expected.items():
            if type(actual.get(name)) is not type(value) or actual[name] != value:
                metric = field + "." + name
                raise comparison_error("wrong required special metadata: " + metric,
                                       metric, value, actual.get(name))


def _source_imports():
    tests = str(Path(__file__).resolve().parents[1] / "tests")
    if tests not in sys.path:
        sys.path.insert(0, tests)


def _case_truth(symbology, reference, normalized_sha256):
    """Project the same independent recognition and geometry truth in both storage modes."""
    from raw_protocol import symbology_id

    projectors = {"GS1_DATABAR": databar_control, "DOTCODE": dotcode_control,
                  "EAN_UPC": ean_upc_control, "ITF": itf_control, "HAN_XIN": han_xin_control}
    if symbology in ("QR_CODE", "PDF417"):
        control = family_control(reference, symbology)
    elif symbology in projectors:
        control = projectors[symbology](reference)
    else:
        obj = reference["objects"][0]
        image = reference["image"]
        control = {"symbology": symbology_id(symbology), "text": obj["value"],
                   "payloadHex": bytes.fromhex(obj["payload_bytes_hex"]).hex(),
                   "width": image["width"], "height": image["height"],
                   "stride": image["width"], "corners": obj["corners"], "sha256": image["normalized_sha256"]}
        if symbology == "AZTEC":
            control.update({key: obj[key] for key in (*_AZTEC_CONTROL_FIELDS, "variant", "sequence_id_bytes_hex")})
        elif symbology == "MAXICODE":
            control.update({key: obj[key] for key in MAXICODE_CONTROL_FIELDS})
    if control["sha256"] != normalized_sha256:
        raise ValueError("changed named control normalized pixels")
    return {"control": control, "required_metadata": reference["required_metadata"]}


def _artifact_hashes(item, image):
    return {"image_sha256": item["image_sha256"], "reference_sha256": item["reference_sha256"],
            "source_sha512": image["source_sha512"], "normalized_sha256": image["normalized_sha256"]}


def _dataset(root, symbology, path, *, write_raw, historical=False):
    _source_imports()
    from barry_testdata.special_cases import load_special_cases, case_ids, _validate
    from barry.images import load_gray
    from raw_protocol import manifest_entry
    if historical:
        # Replay against the original contract fingerprint and the source case recipes.
        # The parent report receipt authenticates the earlier source stamp.
        frozen = _read(_member(path, "manifest.json"))
        samples = _validate(path, frozen, frozen["contract"])
    else:
        samples = load_special_cases(path)
    manifest = _read(path / "manifest.json")
    ids = list(case_ids(symbology))
    if [sample.case_id for sample in samples] != ids or manifest["contract"]["symbology"] != symbology:
        raise ValueError("special corpus membership differs from source inventory")
    dataset = {"symbology": symbology, "path": path.relative_to(root).as_posix(),
               "manifest_sha256": _hash(path / "manifest.json"), "case_ids": ids}
    cases = []
    for wrapped, item in zip(samples, manifest["entries"], strict=True):
        sample = wrapped.sample
        ref = _read(sample.reference_path)
        with load_gray(sample.image_path) as image:
            data = image.tobytes()
        name = symbology.lower() + "-" + wrapped.case_id
        raw_path = root / "special-cases" / "raw" / (name + ".gray")
        if write_raw:
            entry = manifest_entry(name, data, sample.width, sample.height, sample.width, raw_path.parent)
        else:
            _member(root, raw_path.relative_to(root).as_posix())
            if raw_path.read_bytes() != data:
                raise ValueError("changed special raw input")
            entry = {"path": str(raw_path.resolve()), "width": sample.width, "height": sample.height, "stride": sample.width}
        truth = _case_truth(symbology, ref, hashlib.sha256(data).hexdigest())
        identity = {"image": sample.image_path.relative_to(root).as_posix(),
                    "reference": sample.reference_path.relative_to(root).as_posix(),
                    **_artifact_hashes(item, ref["image"]), "raw_sha256": truth["control"]["sha256"]}
        cases.append({"symbology": symbology, "case_id": wrapped.case_id, "input": identity,
                      **truth, "entry": entry})
    return dataset, cases


def _retained_dataset(root, symbology, declared):
    """Authenticate frozen named members without the live source registry or writer."""
    path = _member(root, declared["path"])
    manifest_path = _member(path, "manifest.json")
    data = manifest_path.read_bytes()
    manifest = _loads(data)
    if (hashlib.sha256(data).hexdigest() != declared["manifest_sha256"]
            or manifest["schema_version"] != 1 or manifest["status"] != "complete"
            or manifest["kind"] != "synthetic-barcode-special-case-dataset"
            or declared["symbology"] != symbology or manifest["contract"]["symbology"] != symbology
            or path.name != manifest["contract_sha256"]
            or declared["path"] != f"special-cases/{symbology.lower()}/{path.name}"
            or [item["case_id"] for item in manifest["entries"]] != declared["case_ids"]):
        raise ValueError("changed retained special dataset identity")
    cases = []
    for index, item in enumerate(manifest["entries"]):
        case_id = item["case_id"]
        image = _member(path, item["image"])
        reference = _member(path, item["reference"])
        data = reference.read_bytes()
        ref = _loads(data)
        raw = _member(root, f"special-cases/raw/{symbology.lower()}-{case_id}.gray")
        if (item["index"] != index or ref["index"] != index or ref["case_id"] != case_id
                or ref["contract_sha256"] != path.name or ref["image"]["file"] != item["image"]
                or hashlib.sha256(data).hexdigest() != item["reference_sha256"]
                or _hash(image) != item["image_sha256"] or _hash(raw) != ref["image"]["normalized_sha256"]):
            raise ValueError("changed retained special input")
        identity = {"image": image.relative_to(root).as_posix(), "reference": reference.relative_to(root).as_posix(),
                    "image_sha256": item["image_sha256"], "reference_sha256": item["reference_sha256"],
                    "source_sha512": ref["image"]["source_sha512"],
                    "normalized_sha256": ref["image"]["normalized_sha256"],
                    "raw_sha256": ref["image"]["normalized_sha256"]}
        cases.append({"symbology": symbology, "case_id": case_id, "input": identity,
                      "control": {"decode_corners": ref.get("decode_corners", (None,))}})
    return cases


def _prepare_special_family(task):
    _source_imports()
    from barry_testdata.special_cases import generate_special_cases

    root, symbology = task
    path = generate_special_cases(symbology, output_dir=root)
    return _dataset(root, symbology, path, write_raw=True)


def prepare_special_cases(output_root, symbologies, *, workers=1):
    """Reserve a separate corpus/input namespace; never repair conflicting output."""
    from functional_workers import ordered_spawn
    from generated_evidence import safe_directory

    selected = select_types(symbologies)
    root = Path(output_root).absolute()
    special = root / "special-cases"
    if special.exists() or special.is_symlink():
        raise ValueError("refusing existing special output root: " + str(special))
    safe_directory(special)
    bundle = {"marker": MARKER, "selected_types": selected, "datasets": [], "cases": [], "output_root": str(root)}
    tasks = [(root, symbology) for symbology in selected]
    for dataset, cases in ordered_spawn(_prepare_special_family, tasks, workers, label="named corpus render"):
        bundle["datasets"].append(dataset)
        bundle["cases"].extend(cases)
    return _authenticate_bundle(bundle)


def _memory_schedule(root, selected, *, historical_datasets=None):
    _source_imports()
    from barry_testdata import special_cases

    datasets, cases = [], []
    for symbology in selected:
        ids = list(special_cases.case_ids(symbology))
        contract = special_cases._contract(symbology)
        fingerprint = hashlib.sha256(special_cases._json_bytes(contract)).hexdigest()
        if historical_datasets is not None:
            fingerprint = historical_datasets[symbology]
            if (type(fingerprint) is not str or len(fingerprint) != 64
                    or any(char not in "0123456789abcdef" for char in fingerprint)):
                raise ValueError("invalid historical named contract fingerprint")
        definitions = contract["case_definitions"]
        if contract["symbology"] != symbology or [case["case_id"] for case in definitions] != ids:
            raise ValueError("special contract membership differs from source inventory")
        datasets.append({"symbology": symbology, "contract_sha256": fingerprint, "case_ids": ids})
        cases.extend({"symbology": symbology, "case_id": definition["case_id"], "index": index,
                      "input": {"contract_sha256": fingerprint}, "definition": definition}
                     for index, definition in enumerate(definitions))
    return {"marker": MARKER, "input_storage": "memory", "selected_types": selected,
            "datasets": datasets, "cases": cases, "output_root": str(root)}


def prepare_special_cases_memory(output_root, symbologies):
    """Read and authenticate the named source schedule without rendering any member."""
    from generated_evidence import check_output_path

    root = Path(output_root).absolute()
    check_output_path(root)
    return _memory_schedule(root, select_types(symbologies))


def _memory_artifact(scheduled):
    from barry.images import load_gray
    from barry_testdata import special_cases

    fingerprint = scheduled["input"]["contract_sha256"]
    symbology, case_id, index = (scheduled[key] for key in ("symbology", "case_id", "index"))
    entry, reference, reference_bytes, png, pixels = special_cases._artifact(scheduled["definition"], index, fingerprint)
    image = reference["image"]
    if (entry["case_id"] != case_id or reference["case_id"] != case_id or entry["index"] != index
            or reference["index"] != index or reference["contract_sha256"] != fingerprint
            or image["file"] != entry["image"] or reference_bytes != special_cases._json_bytes(reference)
            or hashlib.sha256(reference_bytes).hexdigest() != entry["reference_sha256"]
            or hashlib.sha256(png).hexdigest() != entry["image_sha256"]
            or hashlib.sha512(png).hexdigest() != image["source_sha512"]):
        raise ValueError("changed named memory artifact identity")
    if type(pixels) is not bytes:
        raise ValueError("named memory artifact requires an immutable pixel plane")
    with BytesIO(png) as stream, load_gray(stream) as normalized:
        if normalized.size != (image["width"], image["height"]) or normalized.tobytes() != pixels:
            raise ValueError("named memory artifact does not match normalized PNG")
    truth = _case_truth(symbology, reference, hashlib.sha256(pixels).hexdigest())
    identity = {**scheduled["input"], **_artifact_hashes(entry, image)}
    return {"symbology": symbology, "case_id": case_id, "input": identity, **truth}, pixels


def _authenticate_bundle(bundle):
    if type(bundle) is not dict or bundle.get("marker") != MARKER:
        raise ValueError("missing special corpus marker")
    root = Path(bundle["output_root"])
    selected = select_types(bundle["selected_types"])
    if bundle.get("input_storage") == "memory":
        actual = _memory_schedule(root, selected)
        if actual != bundle:
            raise ValueError("changed named memory schedule")
        return actual
    if selected != bundle["selected_types"] or len(bundle["datasets"]) != len(selected):
        raise ValueError("invalid special dataset inventory")
    datasets, cases = [], []
    for name, declared in zip(selected, bundle["datasets"], strict=True):
        path = _member(root, declared["path"])
        dataset, loaded = _dataset(root, name, path, write_raw=False)
        if dataset != declared:
            raise ValueError("changed special dataset identity")
        datasets.append(dataset)
        cases.extend(loaded)
    actual = {"marker": MARKER, "selected_types": selected, "datasets": datasets, "cases": cases, "output_root": str(root)}
    if actual != bundle:
        raise ValueError("changed special case inputs/truth")
    return actual


def _named_subset(bundle, case_id):
    if case_id is None:
        return bundle
    cases = [case for case in bundle["cases"] if case["case_id"] == case_id]
    if len(cases) != 1:
        raise ValueError(f"expected exactly one authenticated named case: {case_id}")
    return {**bundle, "cases": cases, "case_id": case_id}


_SPECIAL_OPERATIONS = ("scan", "decode_regions", "find_regions")


def _case_applies(symbology, operation, *, retained_ean=False, retained_itf=False):
    geometry_types = ("GS1_DATABAR", "DOTCODE", "EAN_UPC")
    if not retained_ean:
        geometry_types += ("ITF",)
    if not (retained_ean or retained_itf):
        geometry_types += ("QR_CODE", "PDF417", "HAN_XIN")
    return operation != "find_regions" or symbology in geometry_types


def _calls(deployments, operations, selected):
    from raw_protocol import single_symbology_mask, supported_mask
    if not operations or len(set(operations)) != len(operations) or any(op not in _SPECIAL_OPERATIONS for op in operations):
        raise ValueError("invalid special operations")
    labels, calls = set(), []
    if not deployments:
        raise ValueError("special phase requires a deployment")
    for deployment in deployments:
        label, backend = deployment["target"], deployment["backend"]
        if not isinstance(label, str) or not label or label in labels:
            raise ValueError("duplicate/invalid special deployment label")
        if backend not in ("rust", "java", "wasm", "wasm-threads", "c-static", "c-shared", "ctypes"):
            raise ValueError("unknown special backend")
        labels.add(label)
        if any(not supported_mask(backend) & single_symbology_mask(name) for name in selected):
            raise ValueError("selected special format unsupported by deployment")
        calls.extend([[label, operation] for operation in operations])
    return calls


def _require_mask_scope(selected, masks_by_type, dotcode_both_masks):
    if masks_by_type is not None and set(masks_by_type) != set(selected):
        raise ValueError("special request mask keys differ from selected formats")
    if dotcode_both_masks and (masks_by_type is not None or "DOTCODE" not in selected):
        raise ValueError("two-mask DotCode controls need DotCode and no fixed mask scope")


_ITF_SELECTIONS = {
    "bounds-exact-five": (7, 5, 5), "minimum-five": (7, 5, -1), "maximum-five": (7, 0, 5),
    "minimum-six": (7, 6, -1), "maximum-four": (7, 0, 4), "maximum-zero": (7, 0, 0),
    "maximum-thirteen": (7, 0, 13), "iata-only": (2, 0, -1), "iata-excluded": (5, 0, -1),
    "no-itf-subtypes": (0, 0, -1),
}
_ITF_CASE_SELECTIONS = {
    "itf-iata-00123": tuple(name for name in _ITF_SELECTIONS if name != "maximum-thirteen"),
    "itf-valid-itf14": ("maximum-thirteen", "iata-only"),
    "itf-independent-bodies": ("maximum-five", "iata-only"),
    "itf-nearby-qr": ("maximum-zero",),
}


def _itf_request(selection):
    subtypes, minimum, maximum = _ITF_SELECTIONS.get(selection, (7, 0, -1))
    return dict(itf_subtypes=subtypes, itf_min_length=minimum, itf_max_length=maximum)


_FAMILY_SELECTIONS = {
    "qr-model-1": {"qr_subtypes": 1}, "qr-model-2": {"qr_subtypes": 2},
    "qr-micro": {"qr_subtypes": 4}, "qr-empty": {"qr_subtypes": 0},
    "pdf-standard": {"pdf417_subtypes": 1}, "pdf-micro": {"pdf417_subtypes": 2},
    "pdf-empty": {"pdf417_subtypes": 0},
    **{f"databar-singleton-{i}": {"databar_subtypes": 1 << i} for i in range(7)},
    "databar-empty": {"databar_subtypes": 0},
    "databar-primary-only": {"databar_read_linked_component": 0},
    "databar-primary-quad": {"databar_read_linked_component": 0},
    "databar-read-linked": {"databar_read_linked_component": 1},
    "databar-parent-off": {"databar_read_linked_component": 0},
}


_DATABAR_LINKED_CASES = ("databar-limited-iso-cc-a", "databar-expanded-cc-b-variable-join",
                        "databar-limited-cc-b-escape")


def _family_case_selections(case, operation, *, retained_subtypes=False):
    case_id = case["case_id"]
    if case_id == "qr-same-payload-three-models":
        return ("qr-model-1", "qr-model-2", "qr-micro", "qr-empty", "parent-off")
    if case_id in ("pdf417-same-payload-neighbors", "pdf417-equal-width-full-compact"):
        return ("pdf-standard", "pdf-micro", "pdf-empty", "parent-off")
    if not retained_subtypes and case_id in _DATABAR_LINKED_CASES:
        linked = ("databar-primary-only", "databar-read-linked")
        if operation == "decode_regions":
            linked += ("databar-primary-quad",)
        if case_id == "databar-limited-cc-b-escape":
            linked += ("pdf-empty",)
        if case_id == "databar-limited-iso-cc-a":
            linked += ("databar-parent-off",)
        return linked
    if case_id == "databar-limited-nearby-micro":
        return ("pdf-empty", "databar-empty") + (() if retained_subtypes else ("databar-primary-only",))
    if case_id == "databar-limited-cc-b-escape":
        return ("pdf-empty",)
    shapes = ("omnidirectional", "truncated", "stacked", "stacked-omnidirectional",
              "limited", "expanded", "expanded-stacked")
    pairing = any(case_id == f"databar-{shape}-{linkage}" for shape in shapes
                  for linkage in ("standalone", "cc-a", "cc-b"))
    if pairing or case_id == "databar-stacked-unspecified":
        return tuple(f"databar-singleton-{i}" for i in range(7))
    if not retained_subtypes and operation != "find_regions" and case_id in (
            "databar-limited-invalid-primary-check", "databar-orphan-cc-b"):
        return ("databar-primary-only",)
    return ()


def _nested_words(selection):
    return _itf_request(selection) if selection in _ITF_SELECTIONS else _FAMILY_SELECTIONS.get(selection, {})


def _named_request(operation, control, mask, policy, nested, *, primary_only=False, retained_subtypes=False,
                   retained_linked=False):
    from raw_protocol import request_options, retained_subtype_request_options, retained_linked_component_request_options

    cap = 32
    if operation == "decode_regions":
        # Null means the independent quads were never materialized, not that there were zero.
        cap = None if control is None else 1 if primary_only else len(control.get("decode_corners", (None,)))
    build = (retained_subtype_request_options if retained_subtypes
             else retained_linked_component_request_options if retained_linked else request_options)
    return build(0, mask, 15, policy, cap, **nested)


def _case_requests(cases, operation, dotcode_both_masks, *,
                   retained_ean=False, retained_itf=False, retained_subtypes=False):
    from raw_protocol import SUPPLEMENT_POLICIES

    for case in cases:
        name = case["symbology"]
        if _case_applies(name, operation, retained_ean=retained_ean, retained_itf=retained_itf):
            if name == "EAN_UPC":
                selections = _RETAINED_EAN_POLICIES if retained_ean else SUPPLEMENT_POLICIES
            elif name == "ITF" and not retained_ean:
                selections = (None, *_ITF_CASE_SELECTIONS.get(case["case_id"], ()))
            elif dotcode_both_masks and name == "DOTCODE":
                selections = ("dotcode-only", "default-all")
            elif name in _REFINED_FAMILIES and not (retained_ean or retained_itf):
                selections = (None, *_family_case_selections(case, operation, retained_subtypes=retained_subtypes))
            elif name == "HAN_XIN" and case["case_id"] == "hanxin-numeric-leading-zero":
                selections = (None, "parent-off")
            else:
                selections = (None,)
            for selection in selections:
                yield case, selection


def special_call_count(cases, operations):
    """Count the same scheduled options used by execution and replay."""
    return sum(1 for operation in operations for _ in _case_requests(cases, operation, False))


def _request_mask(name, selection, masks_by_type, *, operation, case_id, backend="rust", retained=False,
                  protocol_version=None):
    from raw_protocol import single_symbology_mask, supported_mask
    if masks_by_type is not None:
        mask = masks_by_type[name]
    elif protocol_version is not None:
        mask = supported_mask(backend, protocol_version=protocol_version)
    else:
        mask = supported_mask(backend)
    if not retained and operation == "find_regions" and name in (*_REFINED_FAMILIES, "HAN_XIN"):
        # These controls assert exact structural multiplicity. Broad Find Regions can
        # also return untyped linear proposals, even over disabled structural bodies.
        # Keep every structural family under test without admitting unrelated proposals.
        structural = single_symbology_mask(name)
        if case_id == "databar-limited-nearby-micro":
            structural |= single_symbology_mask("PDF417")
        mask &= structural
    if selection == "databar-parent-off":
        return 0
    if selection == "parent-off":
        return mask & ~single_symbology_mask(name)
    if selection == "dotcode-only" and masks_by_type is None:
        return single_symbology_mask(name)
    return mask


def _supplement_policy(name, selection, *, retained_ean=False):
    from raw_protocol import SUPPLEMENT_POLICIES

    policies = _RETAINED_EAN_POLICIES if retained_ean else SUPPLEMENT_POLICIES
    return policies.index(selection) if name == "EAN_UPC" else 0


def _check_policy_localization(result, baseline, target, case_id, policy):
    """Compare the geometry snapshot, not timings, across identical retail pixels."""
    key = target, case_id
    facts = (result["complete"], result["stop_reason"], sorted(map(_canonical, result["regions"])))
    if policy == 0:
        baseline[key] = facts
    elif baseline.get(key) != facts:
        raise AssertionError("EAN/UPC Find Regions changed with the supplement policy")


def _check_itf_localization(result, baseline, target, case_id, selection):
    """Changed bounds alone cannot change geometry under Unlimited."""
    key = target, case_id
    facts = (result["complete"], result["stop_reason"], sorted(map(_canonical, result["regions"])))
    if selection is None:
        baseline[key] = facts
    elif _itf_request(selection)["itf_subtypes"] == 7 and baseline.get(key) != facts:
        raise AssertionError("ITF Find Regions changed with the requested digit bounds")


def _check_databar_localization(result, baseline, target, case_id, selection):
    """The linked-payload preference cannot change structural Find Regions."""
    key = target, case_id
    facts = (result["complete"], result["stop_reason"], sorted(map(_canonical, result["regions"])))
    if selection is None:
        baseline[key] = facts
    elif selection in ("databar-primary-only", "databar-read-linked") and baseline.get(key) != facts:
        raise AssertionError("DataBar Find Regions changed with the linked-component preference")


def _check_named_result(result, case, target, operation, selection, mask, policy, nested, localization):
    check_special_result(result, case, operation, symbology_mask=mask, supplement_policy=policy, **nested)
    if operation == "find_regions":
        if case["symbology"] == "EAN_UPC":
            _check_policy_localization(result, localization, target, case["case_id"], policy)
        elif case["symbology"] == "ITF":
            _check_itf_localization(result, localization, target, case["case_id"], selection)
        elif case["symbology"] == "GS1_DATABAR":
            _check_databar_localization(result, localization, target, case["case_id"], selection)


def _memory_row_case(row, key, scheduled, prior, projections, *, regenerate):
    status = row.get("status")
    if status not in ("success", "failed", "error", "not_run"):
        raise ValueError("invalid named memory outcome status")
    completed = status in ("success", "failed")
    fields = {"target", "operation", "symbology", "case_id", "input", "request_options", "status", "passed"}
    if completed:
        fields.add("result")
    if key[4] is not None:
        fields.add("selection")
    if status != "success":
        fields.add("error")
    if set(row) != fields or (status != "success" and type(row["error"]) is not str):
        raise ValueError("invalid named memory outcome fields")

    identity = row["input"]
    if type(identity) is not dict or identity.get("contract_sha256") != scheduled["input"]["contract_sha256"]:
        raise ValueError("changed named memory outcome contract")
    materialized = identity != scheduled["input"]
    if materialized and set(identity) != {"contract_sha256", "image_sha256", "reference_sha256",
                                          "source_sha512", "normalized_sha256"}:
        raise ValueError("invalid named memory artifact identity")
    if (completed and not materialized or key[:4] in prior and not materialized
            or status == "not_run" and materialized and key[:4] not in prior):
        raise ValueError("named memory outcome has inconsistent artifact coverage")
    if not materialized:
        return scheduled
    prior.add(key[:4])
    case_key = key[2:4]
    if case_key not in projections:
        if not regenerate:
            raise ValueError("missing live named memory projection")
        projections[case_key] = _memory_artifact(scheduled)[0]
    return projections[case_key]


def _owner_partitions(cases, calls, workers, allocations, *, shard_processes):
    """Stripe whole cases across persistent owners; keep each case's options together."""
    from functional_workers import session_shard_count

    if workers < 2 or allocations is None:
        return {}
    partitions = {}
    for target, operation in calls:
        if target not in ("wasm", "wasm-threads") and not (
                shard_processes and target in ("rust", "c-static", "c-shared", "java")):
            continue
        eligible = [case for case in cases if _case_applies(case["symbology"], operation)]
        count = session_shard_count(len(eligible), workers, allocations[target])
        if count > 1:
            partitions[target, operation] = [eligible[index::count] for index in range(count)]
    return partitions


def _summarize(bundle, calls, rows, outcome_path, outcome_hash, *, masks_by_type=None, dotcode_both_masks=False,
               retained_ean=False, retained_itf=False, retained_subtypes=False, retained_linked=False, projections=None,
               owner_partitions=None):
    retained = retained_ean or retained_itf
    epoch = 9 if retained_subtypes else 10 if retained_linked else None
    memory = bundle.get("input_storage") == "memory"
    families_by_operation = ("DOTCODE", "EAN_UPC")
    if not retained_ean:
        families_by_operation += ("ITF",)
    if not retained:
        families_by_operation += (*_REFINED_FAMILIES, "HAN_XIN")

    cases = {(case["symbology"], case["case_id"]): case for case in bundle["cases"]}
    ordered = [(target, operation, case["symbology"], case["case_id"], selection)
               for target, operation in calls
               for case, selection in _case_requests(bundle["cases"], operation, dotcode_both_masks,
                                                     retained_ean=retained_ean, retained_itf=retained_itf,
                                                     retained_subtypes=retained_subtypes)]
    expected = set(ordered)
    next_key = iter(ordered)
    next_owner_keys = {}
    owner_partitions = owner_partitions or {}
    shard_for_case = {scope: {(case["symbology"], case["case_id"]): index
                               for index, shard in enumerate(partitions)
                               for case in shard}
                      for scope, partitions in owner_partitions.items()}

    def owner(key):
        scope = key[:2]
        shards = shard_for_case.get(scope)
        return (*scope, shards[key[2:4]]) if shards is not None else scope

    if not (memory or retained or retained_subtypes):
        for key in ordered:
            next_owner_keys.setdefault(owner(key), []).append(key)
        next_owner_keys = {scope: iter(keys) for scope, keys in next_owner_keys.items()}
    prior, owner_blocked = set(), {}
    regenerate = projections is None
    if regenerate:
        projections = {}
    seen, errors = set(), []
    counts = {name: {"scheduled": sum(key[2] == name for key in expected),
                     "completed": 0, "passed": 0} for name in bundle["selected_types"]}
    by_operation = {
        name: {operation: {"scheduled": sum(key[1:3] == (operation, name) for key in expected),
                           "completed": 0, "passed": 0}
               for operation in dict.fromkeys(op for _, op in calls)}
        for name in families_by_operation if name in counts
    }
    completed = successes = 0
    localization = {}
    for row in rows:
        if row.get("kind") == "lifecycle-error":
            if set(row) != {"kind", "target", "operation", "error"} or type(row["error"]) is not str:
                raise ValueError("invalid special lifecycle error")
            if memory:
                scope = row["target"], row["operation"]
                if scope not in owner_blocked and scope != ("inputs", "authentication"):
                    raise ValueError("invalid named memory lifecycle scope")
                owner_blocked[scope] = True
            errors.append(row)
            continue
        key = tuple(row.get(name) for name in ("target", "operation", "symbology", "case_id", "selection"))
        if key not in expected or key in seen:
            raise ValueError("unexpected or duplicate special outcome")
        status = row.get("status")
        scope = key[:2]
        if memory:
            if key != next(next_key):
                raise ValueError("changed named memory outcome order")
            if status == "not_run":
                if owner_blocked.get(scope) is False:
                    raise ValueError("named memory not-run outcome has no blocking failure")
            elif owner_blocked.get(scope):
                raise ValueError("named memory owner resumed after failure")
            owner_blocked[scope] = status in ("error", "not_run")
        elif next_owner_keys and key != next(next_owner_keys[owner(key)]):
            raise ValueError("changed named owner outcome order")
        seen.add(key)
        case = cases[key[2:4]]
        if memory:
            case = _memory_row_case(row, key, case, prior, projections, regenerate=regenerate)
        if row.get("input") != case["input"]:
            raise ValueError("changed special outcome input")
        symbology_mask = _request_mask(key[2], key[4], masks_by_type,
                                       operation=key[1], case_id=key[3], retained=retained, protocol_version=epoch)
        policy = _supplement_policy(key[2], key[4], retained_ean=retained_ean)
        nested = _nested_words(key[4])
        control = case.get("control")
        if retained:
            cap = len(control["decode_corners"]) if key[1] == "decode_regions" else 32
            if retained_ean:
                request = retained_ean_options(0, symbology_mask, policy, cap)
            else:
                request = {**retained_ean_options(0, symbology_mask, policy, cap),
                           "protocol_version": 8, "options_contract": 4, **_itf_request(key[4])}
        else:
            request = _named_request(key[1], control, symbology_mask, policy, nested,
                                     primary_only=key[4] == "databar-primary-quad",
                                     retained_subtypes=retained_subtypes, retained_linked=retained_linked)
        if (not retained or retained_itf and key[2] == "ITF") and (
                _canonical(row.get("request_options")) != _canonical(request)):
            raise ValueError("special scheduled request was substituted")
        if (not retained or masks_by_type is not None or key[2] in ("DOTCODE", "EAN_UPC", "ITF")) and (
                status in ("success", "failed") or "result" in row):
            result = row.get("result")
            options = result.get("request_options") if isinstance(result, dict) else None
            if _canonical(options) != _canonical(request):
                raise ValueError("special result options differ from the submitted raw request")
            if retained_linked:
                from raw_protocol import validate_retained_linked_component_result
                validate_retained_linked_component_result(result, key[1], request)
            elif key[2] == "HAN_XIN":
                from raw_protocol import validate_result
                validate_result(result, key[1], request)
        if status in ("success", "failed"):
            completed += 1
            counts[key[2]]["completed"] += 1
            if retained:
                # Marks are authenticated by the retained journal digest. Never run a newer grader on them.
                passed = status == "success"
            else:
                try:
                    _check_named_result(row["result"], case, key[0], key[1], key[4],
                                        symbology_mask, policy, nested, localization)
                except (AssertionError, ValueError, TypeError, KeyError):
                    passed = False
                else:
                    passed = True
            if status != ("success" if passed else "failed") or row.get("passed") is not passed:
                raise ValueError("forged special result grade")
            if passed:
                successes += 1
                counts[key[2]]["passed"] += 1
            if key[2] in by_operation:
                facts = by_operation[key[2]][key[1]]
                facts["completed"] += 1
                facts["passed"] += passed
        elif status in ("error", "not_run") and row.get("passed") is False and type(row.get("error")) is str:
            errors.append({"target": key[0], "operation": key[1], "symbology": key[2], "case_id": key[3],
                           **({"selection": key[4]} if key[4] is not None else {}),
                           "status": status, "error": row["error"]})
        else:
            raise ValueError("invalid special outcome status")
    if seen != expected:
        raise ValueError("missing special outcome coverage")
    if memory and {key[2:4] for key in prior} != projections.keys():
        raise ValueError("named memory projection coverage differs from the journal")
    complete = completed == len(expected) and not errors
    shard_counts = {"browser_shards": [], "native_shards": []}
    for (target, operation), partitions in owner_partitions.items():
        key = "browser_shards" if target in ("wasm", "wasm-threads") else "native_shards"
        shard_counts[key].append({"target": target, "operation": operation, "shards": len(partitions)})
    return {"marker": MARKER, "selected_types": bundle["selected_types"], "datasets": bundle["datasets"],
            "expected_calls": calls, "outcomes_path": outcome_path, "outcomes_sha256": outcome_hash,
            "scheduled": len(expected), "completed": completed, "per_type": counts, "errors": errors,
            "complete": complete, "passed": complete and successes == len(expected),
            **{key: entries for key, entries in shard_counts.items() if entries},
            **{name.lower() + "_by_operation": facts for name, facts in by_operation.items()},
            **({"input_storage": "memory"} if memory else {}),
            **({"case_id": bundle["case_id"]} if "case_id" in bundle else {}),
            **({"dotcode_both_masks": True} if dotcode_both_masks else {})}


def _execute_special_owner(deployment, operation, cases, *, memory, projections, blocked_reason,
                           masks_by_type, dotcode_both_masks, retain, gate, request_timeout, on_mismatch):
    from consumers import Session

    target, backend = deployment["target"], deployment["backend"]
    browser = backend in ("wasm", "wasm-threads")

    def hold(*, exclusive=False, cleanup=False):
        return nullcontext() if gate is None else gate.hold(exclusive=exclusive, cleanup=cleanup)

    session, snapshots = None, []
    scheduled_case = lease = data = None
    localization = {}
    failure = blocked_reason
    try:
        for scheduled, selection in _case_requests(cases, operation, dotcode_both_masks):
            if scheduled_case is not scheduled:
                scheduled_case, lease, data = scheduled, None, None
            case = lease if lease is not None else scheduled
            row = {"target": target, "operation": operation, "symbology": case["symbology"],
                   "case_id": case["case_id"], "input": case["input"]}
            if selection is not None:
                row["selection"] = selection
            control = case.get("control")
            mask = _request_mask(case["symbology"], selection, masks_by_type,
                                 operation=operation, case_id=case["case_id"], backend=backend)
            policy = _supplement_policy(case["symbology"], selection)
            nested = _nested_words(selection)
            primary_only = selection == "databar-primary-quad"
            row["request_options"] = _named_request(operation, control, mask, policy, nested,
                                                    primary_only=primary_only)
            if session is None and not failure:
                with hold(exclusive=browser):
                    try:
                        command = deployment["command"]
                        if memory and command is None:
                            raise ValueError("missing authenticated Rust stdin command")
                        session = Session(backend, command, operation=operation,
                                          **({"initialization_timeout": 60, "request_timeout": request_timeout}
                                             if command is not None else {}),
                                          **({"raw_stdin": True} if memory else {}),
                                          **({"rust_native": deployment["rust_native"]}
                                             if "rust_native" in deployment else {}))
                    except Exception as error:
                        failure = f"{type(error).__name__}: {error}"
                        retain({**row, "status": "error", "passed": False, "error": failure})
                        continue
            # Both Wasm variants exceeded the former 120-second watchdog on
            # the projected REQUIRE_2 scan under concurrent load. Keep it in
            # its original reuse sequence, but do not overlap its request.
            isolated = (browser and operation == "scan" and case["symbology"] == "EAN_UPC"
                        and case["case_id"] == "ean-upc-projected" and selection == "REQUIRE_2")
            with hold(exclusive=isolated):
                if failure:
                    retain({**row, "status": "not_run", "passed": False, "error": str(failure)})
                    continue
                try:
                    if memory:
                        entry = None
                        if lease is None:
                            materialized, data = _memory_artifact(scheduled)
                            key = scheduled["symbology"], scheduled["case_id"]
                            prior = projections.setdefault(key, materialized)
                            if prior != materialized:
                                raise ValueError("named memory artifact changed between operations")
                            lease = case = prior
                            control = case["control"]
                            row["input"] = case["input"]
                            row["request_options"] = _named_request(operation, control, mask, policy, nested,
                                                                    primary_only=primary_only)
                    else:
                        entry = case["entry"]
                        data = Path(entry["path"]).read_bytes()
                    options = {"budget_ms": None}
                    if selection != "default-all":
                        options["symbology_mask"] = mask
                    if case["symbology"] == "EAN_UPC":
                        options.update(ean_upc_subtypes=15, supplement_policy=policy)
                    options.update(nested)
                    if operation != "decode_regions":
                        result = getattr(session, operation)(
                            data, control["width"], control["height"], control["stride"], entry,
                            max_regions=32, **options)
                    else:
                        result = session.decode_regions(data, control["width"], control["height"], control["stride"],
                                                        control_regions(control, primary_only=primary_only),
                                                        entry, **options)
                    snapshots.append((result, _canonical(result)))
                    row["result"] = json.loads(snapshots[-1][1])
                except Exception as error:
                    data = None
                    failure = f"{type(error).__name__}: {error}"
                    retain({**row, "status": "error", "passed": False, "error": failure})
                    continue
                mismatch = None
                try:
                    _check_named_result(result, case, target, operation, selection, mask, policy, nested, localization)
                except (AssertionError, ValueError, TypeError, KeyError) as error:
                    row.update(status="failed", passed=False, error=f"{type(error).__name__}: {error}")
                    if on_mismatch is not None:
                        mismatch = getattr(error, "mismatch", None)
                else:
                    row.update(status="success", passed=True)
                retain(row)
                if on_mismatch is not None and mismatch is not None:
                    on_mismatch({"target": target, "operation": operation, "symbology": case["symbology"],
                                 "case_id": case["case_id"], "selection": selection, "mismatch": mismatch})
                if any(_canonical(value) != frozen for value, frozen in snapshots):
                    failure = "prior independent snapshot changed during reuse"
                    retain({"kind": "lifecycle-error", "target": target, "operation": operation, "error": failure})
    finally:
        data = None
        if session is not None:
            with hold(exclusive=browser, cleanup=True):
                try:
                    session.close()
                    if any(_canonical(value) != frozen for value, frozen in snapshots):
                        raise AssertionError("independent snapshot changed after owner close")
                except Exception as error:
                    retain({"kind": "lifecycle-error", "target": target, "operation": operation,
                            "error": f"{type(error).__name__}: {error}"})


def execute_special_cases(bundle, deployments, *, operations=("scan",), blocked_reason=None, masks_by_type=None,
                          dotcode_both_masks=False, live_projections=None, workers=1, allocations=None,
                          shard_processes=False, request_timeout=120, on_timing=None, on_mismatch=None, case_id=None):
    """Run fresh owners; optionally observe live assertion comparisons on their owner threads."""
    from functools import partial
    from functional_workers import Job, SharedGate, run_jobs
    from generated_evidence import DurableRows, safe_directory

    authenticated = _authenticate_bundle(bundle)
    bundle = _named_subset(authenticated, case_id)
    memory = bundle.get("input_storage") == "memory"
    if live_projections is not None and (not memory or type(live_projections) is not dict or live_projections):
        raise ValueError("live named projections require an empty memory projection dict")
    projections = live_projections if live_projections is not None else {}
    _require_mask_scope(bundle["selected_types"], masks_by_type, dotcode_both_masks)
    calls = _calls(deployments, operations, bundle["selected_types"])
    root = Path(bundle["output_root"])
    if memory:
        if any(deployment["backend"] != "rust" for deployment in deployments):
            raise ValueError("memory named cases require Rust owners")
        safe_directory(root / "special-cases")
    scheduled = not (memory or blocked_reason) and (workers > 1 or allocations is not None)
    if scheduled and (allocations is None or set(allocations) != {target for target, _ in calls}
                     or any(type(weight) is not int or weight < 1 for weight in allocations.values())):
        raise ValueError("parallel named owners require each deployment's participant count")
    partitions_by_scope = (_owner_partitions(bundle["cases"], calls, workers, allocations,
                                             shard_processes=shard_processes) if scheduled else {})
    gate = SharedGate() if scheduled and workers > 1 else None
    path = _member(root, "special-cases/outcomes.jsonl")
    rows = []
    record_lock = Lock()
    with DurableRows(path) as journal:
        def retain(row):
            frozen = json.loads(_canonical(row))
            with record_lock:
                journal.append(frozen)
                rows.append(frozen)

        execute = partial(_execute_special_owner, cases=bundle["cases"], memory=memory, projections=projections,
                          blocked_reason=blocked_reason, masks_by_type=masks_by_type, dotcode_both_masks=dotcode_both_masks,
                          retain=retain, gate=gate, request_timeout=request_timeout, on_mismatch=on_mismatch)
        if scheduled:
            jobs = []
            for deployment in deployments:
                target = deployment["target"]
                independent = target in ("wasm", "wasm-threads") or (
                    shard_processes and target in ("rust", "c-static", "c-shared", "java"))
                resources = () if independent else (f"deployment:{target}",)
                for operation in operations:
                    if not any(_case_applies(case["symbology"], operation) for case in bundle["cases"]):
                        continue
                    scope = target, operation
                    partitions = partitions_by_scope.get(scope, (bundle["cases"],))
                    for index, cases in enumerate(partitions, 1):
                        key = f"{target}/{operation}"
                        if len(partitions) > 1:
                            key += f"/shard-{index}"
                        jobs.append(Job(key, partial(execute, deployment, operation, cases=cases),
                                        weight=allocations[target], resources=resources))
            if shard_processes and workers > 1:
                jobs.sort(key=lambda job: job.key.split("/")[1] != "scan")
            run_jobs(jobs, workers, label="named owners", on_cancel=gate.cancel if gate is not None else None,
                     on_timing=on_timing)
        else:
            for deployment in deployments:
                for operation in operations:
                    if (on_timing is None or blocked_reason
                            or not any(_case_applies(case["symbology"], operation) for case in bundle["cases"])):
                        execute(deployment, operation)
                    else:
                        started = monotonic_ns()
                        try:
                            execute(deployment, operation)
                        finally:
                            on_timing(f"{deployment['target']}/{operation}", (monotonic_ns() - started) / 1e6)
        try:
            _authenticate_bundle(authenticated)
        except Exception as error:
            retain({"kind": "lifecycle-error", "target": "inputs", "operation": "authentication",
                    "error": f"{type(error).__name__}: {error}"})
    return _summarize(bundle, calls, rows, path.relative_to(root).as_posix(), _hash(path),
                      masks_by_type=masks_by_type, dotcode_both_masks=dotcode_both_masks, projections=projections,
                      owner_partitions=partitions_by_scope)


def authenticate_special_cases(summary, *, output_root, expected_types, expected_calls, masks_by_type=None,
                               dotcode_both_masks=False, retained_ean=False, retained_itf=False,
                               retained_subtypes=False, retained_linked=False,
                               input_storage="persistent", live_projections=None, workers=1, allocations=None,
                               shard_processes=False, case_id=None):
    """Replay named evidence under its authenticated storage policy, not a tag from the evidence."""
    if type(summary) is not dict or summary.get("marker") != MARKER:
        raise ValueError("missing special result marker")
    retained_modes = (retained_ean, retained_itf, retained_subtypes, retained_linked)
    if any(type(flag) is not bool for flag in retained_modes) or sum(retained_modes) > 1:
        raise ValueError("invalid retained special selection")
    retained = retained_ean or retained_itf
    memory = input_storage == "memory"
    if (input_storage not in ("memory", "persistent") or retained and memory
            or (summary.get("input_storage") != "memory" if memory else "input_storage" in summary)
            or live_projections is not None and (not memory or type(live_projections) is not dict)):
        raise ValueError("special input storage differs from authenticated parent")
    if retained_ean:
        selected = list(expected_types)
        mask = RETAINED_EAN_ONLY if selected == ["EAN_UPC"] else RETAINED_EAN_ALL
        if (selected not in (["EAN_UPC"], list(RETAINED_EAN_TYPES)) or dotcode_both_masks
                or _canonical(masks_by_type) != _canonical(dict.fromkeys(selected, mask))):
            raise ValueError("invalid retained EAN special scope")
    elif retained_itf:
        selected = list(expected_types)
        allowed = ([1 << 18, RETAINED_ITF_ALL] if selected == ["ITF"] else [RETAINED_ITF_ALL])
        if (selected not in (["ITF"], list(RETAINED_ITF_TYPES)) or dotcode_both_masks
                or _canonical(masks_by_type) not in [_canonical(dict.fromkeys(selected, mask)) for mask in allowed]):
            raise ValueError("invalid retained ITF special scope")
    else:
        selected = select_types(expected_types)
        if (retained_subtypes or retained_linked) and "HAN_XIN" in selected:
            raise ValueError("Han Xin is not part of this retained raw epoch")
    _require_mask_scope(selected, masks_by_type, dotcode_both_masks)
    calls = [list(call) for call in expected_calls]
    if (not calls or len({tuple(call) for call in calls}) != len(calls)
            or any(len(call) != 2 or type(call[0]) is not str or not call[0] or call[1] not in _SPECIAL_OPERATIONS for call in calls)
            or summary.get("selected_types") != selected or summary.get("expected_calls") != calls):
        raise ValueError("special scope differs from authenticated parent")
    root = Path(output_root).absolute()
    if memory:
        historical_datasets = ({item["symbology"]: item["contract_sha256"] for item in summary["datasets"]}
                               if retained_subtypes or retained_linked else None)
        bundle = _memory_schedule(root, selected, historical_datasets=historical_datasets)
        if bundle["datasets"] != summary.get("datasets"):
            raise ValueError("changed named memory contract or ordered case inventory")
    else:
        bundle = {"marker": MARKER, "selected_types": selected, "datasets": summary["datasets"], "cases": [], "output_root": str(root)}
        if len(bundle["datasets"]) != len(selected):
            raise ValueError("missing special dataset inventory")
        for name, declared in zip(selected, bundle["datasets"], strict=True):
            if retained:
                cases = _retained_dataset(root, name, declared)
            else:
                dataset, cases = _dataset(root, name, _member(root, declared["path"]), write_raw=False,
                                          historical=retained_subtypes or retained_linked)
                if dataset != declared:
                    raise ValueError("changed special manifest identity")
            bundle["cases"].extend(cases)
    bundle = _named_subset(bundle, case_id)
    partitions_by_scope = _owner_partitions(bundle["cases"], calls, workers, allocations,
                                            shard_processes=shard_processes)
    if summary.get("outcomes_path") != "special-cases/outcomes.jsonl":
        raise ValueError("unexpected special journal path")
    path = _member(root, summary["outcomes_path"])
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != summary["outcomes_sha256"]:
        raise ValueError("changed special outcome journal")
    rows = []
    for line in data.decode("utf-8").splitlines():
        row = _loads(line)
        if type(row) is not dict:
            raise ValueError("invalid special outcome row")
        rows.append(row)
    actual = _summarize(bundle, calls, rows, summary["outcomes_path"], digest,
                        masks_by_type=masks_by_type, dotcode_both_masks=dotcode_both_masks,
                        retained_ean=retained_ean, retained_itf=retained_itf, retained_subtypes=retained_subtypes,
                        retained_linked=retained_linked,
                        projections=live_projections, owner_partitions=partitions_by_scope)
    if actual != summary:
        raise ValueError("stored special summary differs from independent replay")
    return actual
