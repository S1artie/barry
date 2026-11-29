# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Lossless JSON and human-readable presentation of independent public results."""
from __future__ import annotations

from dataclasses import asdict
from typing import TypeAlias

from . import DecodedBarcode, DecodingResult, DotCodeInfo, HanXinInfo, LocalizationResult

# asdict preserves tuples on localization results; json.dumps accepts them as arrays.
SerializedValue: TypeAlias = (None | bool | int | float | str | list["SerializedValue"]
                             | tuple["SerializedValue", ...] | dict[str, "SerializedValue"])


def result_to_dict(result: DecodingResult | LocalizationResult) -> dict[str, SerializedValue]:
    """Copy a public result dataclass into presentation-ready nested containers.

    Counted binary payloads become integer lists, never guessed Unicode or
    NUL-terminated strings. PDF ECI controls become [byte offset, control,
    assignment] triples; Aztec, MaxiCode, DotCode and Han Xin ECI controls become
    [offset, assignment] pairs. DataBar extra transmissions preserve their order and
    separate identifiers and byte counts. EAN/UPC metadata retains the physical
    subtype and exact (or absent) supplement. ITF metadata retains its physical
    subtype. Timing and absent metadata are preserved.
    This serializes a snapshot; it does not validate native output.
    """
    value = asdict(result)
    if "barcodes" in value:
        value["barcodes"] = list(value["barcodes"])
        for record in value["barcodes"]:
            record["corners"] = list(record["corners"])
            for name in ("data_matrix_info", "pdf417_info", "aztec_info", "maxicode_info",
                         "dotcode_info", "han_xin_info"):
                info = record[name]
                if info is not None:
                    info["payload_bytes"] = list(info["payload_bytes"])
            pdf = record["pdf417_info"]
            if pdf is not None:
                pdf["eci_controls"] = [[item["offset"], item["control"], item["assignment"]]
                                       for item in pdf["eci_controls"]]
                if pdf["macro_info"] is not None:
                    macro = pdf["macro_info"]
                    macro["optional_fields"] = list(macro["optional_fields"])
            for name in ("aztec_info", "maxicode_info", "dotcode_info", "han_xin_info"):
                info = record[name]
                if info is not None:
                    info["eci_controls"] = [list(item) for item in info["eci_controls"]]
            aztec = record["aztec_info"]
            if aztec is not None:
                aztec["sequence_id_bytes"] = list(aztec["sequence_id_bytes"])
            data_bar = record["data_bar_info"]
            if data_bar is not None:
                data_bar["extra_packets"] = [
                    {"identifier": packet["identifier"], "bytes": list(packet["bytes"])}
                    for packet in data_bar["extra_packets"]
                ]
    return value


def barcode_payload_display(record: DecodedBarcode) -> str:
    """Return decoded text or an explicit byte count and hexadecimal display.

    Unavailable matrix text takes precedence over empty presentation text.
    DotCode and Han Xin group separators are visible here; the record retains exact text.
    """
    text = record.text_or_none
    if text is not None:
        return text.replace("\x1d", "<GS>") if record.symbology in ("DOTCODE", "HAN_XIN") else text
    payload = record.payload_bytes_or_none
    if payload is None:
        return "Payload unavailable"
    return f"Binary ({len(payload)} bytes): {payload.hex()}"


def dotcode_detail_display(info: DotCodeInfo) -> str:
    """Describe physical and control evidence without altering the scanner bytes."""
    fields = [f"{info.rows}×{info.columns}", f"mask {info.mask}", f"{info.corrected_codewords} corrected"]
    if info.gs1:
        fields.append("GS1")
    if info.reader_programming:
        fields.append("Reader programming")
    if info.macro_format is not None:
        fields.append(f"Macro {info.macro_format}")
    if info.eci_controls:
        fields.append("ECI " + ", ".join(f"{assignment}@{offset}" for offset, assignment in info.eci_controls))
    if info.sequence_index is not None:
        fields.append(f"Append {info.sequence_index}/{info.sequence_count}")
    return "DotCode (" + " · ".join(fields) + ")"


def han_xin_detail_display(info: HanXinInfo) -> str:
    """Describe physical and control evidence separately from inert payload text."""
    fields = [f"version {info.version}", f"level {info.level}", f"mask {info.mask}",
              f"{info.corrected_codewords} corrected"]
    if info.gs1:
        fields.append("GS1")
    if info.eci_controls:
        fields.append("ECI " + ", ".join(f"{assignment}@{offset}" for offset, assignment in info.eci_controls))
    return "Han Xin Code (" + " · ".join(fields) + ")"
