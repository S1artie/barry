# MIT License - see LICENSE file in the project root for details.
# Copyright (c) 2026 Barry contributors
# SPDX-License-Identifier: MIT
"""Resource-staging boundaries; receipt authenticity itself is tested by native_build."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))


import indexed_notices as notices
import stage_java_natives as staging


class StageJavaNativesTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.release = self.root / "native"
        self.release.mkdir()
        self.output = self.root / "generated-resources"
        self.manifest = {"schema_version": 3, "library_version": "1.0.0", "source_identity": "a" * 64,
                         "target_scope": list(staging.JNI_PLATFORMS), "artifacts": {}}
        for platform in staging.JNI_PLATFORMS:
            name = "barry.dll" if platform.startswith("windows-") else "libbarry.dylib" if platform.startswith("macos-") else "libbarry.so"
            directory = self.release / platform
            directory.mkdir()
            data = (platform + "-sealed-native").encode()
            (directory / name).write_bytes(data)
            self.add_notice(platform, "barry/NOTICE", b"Owned release notice\n")
            self.add_notice(platform, "barry/LICENSE", (Path(__file__).resolve().parents[1] / "LICENSE").read_bytes())
            self.manifest["artifacts"][platform] = {
                "path": f"{platform}/{name}", "sha256": hashlib.sha256(data).hexdigest(),
                "size": len(data), "abi": 16, "jni": 12, "options_contract": 6,
                "supported_symbologies": 1044080, "receipt": f"{platform}/build.json",
            }
        # iOS is intentionally unusable: Java must not inspect or require it.
        self.manifest["products"] = {"ios": {"path": "ios/missing.xcframework"}}

    def add_notice(self, platform, suffix, data):
        original = "notices/" + suffix
        directory = self.release / platform
        path = directory / original
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        receipt = directory / "build.json"
        row = json.loads(receipt.read_text()) if receipt.exists() else {"inventory": {}}
        row["inventory"][original] = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
        receipt.write_text(json.dumps(row))

    def resources(self):
        return {path.relative_to(self.output).as_posix(): path.read_bytes()
                for path in self.output.rglob("*")
                if path.is_file() and (path == self.output / notices.LICENSE
                                      or path.relative_to(self.output).as_posix().startswith(notices.PREFIX))}

    def stage(self, scope="full", **kwargs):
        with patch.object(staging, "authenticate", return_value=copy.deepcopy(self.manifest)):
            return staging.stage(self.release, self.output, scope, **kwargs)

    def test_exactly_eight_resources_notices_and_no_ios(self):
        self.stage()
        natives = list((self.output / "META-INF/barry/native").rglob("*"))
        self.assertEqual(len([path for path in natives if path.is_file()]), 8)
        self.assertEqual(1, len(list((self.output / notices.PREFIX).rglob("NOTICE"))))
        self.assertEqual(1, len([data for data in self.resources().values()
                                 if data == (self.output / notices.LICENSE).read_bytes()]))
        self.assertFalse((self.output / "ios").exists())
        self.stage()  # Replace only the previous authenticated staging tree.

    def test_android_projection_has_exact_two_platform_metadata_and_bytes(self):
        self.stage("android")
        properties = dict(line.split("=", 1) for line in
                          (self.output / "META-INF/barry/native.properties").read_text().splitlines()
                          if line and not line.startswith("#"))
        self.assertEqual("2", properties["schema"])
        self.assertEqual(("16", "12", "6", "1044080"), tuple(properties[key] for key in
                         ("abi", "jni", "options_contract", "supported_symbologies")))
        self.assertEqual(",".join(staging.ANDROID_PLATFORMS), properties["platforms"])
        native_root = self.output / "META-INF/barry/native"
        self.assertEqual(set(staging.ANDROID_PLATFORMS), {path.name for path in native_root.iterdir()})
        for platform in staging.ANDROID_PLATFORMS:
            artifact = self.manifest["artifacts"][platform]
            self.assertEqual((self.release / artifact["path"]).read_bytes(),
                             (native_root / platform / "libbarry.so").read_bytes())
            self.assertEqual(artifact["sha256"], properties[f"{platform}.sha256"])
            self.assertEqual(str(artifact["size"]), properties[f"{platform}.size"])
        self.assertFalse(any(key.startswith("linux-") for key in properties))

    def test_runtime_variants_keep_only_runtime_and_unclassified_notices(self):
        runtime_keys = {
            "full": ("macos-x86_64", "macos-arm64", "linux-x86_64", "linux-arm64",
                     "windows-x86_64", "windows-arm64", "android-arm64", "android-x86_64"),
            "desktop": ("macos-x86_64", "macos-arm64", "linux-x86_64", "linux-arm64",
                        "windows-x86_64", "windows-arm64"),
            "android": ("android-arm64", "android-x86_64"),
            "linux": ("linux-x86_64", "linux-arm64"),
            "macos": ("macos-x86_64", "macos-arm64"),
            "windows": ("windows-x86_64", "windows-arm64"),
        }
        platform = "android-arm64"
        cases = (("MAVEN", ".tools/native/maven/LICENSE", False),
                 ("RUST_COMPILER", "/producer/.tools/rustup/toolchains/1.99.1-host/share/doc/rust/COPYRIGHT.html", False),
                 ("MINGW_RUNTIME", ".tools/native/llvm-mingw/LICENSE.TXT", True),
                 ("UNKNOWN", "/external/tool/LICENSE", True))
        receipt = self.release / platform / "build.json"
        for basename, _, _ in cases:
            self.add_notice(platform, f"toolchains/host/{basename}", basename.encode())
        row = json.loads(receipt.read_text())
        row["notice_sources"] = {
            f"notices/toolchains/host/{basename}": {"producer_path": source}
            for basename, source, _ in cases
        }
        receipt.write_text(json.dumps(row))
        self.stage(runtime_notices=True)
        expected = self.resources()
        notices.resolve(expected, staging.runtime_notice_origins(self.release, self.manifest))
        for basename, _, keep in cases:
            self.assertEqual(keep, basename.encode() in expected.values(), basename)
            self.assertTrue((self.release / platform / "notices/toolchains/host" / basename).is_file())
        for scope, keys in runtime_keys.items():
            with self.subTest(scope=scope):
                self.assertEqual(keys, staging.platforms(scope))
                self.stage(scope, runtime_notices=True)
                meta = (self.output / "META-INF/barry/native.properties").read_text()
                self.assertIn(f"platforms={','.join(keys)}\n", meta)
                staged = (self.output / "META-INF/barry/native").iterdir()
                self.assertEqual(set(keys), {path.name for path in staged})
                self.assertEqual(expected, self.resources())
                self.assertEqual(scope in ("full", "android"),
                                 (self.output / "META-INF/proguard/barry.pro").is_file())
        self.stage("android")
        pair = json.loads(self.resources()[notices.INDEX])
        self.assertEqual(set(runtime_keys["android"]), {row["platform"] for row in pair["origins"]})
        self.assertIn(b"MAVEN", self.resources().values())

    def test_indexes_are_sorted_byte_exact_and_keep_distinct_same_name(self):
        same = b"Shared grant\r\n"
        self.add_notice("linux-arm64", "barry/FIRST", same)
        self.add_notice("macos-arm64", "crates/example/COPYING", same)
        self.add_notice("linux-arm64", "rust/LICENSE-MIT",
                        (self.release / "linux-arm64/notices/barry/LICENSE").read_bytes())
        for key, data in (("macos-arm64", b"The macOS grant\n"), ("linux-arm64", b"The Linux grant\n")):
            self.add_notice(key, "barry/NOTICE", data)
        self.stage()
        resources = self.resources()
        index = json.loads(resources[notices.INDEX])
        expected = staging.notice_origins(self.release, self.manifest, staging.JNI_PLATFORMS)
        paths = notices.resolve(resources, expected)
        self.assertEqual(sorted(expected, key=lambda key: (key[1], key[0])), list(paths))
        self.assertEqual(notices.LICENSE, paths["linux-arm64", "notices/rust/LICENSE-MIT"])
        self.assertEqual(notices.PREFIX + f"documents/{hashlib.sha256(same).hexdigest()}/FIRST",
                         paths["macos-arm64", "notices/crates/example/COPYING"])
        self.assertEqual(3, len({path for (_, origin), path in paths.items() if origin == "notices/barry/NOTICE"}))
        for origin, path in paths.items():
            self.assertEqual((self.release / origin[0] / origin[1]).read_bytes(), resources[path])
        first_origin = {path: min(origin[1] for origin in paths if paths[origin] == path)
                        for path in set(paths.values())}
        order = [(first_origin[row["path"]], row["sha256"]) for row in index["documents"]]
        self.assertEqual(sorted(order), order)

    def test_linked_closures_preserve_layout_and_deduplicate_only_identical_groups(self):
        html = b'<a href="licenses/COMPANION.htm#grant">Terms</a><a href="https://example.org">External</a>'
        companion = b'<img src="../images/pin%20note.png?scale=1#pixel" />'
        keys = ("linux-arm64", "linux-x86_64", "macos-arm64")
        for key in keys:
            self.add_notice(key, "rust/COPYRIGHT-library.html", html)
            self.add_notice(key, "rust/licenses/COMPANION.htm", companion)
            self.add_notice(key, "rust/OVERVIEW.html", b'<a href="images/pin%20note.png">Image</a>')
            self.add_notice(key, "rust/images/pin note.png", b"\x00same" if key.startswith("linux") else b"\x00different")
        self.stage()
        resources = self.resources()
        paths = notices.resolve(resources, staging.notice_origins(self.release, self.manifest, staging.JNI_PLATFORMS))
        grouped = [paths[key, "notices/rust/COPYRIGHT-library.html"].removesuffix("rust/COPYRIGHT-library.html")
                   for key in keys]
        self.assertEqual(grouped[0], grouped[1])
        self.assertNotEqual(grouped[0], grouped[2])
        self.assertTrue(grouped[0].startswith(notices.PREFIX + "groups/"))
        for group in set(grouped):
            self.assertEqual(html, resources[group + "rust/COPYRIGHT-library.html"])
            self.assertEqual(companion, resources[group + "rust/licenses/COMPANION.htm"])
            self.assertIn(group + "rust/OVERVIEW.html", resources)
            self.assertIn(group + "rust/images/pin note.png", resources)

    def test_linked_notice_escape_missing_and_symlinks_are_rejected(self):
        key = "linux-arm64"
        for reference in ("missing.txt", "../../bad", "%2e%2e/%2e%2e/bad", "/outside", "file:///outside"):
            self.add_notice(key, "rust/INDEX.html", f'<a href="{reference}">Terms</a>'.encode())
            with self.subTest(reference=reference), self.assertRaisesRegex(ValueError, "linked notice|escaping"):
                self.stage()
        self.add_notice(key, "rust/INDEX.html", b'<a href="companion.txt">Terms</a>')
        self.add_notice(key, "rust/companion.txt", b"Real grant")
        companion = self.release / key / "notices/rust/companion.txt"
        companion.unlink()
        companion.symlink_to(self.release / key / "notices/barry/NOTICE")
        with self.assertRaisesRegex(ValueError, "non-regular notice"):
            self.stage()

    def test_invalid_index_references_and_inventory_fail(self):
        self.stage()
        expected = staging.notice_origins(self.release, self.manifest, staging.JNI_PLATFORMS)
        baseline = self.resources()
        for kind in ("missing", "unknown", "duplicate", "traversal", "orphan", "digest", "size", "duplicate-json"):
            with self.subTest(kind=kind):
                resources = dict(baseline)
                index = json.loads(baseline[notices.INDEX])
                if kind == "missing":
                    index["origins"].pop()
                elif kind == "unknown":
                    index["origins"][0]["platform"] = "unclassified"
                elif kind == "duplicate":
                    index["origins"].append(index["origins"][0])
                elif kind == "traversal":
                    index["documents"][0]["path"] = notices.PREFIX + "../LICENSE"
                elif kind == "orphan":
                    resources[notices.PREFIX + "documents/orphan"] = b"orphan"
                elif kind == "digest":
                    index["documents"][0]["sha256"] = "0" * 64
                elif kind == "size":
                    index["documents"][0]["size"] += 1
                resources[notices.INDEX] = (b'{"schema_version": 1, "schema_version": 1, "documents": [], "origins": []}'
                                            if kind == "duplicate-json" else json.dumps(index).encode())
                with self.assertRaises(ValueError):
                    notices.resolve(resources, expected)

    def test_exact_android_release_cannot_be_staged_as_full(self):
        self.manifest["artifacts"] = {key: self.manifest["artifacts"][key]
                                      for key in staging.ANDROID_PLATFORMS}
        self.manifest["target_scope"] = list(staging.ANDROID_PLATFORMS)
        self.stage("android")
        for scope in ("full", "desktop", "linux", "macos", "windows"):
            with self.subTest(scope=scope), self.assertRaises(ValueError):
                self.stage(scope)
        with self.assertRaises(ValueError):
            self.stage("android", runtime_notices=True)

    def test_unknown_scope_and_partial_or_extra_platforms_rejected(self):
        with self.assertRaises(ValueError):
            self.stage("host")
        original = copy.deepcopy(self.manifest)
        for key in ("android-x86_64", "unknown"):
            self.manifest = copy.deepcopy(original)
            if key == "unknown":
                self.manifest["artifacts"][key] = {}
            else:
                del self.manifest["artifacts"][key]
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.stage("android")
        self.manifest = original
        self.manifest["target_scope"].reverse()
        with self.assertRaisesRegex(ValueError, "exactly all eight"):
            self.stage("linux")

    def test_old_schema_or_invalid_source_identity_rejected(self):
        for field, value in (("schema_version", 2), ("source_identity", "not-a-hash"), ("library_version", None)):
            original = self.manifest[field]
            self.manifest[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.stage()
            self.manifest[field] = original

    def test_authentication_failure_preserves_previous_output(self):
        self.stage()
        before = (self.output / "META-INF/barry/native.properties").read_bytes()
        with patch.object(staging, "authenticate", side_effect=ValueError("mixed-source receipt")):
            with self.assertRaises(ValueError):
                staging.stage(self.release, self.output)
        self.assertEqual(before, (self.output / "META-INF/barry/native.properties").read_bytes())

    def test_missing_variant_or_wrong_metadata_rejected(self):
        original = copy.deepcopy(self.manifest)
        del self.manifest["artifacts"]["android-arm64"]
        with self.assertRaises(ValueError):
            self.stage()
        for field, value in (("path", "../libbarry.so"), ("receipt", "linux-arm64/build.json"),
                             ("size", True), ("abi", 5), ("jni", 2), ("options_contract", 1),
                             ("supported_symbologies", 2047), ("supported_symbologies", True), ("sha256", "0")):
            self.manifest = copy.deepcopy(original)
            self.manifest["artifacts"]["android-arm64"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.stage()

    def test_each_variant_rejects_old_contract_or_wrong_c_capability(self):
        original = copy.deepcopy(self.manifest)
        for platform in staging.JNI_PLATFORMS:
            for field, value in (("abi", 8), ("jni", 4), ("options_contract", 1), ("supported_symbologies", 16383),
                                 ("abi", 14), ("jni", 10), ("options_contract", 5), ("supported_symbologies", 523888)):
                self.manifest = copy.deepcopy(original)
                self.manifest["artifacts"][platform][field] = value
                with self.subTest(platform=platform, field=field), self.assertRaises(ValueError):
                    self.stage()


    def test_digest_and_size_checked_while_copying(self):
        native = self.release / self.manifest["artifacts"]["linux-arm64"]["path"]
        native.write_bytes(b"corrupt")
        with self.assertRaises(ValueError):
            self.stage()
        self.assertFalse(self.output.exists())
        self.assertEqual([], list(self.root.glob(".barry-java-*")))

    def test_missing_and_symlink_resources_or_notices_rejected(self):
        native = self.release / self.manifest["artifacts"]["linux-arm64"]["path"]
        native.unlink()
        with self.assertRaises(ValueError):
            self.stage()
        outside = self.root / "foreign.so"
        outside.write_bytes(b"foreign")
        native.symlink_to(outside)
        with self.assertRaises(ValueError):
            self.stage()

    def test_notice_directory_is_required(self):
        notices = self.release / "android-arm64/notices"
        (notices / "barry/NOTICE").unlink()
        (notices / "barry/LICENSE").unlink()
        (notices / "barry").rmdir()
        notices.rmdir()
        with self.assertRaises(ValueError):
            self.stage()

    def test_changed_release_during_staging_rejected(self):
        changed = copy.deepcopy(self.manifest)
        changed["source_identity"] = "b" * 64
        with patch.object(staging, "authenticate", side_effect=[self.manifest, changed]):
            with self.assertRaises(ValueError):
                staging.stage(self.release, self.output)
        self.assertFalse(self.output.exists())

    def test_notice_receipt_reseal_during_staging_preserves_prior_output(self):
        self.stage()
        before = self.resources()
        counter = 0

        def authenticate(*_args):
            nonlocal counter
            counter += 1
            if counter == 2:
                self.add_notice("linux-arm64", "barry/NOTICE", b"New notice acquired while staging")
            return self.manifest

        with patch.object(staging, "authenticate", side_effect=authenticate):
            with self.assertRaisesRegex(ValueError, "changed during Java resource staging"):
                staging.stage(self.release, self.output)
        self.assertEqual(before, self.resources())

    def test_output_cannot_overwrite_foreign_tree_or_release(self):
        self.output.mkdir()
        (self.output / "user-file").write_text("not ours")
        with self.assertRaises(ValueError):
            self.stage()
        self.assertEqual("not ours", (self.output / "user-file").read_text())
        with self.assertRaises(ValueError):
            staging.stage(self.release, self.release / "jar")


if __name__ == "__main__":
    unittest.main()
