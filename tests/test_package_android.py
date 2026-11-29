# MIT License - see LICENSE file in the project root for details.
# Copyright (c) 2026 Barry contributors
# SPDX-License-Identifier: MIT
"""Exercise actual AAR archives with controlled authenticated release inputs.

Authentication is the native receipt suite's boundary; these tests retain real
staging, resource comparison, hashing and ZIP construction without a JDK/NDK.
"""
from __future__ import annotations

import copy
import io
import hashlib
import json
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
import zipfile

import test_stage_java_natives as staging_tests
from artifact_readme import write_target
import indexed_notices as notices
import stage_java_natives as staging
import package_android as android
from product_versions import verify_product
from release_version import library_version


ENUMS = ("Symbology", "EanUpcSubtype", "ItfSubtype", "QrSubtype", "Pdf417Subtype", "DataBarSubtype")
OPTIONS = ("AztecOptions", "Code128Options", "Code39Options", "Code93Options",
                   "DataBarOptions", "DataMatrixOptions", "DotCodeOptions", "EanUpcOptions",
                   "HanXinOptions",
                   "ItfOptions", "MaxiCodeOptions", "Pdf417Options", "QrOptions",
                   "SubtypeSelection", "SymbologyOptions")
SELECTION_CLASSES = (
    tuple(f"symbologies/{name}" for name in ENUMS)
    + tuple(f"input/symbologies/{name}" for name in OPTIONS)
    + ("input/symbologies/EanUpcOptions$SupplementPolicy",)
)
ANDROID_API = ("Scanner", "RegionDecoder", "ScannerAndroid", "RegionDecoderAndroid", "AndroidGrayInput",
               "output/ExactPayloadDetails")
RETIRED_CLASSES = ENUMS + ("input/SupplementPolicy", "input/EanUpcOptions", "input/ItfOptions")


class PackageAndroidTest(unittest.TestCase):
    setUp = staging_tests.StageJavaNativesTest.setUp
    add_notice = staging_tests.StageJavaNativesTest.add_notice

    def prepare(self, scope="android", *, version=None):
        self.version = library_version(android.ROOT) if version is None else version
        self.aar = self.root / f"barry-{self.version}.aar"
        self.manifest["library_version"] = self.version
        for key in staging.ANDROID_PLATFORMS:
            path = self.release / key / "build.json"
            receipt = json.loads(path.read_bytes())
            receipt.update(schema_version=3, target=key, library_version=self.version)
            path.write_text(json.dumps(receipt), encoding="utf-8")
            path.with_name("README.md").write_text(f"Library release: `{self.version}`.\n", encoding="utf-8")
        self.classes = self.root / "classes"
        with patch.object(staging, "authenticate", return_value=copy.deepcopy(self.manifest)):
            staging.stage(self.release, self.classes, scope)
        library = self.classes / "de/firehead/barry/NativeLibrary.class"
        library.parent.mkdir(parents=True)
        # The packager checks the classfile envelope, not JVM execution; no
        # compiler/runtime is needed to test its exact major-version boundary.
        library.write_bytes(b"\xca\xfe\xba\xbe\x00\x00\x00\x34")
        details = library.parent / "output/AztecDetails.class"
        details.parent.mkdir()
        details.write_bytes(library.read_bytes())
        (details.parent / "MaxiCodeDetails.class").write_bytes(library.read_bytes())
        (details.parent / "DataBarDetails.class").write_bytes(library.read_bytes())
        (details.parent / "DotCodeDetails.class").write_bytes(library.read_bytes())
        (details.parent / "EanUpcDetails.class").write_bytes(library.read_bytes())
        (details.parent / "ItfDetails.class").write_bytes(library.read_bytes())
        (details.parent / "HanXinDetails.class").write_bytes(library.read_bytes())
        for name in ("QR", "Pdf417"):
            (details.parent / f"{name}Details.class").write_bytes(library.read_bytes())
        for name in (*SELECTION_CLASSES, *ANDROID_API):
            member = library.parent / f"{name}.class"
            member.parent.mkdir(parents=True, exist_ok=True)
            member.write_bytes(library.read_bytes())
        header = (android.ROOT / "bindings/c/barry.h").read_bytes()
        for key in staging.ANDROID_PLATFORMS:
            (self.release / key / "barry.h").write_bytes(header)

    def verify_version(self):
        verify_product("android", self.root, {"android_aar": self.aar.name, "android_native_package": "native"},
                       self.version)

    def package(self):
        with patch.object(staging, "authenticate", return_value=copy.deepcopy(self.manifest)), \
                patch.object(android, "authenticate", return_value=copy.deepcopy(self.manifest)):
            return android.package(self.classes, self.release, self.aar)

    def test_two_abis_prefab_api24_and_no_native_copies_in_classes_jar(self):
        self.prepare()
        self.package()
        self.verify_version()
        write_target("android", self.root, host="linux-arm64",
                     roles={"android_aar": self.aar.name, "android_native_package": "native"}, version=self.version)
        guide = (self.root / "README.md").read_text()
        self.assertIn("Barry code and binaries are MIT-licensed; see `LICENSE` in the AAR.", guide)
        first = self.aar.read_bytes()
        with zipfile.ZipFile(self.aar) as archive:
            names = archive.namelist()
            self.assertEqual(len(names), len(set(names)))
            self.assertEqual((android.ROOT / "LICENSE").read_bytes(), archive.read("LICENSE"))
            self.assertIn("notices/README.md", names)
            self.assertEqual({"jni/arm64-v8a/libbarry.so", "jni/x86_64/libbarry.so"},
                             {name for name in names if name.startswith("jni/")})
            manifest = ET.fromstring(archive.read("AndroidManifest.xml"))
            self.assertEqual("24", manifest.find("uses-sdk").get("{http://schemas.android.com/apk/res/android}minSdkVersion"))
            self.assertEqual({"schema_version": 2, "name": "barry", "version": self.version, "dependencies": []},
                             json.loads(archive.read("prefab/prefab.json")))
            self.assertEqual({"export_libraries": [], "library_name": "libbarry"},
                             json.loads(archive.read("prefab/modules/barry/module.json")))
            self.assertEqual((android.ROOT / "bindings/c/barry.h").read_bytes(),
                             archive.read("prefab/modules/barry/include/barry.h"))
            for key, abi in android.ABIS.items():
                native = (self.release / self.manifest["artifacts"][key]["path"]).read_bytes()
                self.assertEqual(native, archive.read(f"jni/{abi}/libbarry.so"))
                self.assertEqual(native, archive.read(f"prefab/modules/barry/libs/android.{abi}/libbarry.so"))
                self.assertEqual({"abi": abi, "api": 24, "ndk": 27, "stl": "none", "static": False},
                                 json.loads(archive.read(f"prefab/modules/barry/libs/android.{abi}/abi.json")))
            with zipfile.ZipFile(io.BytesIO(archive.read("classes.jar"))) as jar:
                self.assertIn(f"Implementation-Version: {self.version}", jar.read("META-INF/MANIFEST.MF").decode("ascii").splitlines())
                self.assertIn("Barry-API-Profile: android", jar.read("META-INF/MANIFEST.MF").decode("ascii").splitlines())
                self.assertFalse(any(name.startswith("META-INF/barry/native/") for name in jar.namelist()))
                self.assertNotIn(notices.LICENSE, jar.namelist())
                self.assertFalse(any(name.startswith(notices.PREFIX) for name in jar.namelist()))
                self.assertEqual(52, int.from_bytes(jar.read("de/firehead/barry/NativeLibrary.class")[6:8], "big"))
                metadata = jar.read("META-INF/barry/native.properties").decode().splitlines()
                for stamp in ("platforms=android-arm64,android-x86_64", "abi=16", "jni=12",
                              "options_contract=6", "supported_symbologies=1044080"):
                    self.assertIn(stamp, metadata)
                self.assertIn("de/firehead/barry/output/AztecDetails.class", jar.namelist())
                self.assertIn("de/firehead/barry/output/MaxiCodeDetails.class", jar.namelist())
                self.assertIn("de/firehead/barry/output/DataBarDetails.class", jar.namelist())
                self.assertIn("de/firehead/barry/output/DotCodeDetails.class", jar.namelist())
                self.assertIn("de/firehead/barry/output/EanUpcDetails.class", jar.namelist())
                self.assertIn("de/firehead/barry/output/ItfDetails.class", jar.namelist())
                self.assertIn("de/firehead/barry/output/HanXinDetails.class", jar.namelist())
                for name in (*SELECTION_CLASSES, *ANDROID_API):
                    self.assertIn(f"de/firehead/barry/{name}.class", jar.namelist())
                for name in RETIRED_CLASSES:
                    self.assertNotIn(f"de/firehead/barry/{name}.class", jar.namelist())
                self.assertEqual(jar.read("META-INF/proguard/barry.pro"), archive.read("consumer-rules.pro"))
            self.assertEqual(archive.read("consumer-rules.pro"), archive.read("proguard.txt"))
            self.assertFalse(any("macos-" in name or "ios" in name or "windows-" in name for name in names))
            indexed = notices.read_aar(archive)
            paths = notices.resolve(indexed, staging.notice_origins(self.release, self.manifest, android.ANDROID_PLATFORMS))
            for (key, original), document in paths.items():
                self.assertEqual((self.release / key / original).read_bytes(), archive.read(notices.aar_path(document)))
            self.assertEqual({"LICENSE"}, {notices.aar_path(path) for (key, original), path in paths.items()
                                           if original == "notices/barry/LICENSE"})
        self.package()
        self.assertEqual(first, self.aar.read_bytes())

    def test_future_version_manifest_and_prefab_are_checked_independently(self):
        previous_version = library_version(android.ROOT)
        self.prepare(version="2.10.3")
        project = self.root / "project"
        for name in ("LICENSE", "bindings/c/barry.h", "src/java/pom.xml"):
            source = (android.ROOT / name).read_bytes()
            if name.endswith("/pom.xml"):
                source = source.replace(f"<version>{previous_version}</version>".encode(),
                                        f"<version>{self.version}</version>".encode(), 1)
            destination = project / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(source)
        with patch.object(android, "ROOT", project):
            self.package()
        self.verify_version()

        original = self.aar.read_bytes()
        with zipfile.ZipFile(io.BytesIO(original)) as aar:
            prefab = json.loads(aar.read("prefab/prefab.json"))
            prefab["version"] = "0.3.0"
            bad_classes = io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(aar.read("classes.jar"))) as good, zipfile.ZipFile(bad_classes, "w") as bad:
                for member in good.infolist():
                    data = good.read(member)
                    if member.filename == "META-INF/MANIFEST.MF":
                        data = data.replace(b"Implementation-Version: 2.10.3", b"Implementation-Version: 0.3.0")
                    bad.writestr(member.filename, data)
            for member, data, diagnostic in (
                    ("prefab/prefab.json", json.dumps(prefab), "prefab.json version"),
                    ("classes.jar", bad_classes.getvalue(), "classes.jar Implementation-Version")):
                with self.subTest(member=member):
                    with zipfile.ZipFile(self.aar, "w") as changed:
                        for info in aar.infolist():
                            changed.writestr(info.filename, data if info.filename == member else aar.read(info))
                    with self.assertRaisesRegex(ValueError, diagnostic):
                        self.verify_version()

    def test_aar_index_cannot_authenticate_changed_or_missing_document(self):
        self.prepare()
        self.package()
        expected = staging.notice_origins(self.release, self.manifest, android.ANDROID_PLATFORMS)
        with zipfile.ZipFile(self.aar) as archive:
            members = {name: archive.read(name) for name in archive.namelist()}
        index = json.loads(members["notices/index.json"])
        record = next(row for row in index["documents"] if row["path"] != notices.LICENSE)
        document = notices.aar_path(record["path"])
        altered = members[document] + b"changed"
        for change in ("alter", "remove", "reseal"):
            stream = io.BytesIO()
            with zipfile.ZipFile(stream, "w") as archive:
                for name, data in members.items():
                    if name == document:
                        if change == "remove":
                            continue
                        data = altered
                    if change == "reseal" and name == "notices/index.json":
                        record.update(sha256=hashlib.sha256(altered).hexdigest(), size=len(altered))
                        data = json.dumps(index).encode()
                    android.add(archive, name, data)
            with self.subTest(change=change), zipfile.ZipFile(stream) as archive, self.assertRaises(ValueError):
                notices.resolve(notices.read_aar(archive), expected)

    def test_full_metadata_is_not_silently_projected(self):
        self.prepare("full")
        with self.assertRaises(ValueError):
            self.package()
        self.assertFalse(self.aar.exists())

    def test_wrong_bytecode_or_unclassified_member_rejected(self):
        self.prepare()
        library = self.classes / "de/firehead/barry/NativeLibrary.class"
        original = library.read_bytes()
        for data in (b"not-a-class", original[:6] + b"\x00\x35"):
            library.write_bytes(data)
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.package()
        library.write_bytes(original)
        (self.classes / "unexpected.txt").write_text("foreign resource")
        with self.assertRaises(ValueError):
            self.package()

    def test_obsolete_classes_cannot_be_repackaged_with_current_native_resources(self):
        self.prepare()
        for name in ("output/ItfDetails", "output/HanXinDetails", *SELECTION_CLASSES, *ANDROID_API):
            member = self.classes / f"de/firehead/barry/{name}.class"
            data = member.read_bytes()
            member.unlink()
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "current JNI12"):
                self.package()
            self.assertFalse(self.aar.exists())
            member.write_bytes(data)

    def test_retired_classes_cannot_be_mixed_with_current_java_api(self):
        self.prepare()
        package = self.classes / "de/firehead/barry"
        data = (package / "NativeLibrary.class").read_bytes()
        for name in (*RETIRED_CLASSES, "ScannerAWT", "RegionDecoderAWT", "AwtGrayInput", "AwtGrayInput$Window"):
            member = package / f"{name}.class"
            member.write_bytes(data)
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "typed Java API"):
                self.package()
            self.assertFalse(self.aar.exists())
            member.unlink()

    def test_metadata_notice_and_license_tampering_preserves_existing_archive(self):
        self.prepare()
        self.package()
        original_archive = self.aar.read_bytes()
        staged_index = json.loads((self.classes / notices.INDEX).read_bytes())
        payload = next(row["path"] for row in staged_index["documents"] if row["path"] != notices.LICENSE)
        for relative in ("META-INF/barry/native.properties", notices.INDEX, payload, notices.LICENSE):
            path = self.classes / relative
            original = path.read_bytes()
            path.write_bytes(original + b"tampered")
            with self.subTest(relative=relative), self.assertRaises(ValueError):
                self.package()
            self.assertEqual(original_archive, self.aar.read_bytes())
            path.write_bytes(original)
            path.unlink()
            with self.assertRaises(ValueError):
                self.package()
            self.assertEqual(original_archive, self.aar.read_bytes())
            path.write_bytes(original)

    def test_native_hash_and_header_tampering_rejected(self):
        self.prepare()
        native = self.release / self.manifest["artifacts"]["android-x86_64"]["path"]
        original = native.read_bytes()
        native.write_bytes(b"tampered")
        with self.assertRaises(ValueError):
            self.package()
        native.write_bytes(original)
        (self.release / "android-x86_64/barry.h").write_bytes(b"wrong header")
        with self.assertRaises(ValueError):
            self.package()
        self.assertFalse(self.aar.exists())

    def test_reauthentication_source_change_prevents_publication(self):
        self.prepare()
        changed = copy.deepcopy(self.manifest)
        changed["source_identity"] = "b" * 64
        with patch.object(staging, "authenticate", return_value=copy.deepcopy(self.manifest)), \
                patch.object(android, "authenticate", return_value=changed):
            with self.assertRaises(ValueError):
                android.package(self.classes, self.release, self.aar)
        self.assertFalse(self.aar.exists())


if __name__ == "__main__":
    unittest.main()
