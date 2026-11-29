# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Read-only comparison of historical frozen observations and independent truth.

Preserves the original recorded geometry/error tolerances. These functions do
not qualify current generated gates, run decoders, construct fixtures, invoke
compilers, or reinterpret historical Python measurements as Rust execution.
"""
import math

def compare_observation(actual, expected):
    """Describe exact-policy/numeric disagreements against frozen Python only."""
    differences = []
    def walk(a, b, path):
        if isinstance(a, dict) and isinstance(b, dict):
            if a.keys() != b.keys():
                differences.append(path + ": fields differ")
            for key in a.keys() & b.keys():
                walk(a[key], b[key], path + "." + key)
        elif isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
            if len(a) != len(b):
                differences.append(path + ": count differs")
            for index, (x, y) in enumerate(zip(a, b)):
                walk(x, y, f"{path}[{index}]")
        elif type(a) in (int, float) and type(b) in (int, float):
            if path.endswith("fit_error"):
                equal = math.isclose(a, b, rel_tol=1e-4, abs_tol=1e-5)
            elif ".corners[" in path:
                equal = abs(a - b) <= .05
            elif path.rsplit(".", 1)[-1] in ("left", "top", "right", "bottom") or ".bounds[" in path:
                equal = abs(a - b) <= 1
            else:
                equal = a == b
            if not equal:
                differences.append(path + ": value differs")
        elif a != b:
            differences.append(path + ": value differs")
    walk(actual, expected, "result")
    return differences

def independent_truth_differences(row, value):
    """Check independent scene truth without inventing decode reachability."""
    from collections import Counter
    truth = row["truth"]
    records = value["barcodes"]
    if truth.get("valid_complete_body") is False:
        return ["invalid/absent synthetic body accepted"] if records else []
    if "expected_payloads" in truth:
        expected = Counter((item["symbology"], item["text"]) for item in truth["expected_payloads"])
        actual = Counter((item["symbology"], item["text"]) for item in records)
        return [] if actual == expected else ["independent Code128 payload/multiplicity differs"]
    text = truth.get("scene_payload")
    if text is None:
        return []
    # This independently rendered EAN13 source represents UPC-A's leading-zero
    # equivalent. This is synthetic truth interpretation, never SDK trimming.
    actual = []
    for record in records:
        equivalent = (record["symbology"] == "UPC_A" and len(text) == 13
                      and text.startswith("0") and record["text"] == text[1:])
        actual.append(text if equivalent else record["text"])
    return [] if actual == [text] * truth["body_count"] else [
        "independent synthetic payload/multiplicity differs"]
