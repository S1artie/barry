# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
#!/usr/bin/env python3
"""Copy a deterministic small, authenticated generated cohort into Java test data.

This is an explicit developer action, never a runtime reader or an encoder. It
selects prescribed clean or named members before decoding without changing
their source cohort. Maven tests only the retained normalized bytes and truth.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
from pathlib import Path

import sys

from barry.images import load_gray

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))


def sha(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def publish(path: Path, data: bytes) -> None:
    if path.is_symlink() or (path.exists() and path.read_bytes() != data):
        raise ValueError(f"refusing conflicting test fixture: {path}")
    if path.exists():
        return
    with path.open("xb") as stream:
        stream.write(data)


def authenticated_datasets(datasets, *, historical=False):
    from barry_testdata import load, _contract
    from generated_decoding_quality import _authenticated_manifest
    if not datasets:
        raise ValueError("explicit authenticated datasets or --controls are required")
    result={}
    for name,directory in datasets.items():
        directory=Path(directory).resolve()
        manifest=json.loads((directory/'manifest.json').read_text())
        contract=manifest['contract']
        if contract['symbology'] != name:
            raise ValueError("dataset symbology differs from explicit selection")
        if historical:
            _authenticated_manifest(directory,name,contract['count'])
        else:
            load(directory)
            expected=_contract(name,contract['count'],contract['seed'],
                               contract['generation_profile']['input'])
            if contract != expected:
                raise ValueError("dataset is not authenticated to the current public producer")
        result[name]=(directory/'manifest.json',manifest)
    return result


def prepare(destination: Path, *, datasets=None, historical=False) -> dict:
    from generated_special_cases import ean_upc_fields
    from raw_protocol import RETAIL_SUBTYPES

    authenticated=authenticated_datasets(datasets,historical=historical)
    for name, (_, manifest) in authenticated.items():
        if sum(entry["category"] == "clean" for entry in manifest["entries"]) < 3:
            raise ValueError(f"three independent clean samples missing for {name}")
    destination.mkdir(parents=True, exist_ok=True)
    properties = ["# Frozen generated samples; only tests consume expected data."]
    observations = []
    fixture_index = 0
    for symbology,(manifest_path,manifest) in sorted(authenticated.items()):
        entries = sorted((entry for entry in manifest["entries"] if entry["category"] == "clean"),
                         key=lambda entry: entry["index"])[:3]
        if len(entries) != 3:
            raise ValueError(f"three independent clean samples missing for {symbology}")
        for entry in entries:
            image_path = manifest_path.parent / entry["image"]
            reference_path = manifest_path.parent / entry["reference"]
            if sha(image_path) != entry["image_sha256"] or sha(reference_path) != entry["reference_sha256"]:
                raise ValueError("frozen generated input identity mismatch")
            reference = json.loads(reference_path.read_text())
            image = load_gray(image_path)
            pixels = image.tobytes()
            normalized_sha = hashlib.sha256(pixels).hexdigest()
            identity = reference["image"]
            if (normalized_sha != identity["normalized_sha256"]
                    or image.size != (identity["width"], identity["height"])):
                raise ValueError("normalization differs from frozen generated reference")
            objects = reference["objects"]
            if len(objects) != 1:
                raise ValueError("clean single-body control has unexpected multiplicity")
            obj = objects[0]
            filename = f"{symbology.lower()}-{entry['index']:06d}.gray.gz"
            publish(destination / filename, gzip.compress(pixels, mtime=0))
            prefix = f"fixture.{fixture_index}."
            expected_text = obj.get("value")
            text = expected_text if isinstance(expected_text, str) else ""
            encoding = reference["recipe"]["parameters"]["encoding"]
            fields = {
                "file": filename, "width": image.width, "height": image.height,
                "symbology": obj["symbology"], "textHex": text.encode("utf-8").hex(),
                "hasText": str(isinstance(expected_text, str)).lower(),
                "payloadHex": obj.get("payload_bytes_hex", ""),
                "corners": ",".join(repr(float(n)) for n in obj["corners"]),
                "normalizedSha256": normalized_sha,
                "rows": encoding.get("rows", 0), "columns": encoding.get("columns", 0),
            }
            if symbology == "QR_CODE":
                fields.update(qrSubtype=encoding.get("subtype", "MODEL_2"), qrVersion=encoding["version"],
                              qrErrorCorrection=encoding["error"], qrMask=encoding["mask"])
            if symbology == "PDF417":
                fields["pdf417Variant"] = obj["variant"]
            if symbology == "MAXICODE":
                fields.update(_maxicode_properties({**obj, "role": "clean"}))
            if symbology == "GS1_DATABAR":
                fields.update(_databar_properties({**obj, "role": "clean"}))
            if symbology == "DOTCODE":
                fields.update(_dotcode_properties({**obj, "role": "clean"}))
            if symbology == "ITF" and "itf_subtype" in obj:
                fields["itfSubtype"] = obj["itf_subtype"]
            if symbology in ("EAN_UPC", *RETAIL_SUBTYPES):
                retail = (ean_upc_fields(obj) if symbology == "EAN_UPC" else
                          {"retailSubtype": symbology, "retailPrimary": text,
                           "retailSupplement": None, "primaryCorners": obj["corners"]})
                fields.update(symbology="EAN_UPC", payloadHex=text.encode("ascii").hex(),
                              **_retail_properties(retail, role="clean"))
            properties.extend(prefix + key + "=" + str(value) for key, value in fields.items())
            observations.append({"fixture": fixture_index, "symbology": symbology,
                "source_image": str(image_path.resolve()), "source_sha256": entry["image_sha256"],
                "source_reference": str(reference_path.resolve()),
                "reference_sha256": entry["reference_sha256"], "cohort": manifest["contract_sha256"],
                "resource": filename, "normalized_sha256": normalized_sha})
            fixture_index += 1
    properties.append(f"count={fixture_index}")
    publish(destination / "samples.properties", ("\n".join(properties) + "\n").encode("ascii"))
    result = {"schema_version": 1, "selection": "first-three-clean-per-frozen-format-before-decoding",
              "fixtures": observations}
    publish(destination / "provenance.json", (json.dumps(result, indent=2, sort_keys=True) + "\n").encode())
    return {"count": fixture_index, "formats": len(authenticated), "output": str(destination)}


def _edge_selection(datasets, historical):
    authenticated = authenticated_datasets(datasets, historical=historical)
    if "DATA_MATRIX" not in authenticated:
        raise ValueError("edge preparation requires an explicit authenticated Data Matrix dataset")
    manifest_path, manifest = authenticated["DATA_MATRIX"]
    selected = {}
    for entry in manifest["entries"]:
        if entry["category"] != "clean":
            continue
        reference = json.loads((manifest_path.parent / entry["reference"]).read_text())
        obj = reference["objects"][0]
        text, payload = obj.get("value"), bytes.fromhex(obj["payload_bytes_hex"])
        tags = []
        if isinstance(text, str) and "\0" in text:
            tags.append("nul-text")
        if text is None:
            tags.append("byte-only")
        if len(payload) >= 128:
            tags.append("long-payload")
        for tag in tags:
            selected.setdefault(tag, (entry, reference))
    if set(selected) != {"nul-text", "byte-only", "long-payload"}:
        raise ValueError("missing existing independent matrix boundary controls")
    return manifest_path, selected


def prepare_edges(destination: Path, *, datasets=None, historical=False) -> dict:
    """Freeze byte/control/Unicode boundaries independently of decode outcomes."""
    from barry_testdata import _qr

    manifest_path, selected = _edge_selection(datasets, historical)
    destination.mkdir(parents=True, exist_ok=True)
    properties = ["# Byte/control/Unicode boundaries selected before decoding."]
    observations = []

    def add(index, name, pixels, width, height, kind, text, payload, corners, rows, columns, origin):
        filename = "edge-" + name + ".gray.gz"
        publish(destination / filename, gzip.compress(pixels, mtime=0))
        fields = {"file": filename, "width": width, "height": height, "symbology": kind,
            "textHex": (text or "").encode("utf-8").hex(), "hasText": str(text is not None).lower(),
            "payloadHex": payload.hex(), "corners": ",".join(str(n) for n in corners),
            "rows": rows, "columns": columns, "normalizedSha256": hashlib.sha256(pixels).hexdigest()}
        if kind == "QR_CODE":
            fields.update({key: origin[key] for key in ("qrVersion", "qrErrorCorrection", "qrMask")})
        properties.extend(f"fixture.{index}.{key}={value}" for key, value in fields.items())
        observations.append({"fixture": index, "name": name, "resource": filename, **origin})

    for index, tag in enumerate(("long-payload", "nul-text", "byte-only")):
        entry, reference = selected[tag]
        image_path = manifest_path.parent / entry["image"]
        reference_path = manifest_path.parent / entry["reference"]
        if sha(image_path) != entry["image_sha256"] or sha(reference_path) != entry["reference_sha256"]:
            raise ValueError("matrix boundary source identity mismatch")
        image = load_gray(image_path)
        pixels = image.tobytes()
        if hashlib.sha256(pixels).hexdigest() != reference["image"]["normalized_sha256"]:
            raise ValueError("matrix boundary normalization mismatch")
        obj = reference["objects"][0]
        encoding = reference["recipe"]["parameters"]["encoding"]
        add(index, tag, pixels, image.width, image.height, "DATA_MATRIX", obj.get("value"),
            bytes.fromhex(obj["payload_bytes_hex"]), obj["corners"], encoding["rows"],
            encoding["columns"], {"source": str(image_path.resolve()),
                "source_sha256": entry["image_sha256"], "reference_sha256": entry["reference_sha256"]})
    text = "\0Barry-é-\U00010348"
    qr = _qr.encode(text, version=2, error="M", encoding="utf-8", eci=True, mask=3)
    scale, quiet = 6, 4
    size = (len(qr.matrix) + quiet * 2) * scale
    pixels = bytearray([255]) * (size * size)
    for y, row in enumerate(qr.matrix):
        for x, black in enumerate(row):
            if black:
                for dy in range(scale):
                    start = ((y + quiet) * scale + dy) * size + (x + quiet) * scale
                    pixels[start:start + scale] = bytes(scale)
    low, high = quiet * scale, (quiet + len(qr.matrix)) * scale
    add(3, "qr-unicode", bytes(pixels), size, size, "QR_CODE", text, b"",
        [low, low, high, low, high, high, low, high], 0, 0,
        {"source": "independent-zint-bindings-M-v2-mask3-UTF8-ECI-control",
         "requested_error_minimum": "M", "qrVersion": qr.version,
         "qrErrorCorrection": qr.error, "qrMask": qr.mask,
         "writer_identity": _qr.identity(), "not_a_frozen_quality_cohort": True})
    properties.append("count=4")
    publish(destination / "edges.properties", ("\n".join(properties) + "\n").encode("ascii"))
    publish(destination / "edge-provenance.json",
        (json.dumps({"schema_version": 1, "fixtures": observations}, indent=2, sort_keys=True) + "\n").encode())
    return {"edge_count": 4}


_MAXICODE_FIELDS = ("mode", "postal_code", "country_code", "service_class",
                    "eci_controls", "sequence_index", "sequence_count")
_MAXICODE_CORRECTIONS = ("primary_corrected_codewords", "secondary_corrected_codewords")
_MAXICODE_NAMED_ROLE = "single-secondary-error"


def _maxicode_properties(row):
    postal_code = row["postal_code"] or ""
    fields = {"mode": row["mode"], "postalCode": postal_code.replace(" ", r"\ "),
              "countryCode": row["country_code"] or "", "serviceClass": row["service_class"] or "",
              "sequenceIndex": row["sequence_index"], "sequenceCount": row["sequence_count"],
              "eciControls": ",".join(f"{offset}:{assignment}" for offset, assignment in row["eci_controls"]),
              "role": row["role"]}
    for key, prop in zip(_MAXICODE_CORRECTIONS, ("primaryCorrectedCodewords", "secondaryCorrectedCodewords")):
        if key in row:
            fields[prop] = row[key]
    return fields


def _databar_properties(row):
    info = row["data_bar_info"]
    return {"layout": info["layout"], "dataRows": info["data_rows"],
            "linkage": info["linkage"], "primaryLength": info["primary_length"],
            "secondaryOffset": "" if info["secondary_offset"] is None else info["secondary_offset"],
            "extraPackets": ",".join(f'{packet["identifier"]}:{packet["bytes_hex"]}'
                                     for packet in info["extra_packets"]),
            "role": row["role"]}


def _retail_properties(row, *, role):
    return {"retailSubtype": row["retailSubtype"], "retailPrimary": row["retailPrimary"],
            "retailSupplement": row["retailSupplement"] or "",
            "primaryCorners": _quad_csv(row["primaryCorners"]), "role": role}


def _quad_csv(corners):
    return ",".join(repr(float(n)) for n in corners)


def _sample_properties(filename, row, name, encoding):
    return {"file": filename, "width": row["width"], "height": row["height"],
            "symbology": name, "textHex": (row["text"] or "").encode("utf-8").hex(),
            "hasText": str(row["text"] is not None).lower(), "payloadHex": row["payloadHex"],
            "corners": _quad_csv(row["corners"]), "normalizedSha256": row["sha256"],
            "rows": encoding.get("rows", 0), "columns": encoding.get("columns", 0)}


def prepare_named_extension(destination: Path, frozen: Path, first_index: int, family: str) -> dict:
    """Emit an append-only resource block from the explicitly frozen named source.

    Keep the preexisting samples and historical provenance immutable here. Apply
    the emitted property block at first_index and advance count in the checked
    manifest separately.
    """
    from barry_testdata.special_cases import load_special_cases
    from generated_special_cases import ean_upc_control, itf_control

    if type(first_index) is not int or first_index < 0:
        raise ValueError("first fixture index must be nonnegative")
    frozen = frozen.absolute()
    samples = load_special_cases(frozen)
    manifest_path = frozen / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    itf = family == "ITF"
    if family not in ("ITF", "EAN_UPC") or manifest["contract"]["symbology"] != family:
        raise ValueError(f"{family} extension requires its explicit frozen named corpus")
    itf_cases = {"itf-iata-00123", "itf-standard-bad-check14", "itf-valid-itf14"}
    properties, observations = [], []
    destination.mkdir(parents=True, exist_ok=True)
    for wrapped, identity in zip(samples, manifest["entries"], strict=True):
        sample = wrapped.sample
        reference = json.loads(sample.reference_path.read_text())
        if itf:
            if wrapped.case_id not in itf_cases:
                continue
        elif (reference["recipe"]["construction"]["scene"] != "plain"
              or reference["objects"][0]["retail_supplement"] is None):
            continue
        index = first_index + len(observations)
        row = (itf_control if itf else ean_upc_control)(reference)
        filename = wrapped.case_id + ".gray.gz"
        with load_gray(sample.image_path) as image:
            pixels = image.tobytes()
        if hashlib.sha256(pixels).hexdigest() != row["sha256"]:
            raise ValueError(f"{family} extension normalization changed")
        resource = gzip.compress(pixels, mtime=0)
        publish(destination / filename, resource)
        fields = _sample_properties(filename, row, family, {})
        if itf:
            fields.update(itfSubtype=row["itfSubtype"], role=wrapped.case_id)
        else:
            fields.update(_retail_properties(row, role=wrapped.case_id))
        block = [f"fixture.{index}.{key}={value}" for key, value in fields.items()]
        properties.extend(block)
        observations.append({"fixture": index, "case_id": wrapped.case_id, "resource": filename,
                             "resource_sha256": hashlib.sha256(resource).hexdigest(),
                             "source_image": identity["image"], "source_sha256": identity["image_sha256"],
                             "source_reference": identity["reference"], "reference_sha256": identity["reference_sha256"],
                             "normalized_sha256": row["sha256"],
                             "properties_sha256": hashlib.sha256(("\n".join(block) + "\n").encode("ascii")).hexdigest()})
    prefix = "itf" if itf else "retail"
    if itf and {observation["case_id"] for observation in observations} != itf_cases:
        raise ValueError("missing independent ITF extension fixture")
    selection = "named-independent-itf-before-decoding" if itf else "named-plain-attached-retail-before-decoding"
    result = {"schema_version": 1, "selection": selection,
              "cohort": manifest["contract_sha256"], "manifest_sha256": sha(manifest_path),
              "first_fixture_index": first_index, "fixtures": observations}
    publish(destination / f"{prefix}-extension.properties", ("\n".join(properties) + "\n").encode("ascii"))
    publish(destination / f"{prefix}-provenance.json", (json.dumps(result, indent=2, sort_keys=True) + "\n").encode())
    return {"count": len(observations), "first_fixture_index": first_index, "output": str(destination)}


def _dotcode_properties(row):
    from generated_special_cases import dotcode_expected_info

    info = dotcode_expected_info(row["dotcode_info"])
    fields = {"rows": info["rows"], "columns": info["columns"], "mask": info["mask"],
              "gs1": str(info["gs1"]).lower(), "readerProgramming": str(info["reader_programming"]).lower(),
              "macroFormat": info["macro_format"] or "",
              "eciControls": ",".join(f"{offset}:{assignment}" for offset, assignment in info["eci_controls"]),
              "sequenceIndex": info["sequence_index"] or "", "sequenceCount": info["sequence_count"] or "",
              "role": row["role"]}
    if "corrected_codewords" in row:
        fields["correctedCodewords"] = row["corrected_codewords"]
    return fields


def _current_maxicode_witnesses(rows, root, symbology):
    """Authenticate explicit single-body planes against the independent source recipes."""
    from barry_testdata import _maxicode, maxicode_fixtures, special_cases

    explicit = [row for row in rows if row["symbology"] == symbology and "baseline_index" not in row]
    inventory = {row["role"]: row for row in explicit}
    if len(inventory) != len(explicit):
        raise ValueError("current controls MaxiCode witness membership changed")

    def authenticate(role, filename, pixels, size, corners, expected, corrections):
        row = inventory.pop(role, None)
        if row is None or row["file"] != filename:
            raise ValueError("missing or renamed MaxiCode witness: " + role)
        if ((root / filename).is_symlink()
                or (root / filename).read_bytes() != pixels or size != (row["width"], row["height"])
                or row["stride"] != row["width"] or hashlib.sha256(pixels).hexdigest() != row["sha256"]):
            raise ValueError("MaxiCode witness pixels changed: " + role)
        if (row["text"] != expected["value"] or row["payloadHex"] != expected["payload_bytes_hex"]
                or row["corners"] != list(corners)
                or any(row[key] != expected[key] for key in _MAXICODE_FIELDS)
                or {key: row[key] for key in _MAXICODE_CORRECTIONS if key in row} != corrections):
            raise ValueError("MaxiCode witness truth changed: " + role)
        return row, expected, pixels

    for name, image, bodies, _ in maxicode_fixtures.scenes():
        if len(bodies) != 1:
            continue
        encoded, corners = bodies[0]
        if encoded.symbology != "MAXICODE":
            continue
        role = "carrier" if name == "carrier-numeric" else name
        stem = {"carrier-alphanumeric": "mode3", "enhanced-ecc": "mode5", "programming-data": "mode6"}.get(role, role)
        yield authenticate(role, f"maxicode-{stem}.gray", image.tobytes(), image.size, corners,
                           {**_maxicode.byte_truth(encoded), "value": encoded.value}, {})

    contract = special_cases._contract("MAXICODE")
    fingerprint = hashlib.sha256(special_cases._json_bytes(contract)).hexdigest()
    _, reference, _, _, pixels = special_cases._artifact(special_cases._MAXICODE_DEFINITION, 0, fingerprint)
    expected = reference["objects"][0]
    yield authenticate(_MAXICODE_NAMED_ROLE, "maxicode-mode4-single-secondary-error.gray", pixels,
                       (reference["image"]["width"], reference["image"]["height"]),
                       expected["corners"], expected, reference["required_metadata"]["maxicode_info"])
    if inventory:
        raise ValueError("unrecognized MaxiCode control roles: " + ", ".join(sorted(inventory)))


def prepare_current_controls(destination: Path, controls: Path) -> dict:
    """Select current public controls; never search an outer or historical cache."""
    from barry_testdata import _aztec, _contract, aztec_fixtures, maxicode_fixtures, special_cases
    from generated_controls import (BASELINE_COUNT, BASELINE_INDICES, EAN_UPC_COUNT, EAN_UPC_INDICES, NAMES,
                                    baseline_schedule, databar_named_controls, dotcode_fixture_hashes,
                                    dotcode_named_controls, ean_upc_fixture_hashes, ean_upc_named_controls,
                                    family_named_controls, itf_fixture_hashes, itf_named_controls)
    from generated_special_cases import dotcode_expected_info, ean_upc_fields
    from raw_protocol import SYMBOLOGY_IDS, symbology_id
    from test_support import prepare_input
    controls=Path(controls).resolve()
    document=json.loads(controls.read_text())
    root=controls.parent
    generation=document['generation']
    if (document.get('schema_version') != 1 or generation['count'] != BASELINE_COUNT
            or generation['seed'] != 0 or generation['indices'] != list(BASELINE_INDICES)
            or generation['ean_upc_count'] != EAN_UPC_COUNT
            or generation['ean_upc_indices'] != list(EAN_UPC_INDICES)
            or set(generation['contracts']) != set(NAMES)
            or generation['aztec_fixtures_sha256'] != sha(Path(aztec_fixtures.__file__))
            or generation['maxicode_fixtures_sha256'] != sha(Path(maxicode_fixtures.__file__))
            or generation['databar_fixtures_sha256'] != sha(Path(special_cases.__file__))
            or generation['databar_case_ids'] != list(special_cases.case_ids('GS1_DATABAR'))
            or generation['dotcode_fixtures_sha256'] != dotcode_fixture_hashes()
            or generation['dotcode_case_ids'] != list(special_cases.case_ids('DOTCODE'))
            or generation['ean_upc_fixtures_sha256'] != ean_upc_fixture_hashes()
            or generation['ean_upc_case_ids'] != list(special_cases.case_ids('EAN_UPC'))
            or (generation['itf_count'], generation['itf_indices']) != (60, [0, 40, 50])
            or generation['itf_fixtures_sha256'] != itf_fixture_hashes()
            or generation['itf_case_ids'] != list(special_cases.case_ids('ITF'))
            or generation['qr_case_ids'] != list(special_cases.case_ids('QR_CODE'))
            or generation['pdf417_case_ids'] != list(special_cases.case_ids('PDF417'))):
        raise ValueError("not current public functional controls")
    for name in NAMES:
        if generation['contracts'][name] != _contract(name, baseline_schedule(name)[0], 0):
            raise ValueError("control producer source identity changed")
    selected=[row for row in document['controls'] if 'baseline_index' in row]
    expected_baselines = {(name, index) for name in NAMES for index in baseline_schedule(name)[1]}
    if ({(SYMBOLOGY_IDS[row['symbology']], row['baseline_index']) for row in selected} != expected_baselines
            or len(selected) != len(expected_baselines)):
        raise ValueError("current controls baseline membership changed")
    owned=[]
    for row in selected:
        name=SYMBOLOGY_IDS[row['symbology']]
        relative=Path(row['reference'])
        raw_relative=Path(row['file'])
        if any(p.is_absolute() or '..' in p.parts for p in (relative,raw_relative)):
            raise ValueError("foreign control member")
        ref_path=root/relative
        reference=json.loads(ref_path.read_text())
        image,_=prepare_input({'dataset':root/'baseline'/name,
            'entry':{'index':row['baseline_index'],'image':reference['image']['file'],
                     'reference':str(ref_path.relative_to(root/'baseline'/name)),
                     'image_sha256':row['image_sha256'],'reference_sha256':sha(ref_path)},
            'symbology':name,'index':row['baseline_index']})
        with image:
            pixels=image.tobytes()
            if (pixels != (root/raw_relative).read_bytes()
                    or hashlib.sha256(pixels).hexdigest() != row['sha256']
                    or image.size != (row['width'],row['height'])
                    or row['stride'] != row['width']):
                raise ValueError("control pixels changed")
        obj=reference['objects'][0]
        payload=obj.get('payload_bytes_hex',obj['value'].encode('utf-8').hex() if obj['value'] is not None else '')
        if (row['text'] != obj['value'] or row['payloadHex'] != payload
                or row['corners'] != obj['corners']):
            raise ValueError("control truth changed")
        if name == 'MAXICODE' and any(row[key] != obj[key] for key in _MAXICODE_FIELDS):
            raise ValueError("MaxiCode baseline truth changed")
        if name == 'GS1_DATABAR' and any(row[key] != obj[key] for key in ("shape", "data_bar_info")):
            raise ValueError("DataBar baseline truth changed")
        if name == 'DOTCODE' and row['dotcode_info'] != dotcode_expected_info(obj['dotcode_info']):
            raise ValueError("DotCode baseline truth changed")
        if name == 'EAN_UPC' and any(row[key] != value for key, value in ean_upc_fields(obj).items()):
            raise ValueError("EAN/UPC baseline truth changed")
        if name == 'ITF' and row['itfSubtype'] != obj['itf_subtype']:
            raise ValueError("ITF baseline truth changed")
        physical = {"QR_CODE": ("qr_subtype", "qr_version", "qr_error", "qr_mask"),
                    "PDF417": ("pdf417_subtype", "variant", "rows", "columns", "eci")}
        if any(row[key] != obj[key] for key in physical.get(name, ())):
            raise ValueError("physical family baseline truth changed")
        owned.append((row, reference['recipe']['parameters']['encoding'], pixels))
    explicit = [row for row in document['controls'] if row['symbology'] == symbology_id("AZTEC")
                and 'baseline_index' not in row]
    inventory = {row['file']: row for row in explicit}
    witnesses = tuple(aztec_fixtures.product_symbols())
    if set(inventory) != {filename for filename, _, _ in witnesses} or len(explicit) != len(witnesses):
        raise ValueError("current controls Aztec witness membership changed")
    for filename, role, symbol in witnesses:
        row = inventory[filename]
        image, corners = aztec_fixtures.raster(symbol.matrix)
        with image:
            pixels = image.tobytes()
            if (image.size != (row['width'], row['height']) or row['stride'] != row['width']
                    or (root / filename).is_symlink() or (root / filename).read_bytes() != pixels
                    or hashlib.sha256(pixels).hexdigest() != row['sha256']):
                raise ValueError("Aztec witness pixels changed")
        truth = _aztec.byte_truth(symbol)
        if (row['text'] != symbol.value or row['payloadHex'] != symbol.payload_bytes.hex()
                or row['corners'] != list(corners) or row['role'] != role
                or any(row[key] != truth[key] for key in ('compact', 'layers', 'eci_controls', 'gs1',
                      'reader_initialization', 'sequence_index', 'sequence_count', 'sequence_id_bytes_hex'))):
            raise ValueError("Aztec witness truth changed")
        owned.append((row, truth, pixels))
    owned.extend(_current_maxicode_witnesses(document['controls'], root, symbology_id("MAXICODE")))
    for name, key, witnesses in (("GS1_DATABAR", "databar_scene_checks", databar_named_controls),
                                  ("DOTCODE", "dotcode_scene_checks", dotcode_named_controls),
                                  ("EAN_UPC", "ean_upc_cases", ean_upc_named_controls),
                                  ("ITF", "itf_cases", itf_named_controls),
                                  ("QR_CODE", "qr_family_cases", lambda: family_named_controls("QR_CODE")),
                                  ("PDF417", "pdf417_family_cases", lambda: family_named_controls("PDF417"))):
        named = [row for row in document['controls']
                 if row['symbology'] == symbology_id(name) and 'decode_corners' in row and 'baseline_index' not in row]
        named.extend(document[key])
        inventory = {row['file']: row for row in named}
        if len(inventory) != len(named):
            raise ValueError(f"duplicate named {name} inputs")
        for expected, pixels in witnesses():
            filename = expected['file']
            row = inventory.pop(filename, None)
            if row != expected or (root / filename).is_symlink() or (root / filename).read_bytes() != pixels:
                raise ValueError(f"named {name} control differs from its independent source artifact")
            if "bodies" not in expected:
                owned.append((row, {}, pixels))
        if inventory:
            raise ValueError(f"unexpected named {name} inputs")
    destination.mkdir(parents=True,exist_ok=True)
    properties=['# Current source-bound generated functional controls.']
    observations=[]
    for index,(row,encoding,pixels) in enumerate(owned):
        name=SYMBOLOGY_IDS[row['symbology']]
        filename = (f'{name.lower()}-{row["baseline_index"]:06d}.gray.gz'
                    if 'baseline_index' in row else row['file'] + '.gz')
        publish(destination/filename,gzip.compress(pixels,mtime=0))
        fields = _sample_properties(filename, row, name, encoding)
        if name=='QR_CODE':
            fields.update(qrSubtype=row['qr_subtype'], qrVersion=row['qr_version'],
                          qrErrorCorrection=row['qr_error'], qrMask=row['qr_mask'], role=row['role'])
        if name == 'PDF417':
            fields.update(pdf417Variant=row['variant'], rows=row['rows'], columns=row['columns'], role=row['role'])
        if name == 'AZTEC':
            fields.update(compact=str(encoding['compact']).lower(), layers=encoding['layers'],
                          role=row['role'])
        if name == 'MAXICODE':
            fields.update(_maxicode_properties(row))
        if name == "GS1_DATABAR":
            fields.update(_databar_properties(row))
        if name == "DOTCODE":
            fields.update(_dotcode_properties(row))
        if name == "EAN_UPC":
            fields.update(_retail_properties(row, role=row["role"]))
        if name == "ITF":
            fields.update(itfSubtype=row["itfSubtype"], role=row["role"])
        properties.extend(f'fixture.{index}.{key}={value}' for key,value in fields.items())
        observations.append({'fixture':index,'resource':filename,'control':row})
    properties.append(f'count={len(owned)}')
    publish(destination/'samples.properties',('\n'.join(properties)+'\n').encode('ascii'))
    publish(destination/'provenance.json',(json.dumps({'schema_version':1,'controls':str(controls),
        'controls_sha256':sha(controls),'fixtures':observations},indent=2,sort_keys=True)+'\n').encode())
    return {'count':len(owned),'formats':len(NAMES),'output':str(destination)}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=ROOT/'build/java-fixtures')
    selection=parser.add_mutually_exclusive_group(required=True)
    selection.add_argument('--dataset',action='append',metavar='TYPE=PATH')
    selection.add_argument('--controls',type=Path,help='explicit current public controls.json')
    selection.add_argument('--retail-cases', type=Path, help='explicit frozen EAN/UPC named manifest directory')
    selection.add_argument('--itf-cases', type=Path, help='explicit frozen ITF named manifest directory')
    parser.add_argument('--first-fixture-index', type=int, help='first index for a named extension')
    parser.add_argument('--historical',action='store_true',help='read-only frozen producer6/7 datasets')
    parser.add_argument('--edges',action='store_true',help='select existing matrix boundaries from explicit datasets')
    args=parser.parse_args()
    if args.retail_cases or args.itf_cases:
        if args.historical or args.edges or args.first_fixture_index is None:
            parser.error('named extension requires --first-fixture-index, not --historical/--edges')
        result = prepare_named_extension(args.output, args.retail_cases or args.itf_cases,
                                         args.first_fixture_index, "EAN_UPC" if args.retail_cases else "ITF")
    elif args.first_fixture_index is not None:
        parser.error('--first-fixture-index requires --retail-cases or --itf-cases')
    elif args.controls:
        if args.historical or args.edges:
            parser.error('--historical/--edges require explicit datasets')
        result=prepare_current_controls(args.output,args.controls)
    else:
        datasets={}
        for item in args.dataset:
            name,separator,path=item.partition('=')
            if not separator or not path or name in datasets:
                parser.error('datasets require distinct TYPE=PATH entries')
            datasets[name]=Path(path)
        if args.edges:
            # Authenticate edge selection before any output mutation.
            _edge_selection(datasets, args.historical)
        result=prepare(args.output,datasets=datasets,historical=args.historical)
        if args.edges:
            result.update(prepare_edges(args.output,datasets=datasets,historical=args.historical))
    print(json.dumps(result,sort_keys=True))


if __name__=='__main__':main()
