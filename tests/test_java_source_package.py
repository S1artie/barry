# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Inspect the actual authenticated Java release archives and consumer POMs."""
import hashlib
import json
from pathlib import Path, PurePosixPath
import os
import re
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import indexed_notices
import rust_build_proof
from native_build import authenticate_release
from stage_java_natives import runtime_notice_origins


PLATFORMS = {
    "macos": ("macos-x86_64", "macos-arm64"),
    "linux": ("linux-x86_64", "linux-arm64"),
    "windows": ("windows-x86_64", "windows-arm64"),
    "android": ("android-arm64", "android-x86_64"),
}
ALL = sum(PLATFORMS.values(), ())
DESKTOP = ALL[:-2]
NATIVE = "META-INF/barry/native/"
METADATA = "META-INF/barry/native.properties"
LICENSE = "META-INF/LICENSE"
RULES = "META-INF/proguard/barry.pro"
CLASSES = "de/firehead/barry/"
ENUMS = ("Symbology", "EanUpcSubtype", "ItfSubtype", "QrSubtype", "Pdf417Subtype", "DataBarSubtype")
OPTIONS = ("AztecOptions", "Code128Options", "Code39Options", "Code93Options",
                   "DataBarOptions", "DataMatrixOptions", "DotCodeOptions", "EanUpcOptions",
                   "HanXinOptions", "ItfOptions", "MaxiCodeOptions", "Pdf417Options", "QrOptions",
                   "SubtypeSelection", "SymbologyOptions")
AWT = ("ScannerAWT", "RegionDecoderAWT", "AwtGrayInput")
ANDROID = ("ScannerAndroid", "RegionDecoderAndroid", "AndroidGrayInput")
SELECTION_TYPES = (tuple(f"symbologies/{name}" for name in ENUMS)
                   + tuple(f"input/symbologies/{name}" for name in OPTIONS))
POLICY = "input/symbologies/EanUpcOptions"
RETIRED_TYPES = ENUMS + ("input/SupplementPolicy", "input/ItfOptions", "input/EanUpcOptions")
BINARIES = (".so", ".dylib", ".dll", ".a", ".lib", ".rlib", ".wasm")
NS = {"": "http://maven.apache.org/POM/4.0.0"}


def file_names(archive):
    return [entry.filename for entry in archive.infolist() if not entry.is_dir()]


def adapter_family(names, adapter):
    prefix = CLASSES + adapter
    return {name for name in names if name == prefix + ".class"
            or (name.startswith(prefix + "$") and name.endswith(".class"))}


class JavaSourcePackageTests(unittest.TestCase):
    """Keep both the runtime and common-attachment boundaries exact."""

    @classmethod
    def setUpClass(cls):
        selected = os.environ.get("BARRY_JAVA_BUILD_PROOF")
        if not selected:
            raise AssertionError("Run tools/test.py --suite integration with a current full publication")
        product = rust_build_proof.authenticate_build(selected, required_targets=("java",))
        # Compare against the native receipts from the selected Java build,
        # not a newer, possibly host-only projection in dist/.
        native = Path(selected).resolve().parents[1] / "native/products/native"
        cls.native = native
        authenticate_release(native, required=ALL)
        cls.artifacts = {role: Path(path) for role, path in product["artifacts"].items()}
        cls.version = product["library_version"]
        cls.variants = {variant: cls.artifacts["java_jar" if variant == "all" else f"java_{variant}_jar"]
                        for variant in ("all", *PLATFORMS)}
        cls.license = (ROOT / "LICENSE").read_bytes()

    def test_signature_seal_ignores_private_edits_but_rejects_nested_generic_break(self):
        # The erased descriptor stays ()Ljava/util/List; in both builds.
        # Only the exported protected method's generic return changes.
        jdk = rust_build_proof.java_home() / "bin"
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            sources = []
            for pkg in ("de.firehead.barry", "de.firehead.barry.input", "de.firehead.barry.input.symbologies",
                        "de.firehead.barry.output", "de.firehead.barry.symbologies"):
                source = work / pkg.replace(".", "/") / "Probe.java"
                source.parent.mkdir(parents=True, exist_ok=True)
                source.write_text("package " + pkg + "; public class Probe {}\n")
                sources.append(source)
            desktop = sources[0].with_name("ScannerAWT.java")
            desktop.write_text("package de.firehead.barry; public class ScannerAWT { public static class View {} }\n")
            sources.append(desktop)
            baseline = work / "sealed.txt"
            jar = work / "api.jar"
            arguments = ["--pom", str(ROOT / "src/java/pom.xml"), "--baseline", str(baseline),
                         "--javap", str(jdk / "javap")]

            def checker(mode, api=jar):
                return subprocess.run([sys.executable, ROOT / "tools/java_api_baseline.py", mode, "--jar", api, *arguments],
                                      capture_output=True, text=True)
            for revision, element in enumerate(("String", "String", "Integer")):
                sources[0].write_text(
                    "package de.firehead.barry; public class Probe {"
                    "protected static class Visible {"
                    f"protected java.util.List<{element}> values() {{ return null; }} }}"
                    f"private int implementation{revision}() {{ return {revision}; }}"
                    "private static class Hidden { public static class Inner {} } }\n")
                classes = work / str(revision)
                classes.mkdir()
                subprocess.run([jdk / "javac", "--release", "8", "-d", classes, *sources], check=True)
                with zipfile.ZipFile(jar, "w") as archive:
                    for compiled in classes.rglob("*.class"):
                        archive.write(compiled, compiled.relative_to(classes))
                if revision == 0:
                    emitted = checker("emit")
                    self.assertEqual(0, emitted.returncode, emitted.stderr)
                    sealed = baseline.read_bytes()
                    self.assertIn(b"protected static class de.firehead.barry.Probe$Visible", sealed)
                    self.assertNotIn(b"Hidden", sealed)
                    self.assertNotEqual(0, checker("emit").returncode)
                    # A standalone AAR build compares its actual classes.jar to this
                    # same seal. Only AWT declarations (including nested types) vanish.
                    android = work / "android.jar"
                    with zipfile.ZipFile(android, "w") as archive, zipfile.ZipFile(jar) as all_jar:
                        for name in all_jar.namelist():
                            if "/ScannerAWT" not in name:
                                archive.writestr(name, all_jar.read(name))
                        archive.writestr("META-INF/MANIFEST.MF", "Manifest-Version: 1.0\r\n"
                                         f"Implementation-Version: {self.version}\r\nBarry-API-Profile: android\r\n\r\n")
                        archive.writestr("META-INF/barry/native.properties", "platforms=android-arm64,android-x86_64\n")
                    projected = checker("check", android)
                    self.assertEqual(0, projected.returncode, projected.stderr)
                result = checker("check")
                if revision < 2:
                    self.assertEqual(0, result.returncode, result.stderr)
                else:
                    self.assertNotEqual(0, result.returncode)
                    self.assertIn("values()", result.stderr)
                self.assertEqual(sealed, baseline.read_bytes())

    def test_common_attachments_contain_only_authored_sources_and_api_docs(self):
        source_root = ROOT / "src/java/src/main/java"
        expected = {path.relative_to(source_root).as_posix() for path in source_root.rglob("*.java")}
        for role, license_path in (("java_sources_jar", LICENSE), ("java_javadoc_jar", "resources/LICENSE")):
            with self.subTest(role=role), zipfile.ZipFile(self.artifacts[role]) as archive:
                members = file_names(archive)
                self.assertEqual(len(set(members)), len(members))
                for name in members:
                    self.assertFalse(name.startswith(("META-INF/barry/", "META-INF/maven/")), name)
                    self.assertFalse(name.endswith((*BINARIES, ".class")), name)
                    self.assertFalse({".git", ".tools", ".venv", "node_modules", "barcodes", "reference",
                                      "evaluations"}.intersection(PurePosixPath(name).parts), name)
                self.assertEqual(self.license, archive.read(license_path))
                suffix = ".java" if role == "java_sources_jar" else ".html"
                self.assertTrue({CLASSES + name + suffix for name in SELECTION_TYPES} <= set(members))
                self.assertFalse({CLASSES + name + suffix for name in RETIRED_TYPES} & set(members))
                if role == "java_sources_jar":
                    self.assertEqual(expected, {name for name in members if name.endswith(".java")})
                    for name in expected:
                        self.assertEqual((source_root / name).read_bytes(), archive.read(name), name)
                else:
                    self.assertFalse(any(name.endswith(".java") for name in members))
                    for name in (POLICY + ".SupplementPolicy.html",
                                 "package-summary.html", "input/package-summary.html", "output/package-summary.html",
                                 "symbologies/package-summary.html", "input/symbologies/package-summary.html"):
                        self.assertIn(CLASSES + name, members)
                    for name in ("Scanner", "RegionDecoder", "NativeLibrary", *AWT[:2], *ANDROID[:2],
                                 "output/ExactPayloadDetails", "output/AztecDetails", "output/MaxiCodeDetails",
                                 "output/HanXinDetails", "output/HanXinDetails.EciControl"):
                        self.assertIn(CLASSES + name + ".html", members)

    def test_variant_bytes_and_notice_closure_match_native_receipts(self):
        native = self.native
        manifest = json.loads((native / "native-manifest.json").read_bytes())
        receipts = {key: json.loads((native / manifest["artifacts"][key]["receipt"]).read_bytes())
                    for key in ALL}
        origins = runtime_notice_origins(native, manifest)
        omitted = indexed_notices.receipt_origins(receipts).keys() - origins.keys()
        self.assertTrue(all(path.startswith("notices/toolchains/") for _, path in omitted))
        common = self.artifacts["java_sources_jar"].parent / "notices"
        closure = {indexed_notices.PREFIX + path.relative_to(common).as_posix(): path.read_bytes()
                   for path in common.rglob("*") if path.is_file()}
        closure[LICENSE] = self.license
        paths = indexed_notices.resolve(closure, origins)
        for key in ALL:
            self.assertEqual(LICENSE, paths[key, "notices/barry/LICENSE"])
        index = json.loads(closure[indexed_notices.INDEX])
        digests = [row["sha256"] for row in index["documents"]
                   if row["path"].startswith(indexed_notices.PREFIX + "documents/")]
        self.assertEqual(len(digests), len(set(digests)))

        with zipfile.ZipFile(self.variants["all"]) as archive:
            classes = {member.filename: member.CRC for member in archive.infolist()
                       if member.filename.endswith(".class")}
        self.assertIn(CLASSES + "Scanner.class", classes)
        for name in (*AWT, "RegionDecoder", "output/ExactPayloadDetails"):
            self.assertIn(CLASSES + name + ".class", classes)
        self.assertFalse(any(adapter_family(classes, adapter) for adapter in ANDROID))
        self.assertIn(CLASSES + "output/AztecDetails.class", classes)
        self.assertIn(CLASSES + "output/MaxiCodeDetails.class", classes)
        self.assertIn(CLASSES + "output/DataBarDetails.class", classes)
        self.assertIn(CLASSES + "output/DotCodeDetails.class", classes)
        self.assertIn(CLASSES + "output/HanXinDetails.class", classes)
        for variant, runtime in self.variants.items():
            with self.subTest(variant=variant), zipfile.ZipFile(runtime) as archive:
                members = file_names(archive)
                self.assertEqual(len(set(members)), len(members))
                available = DESKTOP if variant == "all" else PLATFORMS[variant]
                expected = {NATIVE + key + "/" + PurePosixPath(manifest["artifacts"][key]["path"]).name
                            for key in available}
                self.assertEqual(expected, {name for name in members if name.startswith(NATIVE)
                                            or name.endswith(BINARIES)})
                self.assertEqual(variant == "android", RULES in members)
                metadata = dict(line.split("=", 1) for line in archive.read(METADATA).decode("ascii").splitlines()
                                if line and not line.startswith("#"))
                self.assertEqual(",".join(available), metadata.pop("platforms"))
                self.assertEqual(manifest["source_identity"], metadata.pop("source_identity"))
                for field, value in (("schema", "2"), ("abi", "16"), ("jni", "12"),
                                     ("options_contract", "6"), ("supported_symbologies", "1044080")):
                    self.assertEqual(value, metadata.pop(field))
                for key in available:
                    facts = manifest["artifacts"][key]
                    basename = PurePosixPath(facts["path"]).name
                    self.assertEqual(basename, metadata.pop(key + ".file"))
                    self.assertEqual(facts["sha256"], metadata.pop(key + ".sha256"))
                    self.assertEqual(str(facts["size"]), metadata.pop(key + ".size"))
                    self.assertTrue(metadata.pop(key + ".minimum"))
                    with archive.open(NATIVE + key + "/" + basename) as stream:
                        self.assertEqual(facts["sha256"], hashlib.file_digest(stream, "sha256").hexdigest())
                    self.assertEqual(facts["size"], archive.getinfo(NATIVE + key + "/" + basename).file_size)
                self.assertEqual({}, metadata)

                for name in (*SELECTION_TYPES, POLICY + "$SupplementPolicy"):
                    self.assertIn(CLASSES + name + ".class", members)
                self.assertFalse({CLASSES + name + ".class" for name in RETIRED_TYPES} & set(members))
                expected_classes = set(classes)
                actual_classes = {name for name in members if name.endswith(".class")}
                if variant == "android":
                    for omitted in AWT:
                        expected_classes -= adapter_family(classes, omitted)
                    for adapter in ANDROID:
                        self.assertIn(CLASSES + adapter + ".class", actual_classes)
                        actual_classes -= adapter_family(actual_classes, adapter)
                self.assertEqual(expected_classes, actual_classes)
                for name in expected_classes:
                    self.assertTrue(name.startswith(CLASSES), name)
                    with archive.open(name) as stream:
                        header = stream.read(8)
                    self.assertEqual(bytes.fromhex("cafebabe"), header[:4], name)
                    self.assertEqual(52, int.from_bytes(header[6:8], "big"), name)
                    self.assertEqual(classes[name], archive.getinfo(name).CRC, name)
                self.assertEqual(closure, {name: archive.read(name) for name in members
                                           if name == LICENSE or name.startswith(indexed_notices.PREFIX)})

    def test_consumer_pom_and_bundle_requirements_follow_included_adapters(self):
        android_apis = {("androidx.camera", "camera-core", "aar"),
                        ("androidx.annotation", "annotation", "jar"),
                        ("androidx.annotation", "annotation-experimental", "aar"),
                        ("org.robolectric", "android-all", "jar")}
        for variant, runtime in self.variants.items():
            with self.subTest(variant=variant):
                android = variant == "android"
                root = ET.parse(runtime.with_name("pom.xml")).getroot()
                for field, value in (("groupId", "de.firehead.barry"), ("artifactId", f"barry-{variant}"),
                                     ("version", self.version), ("packaging", "jar"),
                                     ("licenses/license/name", "MIT License")):
                    self.assertEqual(value, root.findtext(field, namespaces=NS))
                for field in ("url", "developers", "scm"):
                    self.assertIsNone(root.find(field, NS))
                self.assertTrue(root.findtext("licenses/license/url", namespaces=NS))
                self.assertEqual("https://dl.google.com/dl/android/maven2/" if android else None,
                                 root.findtext("repositories/repository/url", namespaces=NS))
                self.assertIsNone(root.find("build", NS))
                self.assertIsNone(root.find("parent", NS))
                dependencies = set()
                for dep in root.findall("dependencies/dependency", NS):
                    self.assertEqual("provided", dep.findtext("scope", namespaces=NS))
                    self.assertEqual("true", dep.findtext("optional", namespaces=NS))
                    self.assertTrue(dep.findtext("version", namespaces=NS))
                    dependencies.add((dep.findtext("groupId", namespaces=NS), dep.findtext("artifactId", namespaces=NS),
                                      dep.findtext("type", "jar", NS)))
                self.assertEqual(android_apis if android else set(), dependencies)

                with zipfile.ZipFile(runtime) as archive:
                    manifest = archive.read("META-INF/MANIFEST.MF").replace(b"\r\n ", b"").decode("ascii")
                headers = dict(line.split(": ", 1) for line in manifest.splitlines() if line)
                self.assertEqual(f"de.firehead.barry.{variant}", headers["Bundle-SymbolicName"])
                self.assertEqual(self.version, headers["Bundle-Version"])
                self.assertEqual(headers["Bundle-Version"], headers["Implementation-Version"])
                self.assertEqual('osgi.ee;filter:="(&(osgi.ee=JavaSE)(version>=1.8))"', headers["Require-Capability"])
                exports = headers["Export-Package"]
                package = "de.firehead.barry"
                root_uses = [package + ".input", package + ".output", package + ".symbologies"]
                if variant != "android":
                    root_uses.append("java.awt.image")
                if android:
                    root_uses.append("androidx.camera.core")
                expected_exports = {
                    package: root_uses,
                    package + ".input": [package + ".input.symbologies"],
                    package + ".input.symbologies": [package + ".symbologies"],
                    package + ".output": [package, package + ".symbologies"],
                    package + ".symbologies": [],
                }
                clauses = re.split(r",(?=de\.firehead\.barry(?:\.[a-z]+)*;version=)", exports)
                expected_clauses = []
                for name, uses in expected_exports.items():
                    clause = f'{name};version="{self.version}"'
                    expected_clauses.append(clause + (f';uses:="{",".join(uses)}"' if uses else ""))
                self.assertEqual(expected_clauses, clauses)
                imports = set()
                if variant != "android":
                    imports.add("java.awt.image")
                if android:
                    imports.update(("androidx.camera.core", "android.graphics", "android.system"))
                self.assertEqual({name + ";resolution:=optional" for name in imports},
                                 set(headers["Import-Package"].split(",")))


if __name__ == "__main__":
    unittest.main()
