# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Independent ECC200 construction, byte, geometry and publication boundaries.

Writer cases run only with explicitly provisioned real Zint, never an echo stub.
"""
from collections import Counter
from copy import deepcopy
from dataclasses import FrozenInstanceError
import hashlib
import json
import math
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from barry_testdata import SUPPORTED_SYMBOLOGIES, _contract, _json_bytes, _recipes, generate, load
from barry_testdata import _datamatrix as dm, _profiles, _scenes, _zint
from barry.geometry import canonical_corners


# ISO/IEC16022 Table7: rows, columns, data codewords, region rows/columns,
# data words per RS block, parity words per block. Independent expected facts.
SYMBOLS = (
    (10,10,3,10,10,3,5), (12,12,5,12,12,5,7), (14,14,8,14,14,8,10),
    (16,16,12,16,16,12,12), (18,18,18,18,18,18,14), (20,20,22,20,20,22,18),
    (22,22,30,22,22,30,20), (24,24,36,24,24,36,24), (26,26,44,26,26,44,28),
    (32,32,62,16,16,62,36), (36,36,86,18,18,86,42), (40,40,114,20,20,114,48),
    (44,44,144,22,22,144,56), (48,48,174,24,24,174,68), (52,52,204,26,26,102,42),
    (64,64,280,16,16,140,56), (72,72,368,18,18,92,36), (80,80,456,20,20,114,48),
    (88,88,576,22,22,144,56), (96,96,696,24,24,174,68), (104,104,816,26,26,136,56),
    (120,120,1050,20,20,175,68), (132,132,1304,22,22,163,62), (144,144,1558,24,24,156,62),
    (8,18,5,8,18,5,7), (8,32,10,8,16,10,11), (12,26,16,12,26,16,14),
    (12,36,22,12,18,22,18), (16,36,32,16,18,32,24), (16,48,49,16,24,49,28),
)


def multiply(a, b):
    result = 0
    while b:
        if b & 1:
            result ^= a
        a <<= 1
        if a & 256:
            a ^= 0x12d
        b >>= 1
    return result


def parity(data, degree):
    polynomial, root = [1], 1
    for _ in range(degree):
        root = multiply(root, 2)
        product = [0] * (len(polynomial) + 1)
        for index, coefficient in enumerate(polynomial):
            product[index] ^= coefficient
            product[index + 1] ^= multiply(coefficient, root)
        polynomial = product
    dividend = list(data) + [0] * degree
    for index in range(len(data)):
        factor = dividend[index]
        for offset, coefficient in enumerate(polynomial):
            dividend[index + offset] ^= multiply(factor, coefficient)
    return dividend[-degree:]


def placement(words, rows, columns):
    """Test-only Annex F bit placement, independently checked by ZXing golden."""
    bits = [[None] * columns for _ in range(rows)]
    position = 0

    def word(coordinates):
        nonlocal position
        value = words[position]
        position += 1
        for shift, (y, x) in zip(range(7, -1, -1), coordinates):
            if y < 0:
                y += rows
                x += 4 - ((rows + 4) % 8)
            if x < 0:
                x += columns
                y += 4 - ((columns + 4) % 8)
            bits[y][x] = (value >> shift) & 1

    y, x = 4, 0
    while True:
        if y == rows and x == 0:
            word(((rows-1,0),(rows-1,1),(rows-1,2),(0,columns-2),(0,columns-1),
                  (1,columns-1),(2,columns-1),(3,columns-1)))
        if y == rows-2 and x == 0 and columns % 4:
            word(((rows-3,0),(rows-2,0),(rows-1,0),(0,columns-4),(0,columns-3),
                  (0,columns-2),(0,columns-1),(1,columns-1)))
        if y == rows-2 and x == 0 and columns % 8 == 4:
            word(((rows-3,0),(rows-2,0),(rows-1,0),(0,columns-2),(0,columns-1),
                  (1,columns-1),(2,columns-1),(3,columns-1)))
        if y == rows+4 and x == 2 and columns % 8 == 0:
            word(((rows-1,0),(rows-1,columns-1),(0,columns-3),(0,columns-2),(0,columns-1),
                  (1,columns-3),(1,columns-2),(1,columns-1)))
        while True:
            if y < rows and x >= 0 and bits[y][x] is None:
                word(((y-2,x-2),(y-2,x-1),(y-1,x-2),(y-1,x-1),
                      (y-1,x),(y,x-2),(y,x-1),(y,x)))
            y, x = y-2, x+2
            if y < 0 or x >= columns:
                break
        y, x = y+1, x+3
        while True:
            if y >= 0 and x < columns and bits[y][x] is None:
                word(((y-2,x-2),(y-2,x-1),(y-1,x-2),(y-1,x-1),
                      (y-1,x),(y,x-2),(y,x-1),(y,x)))
            y, x = y+2, x-2
            if y >= rows or x < 0:
                break
        y, x = y+3, x+1
        if y >= rows and x >= columns:
            break
    if bits[-1][-1] is None:
        bits[-1][-1] = bits[-2][-2] = 1
    return tuple(tuple(0 if bit is None else bit for bit in row) for row in bits)


def expected_matrix(symbol, initial):
    rows, columns, capacity, region_rows, region_columns, block_data, ecc = symbol
    words = list(initial)
    if len(words) < capacity:
        words.append(129)
    while len(words) < capacity:
        pad = 129 + ((149 * (len(words) + 1)) % 253) + 1
        words.append(pad if pad <= 254 else pad - 254)
    blocks = math.ceil(capacity / block_data)
    checks = [parity(words[index::blocks], ecc) for index in range(blocks)]
    words.extend(checks[block][offset] for offset in range(ecc) for block in range(blocks))
    interior = placement(words, rows - 2 * (rows // region_rows), columns - 2 * (columns // region_columns))
    matrix = [[0] * columns for _ in range(rows)]
    for y in range(rows):
        for x in range(columns):
            ry, rx = y % region_rows, x % region_columns
            if ry == 0:
                matrix[y][x] = int(x % 2 == 0)
            elif ry == region_rows - 1 or rx == 0:
                matrix[y][x] = 1
            elif rx == region_columns - 1:
                matrix[y][x] = int(y % 2 == 1)
            else:
                matrix[y][x] = interior[y - 2 * (y // region_rows) - 1][x - 2 * (x // region_columns) - 1]
    return tuple(tuple(row) for row in matrix)


def members(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


class MatrixPolicyTests(unittest.TestCase):
    def test_independent_placement_golden(self):
        # ZXing zxing-3.5.3 PlacementTestCase, Copyright2006 Jeremias Maerki,
        # Apache-2.0 (repository LICENSE-Code128). Explicit ASCII AIMAIM words.
        words = [66,74,78,66,74,78,129,56,35,102,192,96,226,100,156,1,107,221]
        expected = ("011100001111","001010101000","010001010100","001010100010",
                    "000111000100","011000010100","000100001101","011000010000",
                    "001100001101","100010010111","011101011010","001011001010")
        self.assertEqual(tuple("".join(map(str, row)) for row in placement(words,12,12)), expected)
        self.assertEqual(parity(words[:8], 10), words[8:])

    def test_schedule_thousand_and_count_seed_semantics(self):
        coverage = [dm.coverage(index) for index in range(1000)]
        self.assertEqual(Counter(role["shape"] for role in coverage), {"square":500,"rectangular":500})
        self.assertEqual(Counter(_scenes.CATEGORIES[index % 10] for index in range(1000)),
                         {"clean":200, **dict.fromkeys(_profiles.CATEGORY_NAMES,100)})
        for clean in (True, False):
            self.assertEqual({(role["rows"],role["columns"]) for index,role in enumerate(coverage)
                              if (index % 10 < 2) == clean}, set(dm.SIZES))
        roles = set()
        for index, (_, seeds) in enumerate(_recipes("DATA_MATRIX",1000,0)):
            payload, eci, gs1 = dm.scheduled_input(index,seeds[0])
            role = coverage[index]
            roles.add(role["role"])
            self.assertIn(role["role"], role["feasible_roles"])
            self.assertEqual(set(role["feasible_roles"]) | set(role["infeasible_roles"]), set(dm.ROLES))
            self.assertTrue(payload)
            self.assertEqual(gs1, role["role"] == "gs1")
            self.assertEqual(eci == 26, role["role"] == "utf8")
        self.assertEqual(roles,set(dm.ROLES))
        self.assertNotEqual(next(_recipes("DATA_MATRIX",3,0)),next(_recipes("DATA_MATRIX",1000,0)))
        self.assertNotEqual(next(_recipes("DATA_MATRIX",3,0)),next(_recipes("DATA_MATRIX",3,1)))

    def test_missing_writer_is_lazy_and_options_fail_before_publication(self):
        with patch.object(_zint.metadata, "distribution", side_effect=_zint.metadata.PackageNotFoundError), TemporaryDirectory() as temporary:
            self.assertIn("DATA_MATRIX", SUPPORTED_SYMBOLOGIES)
            for family in ("EAN_UPC", "DATA_MATRIX", "PDF417"):
                output = Path(temporary) / family
                with self.subTest(family=family), self.assertRaisesRegex(ValueError, "zint-bindings==1.2.2"):
                    generate(family, 0, output_dir=output)
                self.assertFalse(output.exists())
            for payload,options in ((b"",{}),(b"A",{"rows":8,"columns":48}),
                                    (b"A",{"eci":True}),(b"A",{"gs1":1})):
                with self.assertRaises(ValueError):
                    dm.encode(payload,**({"rows":10,"columns":10}|options))

    def test_strict_optional_text_and_gs1_semantics(self):
        self.assertEqual(dm.gs1_payload(b"[01]09501101530003[10]ABC[21]123"),
                         b"010950110153000310ABC\x1d21123")
        self.assertEqual(dm.gs1_payload(b"[17]260101[10]LOT"),b"1726010110LOT")
        for invalid in (b"10A",b"[99]A",b"[01]123",b"[10]A[",b"[10]\xff"):
            with self.assertRaises(ValueError):
                dm.gs1_payload(invalid)
        self.assertEqual(dm.payload_view(b"\x00\t\n",None,False),("\x00\t\n","ascii"))
        self.assertEqual(dm.payload_view(b"\xff",None,False),(None,None))
        self.assertEqual(dm.payload_view(b"\xff",26,False),(None,None))
        self.assertEqual(dm.payload_view(b"\xff",999,False),(None,None))
        self.assertEqual(dm.payload_view("é".encode(),26,False),("é","utf-8"))

    def test_profile_history_and_forged_old_producers(self):
        current = _profiles.resolve_profile(None)
        previous_input = deepcopy(current["input"])
        previous_input["profile_version"] = 3
        previous = _profiles.resolve_profile(previous_input)
        self.assertNotIn("DATA_MATRIX",previous["geometry"]["label_frame_fraction"])
        self.assertEqual(previous["categories"],current["categories"])
        self.assertEqual(previous["physical_damage"],current["physical_damage"])
        from barry_testdata import _validate_contract
        contract = _contract("CODE_128", 0, 0)
        contract["symbology"] = "EAN_8"
        contract["generator_version"] = 6
        contract["sources"].pop("_datamatrix")
        contract["sources"].pop("_pdf417")
        contract["generation_profile"] = previous
        with self.assertRaisesRegex(ValueError, "obsolete generator version"):
            _validate_contract(contract)
        contract["symbology"] = "DATA_MATRIX"
        with self.assertRaisesRegex(ValueError, "obsolete generator version"):
            _validate_contract(contract)

    def test_obsolete_producer_six_is_rejected_writer_free_and_read_only(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            contract = _contract("DATA_MATRIX", 0, 0)
            contract["generator_version"] = 6
            fingerprint = hashlib.sha256(_json_bytes(contract)).hexdigest()
            (root / "manifest.json").write_bytes(_json_bytes({"schema_version": 1,
                "kind": "synthetic-barcode-dataset", "status": "complete", "contract": contract,
                "contract_sha256": fingerprint, "entries": []}))
            before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()}
            with patch.object(_zint, "identity", side_effect=AssertionError("obsolete writer reached")), \
                    patch("barry_testdata._scenes.render", side_effect=AssertionError("obsolete pixels reached")):
                with self.assertRaisesRegex(ValueError, "obsolete generator version"):
                    load(root)
            self.assertEqual(before, {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in before})

    def test_shared_adapter_fresh_symbols_strict_warnings_and_detached_modules(self):
        import zint
        native_symbol = zint.Symbol
        owners = []
        def fresh():
            owner = native_symbol()
            owners.append(owner)
            return owner
        with patch.object(zint, "Symbol", side_effect=fresh):
            first = _zint.encode(b"\x00\xff", symbology=71, option_2=3, option_3=128)
            second = _zint.encode(b"other", symbology=71, option_2=3, option_3=128)
        self.assertEqual(len(owners), 2)
        self.assertIsNot(owners[0], owners[1])
        for owner in owners:
            self.assertEqual(owner.input_mode, zint.InputMode(0))
            self.assertEqual(owner.warn_level, zint.WarningLevel.FAIL_ALL)
        self.assertNotEqual(first, second)
        saved = tuple(tuple(row) for row in first)
        owners[0].encoded_data[0, 0] ^= 255
        self.assertEqual(first, saved)
        self.assertTrue(all(type(bit) is int for row in first for bit in row))

    def test_gtin_completion_rejects_invalid_inputs_before_writer(self):
        invalid = ((True, "1234567"), (14, "1234567"), (13, "123"), (13, "１２３４５６７"),
                   (34, "12345678901 "), (37, "2123456"), (89, "123456789012"), (13, b"1234567"))
        with patch.object(_zint, "_symbol", side_effect=AssertionError("invalid completion reached writer")):
            for symbology, data in invalid:
                with self.subTest(symbology=symbology, data=data), self.assertRaises(ValueError):
                    _zint.complete_gtin(symbology, data)
        with self.assertRaisesRegex(ValueError, "writer changed supplied barcode value"):
            _zint.encode(b"4006381333931", symbology=14, expected_text="4006381333932")

    def test_binding_versions_are_required_before_output_publication(self):
        import zint
        for attribute in ("__version__", "__upstream_version__"):
            with self.subTest(attribute=attribute), patch.object(zint, attribute, "0.0.0"), TemporaryDirectory() as temporary:
                for family in ("EAN_UPC", "DATA_MATRIX"):
                    output = Path(temporary) / family
                    with self.assertRaisesRegex(ValueError, "install '.\\[dev\\]'"):
                        generate(family, 0, output_dir=output)
                    self.assertFalse(output.exists())
        with patch.object(_zint.metadata, "distribution", return_value=SimpleNamespace(version="0.0.0")):
            with self.assertRaisesRegex(ValueError, "zint-bindings==1.2.2"):
                dm.identity()

    def test_native_inventory_hashes_actual_bytes_and_requires_executing_extension(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            extension = root / "zint.so"
            library = root / "bundle" / "libzint.dylib"
            library.parent.mkdir()
            extension.write_bytes(b"extension")
            library.write_bytes(b"library")
            distribution = SimpleNamespace(files=["zint.so", "bundle/libzint.dylib", "RECORD", "cache.pyc"],
                                           locate_file=lambda path: root / path)
            module = SimpleNamespace(__file__=str(extension))
            with patch.object(_zint, "_binding", return_value=(module, distribution)):
                first = _zint.identity()
                self.assertEqual(first["native_files"], {"zint.so": hashlib.sha256(b"extension").hexdigest(),
                    "bundle/libzint.dylib": hashlib.sha256(b"library").hexdigest()})
                library.write_bytes(b"changed")
                self.assertNotEqual(first, _zint.identity())
                for files in ([], ["bundle/libzint.dylib"], ["../escape.so"], ["missing.so"]):
                    distribution.files = files
                    with self.subTest(files=files), self.assertRaises(ValueError):
                        _zint.identity()
            for name in ("/zint.so", "../zint.so", "bundle/../zint.so", "a\\b.so", "C:/zint.dll",
                         "a//zint.so", "a/./zint.so", "a\x00.so", "RECORD"):
                forged = deepcopy(first)
                forged["native_files"] = {name: "0" * 64}
                with self.subTest(name=name), self.assertRaises(ValueError):
                    _zint.validate_identity(forged)

class MatrixWriterTests(unittest.TestCase):
    def test_all_thirty_independent_matrices_including_iso144(self):
        self.assertEqual(dm.SIZES,tuple((entry[0],entry[1]) for entry in SYMBOLS))
        for symbol in SYMBOLS:
            with self.subTest(size=symbol[:2]):
                encoded = dm.encode(b"\x01",rows=symbol[0],columns=symbol[1])
                self.assertEqual(encoded.matrix,expected_matrix(symbol,[2]))
                self.assertEqual(encoded.payload_bytes,b"\x01")
                with self.assertRaises(FrozenInstanceError):
                    encoded.rows = 1

    def test_control_binary_eci_and_fnc1_independent_matrices(self):
        cases = ((b"A",{},SYMBOLS[0],[66]), (b"\xff",{},SYMBOLS[0],[235,128]),
                 (b"\x00\t\n",{},SYMBOLS[0],[1,10,11]),
                 (b"A",{"eci":26},SYMBOLS[0],[241,27,66]),
                 (b"[10]A",{"gs1":True},SYMBOLS[1],[232,140,66]))
        for payload,options,symbol,words in cases:
            with self.subTest(payload=payload,options=options):
                encoded = dm.encode(payload,rows=symbol[0],columns=symbol[1],**options)
                self.assertEqual(encoded.matrix,expected_matrix(symbol,words))
                self.assertEqual(encoded.writer_input,payload)
                self.assertEqual(encoded.payload_bytes,b"10A" if options.get("gs1") else payload)
        gs1 = dm.encode(b"[10]A[21]B",rows=16,columns=36,gs1=True)
        self.assertEqual(gs1.payload_bytes,b"10A\x1d21B")

    def test_capacity_exact_boundaries_without_symbol_substitution(self):
        for rows,columns,length in ((10,10,6),(8,18,10),(16,48,98),(144,144,3116)):
            with self.subTest(size=(rows,columns)):
                encoded = dm.encode(b"1"*length,rows=rows,columns=columns)
                self.assertEqual((len(encoded.matrix),len(encoded.matrix[0])),(rows,columns))
                with self.assertRaisesRegex(ValueError,"capacity"):
                    dm.encode(b"1"*(length+1),rows=rows,columns=columns)
        for index, seeds in _recipes("DATA_MATRIX",1000,0):
            # Full frozen schedule capacity audit is module-only, not camera generation.
            dm.scheduled(index,seeds[0])

    def test_authentication_refuses_changed_binary_and_wrong_identity(self):
        identity = dm.identity()
        _zint.validate_identity(identity)
        self.assertEqual(set(identity), {"schema_version", "name", "version", "upstream_version",
                                        "source_commit", "native_files"})
        self.assertEqual(identity["schema_version"], 2)
        self.assertEqual(identity["name"], "zint-bindings")
        for key, value in (("version", "0.0.0"), ("upstream_version", "0.0.0"),
                           ("source_commit", "0" * 40), ("native_files", {}), ("schema_version", True)):
            forged = deepcopy(identity)
            forged[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                _zint.validate_identity(forged)
        with TemporaryDirectory() as temporary:
            destination = generate("DATA_MATRIX", 0, output_dir=temporary)
            changed = deepcopy(identity)
            name = next(iter(changed["native_files"]))
            changed["native_files"][name] = "0" * 64
            before = members(destination)
            with patch.object(_zint, "identity", return_value=changed), self.assertRaises(ValueError):
                load(destination)
            self.assertEqual(members(destination), before)

    def test_matrix_ownership_survives_fresh_native_encodings(self):
        first = dm.encode(b"\x00\xff A ", rows=16, columns=16)
        saved = first.matrix
        dm.encode(b"different", rows=24, columns=24)
        self.assertEqual(first.matrix, saved)
        self.assertTrue(all(type(row) is tuple for row in saved))
        with self.assertRaises(TypeError):
            saved[0][0] = 0
        self.assertEqual(first.payload_bytes, b"\x00\xff A ")

    def test_rectangular_quiet_support_and_independent_nonaffine_pitches(self):
        encoded = dm.encode(b"A",rows=16,columns=48)
        label,body,meta = _scenes._label(encoded)
        self.addCleanup(label.close)
        self.assertEqual(meta["label_size"],[150,54])
        self.assertEqual(meta["quiet_modules"],[1,1,1,1])
        pixels = np.asarray(label)
        self.assertTrue(np.all(pixels[:24] == 255))
        self.assertTrue(np.all(pixels[-24:] == 255))
        self.assertTrue(np.all(pixels[:,:24] == 255))
        self.assertTrue(np.all(pixels[:,-24:] == 255))
        matrix = np.array(((1.3,.1,45.),(.2,1.1,33.),(.001,.002,1.)))
        def project(x,y):
            denominator = .001*x+.002*y+1
            return ((1.3*x+.1*y+45)/denominator,(.2*x+1.1*y+33)/denominator)
        expected_corners = [coordinate for x,y in zip(body[::2],body[1::2]) for coordinate in project(x,y)]
        actual = _scenes._transform_points(matrix,body)
        np.testing.assert_allclose(actual,expected_corners,rtol=0,atol=1e-12)
        expected_axes = []
        for dx,dy in ((3,0),(0,3)):
            distances = []
            for y in range(17 if dx else 16):
                for x in range(48 if dx else 49):
                    a,b = project(3+3*x,3+3*y),project(3+3*x+dx,3+3*y+dy)
                    distances.append(math.dist(a,b))
            expected_axes.append(min(distances))
        diagnostics = _scenes._projected_diagnostics(encoded,body,matrix,(800,600),3)
        np.testing.assert_allclose(diagnostics["module_axis_min_ppm"],expected_axes,rtol=0,atol=1e-12)

    def test_dense_and_wide_every_template_saved_geometry_damage_independence(self):
        for rows,columns in ((144,144),(16,48)):
            encoded = dm.encode(b"A",rows=rows,columns=columns)
            for index in (2,3,4,5):
                profile = _profiles.resolve_profile(None)["input"]
                profile["physical_damage"]["probability"] = 1
                image,corners,recipe = _scenes.render(encoded,index,123,456,profile)
                self.addCleanup(image.close)
                self.assertEqual(recipe["template_index"],index%4)
                self.assertGreaterEqual(recipe["projected"]["label_clearance"],0)
                self.assertLessEqual(recipe["physical_damage"]["covered_body_fraction"],.02)
                profile["physical_damage"]["probability"] = 0
                pristine,corners2,recipe2 = _scenes.render(encoded,index,123,456,profile)
                self.addCleanup(pristine.close)
                self.assertEqual(corners,corners2)
                for key in ("homography","encoding","effects","placement","package"):
                    self.assertEqual(recipe[key],recipe2[key])
                with TemporaryDirectory() as temporary:
                    path = Path(temporary)/"saved.jpg"
                    image.save(path,**recipe["codec"])
                    with Image.open(path) as saved:
                        self.assertEqual(saved.size,tuple(recipe["dimensions"]))
                    expected = canonical_corners(_scenes._transform_points(
                        np.asarray(recipe["homography"]),recipe["source_body_corners"]))
                    np.testing.assert_allclose(corners,expected,rtol=0,atol=1e-9)

    def test_serial_spawn_noop_and_rehashed_forgeries(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = generate("DATA_MATRIX",8,output_dir=root/"serial",workers=1)
            second = generate("DATA_MATRIX",8,output_dir=root/"spawn",workers=2)
            self.assertEqual(members(first),members(second))
            before = {p:p.stat().st_mtime_ns for p in first.rglob("*")}
            self.assertEqual(generate("DATA_MATRIX",8,output_dir=root/"serial",workers=2),first)
            self.assertEqual(before,{p:p.stat().st_mtime_ns for p in first.rglob("*")})
            samples = load(first)
            for sample in samples:
                record = json.loads(sample.reference_path.read_bytes())
                payload = sample.barcodes[0].payload_bytes
                self.assertEqual(record["objects"][0]["payload_bytes_hex"],payload.hex())
                self.assertEqual(record["objects"][0]["byte_length"],len(payload))
            for mutation in ("payload","matrix","geometry","damage","coverage","normalized"):
                destination = root/mutation
                shutil.copytree(first,destination)
                manifest = json.loads((destination/"manifest.json").read_bytes())
                entry = manifest["entries"][2]
                path = destination/entry["reference"]
                reference = json.loads(path.read_bytes())
                recipe = reference["recipe"]["parameters"]
                if mutation == "payload":
                    reference["objects"][0]["payload_bytes_hex"] = "00"
                elif mutation == "matrix":
                    recipe["encoding"]["matrix"][0][0] ^= 1
                elif mutation == "geometry":
                    recipe["projected"]["module_axis_min_ppm"][1] += .1
                elif mutation == "damage":
                    recipe["physical_damage"]["covered_body_fraction"] = .03
                elif mutation == "normalized":
                    reference["image"]["normalized_sha256"] = "0" * 64
                else:
                    recipe["datamatrix_coverage"]["columns"] += 2
                path.write_bytes(_json_bytes(reference))
                entry["reference_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
                (destination/"manifest.json").write_bytes(_json_bytes(manifest))
                before = members(destination)
                with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                    load(destination)
                self.assertEqual(members(destination),before)



if __name__ == "__main__":
    unittest.main()
