# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Behavioral dataset/API regressions, using temporary outputs only."""
from collections import Counter
from dataclasses import FrozenInstanceError
from copy import deepcopy
import hashlib
import json
import os
import math
from pathlib import Path
import random
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
PROJECT_ROOT = Path(__file__).resolve().parents[1]

from barry import Region
from barry.geometry import canonical_corners
from barry.images import load_gray
from barry_testdata import SUPPORTED_SYMBOLOGIES, generate, load
from barry_testdata._profiles import CATEGORY_NAMES, PHASE_SEED_VERSION, resolve_profile


def profile_input(level=0, *, version=5):
    profile = {"profile_version": version, "geometry_level": level, "resolution_lift": level,
               "category_levels": {name: level for name in (
                   "packaging", "motion-blur", "defocus", "low-light", "overexposure",
                   "jpeg-artifacts", "uneven-light", "combined")}}
    if version >= 3:
        profile["physical_damage"] = {"probability": .5, "max_body_fraction": .02,
                                      "size_modules": [.5, 2.0], "marks": [1, 3]}
    return profile


def files(root):
    return {path.relative_to(root).as_posix(): path.read_bytes()
            for path in root.rglob("*") if path.is_file()}


def cli(*arguments, check=True):
    result = subprocess.run([sys.executable, "-m", "barry_testdata", *map(str, arguments)],
                            env=dict(os.environ, PYTHONPATH=str(PROJECT_ROOT / "tests")),
                            capture_output=True, text=True)
    if check and result.returncode:
        raise AssertionError(result.stderr)
    return result


def write_json(path, value):
    path.write_text(json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")) + "\n")


def historical_dataset(root):
    """Independent version-one envelope and known EAN-8 fixture, not v2 output."""
    root.mkdir()
    (root / "images").mkdir()
    image_path, reference_path = root / "images/000000.png", root / "images/000000.json"
    # Hand-specified standard EAN-8 words; preserve its seven-module quiet zones.
    body = ("101" "0001011" "0101111" "0111101" "0110111" "01010"
            "1001110" "1110010" "1000100" "1011100" "101")
    image = Image.new("RGB", (640, 480), "white")
    draw = ImageDraw.Draw(image)
    for index, bit in enumerate(body):
        if bit == "1":
            left = 128 + 4 * index
            draw.rectangle((left, 150, left + 3, 259), fill="black")
    normalized_hash = hashlib.sha256(image.convert("L").tobytes()).hexdigest()
    image.save(image_path, format="PNG")
    image.close()
    contract = {
        "generator_version": 1, "symbology": "EAN_8", "count": 1, "seed": 47,
        "category_policy_version": 1,
        "sources": {name: hashlib.sha256(("historical-" + name).encode()).hexdigest()
                    for name in ("__init__", "_encoding", "_scenes", "images", "geometry")},
        "environment": {"python_implementation": "CPython", "python_version": "3.13.0",
                        "pillow_version": "11.0.0", "numpy_version": "2.1.0",
                        "imaging_sha256": "a" * 64, "jpeg_version": "9f", "zlib_version": "1.3.1"},
    }
    encoded_contract = (json.dumps(contract, sort_keys=True, separators=(",", ":")) + "\n").encode()
    fingerprint = hashlib.sha256(encoded_contract).hexdigest()
    reference = {
        "schema_version": 1, "kind": "synthetic-barcode-reference", "source": "barry-synthetic",
        "coverage": "complete", "coordinate_system": "exif-normalized-grayscale-pixels",
        "geometry_policy": "full-body", "contract_sha256": fingerprint, "index": 0, "category": "clean",
        "image": {"file": "images/000000.png", "width": 640, "height": 480,
                  "source_sha512": hashlib.sha512(image_path.read_bytes()).hexdigest(),
                  "normalized_sha256": normalized_hash},
        "recipe": {"content_seed": 42, "scene_seed": 43, "degradation_seed": 44,
                   "parameters": {"category": "clean", "dimensions": [640, 480],
                                  "angle_clockwise": 0.0, "template": "plain-label",
                                  "codec": {"format": "PNG"}}},
        "objects": [{"symbology": "EAN_8", "value": "96385074",
                     "corners": [128.0, 150.0, 396.0, 150.0, 396.0, 260.0, 128.0, 260.0],
                     "rect": {"left": 128, "top": 150, "right": 396, "bottom": 260}}],
    }
    write_json(reference_path, reference)
    manifest = {"schema_version": 1, "kind": "synthetic-barcode-dataset", "status": "complete",
                "contract": contract, "contract_sha256": fingerprint, "entries": [
                    {"index": 0, "category": "clean", "image": "images/000000.png",
                     "reference": "images/000000.json",
                     "image_sha256": hashlib.sha256(image_path.read_bytes()).hexdigest(),
                     "reference_sha256": hashlib.sha256(reference_path.read_bytes()).hexdigest()}]}
    write_json(root / "manifest.json", manifest)
    return root


def historical_phase_seeds(symbology, seed):
    # Original count-one SHA256/MT19937 producer domain, not current _recipes.
    return tuple(random.Random(int.from_bytes(hashlib.sha256(
        (json.dumps([1, seed, symbology, 1, phase], sort_keys=True,
                    separators=(",", ":")) + "\n").encode()).digest(), "big")).getrandbits(128)
        for phase in ("content", "scene", "degradation"))


def historical_numeric_code39():
    """Specify one frozen practical numeric-family fixture without make_payload.

    Searching the test-only seed domain makes the broken '9' branch compulsory;
    neither current producer functions nor generated output supply this fixture.
    """
    for seed in range(256):
        seeds = historical_phase_seeds("CODE_39", seed)
        rng = random.Random(seeds[0])
        if rng.randrange(4) == 3:
            value = "".join(rng.choice("0123456789") for _ in range(rng.randint(6, 12)))
            if "9" in value:
                return seed, seeds, value
    raise AssertionError("frozen numeric Code39 fixture seed is missing")


class SyntheticDatasetTests(unittest.TestCase):
    def test_argument_validation_and_zero_process_free_publication(self):
        with TemporaryDirectory() as temporary:
            for kwargs, name in (({"symbology": "ean13"}, "symbology"),
                                 ({"symbology": None}, "symbology"),
                                 ({"count": True}, "count"), ({"count": -1}, "count"),
                                 ({"count": 1.0}, "count"), ({"seed": False}, "seed"),
                                 ({"seed": "0"}, "seed"), ({"workers": 0}, "workers"),
                                 ({"workers": True}, "workers"), ({"workers": 1.0}, "workers")):
                args = {"symbology": "EAN_UPC", "count": 0, "output_dir": temporary} | kwargs
                with self.subTest(kwargs=kwargs), self.assertRaisesRegex(ValueError, name):
                    generate(**args)
            with patch("barry_testdata.ProcessPoolExecutor", side_effect=AssertionError("no processes")):
                directory = generate("EAN_UPC", 0, seed=-17, output_dir=temporary)
            self.assertEqual(load(directory), ())
            self.assertEqual(set(files(directory)), {"manifest.json"})

    def test_profile_validation_is_strict_and_does_not_create_output(self):
        class IntegerSubclass(int):
            pass
        class DictionarySubclass(dict):
            pass
        baseline = profile_input()
        invalid = [[], "profile", 1, DictionarySubclass(baseline), {},
                   baseline | {"extra": 0}, baseline | {"geometry_level": True},
                   baseline | {"geometry_level": IntegerSubclass(1)},
                   baseline | {"resolution_lift": 5}, baseline | {"resolution_lift": -1},
                   baseline | {"resolution_lift": 0.0}, baseline | {"profile_version": True},
                   baseline | {"profile_version": 999}, baseline | {"category_levels": []}]
        for key in baseline:
            missing = deepcopy(baseline)
            del missing[key]
            invalid.append(missing)
        for value in (True, 1.0, -1, 5, float("nan"), float("inf"), IntegerSubclass(1)):
            invalid.append(baseline | {"category_levels": baseline["category_levels"] | {"combined": value}})
        invalid.extend((baseline | {"category_levels": {}},
                        baseline | {"category_levels": baseline["category_levels"] | {"clean": 0}}))
        with TemporaryDirectory() as temporary:
            for index, value in enumerate(invalid):
                output = Path(temporary) / str(index)
                with self.subTest(profile=value), self.assertRaisesRegex(ValueError, "profile"):
                    generate("CODE_128", 0, output_dir=output, profile=value)
                self.assertFalse(output.exists())
        with patch("barry_testdata._profiles._profile_json", side_effect=AssertionError("read default")):
            self.assertEqual(resolve_profile(baseline)["input"], baseline)
        resolved = resolve_profile(baseline)
        resolved["input"]["category_levels"]["combined"] = 4
        resolved["categories"]["combined"]["grain"]["read_sigma"][0] = -1
        self.assertEqual(resolve_profile(baseline)["input"], baseline)
        self.assertGreater(resolve_profile(baseline)["categories"]["combined"]["grain"]["read_sigma"][0], 0)

    def test_profile_policy_ranges_floors_and_integer_rounding(self):
        self.assertEqual(PHASE_SEED_VERSION, 1)
        for level in range(5):
            resolved = resolve_profile(profile_input(level))
            self.assertEqual(set(resolved), {"input", "geometry", "categories", "physical_damage"})
            self.assertEqual(set(resolved["categories"]), set(CATEGORY_NAMES))
            # JSON serialization itself must not need a custom encoder or permit NaN.
            self.assertEqual(json.loads(json.dumps(resolved, allow_nan=False)), resolved)
            for name, category in resolved["categories"].items():
                grain = category["grain"]
                self.assertEqual(grain["model"], "signal-dependent-luma-v1")
                self.assertEqual(grain["weights"], [.8, .6])
                self.assertEqual(grain["correlation_pixels"], 4)
                for strength in ("read_sigma", "shot_sigma"):
                    self.assertTrue(all(math.isfinite(v) and v > 0 for v in grain[strength]))
                self.assertTrue(all(type(v) is int for v in category["motion_length"] + category["jpeg_quality"]))
                if name in ("motion-blur", "combined"):
                    self.assertGreaterEqual(category["motion_length"][0], 3)
                if name in ("defocus", "combined"):
                    self.assertGreaterEqual(category["defocus_radius"][0], .35)
        first = resolve_profile(profile_input(1, version=1))
        self.assertEqual(first["categories"]["motion-blur"]["motion_length"], [3, 12])
        self.assertEqual(first["categories"]["jpeg-artifacts"]["jpeg_quality"], [35, 55])
        easiest = resolve_profile(profile_input(4))
        self.assertEqual(easiest["categories"]["combined"]["motion_length"], [3, 3])
        self.assertEqual(easiest["categories"]["jpeg-artifacts"]["jpeg_quality"], [80, 85])

    def test_profile_two_halves_only_motion_maxima_and_low_light_attenuation(self):
        old_maxima = {"motion-blur": (15, 12, 9, 6, 3), "combined": (9, 8, 6, 5, 3)}
        for level in range(5):
            with self.subTest(level=level):
                historical = resolve_profile(profile_input(level, version=1))
                current = resolve_profile(profile_input(level, version=2))
                self.assertEqual(historical["input"]["profile_version"], 1)
                self.assertEqual(current["input"]["profile_version"], 2)
                for category, maxima in old_maxima.items():
                    self.assertEqual(historical["categories"][category]["motion_length"],
                                     [3, maxima[level]])
                    self.assertEqual(current["categories"][category]["motion_length"],
                                     [3, max(3, math.ceil(maxima[level] / 2))])
                old_light = historical["categories"]["low-light"]["lighting"]
                new_light = current["categories"]["low-light"]["lighting"]
                self.assertNotIn("attenuation_scale", old_light)
                self.assertEqual(new_light, old_light | {"attenuation_scale": .5})
                # Everything else, including geometry and every other category's
                # exposure, grain, JPEG and defocus ranges, is the same policy.
                normalized = deepcopy(current)
                normalized["input"]["profile_version"] = 1
                del normalized["categories"]["low-light"]["lighting"]["attenuation_scale"]
                for category in old_maxima:
                    normalized["categories"][category]["motion_length"] = [3, old_maxima[category][level]]
                self.assertEqual(normalized, historical)

    def test_relative_label_limits_match_measured_format_baselines(self):
        # Frozen measured calibration, not today's resolver/default output.
        baselines = {
            "CODE_128": (.138, .265), "CODE_39": (.169, .257),
            "CODE_93": (.135, .257), "EAN_13": (.088, .202),
            "EAN_8": (.068, .154), "ITF": (.094, .198),
            "ITF_14": (.123, .272), "UPC_A": (.088, .204),
            "UPC_E": (.056, .141),
        }
        for level in range(5):
            limits = resolve_profile(profile_input(level))["geometry"]["label_frame_fraction"]
            self.assertEqual(set(limits), set(baselines) | {"QR_CODE", "DATA_MATRIX", "PDF417", "MICROPDF417"})
            for symbology, baseline in baselines.items():
                self.assertEqual(set(limits[symbology]), {"camera", "clean"})
                for kind, minimum in zip(("camera", "clean"), baseline):
                    with self.subTest(level=level, symbology=symbology, kind=kind):
                        lower, upper = limits[symbology][kind]
                        self.assertAlmostEqual(lower, minimum * (2 + level / 4), places=12)
                        self.assertEqual(upper, .95)
                        self.assertLess(lower, upper)

    def test_profiles_authenticate_parameters_but_freeze_phase_seeds_and_payloads(self):
        from barry_testdata import _recipes
        # Independently retain the original version-one seed derivation.
        for name in SUPPORTED_SYMBOLOGIES:
            original = [random.Random(int.from_bytes(hashlib.sha256(
                (json.dumps([1, 0, name, 1000, phase], separators=(",", ":")) + "\n").encode()
                ).digest(), "big")) for phase in ("content", "scene", "degradation")]
            for index, seeds in _recipes(name, 1000, 0):
                expected = tuple(rng.getrandbits(128) for rng in original)
                self.assertEqual(seeds, expected)
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            baseline = generate("CODE_128", 3, seed=7, output_dir=root, workers=1, profile=profile_input())
            eased = generate("CODE_128", 3, seed=7, output_dir=root, workers=1, profile=profile_input(4))
            self.assertNotEqual(baseline, eased)
            for before, after in zip(load(baseline), load(eased)):
                first = json.loads(before.reference_path.read_bytes())
                second = json.loads(after.reference_path.read_bytes())
                self.assertEqual(before.barcodes[0].value, after.barcodes[0].value)
                for name in ("content_seed", "scene_seed", "degradation_seed"):
                    self.assertEqual(first["recipe"][name], second["recipe"][name])
                self.assertNotEqual(first["contract_sha256"], second["contract_sha256"])
            self.assertNotEqual(load(baseline)[2].image_path.read_bytes(), load(eased)[2].image_path.read_bytes())

    def test_equivalent_defaults_reuse_and_profile_sources_enter_identity(self):
        import barry_testdata._profiles as profiles
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            default = resolve_profile(None)["input"]
            baseline = generate("CODE_128", 3, seed=4, output_dir=root, workers=1)
            before = {p: p.stat().st_mtime_ns for p in baseline.rglob("*")}
            with patch("barry_testdata._render_one", side_effect=AssertionError("equivalent profile rendered")):
                explicit = generate("CODE_128", 3, seed=4, output_dir=root, workers=2, profile=default)
            self.assertEqual(baseline, explicit)
            self.assertEqual(before, {p: p.stat().st_mtime_ns for p in baseline.rglob("*")})
            alternate = profile_input(2)
            # Numeric default changes, not its file spelling, determine identity.
            with patch.object(profiles, "_profile_json", return_value=deepcopy(alternate)):
                selected = generate("CODE_128", 0, output_dir=root)
            self.assertEqual(selected, generate("CODE_128", 0, output_dir=root, profile=alternate))
            manifest = json.loads((selected / "manifest.json").read_bytes())
            self.assertEqual(manifest["contract"]["generation_profile"], resolve_profile(alternate))
            self.assertEqual(manifest["contract"]["phase_seed_version"], 1)
            self.assertEqual(manifest["contract"]["category_policy_version"], 2)
            self.assertEqual(manifest["contract"]["payload_policy_version"], 2)
            source = root / "owned-profile-source.py"
            source.write_bytes(Path(profiles.__file__).read_bytes() + b"\n")
            with patch.object(profiles, "__file__", str(source)):
                changed_source = generate("CODE_128", 0, output_dir=root, profile=alternate)
            self.assertNotEqual(selected, changed_source)
            changed = json.loads((changed_source / "manifest.json").read_bytes())
            self.assertEqual(changed["contract"]["sources"]["_profiles"], hashlib.sha256(source.read_bytes()).hexdigest())
            self.assertEqual(load(selected), ())

    def test_profile_two_low_light_scalar_is_authenticated_after_rehashing(self):
        mutations = [
            ("effect-missing", "effect", None),
            *[(f"effect-forged-{index}", "effect", value)
              for index, value in enumerate((0, 1, .25, True, [.5, .5], "0.5"))],
            ("resolved-missing", "resolved", None),
            ("resolved-forged", "resolved", .25),
            ("recipe-profile-mismatch", "recipe-profile", None),
            ("contract-profile-mismatch", "contract-profile", None),
        ]
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            baseline = generate("CODE_128", 6, seed=29, output_dir=root / "baseline",
                                workers=1, profile=profile_input(2))
            samples = load(baseline)
            low_light = next(sample for sample in samples if sample.category == "low-light")
            self.assertEqual(json.loads(low_light.reference_path.read_bytes())["recipe"]["parameters"]
                             ["effects"]["lighting"]["attenuation_scale"], .5)
            for name, target, value in mutations:
                with self.subTest(mutation=name):
                    directory = root / name
                    shutil.copytree(baseline, directory)
                    manifest = json.loads((directory / "manifest.json").read_bytes())
                    if target in ("resolved", "contract-profile"):
                        profile = manifest["contract"]["generation_profile"]
                        if target == "contract-profile":
                            profile["input"]["profile_version"] = 1
                        elif value is None:
                            del profile["categories"]["low-light"]["lighting"]["attenuation_scale"]
                        else:
                            profile["categories"]["low-light"]["lighting"]["attenuation_scale"] = value
                        for entry in manifest["entries"]:
                            path = directory / entry["reference"]
                            reference = json.loads(path.read_bytes())
                            reference["recipe"]["parameters"]["generation_profile"] = deepcopy(profile)
                            write_json(path, reference)
                    else:
                        entry = next(entry for entry in manifest["entries"] if entry["category"] == "low-light")
                        path = directory / entry["reference"]
                        reference = json.loads(path.read_bytes())
                        parameters = reference["recipe"]["parameters"]
                        if target == "recipe-profile":
                            parameters["generation_profile"] = resolve_profile(profile_input(2, version=1))
                        elif value is None:
                            del parameters["effects"]["lighting"]["attenuation_scale"]
                        else:
                            parameters["effects"]["lighting"]["attenuation_scale"] = value
                        write_json(path, reference)
                    self._rehash_contract(directory, manifest)
                    before = files(directory)
                    with self.assertRaises(ValueError):
                        load(directory)
                    self.assertEqual(files(directory), before)

    def test_obsolete_producers_reject_before_writers_pixels_or_workers_without_mutation(self):
        for version in range(1, 11):
            for symbology in SUPPORTED_SYMBOLOGIES:
                with self.subTest(version=version, symbology=symbology), TemporaryDirectory() as temporary:
                    directory = historical_dataset(Path(temporary) / "historical")
                    manifest = json.loads((directory / "manifest.json").read_bytes())
                    manifest["contract"].update(generator_version=version, symbology=symbology)
                    self._rehash_contract(directory, manifest)
                    before = files(directory)
                    mtimes = {p: p.stat().st_mtime_ns for p in directory.rglob("*")}
                    with patch("barry_testdata._zint.identity", side_effect=AssertionError("old writer")), \
                         patch("barry_testdata._images.load_gray", side_effect=AssertionError("old pixels")), \
                         patch("barry_testdata._scenes.render", side_effect=AssertionError("old render")), \
                         patch("barry_testdata.ProcessPoolExecutor", side_effect=AssertionError("old workers")):
                        with self.assertRaisesRegex(ValueError, "obsolete generator version; regenerate.*new output directory"):
                            load(directory)
                    self.assertEqual(files(directory), before)
                    self.assertEqual(mtimes, {p: p.stat().st_mtime_ns for p in directory.rglob("*")})

    def test_all_families_authenticate_live_writer_even_for_empty_datasets(self):
        from barry_testdata import _zint
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            for symbology in SUPPORTED_SYMBOLOGIES:
                with self.subTest(symbology=symbology):
                    directory = generate(symbology, 0, output_dir=root)
                    manifest = json.loads((directory / "manifest.json").read_bytes())
                    producer = {"EAN_UPC": 15, "ITF": 16, "QR_CODE": 17, "PDF417": 17, "HAN_XIN": 18}.get(
                        symbology, 14)
                    self.assertEqual(manifest["contract"]["generator_version"], producer)
                    self.assertIn("_zint", manifest["contract"]["sources"])
                    identity = deepcopy(_zint.identity())
                    name = next(iter(identity["native_files"]))
                    identity["native_files"][name] = "a" * 64
                    before = files(directory)
                    with patch.object(_zint, "identity", return_value=identity):
                        with self.assertRaisesRegex(ValueError, "writer identity differs"):
                            load(directory)
                    self.assertEqual(files(directory), before)

    def test_current_rejects_legacy_raster_encoding_and_framing_forgeries(self):
        from barry_testdata._encoding import encode
        seed, _, value = historical_numeric_code39()
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            baseline = generate("CODE_39", 1, seed=seed, output_dir=root / "baseline",
                                workers=1, profile=profile_input(4))
            sample = load(baseline)[0]
            manifest = json.loads((baseline / "manifest.json").read_bytes())
            reference = json.loads(sample.reference_path.read_bytes())
            self.assertEqual(sample.barcodes[0].value, value)
            self.assertEqual(reference["recipe"]["parameters"]["encoding"]["runs"], list(encode("CODE_39", value).runs))
            offset = 11 + 10 * value.index("9")
            self.assertEqual(reference["recipe"]["parameters"]["encoding"]["runs"][offset:offset + 9],
                             [1., 1., 2., 2., 1., 1., 2., 1., 1.])
            for mutation in ("bad-nine", "old-raster", "boolean-raster", "raster-sized-logical-label",
                             "missing-frame-range", "incorrect-frame-range", "old-clean-request", "body-truth"):
                with self.subTest(mutation=mutation):
                    directory = root / mutation
                    shutil.copytree(baseline, directory)
                    changed_manifest, changed_reference = deepcopy(manifest), deepcopy(reference)
                    parameters = changed_reference["recipe"]["parameters"]
                    if mutation == "bad-nine":
                        parameters["encoding"]["runs"][offset + 6] = 1.
                    elif mutation in ("old-raster", "boolean-raster"):
                        parameters["label"]["supersampling"] = 4 if mutation == "old-raster" else True
                    elif mutation == "raster-sized-logical-label":
                        parameters["label"]["label_size"] = [8 * size for size in parameters["label"]["label_size"]]
                    elif mutation in ("missing-frame-range", "incorrect-frame-range"):
                        geometry = changed_manifest["contract"]["generation_profile"]["geometry"]
                        if mutation == "missing-frame-range":
                            del geometry["label_frame_fraction"]
                        else:
                            geometry["label_frame_fraction"]["CODE_39"]["clean"][0] = .1
                        parameters["generation_profile"] = deepcopy(changed_manifest["contract"]["generation_profile"])
                    elif mutation == "old-clean-request":
                        parameters["requested_frame_fraction"] = .1
                    else:
                        # Preserve all world corners/PPM while lying about the
                        # source label origin: homography consistency alone is
                        # not enough to authenticate construction geometry.
                        parameters["source_body_corners"] = [
                            coordinate + (3 if axis % 2 == 0 else 0)
                            for axis, coordinate in enumerate(parameters["source_body_corners"])]
                        for row in parameters["homography"]:
                            row[2] -= 3 * row[0]
                    write_json(directory / changed_manifest["entries"][0]["reference"], changed_reference)
                    self._rehash_contract(directory, changed_manifest)
                    before = files(directory)
                    with self.assertRaises(ValueError):
                        load(directory)
                    self.assertEqual(files(directory), before)

    def test_current_framing_rejects_consistent_geometry_outside_label_limits(self):
        def transform(reference, scale, tx, ty):
            parameters = reference["recipe"]["parameters"]
            matrix = parameters["homography"]
            parameters["homography"] = [
                [scale * v + tx * z for v, z in zip(matrix[0], matrix[2])],
                [scale * v + ty * z for v, z in zip(matrix[1], matrix[2])],
                matrix[2][:],
            ]
            def points(values):
                return [scale * value + (tx if axis % 2 == 0 else ty)
                        for axis, value in enumerate(values)]
            obj = reference["objects"][0]
            obj["corners"] = points(obj["corners"])
            corners = obj["corners"]
            obj["rect"] = dict(left=math.floor(min(corners[::2])),
                               top=math.floor(min(corners[1::2])),
                               right=math.ceil(max(corners[::2])),
                               bottom=math.ceil(max(corners[1::2])))
            placement = parameters["placement"]
            placement["scale"] *= scale
            placement["center"] = points(placement["center"])
            placement["destination_label_corners"] = points(placement["destination_label_corners"])
            projected = parameters["projected"]
            for key in ("min_ppm", "median_ppm", "body_height"):
                projected[key] *= scale
            projected["frame_area_fraction"] *= scale * scale
            width, height = parameters["dimensions"]
            projected["clearance"] = min(min(corners[::2]), min(corners[1::2]),
                                         width - max(corners[::2]), height - max(corners[1::2]))
            label = points(projected["label_corners"])
            projected["label_corners"] = label
            aabb = [min(label[::2]), min(label[1::2]), max(label[::2]), max(label[1::2])]
            projected["label_aabb"] = aabb
            projected["label_clearance"] = min(aabb[0], aabb[1], width - aabb[2], height - aabb[3])
            projected["label_frame_fraction"] = max((aabb[2] - aabb[0]) / width,
                                                     (aabb[3] - aabb[1]) / height)

        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            baseline = generate("CODE_128", 1, seed=9, output_dir=root / "baseline",
                                workers=1, profile=profile_input(2))
            manifest = json.loads((baseline / "manifest.json").read_bytes())
            original = json.loads((baseline / manifest["entries"][0]["reference"]).read_bytes())
            for mutation in ("below-minimum", "above-maximum", "quiet-clipped", "wrong-label-metric"):
                directory = root / mutation
                shutil.copytree(baseline, directory)
                changed_manifest, reference = deepcopy(manifest), deepcopy(original)
                parameters = reference["recipe"]["parameters"]
                projected = parameters["projected"]
                width, height = parameters["dimensions"]
                if mutation == "quiet-clipped":
                    # Clip a sliver of full white support, keeping every body
                    # corner inside. Body-only containment must not accept it.
                    transform(reference, 1., -projected["label_aabb"][0] - 1., 0.)
                    self.assertGreater(min(reference["objects"][0]["corners"][::2]), 0)
                    self.assertLess(projected["label_clearance"], 0)
                elif mutation == "wrong-label-metric":
                    projected["label_frame_fraction"] *= .9
                else:
                    fraction = .1 if mutation == "below-minimum" else .97
                    scale = fraction / projected["label_frame_fraction"]
                    aabb = projected["label_aabb"]
                    transform(reference, scale, width / 2 - scale * (aabb[0] + aabb[2]) / 2,
                              height / 2 - scale * (aabb[1] + aabb[3]) / 2)
                    parameters["requested_frame_fraction"] = fraction
                write_json(directory / changed_manifest["entries"][0]["reference"], reference)
                self._rehash_contract(directory, changed_manifest)
                with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                    load(directory)

    def test_current_semantics_reject_rehashed_forgeries(self):
        def bounds(reference, contract):
            reference["image"]["height"] = 700
            reference["recipe"]["parameters"]["dimensions"][1] = 700
        def recipe_profile(reference, contract):
            reference["recipe"]["parameters"]["generation_profile"]["input"]["geometry_level"] = 4
        def resolved_profile(reference, contract):
            contract["generation_profile"]["geometry"]["label_frame_fraction"]["CODE_128"]["camera"][0] = .1
        def invalid_grain(reference, contract):
            reference["recipe"]["parameters"]["effects"]["grain"]["read_sigma"] = 0
        def invalid_codec(reference, contract):
            reference["recipe"]["parameters"]["codec"]["quality"] = 100
        def encoding(reference, contract):
            reference["recipe"]["parameters"]["encoding"]["codewords"] = []
        def runs(reference, contract):
            reference["recipe"]["parameters"]["encoding"]["runs"][1] += 1
        def sampling(reference, contract):
            reference["recipe"]["parameters"]["requested_frame_fraction"] = .01
        def dimensions(reference, contract):
            reference["recipe"]["parameters"]["dimensions"] = [2048, 1536]
        def seeds(reference, contract):
            reference["recipe"]["scene_seed"] += 1
        def payload(reference, contract):
            reference["objects"][0]["value"] = ("96385074" if reference["objects"][0]["value"] != "96385074"
                                                else "12345670")
        def projection(reference, contract):
            reference["recipe"]["parameters"]["projected"]["min_ppm"] = -1
        def homography(reference, contract):
            reference["recipe"]["parameters"]["homography"][0][2] += 10
        def lighting(reference, contract):
            reference["recipe"]["parameters"]["effects"]["lighting"]["kind"] = "low-light"
        def payload_policy(reference, contract):
            contract["payload_policy_version"] = 1
        def boolean_policy(reference, contract):
            contract["payload_policy_version"] = True
        def missing_policy(reference, contract):
            del contract["payload_policy_version"]
        def category_policy(reference, contract):
            contract["category_policy_version"] = 3
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            baseline = generate("CODE_128", 3, seed=9, output_dir=root / "baseline", workers=1,
                                profile=profile_input())
            for index, mutation in enumerate((bounds, recipe_profile, resolved_profile, invalid_grain,
                                               invalid_codec, encoding, runs, sampling, dimensions, seeds,
                                               payload, projection, homography, lighting,
                                               payload_policy, boolean_policy, missing_policy, category_policy)):
                directory = root / str(index)
                shutil.copytree(baseline, directory)
                manifest = json.loads((directory / "manifest.json").read_bytes())
                path = directory / manifest["entries"][2]["reference"]
                reference = json.loads(path.read_bytes())
                mutation(reference, manifest["contract"])
                write_json(path, reference)
                self._rehash_contract(directory, manifest)
                before = files(directory)
                with self.subTest(mutation=mutation.__name__), self.assertRaises(ValueError):
                    load(directory)
                self.assertEqual(files(directory), before)

    def test_cli_profiles_are_finite_duplicate_free_and_shared_by_every_type(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            profile = profile_input(2)
            path = root / "profile.json"
            path.write_text(json.dumps(profile, indent=3) + "\n")
            result = cli("--symbology", "CODE_128", "CODE_93", "--count", 0,
                         "--profile", path, "--output-dir", root / "valid")
            summaries = [json.loads(line) for line in result.stdout.splitlines()]
            self.assertEqual([row["symbology"] for row in summaries], ["CODE_128", "CODE_93"])
            for row in summaries:
                manifest = json.loads(Path(row["manifest"]).read_bytes())
                self.assertEqual(manifest["contract"]["generation_profile"], resolve_profile(profile))
                self.assertEqual(Path(row["manifest"]).parent, generate(
                    row["symbology"], 0, output_dir=root / "valid", profile=profile))
            invalid_json = [
                '{"profile_version":1,"profile_version":1}',
                json.dumps(profile).replace('"geometry_level": 2', '"geometry_level": NaN'),
                json.dumps(profile).replace('"geometry_level": 2', '"geometry_level": 1e999'),
                json.dumps(profile).replace('"combined": 2', '"combined": 2, "combined": 2'),
                json.dumps(profile | {"profile_version": 7}), "[]", "{broken",
            ]
            for index, content in enumerate(invalid_json):
                path.write_text(content)
                output = root / f"invalid-{index}"
                invalid = cli("--count", 0, "--profile", path, "--output-dir", output, check=False)
                self.assertNotEqual(invalid.returncode, 0)
                self.assertIn("profile", invalid.stderr)
                self.assertEqual(invalid.stdout, "")
                self.assertFalse(output.exists())

    def test_determinism_across_serial_and_spawn_workers(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in ("EAN_UPC", "CODE_93"):
                with self.subTest(name=name):
                    serial = generate(name, 20, seed=47, output_dir=root / "serial", workers=1)
                    parallel = generate(name, 20, seed=47, output_dir=root / "parallel", workers=2)
                    self.assertEqual(files(serial), files(parallel))
                    samples = load(serial)
                    expected = {"clean": 4} | {category: 2 for category in (
                        "packaging", "motion-blur", "defocus", "low-light", "overexposure",
                        "jpeg-artifacts", "uneven-light", "combined")}
                    self.assertEqual(Counter(sample.category for sample in samples), expected)
                    self.assertEqual(len(samples), 20)
                    for sample in samples:
                        self.assertTrue(all(32 <= ord(c) <= 126 for c in sample.barcodes[0].value))

    def test_seed_count_and_per_type_independence(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            together = cli("--symbology", "EAN_UPC", "CODE_128", "EAN_UPC", "--count", 10,
                           "--seed", 47, "--workers", 2, "--output-dir", root / "together")
            summaries = [json.loads(line) for line in together.stdout.splitlines()]
            self.assertEqual([row["symbology"] for row in summaries], ["EAN_UPC", "CODE_128"])
            separate = {}
            for name in ("CODE_128", "EAN_UPC"):
                separate[name] = generate(name, 10, seed=47, output_dir=root / "separate", workers=1)
            for row in summaries:
                self.assertEqual(files(Path(row["manifest"]).parent), files(separate[row["symbology"]]))
            base = load(separate["EAN_UPC"])[0]
            seeded = generate("EAN_UPC", 10, seed=48, output_dir=root / "separate", workers=1)
            counted = generate("EAN_UPC", 1, seed=47, output_dir=root / "separate", workers=1)
            self.assertNotEqual(separate["EAN_UPC"].name, seeded.name)
            self.assertNotEqual(separate["EAN_UPC"].name, counted.name)
            self.assertNotEqual(base.barcodes[0].value, load(seeded)[0].barcodes[0].value)
            self.assertNotEqual(base.barcodes[0].value, load(counted)[0].barcodes[0].value)
            self.assertEqual(len(load(generate("EAN_UPC", 2, output_dir=root, workers=1))), 2)

    def test_cache_reuse_immutable_metadata_and_final_normalized_identity(self):
        with TemporaryDirectory() as temporary:
            directory = generate("CODE_128", 3, seed=3, output_dir=temporary, workers=1)
            before = {p: p.stat().st_mtime_ns for p in directory.rglob("*")}
            with patch("barry_testdata._render_one", side_effect=AssertionError("cache rendered")):
                self.assertEqual(generate("CODE_128", 3, seed=3, output_dir=temporary, workers=2), directory)
            self.assertEqual(before, {p: p.stat().st_mtime_ns for p in directory.rglob("*")})
            samples = load(directory)
            self.assertEqual([s.image_path.stem for s in samples], ["000000", "000001", "000002"])
            self.assertIsInstance(samples[0].barcodes[0].region, Region)
            for sample in samples:
                reference = json.loads(sample.reference_path.read_bytes())
                image = load_gray(sample.image_path)
                self.assertEqual(hashlib.sha256(image.tobytes()).hexdigest(),
                                 reference["image"]["normalized_sha256"])
                self.assertEqual(image.size, (sample.width, sample.height))
                obj = reference["objects"][0]
                corners = obj["corners"]
                self.assertEqual(corners, canonical_corners(corners))
                expected_rect = dict(left=math.floor(min(corners[::2])),
                                     top=math.floor(min(corners[1::2])),
                                     right=math.ceil(max(corners[::2])),
                                     bottom=math.ceil(max(corners[1::2])))
                self.assertEqual(obj["rect"], expected_rect)
                region = sample.barcodes[0].region
                self.assertEqual((region.left, region.top, region.right, region.bottom),
                                 tuple(expected_rect[key] for key in ("left", "top", "right", "bottom")))
                projected = reference["recipe"]["parameters"]["projected"]
                aabb = projected["label_aabb"]
                fraction = max((aabb[2] - aabb[0]) / image.width,
                               (aabb[3] - aabb[1]) / image.height)
                self.assertAlmostEqual(fraction, projected["label_frame_fraction"], places=12)
                self.assertGreaterEqual(fraction, (.265 if sample.category == "clean" else .138) * 2 - 1e-9)
                self.assertLessEqual(fraction, .95 + 1e-9)
                with self.assertRaises(FrozenInstanceError):
                    sample.width = 2
                with self.assertRaises(FrozenInstanceError):
                    sample.barcodes[0].region.left = 0
            # Source/environment drift does not prevent explicit schema-1 loading.
            manifest_path = directory / "manifest.json"
            manifest = json.loads(manifest_path.read_bytes())
            manifest["contract"]["environment"]["python_version"] = "older-valid-version"
            self._rehash_contract(directory, manifest)
            self.assertEqual(len(load(directory)), 3)

    def _rehash_contract(self, directory, manifest):
        fingerprint = hashlib.sha256((json.dumps(manifest["contract"], sort_keys=True,
            allow_nan=False, separators=(",", ":")) + "\n").encode()).hexdigest()
        manifest["contract_sha256"] = fingerprint
        for entry in manifest["entries"]:
            reference_path = directory / entry["reference"]
            reference = json.loads(reference_path.read_bytes())
            reference["contract_sha256"] = fingerprint
            write_json(reference_path, reference)
            entry["reference_sha256"] = hashlib.sha256(reference_path.read_bytes()).hexdigest()
        write_json(directory / "manifest.json", manifest)

    def test_corrupt_and_unsafe_datasets_fail_without_mutation(self):
        def missing_image(directory, manifest):
            (directory / manifest["entries"][0]["image"]).unlink()
        def missing_reference(directory, manifest):
            (directory / manifest["entries"][0]["reference"]).unlink()
        def corrupt_image(directory, manifest):
            (directory / manifest["entries"][0]["image"]).write_bytes(b"not the original PNG")
        def geometry(directory, manifest):
            path = directory / manifest["entries"][0]["reference"]
            reference = json.loads(path.read_bytes())
            reference["objects"][0]["corners"][0] = -1
            write_json(path, reference)
            manifest["entries"][0]["reference_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
            write_json(directory / "manifest.json", manifest)
        def duplicate(directory, manifest):
            path = directory / "manifest.json"
            path.write_bytes(b'{"status":"complete",' + path.read_bytes()[1:])
        def extra(directory, manifest):
            (directory / "foreign.txt").write_text("user file")
        def symlink(directory, manifest):
            path = directory / manifest["entries"][0]["image"]
            path.unlink()
            path.symlink_to(directory / "manifest.json")
        def escape(directory, manifest):
            manifest["entries"][0]["image"] = "../escape.png"
            write_json(directory / "manifest.json", manifest)
        def malformed(directory, manifest):
            (directory / "manifest.json").write_text("[]")
        def incomplete(directory, manifest):
            manifest["status"] = "writing"
            write_json(directory / "manifest.json", manifest)
        def nonfinite(directory, manifest):
            path = directory / "manifest.json"
            path.write_bytes(path.read_bytes().replace(b'"count":1', b'"count":1e999'))
        with TemporaryDirectory() as temporary:
            for number, mutation in enumerate((missing_image, missing_reference, corrupt_image,
                                               geometry, duplicate, extra, symlink, escape,
                                               malformed, incomplete, nonfinite)):
                with self.subTest(mutation=mutation.__name__):
                    root = Path(temporary) / str(number)
                    directory = generate("EAN_UPC", 1, output_dir=root, workers=1)
                    mutation(directory, json.loads((directory / "manifest.json").read_bytes()))
                    snapshot = {p.relative_to(directory).as_posix(): (p.read_bytes() if not p.is_symlink() else str(p.readlink()))
                                for p in directory.rglob("*") if not p.is_dir()}
                    with self.assertRaises(ValueError):
                        load(directory)
                    with self.assertRaises(ValueError):
                        generate("EAN_UPC", 1, output_dir=root, workers=1)
                    self.assertEqual(snapshot, {p.relative_to(directory).as_posix(): (p.read_bytes() if not p.is_symlink() else str(p.readlink()))
                                               for p in directory.rglob("*") if not p.is_dir()})

    def test_simultaneous_publication_and_real_filesystem_failure(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            code = "from barry_testdata import generate; import sys; print(generate('EAN_UPC', 3, seed=18, output_dir=sys.argv[1], workers=1))"
            command = [sys.executable, "-c", code, str(root)]
            first = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            second = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            output1, errors1 = first.communicate(timeout=180)
            output2, errors2 = second.communicate(timeout=180)
            self.assertEqual(first.returncode, 0, errors1)
            self.assertEqual(second.returncode, 0, errors2)
            self.assertEqual(output1, output2)
            directory = Path(output1.strip())
            self.assertEqual(len(load(directory)), 3)
            self.assertEqual(list(directory.parent.iterdir()), [directory])
            not_directory = root / "not-directory"
            not_directory.write_text("preserve me")
            with self.assertRaises(OSError):
                generate("EAN_UPC", 1, output_dir=not_directory, workers=1)
            self.assertEqual(not_directory.read_text(), "preserve me")
            self.assertEqual(list(root.rglob("manifest.json")), [directory / "manifest.json"])

    def test_cli_all_validation_and_dependency_boundary(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            for selection in ((), ("--symbology", "all")):
                result = cli(*selection, "--count", 0, "--output-dir", root / "all", check=False)
                selected = [json.loads(line)["symbology"] for line in result.stdout.splitlines()]
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(selected, list(SUPPORTED_SYMBOLOGIES))
            for arguments in (("--symbology", "CODE_11"), ("--symbology", "all", "EAN_UPC"), ("--symbology", "EAN_13"),
                              ("--count", "-1"), ("--workers", "0"), ("--seed", "not-int")):
                invalid = root / "invalid"
                self.assertNotEqual(cli(*arguments, "--output-dir", invalid, check=False).returncode, 0)
                self.assertFalse(invalid.exists())
            corrupt = root / "not-directory"
            corrupt.write_text("owned")
            self.assertNotEqual(cli("--count", 0, "--output-dir", corrupt, check=False).returncode, 0)
            code = '''
import importlib.abc, sys
class Block(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if (fullname.split('.')[0] in ('torch', 'segno', 'barcode', 'reportlab')
                or fullname in ('barry.native', 'barry.decoding', 'tools.reference_sdk')):
            raise AssertionError('forbidden dependency: ' + fullname)
sys.meta_path.insert(0, Block())
from barry_testdata import SUPPORTED_SYMBOLOGIES, generate, load
for symbology in SUPPORTED_SYMBOLOGIES:
    samples = load(generate(symbology, 1, output_dir=sys.argv[1], workers=1))
    assert len(samples) == 1 and samples[0].barcodes[0].symbology == symbology
print('boundary-ok')
'''
            result = subprocess.run([sys.executable, "-c", code, str(root / "boundary")],
                                    env=dict(os.environ, PYTHONPATH=str(PROJECT_ROOT / "tests")),
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "boundary-ok")


if __name__ == "__main__":
    unittest.main()
