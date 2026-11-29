# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Prepare source-bound functional controls, without running any decoder.

Seed zero baselines use count=30 and indices 0/10/20, except retail, which
uses count=40 and also index 30 to cover all four physical subtypes.
Named physical QR, PDF417, DataBar, DotCode, retail and ITF cases carry their
independent payload, structural geometry and field truth.
Selection precedes rendering and never depends on recognition results.
Raw L8 planes and independent pixel-edge quads are shared by desktop/mobile
consumers; these are functional inputs, not a photographic qualification set.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

from raw_protocol import SYMBOLOGY_NAMES as NAMES, symbology_id

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

BASELINE_COUNT = 30
BASELINE_INDICES = (0, 10, 20)
EAN_UPC_COUNT = 40
EAN_UPC_INDICES = (0, 10, 20, 30)
ITF_COUNT = 60
ITF_INDICES = (0, 40, 50)
_AZTEC_FIELDS = ("variant", "compact", "layers", "eci_controls", "gs1",
                 "reader_initialization", "sequence_index", "sequence_count", "sequence_id_bytes_hex")


def generated_preflight():
    """Authenticate the installed bundled writer before any pixels.

    Missing prerequisites raise actionable errors, rather than allowing unittest
    skip guards to turn an unavailable generated lane into a successful result.
    No installation, acquisition or build is performed here.
    """
    try:
        from barry_testdata import _zint
        writer = _zint.identity()
    except (ImportError, OSError, ValueError) as error:
        raise RuntimeError("Generated tests require zint-bindings==1.2.2; explicitly install "
                           "'.[dev]' in the repository .venv. "
                           "No writer was installed automatically. " + str(error)) from error
    return {"qr": writer, "writer": writer}


def _json(path, value):
    """Exclusively create finite, ASCII JSON; never overwrite a prior run."""
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, sort_keys=True, indent=2, ensure_ascii=True, allow_nan=False)
        stream.write("\n")


def databar_named_controls():
    from generated_special_cases import databar_control

    return _named_controls("GS1_DATABAR", databar_control)


def dotcode_named_controls():
    from generated_special_cases import dotcode_control

    return _named_controls("DOTCODE", dotcode_control)


def dotcode_fixture_hashes():
    from barry_testdata import _dotcode_named, _dotcode_vectors, _sha256, special_cases

    return {name: _sha256(module.__file__) for name, module in (
        ("special_cases", special_cases), ("_dotcode_named", _dotcode_named), ("_dotcode_vectors", _dotcode_vectors))}


def ean_upc_named_controls():
    from generated_special_cases import ean_upc_control

    return _named_controls("EAN_UPC", ean_upc_control)


def ean_upc_fixture_hashes():
    from barry_testdata import _ean_upc, _ean_upc_named, _sha256, special_cases

    return {name: _sha256(module.__file__) for name, module in (
        ("special_cases", special_cases), ("_ean_upc", _ean_upc), ("_ean_upc_named", _ean_upc_named))}


def itf_named_controls():
    from generated_special_cases import itf_control

    return _named_controls("ITF", itf_control)


def itf_fixture_hashes():
    from barry_testdata import _itf, _itf_named, _sha256, special_cases

    return {name: _sha256(module.__file__) for name, module in (
        ("special_cases", special_cases), ("_itf", _itf), ("_itf_named", _itf_named))}


def family_named_controls(symbology):
    from functools import partial
    from generated_special_cases import family_control

    return _named_controls(symbology, partial(family_control, symbology=symbology))


def baseline_schedule(name):
    if name == "EAN_UPC":
        return EAN_UPC_COUNT, EAN_UPC_INDICES
    if name == "ITF":
        return ITF_COUNT, ITF_INDICES
    return BASELINE_COUNT, BASELINE_INDICES


def _named_controls(symbology, project_control):
    """Yield independently rendered named controls and their tight L8 planes."""
    from barry_testdata import special_cases
    contract = special_cases._contract(symbology)
    fingerprint = hashlib.sha256(special_cases._json_bytes(contract)).hexdigest()
    for index, definition in enumerate(contract["case_definitions"]):
        _, reference, _, _, pixels = special_cases._artifact(definition, index, fingerprint)
        name = reference["case_id"]
        yield {"file": name + ".gray", "role": name, **project_control(reference)}, pixels


def _render_baseline(task):
    from barry_testdata import _render_one

    directory, name, count, contract, selected = task
    fingerprint = hashlib.sha256(json.dumps(contract, sort_keys=True, separators=(",", ":"),
                                            ensure_ascii=True).encode("ascii")).hexdigest()
    return [(index, _render_one(directory, name, count, fingerprint, index, seeds,
                                contract["generation_profile"]["input"],
                                contract.get("micropdf417_witness_catalog")))
            for index, seeds in selected]


def _render_baselines(output, selections, *, workers):
    from functional_workers import ordered_spawn

    tasks = []
    for name, count, contract, selected in selections:
        directory = output / "baseline" / name
        (directory / "images").mkdir(parents=True)
        _json(directory / "contract.json", contract)
        tasks.append((directory, name, count, contract, selected))
    return ordered_spawn(_render_baseline, tasks, workers, label="ordinary baseline render")


def _han_xin_control(info):
    return {**info, "eci_controls": [{"offset": offset, "assignment": assignment}
                                    for offset, assignment in info["eci_controls"]]}


def _baseline_selections(*, first_only=False):
    from barry_testdata import SUPPORTED_SYMBOLOGIES, _contract, _recipes

    if set(SUPPORTED_SYMBOLOGIES) != set(NAMES):
        raise ValueError("generator format inventory differs from C format IDs")
    selections = []
    for name in NAMES:
        count, indices = baseline_schedule(name)
        if first_only:
            indices = indices[:1]
        selections.append((name, count, _contract(name, count, 0),
                           [(index, seeds) for index, seeds in _recipes(name, count, 0) if index in indices]))
    return selections


def _frame(output, filename, data, size, role):
    width, height = size
    with (output / filename).open("xb") as stream:
        stream.write(data)
    return {"file": filename, "width": width, "height": height, "stride": width,
            "role": role, "sha256": hashlib.sha256(data).hexdigest()}


def _body(name, text, payload, corners, **extra):
    return {"symbology": symbology_id(name), "text": text, "payloadHex": payload.hex(),
            "corners": list(corners), **extra}


def _baseline_controls(output, selections, *, workers):
    from test_support import prepare_input
    from generated_special_cases import MAXICODE_CONTROL_FIELDS, dotcode_expected_info, ean_upc_fields

    controls = []
    rendered = _render_baselines(output, selections, workers=workers)
    for (name, _, _, _), rows in zip(selections, rendered, strict=True):
        directory = output / "baseline" / name
        for index, row in rows:
            reference = json.loads((directory / row["reference"]).read_text())
            if reference["category"] != "clean" or len(reference["objects"]) != 1:
                raise ValueError("predetermined baseline is not a single clean control")
            truth = reference["objects"][0]
            text = truth["value"]
            payload = (bytes.fromhex(truth["payload_bytes_hex"]) if "payload_bytes_hex" in truth
                       else text.encode("utf-8"))
            fields = {"AZTEC": _AZTEC_FIELDS, "MAXICODE": MAXICODE_CONTROL_FIELDS,
                      "GS1_DATABAR": ("shape", "data_bar_info"), "DOTCODE": ("dotcode_info",),
                      "HAN_XIN": ("han_xin_info",),
                      "QR_CODE": ("qr_subtype", "qr_version", "qr_error", "qr_mask"),
                      "PDF417": ("pdf417_subtype", "variant", "rows", "columns", "eci")}.get(name, ())
            extra = {key: truth[key] for key in fields}
            if name == "DOTCODE":
                extra["dotcode_info"] = dotcode_expected_info(extra["dotcode_info"])
            elif name == "EAN_UPC":
                extra = ean_upc_fields(truth)
            elif name == "ITF":
                extra = {"itfSubtype": truth["itf_subtype"]}
            elif name == "QR_CODE":
                extra["encoding"] = reference["recipe"]["parameters"]["encoding"]["encoding"]
            elif name == "HAN_XIN":
                extra["han_xin_info"] = _han_xin_control(truth["han_xin_info"])
            image, _ = prepare_input({"dataset": directory, "entry": row, "symbology": name, "index": index})
            with image:
                frame = _frame(output, f"{name}-{index:06d}.gray", image.tobytes(), image.size, "clean")
            controls.append({**frame, **_body(name, text, payload, truth["corners"], **extra),
                             "baseline_index": index, "image_sha256": row["image_sha256"],
                             "reference": str((directory / row["reference"]).relative_to(output))})
    return controls


def prepare_small_controls(output, *, workers=1):
    """Render only the first clean baseline per family in a fresh directory."""
    output = Path(output).resolve()
    selections = _baseline_selections(first_only=True)
    output.mkdir(parents=True, exist_ok=False)
    manifest = {"schema_version": 1, "controls": _baseline_controls(output, selections, workers=workers)}
    _json(output / "controls.json", manifest)
    return manifest


def prepare_controls(output, *, workers=1):
    """Create a fresh controls directory and return its schema1 manifest.

    ``file`` is relative to this directory. Stride is bytes per row; tight raw
    planes omit final-row padding. C family IDs are explicit and sparse, text
    may be absent (null), payloadHex is counted truth, and corners are flat eight
    pixel-edge coordinates. Rendered baseline sidecars/contracts remain alongside
    the raw files for source/writer/image provenance. Partial generation is kept
    on failure; an existing destination is never reused.
    """
    from PIL import Image, ImageDraw
    from barry_testdata import _aztec, _datamatrix, _encoding, _maxicode, _pdf417, _sha256
    from barry_testdata import aztec_fixtures, maxicode_fixtures, special_cases
    from generated_special_cases import MAXICODE_CONTROL_FIELDS

    output = Path(output).resolve()
    if output.exists():
        raise ValueError(f"refusing existing controls directory: {output}")
    identities = generated_preflight()
    selections = _baseline_selections()
    output.mkdir(parents=True, exist_ok=False)
    controls = _baseline_controls(output, selections, workers=workers)
    contracts = {name: contract for name, _, contract, _ in selections}

    def frame(filename, data, size, role):
        return _frame(output, filename, data, size, role)

    def save(image, filename, name, text, payload, corners, role="clean", **extra):
        """Own normalized pixels and exact independent truth before any consumer runs."""
        with image.convert("L") as gray:
            controls.append({**frame(filename, gray.tobytes(), gray.size, role),
                             **_body(name, text, payload, corners, **extra)})

    # Independent integer bars: no localization, decoder, font or reference hint.
    ean = _encoding.encode("EAN_13", "4006381333931")
    with Image.new("L", (640, 480), 255) as image:
        draw = ImageDraw.Draw(image)
        pitch = 3
        x = (640 - int(sum(ean.runs) * pitch)) // 2
        start = x
        for index, run in enumerate(ean.runs):
            extent = int(run * pitch)
            if index % 2:
                draw.rectangle((x, 160, x + extent - 1, 319), fill=0)
            x += extent
        left, right = start + int(ean.runs[0] * pitch), x - int(ean.runs[-1] * pitch)
        corners = [left, 160, right, 160, right, 320, left, 320]
        save(image, "ean-independent.gray", "EAN_UPC", ean.value, ean.value.encode("ascii"), corners,
             retailSubtype="EAN_13", retailPrimary=ean.value, retailSupplement=None, primaryCorners=corners)

    # Explicit full/Compact/Micro witnesses are additional to, not substitutes for,
    # the exact baseline. Vertical module scale preserves each writer row height.
    for variant in ("full", "compact", "micro"):
        symbol = _pdf417.encode(b"BARRY-417", variant=variant, columns=2, encoding="ascii")
        pitch = 3
        width, height = symbol.bit_width * pitch, symbol.rows * symbol.row_height * pitch
        with Image.new("L", (max(640, width + 120), max(480, height + 120)), 255) as image:
            draw = ImageDraw.Draw(image)
            left, top = (image.width - width) // 2, (image.height - height) // 2
            for row, modules in enumerate(symbol.matrix):
                for column, black in enumerate(modules):
                    if black:
                        x, y = left + column * pitch, top + row * symbol.row_height * pitch
                        draw.rectangle((x, y, x + pitch - 1, y + symbol.row_height * pitch - 1), fill=0)
            save(image, f"pdf-{variant}.gray", "PDF417", symbol.value, symbol.payload_bytes,
                 (left, top, left + width, top, left + width, top + height, left, top + height),
                 variant=variant, pdf417_subtype="MICROPDF417" if variant == "micro" else "STANDARD",
                 rows=symbol.rows, columns=symbol.columns)

    # Adjacent long-binary -> short controls exercise counted ownership and reuse.
    for role, payload in (("binary", bytes((0, 255, 128, 29, 1, 254)) * 4), ("short", b"A")):
        symbol = _datamatrix.encode(payload, rows=26, columns=26)
        with Image.new("L", (640, 480), 255) as image:
            draw = ImageDraw.Draw(image)
            pitch, left, top = 8, 216, 136
            for row, modules in enumerate(symbol.matrix):
                for column, black in enumerate(modules):
                    if black:
                        x, y = left + column * pitch, top + row * pitch
                        draw.rectangle((x, y, x + pitch - 1, y + pitch - 1), fill=0)
            right, bottom = left + symbol.columns * pitch, top + symbol.rows * pitch
            save(image, f"dm-{role}.gray", "DATA_MATRIX", symbol.value, symbol.payload_bytes,
                 (left, top, right, top, right, bottom, left, bottom), role)

    for filename, role, symbol in aztec_fixtures.product_symbols():
        pixels, corners = aztec_fixtures.raster(symbol.matrix)
        with pixels:
            truth = _aztec.byte_truth(symbol)
            save(pixels, filename, "AZTEC", symbol.value, symbol.payload_bytes, corners, role,
                 **{name: truth[name] for name in _AZTEC_FIELDS})

    # These frames have independent expected geometry/negative behavior and
    # are not entries in the mobile positive-control list.
    symbols = aztec_fixtures.symbols()
    damaged = aztec_fixtures.damaged_symbols(symbols["compact-text"])
    checks = []
    for role, matrix, found_body in (
        ("beyond-radius", damaged["beyond-radius"].matrix, True),
        ("rune", aztec_fixtures.rune(), False),
        ("art", aztec_fixtures.concentric_art(), False),
    ):
        image, corners = aztec_fixtures.raster(matrix)
        with image:
            checks.append({**frame(f"aztec-{role}.gray", image.tobytes(), image.size, role),
                           "corners": list(corners), "symbology": symbology_id("AZTEC"),
                           "body": found_body})

    maxicode_negative = []
    maxicode_multi = []
    positive_names = {
        "carrier-numeric": ("carrier", "maxicode-carrier.gray"),
        "carrier-alphanumeric": ("carrier-alphanumeric", "maxicode-mode3.gray"),
        "enhanced-ecc": ("enhanced-ecc", "maxicode-mode5.gray"),
        "programming-data": ("programming-data", "maxicode-mode6.gray"),
    }
    for scene, image, bodies, regions in maxicode_fixtures.scenes():
        role, filename = positive_names.get(scene, (scene, f"maxicode-{scene}.gray"))
        source = frame(filename, image.tobytes(), image.size, role)
        if not bodies or scene == "aztec-lookalike":
            maxicode_negative.append({**source, "symbology": symbology_id("MAXICODE"),
                                      "body": bool(regions), "corners": list(regions[0]) if regions else []})
            continue
        details = []
        for encoded, corners in bodies:
            if encoded.symbology == "MAXICODE":
                truth, fields = _maxicode.byte_truth(encoded), MAXICODE_CONTROL_FIELDS
            elif encoded.symbology == "AZTEC":
                truth, fields = _aztec.byte_truth(encoded), _AZTEC_FIELDS
            else:
                raise ValueError("unexpected format in MaxiCode control scene")
            details.append(_body(encoded.symbology, encoded.value, encoded.payload_bytes, corners,
                                 **{key: truth[key] for key in fields}))
        if len(details) == 1:
            controls.append({**source, **details[0]})
        else:
            maxicode_multi.append({**source, "bodies": details})

    # Stage the same source-authenticated, single-module inversion used by the
    # named replay gate. The artifact checks the clean bit and exact mutation.
    contract = special_cases._contract("MAXICODE")
    fingerprint = hashlib.sha256(special_cases._json_bytes(contract)).hexdigest()
    _, reference, _, _, pixels = special_cases._artifact(special_cases._MAXICODE_DEFINITION, 0, fingerprint)
    truth = reference["objects"][0]
    size = reference["image"]["width"], reference["image"]["height"]
    controls.append({**frame(reference["case_id"] + ".gray", pixels, size, "single-secondary-error"),
                     **_body("MAXICODE", truth["value"], bytes.fromhex(truth["payload_bytes_hex"]), truth["corners"],
                             **{key: truth[key] for key in MAXICODE_CONTROL_FIELDS},
                             **reference["required_metadata"]["maxicode_info"])})
    # A separately pinned profile writer supplies the counted UTF-8/ECI witness.
    contract = special_cases._contract("HAN_XIN")
    fingerprint = hashlib.sha256(special_cases._json_bytes(contract)).hexdigest()
    index, case = next((index, definition) for index, definition in enumerate(contract["case_definitions"])
                       if definition["case_id"] == "hanxin-utf8-eci")
    _, reference, _, _, pixels = special_cases._artifact(case, index, fingerprint)
    truth = reference["objects"][0]
    size = reference["image"]["width"], reference["image"]["height"]
    controls.append({**frame("hanxin-utf8-eci.gray", pixels, size, "hanxin-utf8-eci"),
                     **_body("HAN_XIN", truth["value"], bytes.fromhex(truth["payload_bytes_hex"]), truth["corners"],
                             han_xin_info={**_han_xin_control(truth["han_xin_info"]), "corrected_codewords": 0})})
    named_scenes = {}
    for key, witnesses in (("databar_scene_checks", databar_named_controls),
                           ("dotcode_scene_checks", dotcode_named_controls),
                           ("ean_upc_cases", ean_upc_named_controls),
                           ("itf_cases", itf_named_controls),
                           ("qr_family_cases", lambda: family_named_controls("QR_CODE")),
                           ("pdf417_family_cases", lambda: family_named_controls("PDF417"))):
        scenes = named_scenes[key] = []
        for control, pixels in witnesses():
            emitted = frame(control["file"], pixels, (control["width"], control["height"]), control["role"])
            if any(control[key] != value for key, value in emitted.items()):
                raise ValueError("named raw input differs from its source artifact")
            (scenes if "bodies" in control else controls).append(control)
    manifest = {"schema_version": 1, "controls": controls, "aztec_negative_checks": checks,
                "maxicode_negative_checks": maxicode_negative, "maxicode_multi_checks": maxicode_multi,
                **named_scenes,
                "generation": {"count": BASELINE_COUNT, "seed": 0, "indices": list(BASELINE_INDICES),
                               "ean_upc_count": EAN_UPC_COUNT, "ean_upc_indices": list(EAN_UPC_INDICES),
                               "contracts": contracts, "aztec_fixtures_sha256": _sha256(aztec_fixtures.__file__),
                               "maxicode_fixtures_sha256": _sha256(maxicode_fixtures.__file__),
                               "databar_fixtures_sha256": _sha256(special_cases.__file__),
                               "databar_case_ids": list(special_cases.case_ids("GS1_DATABAR")),
                               "dotcode_fixtures_sha256": dotcode_fixture_hashes(),
                               "dotcode_case_ids": list(special_cases.case_ids("DOTCODE")),
                               "ean_upc_fixtures_sha256": ean_upc_fixture_hashes(),
                               "ean_upc_case_ids": list(special_cases.case_ids("EAN_UPC")),
                               "itf_count": ITF_COUNT, "itf_indices": list(ITF_INDICES),
                               "itf_fixtures_sha256": itf_fixture_hashes(),
                               "itf_case_ids": list(special_cases.case_ids("ITF")),
                               "qr_case_ids": list(special_cases.case_ids("QR_CODE")),
                               "pdf417_case_ids": list(special_cases.case_ids("PDF417")),
                               **identities}}
    _json(output / "controls.json", manifest)
    return manifest


def main():
    """Prepare only; an explicit fresh output directory is required."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    prepare_controls(args.output)
    print(args.output.resolve() / "controls.json")


if __name__ == "__main__":
    main()
