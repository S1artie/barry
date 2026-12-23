# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Exercise the SDK examples with the integration suite's selected products."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
try:
    import rust_build_proof as proof
    import sdk_fixture
    import sdk_python
    import sdk_rust
finally:
    sys.path.pop(0)


class DetachedExamples(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="Barry app "))).resolve()
        self.env = os.environ.copy()
        self.env.pop("PYTHONPATH", None)
        self.stage(sdk_fixture.files())

    def stage(self, files):
        for name, data in files.items():
            path = self.root / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(data)

    def command(self, *args, success=True):
        result = subprocess.run(args, cwd=self.root, env=self.env, text=True, capture_output=True, timeout=60)
        self.assertEqual(result.returncode == 0, success, (args, result.stdout, result.stderr))
        return result

    @unittest.skipUnless(os.environ.get("BARRY_NATIVE_LIBRARY"), "requires a selected native product")
    def test_raw_and_file_scans_distinguish_bad_input_and_no_read(self):
        self.stage(sdk_python.files(proof.library_version(proof.ROOT)))
        scan = (sys.executable, "-I", "examples/scan_gray.py", "examples/barry.gray")
        output = self.command(*scan).stdout.splitlines()
        self.assertEqual(output[1:], ["CODE_39 text='BARRY' bytes=None"])
        image = self.command(sys.executable, "-I", "-m", "barry", "examples/barry.png")
        records = json.loads(image.stdout)["barcodes"]
        self.assertEqual([(r["symbology"], r["text"]) for r in records], [("CODE_39", "BARRY")])

        frame = self.root / "examples/barry.gray"
        frame.write_bytes(b"\xff" * (405 * 100))
        blank = self.command(*scan, success=False)
        self.assertNotIn("BARRY", blank.stdout)
        self.assertRegex(blank.stderr, "completed without a read|inconclusive partial scan")
        frame.write_bytes(b"\xff" * (405 * 100 - 1))
        short = self.command(*scan, success=False)
        self.assertIn("stride 405", short.stderr)
        self.assertEqual(short.stdout, "")

    @unittest.skipUnless(os.environ.get("BARRY_NATIVE_LIBRARY"), "requires a selected native product")
    def test_python_without_pillow_still_reads_raw_and_reports_codec_setup(self):
        self.stage(sdk_python.files(proof.library_version(proof.ROOT)))
        isolated = (sys.executable, "-I", "-c",
                    "import runpy, sys; sys.modules['PIL'] = None; sys.argv.pop(0); "
                    "runpy.run_path(sys.argv[0], run_name='__main__')")
        raw = self.command(*isolated, "examples/scan_gray.py", "examples/barry.gray")
        self.assertIn("CODE_39 text='BARRY' bytes=None", raw.stdout)
        image = self.command(*isolated, "examples/scan_files.py", "examples/barry.png", success=False)
        self.assertEqual(image.stdout, "")
        self.assertIn("Install Pillow from pillow.txt", image.stderr)

    @unittest.skipUnless(os.environ.get("BARRY_NATIVE_LIBRARY"), "requires a selected native product")
    def test_python_image_batch_preserves_oriented_frame_binary_and_families(self):
        from PIL import Image

        self.stage(sdk_python.source_files(proof.library_version(proof.ROOT)))
        with Image.open(self.root / "examples/barry.png") as original:
            exif = Image.Exif()
            exif[0x0112] = 6
            with original.transpose(Image.Transpose.ROTATE_90) as rotated:
                rotated.save(self.root / "rotated photo.png", exif=exif)
        scan = (sys.executable, "-I", "examples/scan_files.py", "--budget-ms", "10000")
        names = ["rotated photo.png", "examples/cases/blank.png", "examples/cases/binary.png",
                 "examples/cases/multiple.png", "examples/cases/other.png"]
        rows = [json.loads(line) for line in self.command(*scan, *names).stdout.splitlines()]
        self.assertEqual([(r["index"], r["path"]) for r in rows], [(i, str(Path(n))) for i, n in enumerate(names)])
        self.assertTrue(all(r["complete"] and r["stop_reason"] == "complete" for r in rows))
        oriented, blank, binary, multiple, other = rows
        self.assertEqual((oriented["width"], oriented["height"]), (405, 100))
        barcode, = oriented["barcodes"]
        self.assertEqual((barcode["text"], barcode["payload_bytes"]), ("BARRY", None))
        left, top, right, bottom = barcode["bounds"]
        self.assertTrue(0 <= left < right <= 405 and 0 <= top < bottom <= 100)
        self.assertEqual(blank["barcodes"], [])
        payload, = binary["barcodes"]
        self.assertEqual((payload["text"], payload["payload_bytes"]), (None, [0, 255]))
        self.assertCountEqual([r["text"] for r in multiple["barcodes"]], ["DM", "BARRY"])
        self.assertEqual([r["text"] for r in other["barcodes"]], ["DM"])
        filtered = json.loads(self.command(*scan, "--family", "CODE_39", names[-1]).stdout)
        self.assertEqual((filtered["complete"], filtered["barcodes"]), (True, []))
        invalid = self.command(*scan, names[0], "examples/barry.gray", names[-1], success=False)
        self.assertIn("Cannot read", invalid.stderr)
        self.assertEqual(json.loads(invalid.stdout)["index"], 0)

    def test_rust_vendor_rejects_resealed_source_or_license_substitution(self):
        import hashlib
        from unittest.mock import patch

        audit = sdk_rust.check_release
        for relative in ("LICENSE-ASSETS.json", "examples/rust/Cargo.lock"):
            target = self.root / relative
            target.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(audit.ROOT / relative, target)
        shutil.copytree(audit.ROOT / audit.RUST_EXAMPLE_SOURCE, self.root / audit.RUST_EXAMPLE_SOURCE)
        with patch.object(sdk_rust, "_ROOT", self.root):
            for filename in ("image-0.25.8.crate", "IJG-9a-README.txt", "index.json"):
                with self.subTest(filename=filename):
                    name = audit.RUST_EXAMPLE_SOURCE + filename
                    path = self.root / name
                    original = path.read_bytes()
                    changed = original + b"\n"
                    path.write_bytes(changed)
                    with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                        sdk_rust.files("7.4.12")
                    assets = audit.license_index()
                    assets[name]["sha256"] = hashlib.sha256(changed).hexdigest()
                    with self.assertRaisesRegex(ValueError, "reviewed inputs"):
                        audit.rust_example_inputs(self.root, assets)
                    path.write_bytes(original)

            assets = audit.license_index()
            assets[audit.RUST_EXAMPLE_SOURCE + "unicode-ident-1.0.27.crate"]["license"] = "MIT"
            with self.assertRaisesRegex(ValueError, "reviewed inputs"):
                audit.rust_example_inputs(self.root, assets)
            lock = self.root / "examples/rust/Cargo.lock"
            lock.write_bytes(lock.read_bytes().replace(b' "wasm-bindgen",', b' "absent",'))
            with self.assertRaisesRegex(ValueError, "reviewed inputs"):
                sdk_rust.files("7.4.12")

    def test_rust_unpacked_terms_cover_every_locked_archive(self):
        import hashlib
        import tomllib

        files = sdk_rust.files("7.4.12")
        lock = tomllib.loads(files["examples/Cargo.lock"].decode())
        notices = json.loads(files["examples/notices/index.json"])
        for package in lock["package"]:
            if "source" not in package:
                self.assertIn(package["name"], ("barry", "barry-scan"))
                self.assertEqual(package["version"], "7.4.12")
                continue
            tag = f"{package['name']}-{package['version']}"
            data = files[f"examples/vendor/{tag}.crate"]
            self.assertEqual(hashlib.sha256(data).hexdigest(), package["checksum"])
            self.assertTrue(notices[tag]["terms"])
            for path in notices[tag]["terms"]:
                self.assertTrue(files["examples/notices/" + path].strip(), path)
        self.assertIn(b"Independent JPEG Group", files["examples/notices/IJG-9a-README.txt"])
        self.assertIn(b"origin of this software", files["examples/notices/zune-LICENSE-ZLIB.txt"])
        self.assertIn("unicode-ident-1.0.27/LICENSE-UNICODE", notices["unicode-ident-1.0.27"]["terms"])

    @unittest.skipUnless(os.environ.get("BARRY_BUILD_PROOF"), "requires a selected Rust product")
    def test_local_crate_resolution_and_direct_rustc_read(self):
        from barry.native import platform_key

        # Authentication also imports the platform-specific proof readers.
        sys.path.insert(0, str(proof.ROOT / "tools"))
        self.addCleanup(sys.path.pop, 0)
        selected = proof.authenticate_build(os.environ["BARRY_BUILD_PROOF"])
        version = selected["library_version"]
        artifacts = selected["artifacts"]
        self.stage(sdk_rust.files(version))
        with tarfile.open(artifacts["rust_source_crate"], "r:gz") as archive:
            archive.extractall(self.root, filter="data")

        key = platform_key()
        variants = selected["rust_build_info"]["variants"]
        triple = variants[key]["triple"]
        rustc = Path(self.env["RUSTC"]) if "RUSTC" in self.env else proof.toolchain_dir(proof.STABLE) / "bin/rustc"
        for name in tuple(self.env):
            if (name.startswith(("CARGO_", "RUST", "BARRY_")) and name != "CARGO_BUILD_JOBS"):
                del self.env[name]
        self.env.update(RUSTC=str(rustc), CARGO_NET_OFFLINE="true")
        workspace = self.root / "examples"

        def cargo(action, *args, home="clean cache", success=True):
            command = (rustc.with_name("cargo"), action, "--locked", "--offline", *args)
            env = dict(self.env, CARGO_HOME=str(self.root / home))
            output = subprocess.run(command, cwd=workspace, env=env, text=True,
                                    capture_output=True, timeout=300)
            self.assertEqual(output.returncode == 0, success, (command, output.stdout, output.stderr))
            return output

        # Always use a new cache: Cargo can reuse an already verified unpacking.
        target = workspace / "vendor/wasm-bindgen-0.2.130.crate"
        hidden = self.root / target.name
        target.rename(hidden)
        missing = cargo("fetch", home="missing target", success=False)
        self.assertIn("wasm-bindgen", missing.stderr)
        hidden.rename(target)
        codec = workspace / "vendor/image-0.25.8.crate"
        source = codec.read_bytes()
        codec.write_bytes(source + b"\n")
        changed = cargo("fetch", home="damaged codec", success=False)
        self.assertIn("checksum", changed.stderr)
        codec.write_bytes(source)

        cargo("fetch")
        resolve = ("metadata", "--format-version", "1", "--all-features")
        graph = json.loads(cargo(*resolve).stdout)
        packages = {package["name"] for package in graph["packages"]}
        self.assertLessEqual({"wasm-bindgen", "image", "png", "zune-jpeg"}, packages)
        for package in graph["packages"]:
            self.assertTrue(Path(package["manifest_path"]).resolve().is_relative_to(self.root))
        barry, = (package for package in graph["packages"] if package["name"] == "barry")
        self.assertEqual(Path(barry["manifest_path"]), self.root / f"barry-{version}/Cargo.toml")
        self.assertEqual(barry["version"], version)
        node, = (entry for entry in graph["resolve"]["nodes"] if entry["id"] == barry["id"])
        self.assertNotIn("c-abi", node["features"])
        fixture = cargo("run", "--release", "--bin", "barry-scan", "--", "barry.gray")
        self.assertEqual(fixture.stdout.splitlines()[1:], ['CODE_39 text=Some("BARRY") bytes=None'])
        images = ("run", "--release", "--features", "images", "--bin", "images", "--")
        batch = cargo(*images, "cases/other.png", "cases/multiple.png", "cases/binary.png", "cases/blank.png")
        first, multiple, binary, blank = batch.stdout.split("frame=")[1:]
        self.assertTrue(first.startswith("1 size=256x192 complete=true stop=Complete"))
        self.assertIn('DATA_MATRIX text=Some("DM") bytes=Some([68, 77]) corners=[', first)
        self.assertIn("bounds=[", first)
        self.assertEqual(multiple.count(" corners="), 2)
        self.assertIn('CODE_39 text=Some("BARRY") bytes=None', multiple)
        self.assertIn('DATA_MATRIX text=Some("DM")', multiple)
        self.assertIn("DATA_MATRIX text=None bytes=Some([0, 255])", binary)
        self.assertEqual(blank.splitlines()[1:], ["completed without a read"])
        selected = cargo(*images, "--code39", "cases/multiple.png").stdout
        self.assertIn("CODE_39", selected)
        self.assertNotIn("DATA_MATRIX", selected)
        partial = cargo(*images, "--budget-ms", "1", "cases/other.png").stdout
        self.assertIn("complete=false stop=Deadline", partial)
        self.assertIn("inconclusive partial scan", partial)
        zero = cargo(*images, "--budget-ms", "0", "barry.png", success=False)
        self.assertIn("positive", zero.stderr)
        invalid = workspace / "truncated input.png"
        invalid.write_bytes((workspace / "barry.png").read_bytes()[:24])
        bad = cargo(*images, invalid.name, success=False)
        self.assertIn(invalid.name, bad.stderr)
        self.assertEqual(bad.stdout, "")

        library = Path(f"rust/{key}/libbarry.rlib")
        (self.root / library.parent).mkdir(parents=True)
        shutil.copyfile(artifacts[f"{key}/rust_rlib"], self.root / library)
        compile_scan = (rustc, "--edition=2021", "--target", triple, "examples/src/main.rs", "--extern")
        self.command(*compile_scan, f"barry={library}", "-o", "scan")
        output = self.command("./scan", "examples/barry.gray").stdout.splitlines()
        self.assertEqual(output[1:], ['CODE_39 text=Some("BARRY") bytes=None'])
        if len(variants) > 1:
            other = next(platform for platform in variants if platform != key)
            wrong = self.command(*compile_scan, f"barry={artifacts[other + '/rust_rlib']}",
                                 "--emit=metadata", success=False)
            self.assertIn("target triple", wrong.stderr)

        # A renamed crate from another release must not satisfy the example manifest.
        new_version = "2.10.4" if version != "2.10.4" else "2.10.5"
        (self.root / f"barry-{version}").rename(self.root / f"barry-{new_version}")
        self.stage(sdk_rust.files(new_version))
        mismatch = cargo(*resolve, success=False)
        self.assertIn(f"={new_version}", mismatch.stderr)
