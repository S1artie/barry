# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Exercise the Java launch contract with the selected local distribution and one JDK."""
import filecmp
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import sdk_fixture
import sdk_java
from native_tools import DESKTOP_PLATFORMS, JNI_PLATFORMS
from rust_build_proof import maven_executable, maven_repository


@unittest.skipUnless(os.environ.get("BARRY_SDK_JAVA_DIST"), "select a distribution with BARRY_SDK_JAVA_DIST")
class JavaDeliveryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="Java application ")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.java = Path(os.environ["BARRY_SDK_JAVA_DIST"]).resolve(strict=True) / "java"
        self.version = ET.parse(self.java / "all/pom.xml").findtext("{*}version")

    def invoke(self, tool, *args, successful=True):
        if tool in ("java", "javac", "javadoc", "jar") and "JAVA_HOME" in os.environ:
            tool = Path(os.environ["JAVA_HOME"]) / "bin" / tool
        result = subprocess.run([tool, *args], cwd=self.work, text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode == 0, successful, (tool, args, result.stdout, result.stderr))
        return result

    def select_jvm(self):
        settings = self.invoke("java", "-XshowSettings:properties", "-version").stderr
        self.jdk = int(re.search(r"java.specification.version = (?:1\.)?(\d+)", settings)[1])
        self.flags = ["--enable-native-access=ALL-UNNAMED"] if self.jdk >= 24 else []
        os_name = re.search(r"os.name = (.+)", settings)[1]
        self.variant = "windows" if os_name.startswith("Windows") else "macos" if os_name == "Mac OS X" else "linux"

    def stage_examples(self):
        self.select_jvm()
        for name, data in {**sdk_java.files(self.version), **sdk_fixture.files()}.items():
            path = self.work / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

    def launch(self, app, main, *args, variant="all", successful=True):
        runtime = self.java / variant / f"barry-{variant}.jar"
        return self.invoke("java", *self.flags, "-cp", os.pathsep.join((app, str(runtime))),
                           "example." + main, *args, successful=successful)

    def test_java8_and_exactly_five_runtime_alternatives(self):
        self.assertEqual({jar.relative_to(self.java).as_posix() for jar in self.java.glob("*/*.jar")}, {
            "all/barry-all.jar", "android/barry-android.jar", "macos/barry-macos.jar",
            "windows/barry-windows.jar", "linux/barry-linux.jar", "common/barry-sources.jar",
            "common/barry-javadoc.jar", f"lib/barry-all-{self.version}.jar"})
        for variant in ("all", "android", "linux", "macos", "windows"):
            with self.subTest(variant=variant):
                path = self.java / variant
                pom = ET.parse(path / "pom.xml")
                self.assertEqual(pom.findtext("{*}groupId"), "de.firehead.barry")
                self.assertEqual(pom.findtext("{*}artifactId"), "barry-" + variant)
                self.assertEqual(pom.findtext("{*}version"), self.version)
                with ZipFile(path / f"barry-{variant}.jar") as runtime:
                    self.assertIn("de/firehead/barry/Scanner.class", runtime.namelist())
                    self.assertGreater(runtime.getinfo("META-INF/LICENSE").file_size, 0)
                    self.assertGreater(runtime.getinfo("META-INF/barry/notices/index.json").file_size, 0)
                    for entry in runtime.namelist():
                        if entry.endswith(".class"):
                            with runtime.open(entry) as stream:
                                self.assertEqual(stream.read(8), b"\xca\xfe\xba\xbe\0\0\0\x34", entry)
                    keys = (set(DESKTOP_PLATFORMS) if variant == "all" else
                            {key for key in JNI_PLATFORMS if key.startswith(variant + "-")})
                    actual = {name.split("/")[3] for name in runtime.namelist()
                              if name.startswith("META-INF/barry/native/") and not name.endswith("/")}
                    self.assertEqual(actual, keys)
        with ZipFile(self.java / "common/barry-sources.jar") as sources:
            self.assertIn("de/firehead/barry/Scanner.java", sources.namelist())
        with ZipFile(self.java / "common/barry-javadoc.jar") as docs:
            self.assertIn("index.html", docs.namelist())
            self.assertIn("de/firehead/barry/Scanner.html", docs.namelist())

    def test_standalone_protocol_control(self):
        launcher = self.java / "barry-consumers.jar"
        with ZipFile(launcher) as archive:
            manifest = archive.read("META-INF/MANIFEST.MF").decode().replace("\r\n ", "")
        relative = f"lib/barry-all-{self.version}.jar"
        self.assertEqual([line for line in manifest.splitlines() if line.startswith("Class-Path:")],
                         ["Class-Path: " + relative])
        self.assertTrue(filecmp.cmp(self.java / relative, self.java / "all/barry-all.jar", shallow=False))
        self.select_jvm()
        control = self.invoke("java", *self.flags, "-jar", launcher, "--self-test")
        self.assertEqual(json.loads(control.stdout), {"self_test": True})

    def test_thin_jar_and_user_frames(self):
        self.stage_examples()
        runtime = self.java / "all/barry-all.jar"
        sources = sorted((self.work / "examples/desktop/src/main/java/example").glob("*.java"))
        release = [] if self.jdk == 8 else ["--release", "8"]
        (self.work / "classes").mkdir()
        self.invoke("javac", *release, "-proc:none", "-Xlint:all,-options", "-Werror",
                    "-cp", runtime, "-d", "classes", *sources)
        self.invoke("javadoc", *release, "-quiet", "-Xdoclint:all", "-package",
                    *([] if self.jdk == 8 else ["-Werror"]), "-classpath", runtime, "-d", "api", *sources)
        self.invoke("jar", "cf", "first.jar", "-C", "classes", ".")
        with ZipFile(self.work / "first.jar") as app:
            for name in app.namelist():
                if name.endswith(".class"):
                    self.assertTrue(name.startswith("example/"), name)
                    self.assertEqual(app.read(name)[6:8], b"\0\x34", name)
                self.assertFalse(name.endswith((".jar", ".so", ".dll", ".dylib")), name)

        for variant in ("all", self.variant):
            fixture = self.launch("first.jar", "FirstScan", "examples/barry.gray", variant=variant)
            self.assertEqual(fixture.stdout.splitlines()[0], "CODE_39: BARRY")
            self.assertNotIn("restricted method", fixture.stderr)
        wrong = "linux" if self.variant == "windows" else "windows"
        failure = self.launch("first.jar", "FirstScan", "examples/barry.gray", variant=wrong, successful=False)
        self.assertIn("Unsupported operating system or architecture for this Barry distribution", failure.stderr)
        self.assertNotIn("No read", failure.stdout)

        (self.work / "blank.gray").write_bytes(bytes(405 * 100))
        empty = self.launch("first.jar", "FirstScan", "blank.gray", successful=False)
        self.assertIn("No read", empty.stdout)
        self.assertNotIn("BARRY", empty.stdout)
        invalid = self.launch("first.jar", "FirstScan", "examples/barry.png", successful=False)
        self.assertIn("Expected 405 x 100", invalid.stderr)
        self.check_images()
        self.check_partial_report(runtime, release)

    def check_partial_report(self, runtime, release):
        # A deterministic partial with committed records; don't try to time a native deadline race.
        probe = self.work / "PartialReport.java"
        probe.write_text(r"""package example;
import de.firehead.barry.output.Barcode;
import de.firehead.barry.output.DecodingResult;
import de.firehead.barry.output.ExecutionInfo;
import de.firehead.barry.output.LocalizationStop;
import de.firehead.barry.output.QRDetails;
import de.firehead.barry.symbologies.QrSubtype;
import de.firehead.barry.symbologies.Symbology;
import java.util.Arrays;

/** Exercises presentation of caller-owned results, not native recognition. */
final class PartialReport {
    private PartialReport() { }

    /**
     * Prints a deadline report containing empty and control-bearing text.
     * @param args unused
     */
    public static void main(final String[] args) {
        final QRDetails details = QRDetails.builder(QrSubtype.MODEL_2, 1, "L", 0).build();
        final Barcode.Builder read = Barcode.builder(Symbology.QR_CODE, details)
                .bounds(0, 0, 8, 8).corners(new double[] {-1, 0, 8, 0, 8, 8, -1, 8});
        final DecodingResult partial = DecodingResult.builder(false, LocalizationStop.DEADLINE,
                ExecutionInfo.builder(1, 1).build())
                .barcodes(Arrays.asList(read.text("").build(), read.text("\0\n\"\u03b1").build()))
                .build();
        System.out.println(ScanReport.describeFrame(partial));
    }
}
""", encoding="ascii")
        self.invoke("javac", *release, "-cp", os.pathsep.join(("first.jar", str(runtime))),
                    "-d", "classes", probe)
        report = self.launch("classes", "PartialReport").stdout
        self.assertIn('QR_CODE: ""\n', report)
        self.assertIn(r'QR_CODE: "\u0000\u000a\"\u03b1"', report)
        self.assertIn("bounds=[0, 0, 8, 8] corners=[-1.0,", report)
        self.assertTrue(report.rstrip().endswith("Partial: DEADLINE"), report)

    def check_images(self):
        def scan(family, budget, *images, successful=True):
            return self.launch("first.jar", "ScanImages", family, str(budget), *images, successful=successful)

        cases = json.loads((self.work / "examples/cases.json").read_bytes())
        order = ("other", "blank", "multiple", "binary", "blank")
        paths = [f"examples/cases/{case}.png" for case in order]
        output = scan("ALL", 5000, *paths).stdout
        frames = re.split(r"^Frame ", output, flags=re.MULTILINE)
        self.assertEqual(frames.pop(0), "")
        for i, (name, frame) in enumerate(zip(order, frames, strict=True), 1):
            with self.subTest(frame=i, case=name):
                case = cases[name]
                width, height = case["width"], case["height"]
                self.assertEqual(frame.splitlines()[0], f"{i}: {width}x{height}")
                self.assertIn("\nComplete: ", frame)
                expected = case["reads"]
                self.assertCountEqual(
                    re.findall(r"^([A-Z][A-Z_0-9]*): (.*)$", frame, re.MULTILINE),
                    [(row["family"], json.dumps(row["text"]) if row["text"] is not None else "<unavailable>")
                     for row in expected])
                self.assertCountEqual(
                    re.findall(r"^(\d+) bytes: (.*)$", frame, re.MULTILINE),
                    [(str(len(row["hex"]) // 2), bytes.fromhex(row["hex"]).hex(" "))
                     for row in expected if row["family"] == "DATA_MATRIX"])
                self.assertEqual("No read this run" in frame, not expected)
                geometry = re.findall(r"^bounds=(\[.*?\]) corners=(\[.*?\])$", frame, re.MULTILINE)
                self.assertEqual(len(geometry), len(expected))
                for bounds, corners in geometry:
                    left, top, right, bottom = json.loads(bounds)
                    self.assertTrue(0 <= left < right <= width and 0 <= top < bottom <= height)
                    points = json.loads(corners)
                    self.assertEqual(len(points), 8)
                    self.assertTrue(all(map(math.isfinite, points)))

        # A 90-degree clockwise EXIF orientation must also rotate the analyzed coordinate system.
        original = (self.work / paths[0]).read_bytes()
        tiff = bytes.fromhex("49492a00 08000000 0100 1201 0300 01000000 06000000 00000000")
        oriented = self.work / "image with EXIF.png"
        oriented.write_bytes(original[:33] + sdk_fixture._chunk(b"eXIf", tiff) + original[33:])
        rotated = scan("ALL", 5000, oriented).stdout
        self.assertIn('Frame 1: 192x256\nDATA_MATRIX: "DM"', rotated)

        selected = scan("CODE_39", 5000, paths[2]).stdout
        self.assertIn('CODE_39: "BARRY"', selected)
        self.assertNotIn("DATA_MATRIX", selected)
        partial = scan("ALL", 1, paths[0]).stdout
        self.assertIn("No read before stop\nPartial: DEADLINE", partial)
        self.assertNotIn("bounds=", partial)

        invalid = scan("ALL", 5000, paths[0], "examples/cases/invalid.gray", paths[2], successful=False)
        self.assertIn("Invalid image for frame 2", invalid.stderr)
        self.assertNotIn("Frame 2:", invalid.stdout)
        self.assertNotIn("BARRY", invalid.stdout)
        self.assertIn("IllegalArgumentException", scan("ALL", 0, paths[0], successful=False).stderr)

    def stage_runtime(self):
        self.stage_examples()
        runtime = self.work / "java/all"
        runtime.mkdir()
        for name in ("barry-all.jar", "pom.xml"):
            shutil.copyfile(self.java / "all" / name, runtime / name)

    @unittest.skipUnless(os.environ.get("BARRY_SDK_JAVA_GRADLE"), "set BARRY_SDK_JAVA_GRADLE to Gradle 8.9")
    def test_gradle_without_cached_dependencies(self):
        self.stage_runtime()
        gradle = os.environ["BARRY_SDK_JAVA_GRADLE"]
        home = self.work / "empty gradle home"
        self.invoke(gradle, "--offline", "--no-daemon", "-g", home, "-p", "examples/desktop", "jar")
        app = "examples/desktop/build/libs/first.jar"
        with ZipFile(self.work / app) as jar:
            self.assertEqual(jar.read("example/ScanImages.class")[6:8], b"\0\x34")
        self.assertIn("CODE_39: BARRY", self.launch(app, "FirstScan", "examples/barry.gray").stdout)

    @unittest.skipUnless(os.environ.get("BARRY_MAVEN_REPOSITORY")
                         or (ROOT / ".tools/maven/repository").is_dir(), "requires prepared Maven plugins")
    def test_maven_prepared_and_missing_offline_plugins(self):
        self.stage_runtime()
        common = self.work / "java/common"
        common.mkdir()
        for name in ("barry-sources.jar", "barry-javadoc.jar"):
            shutil.copyfile(self.java / "common" / name, common / name)
        install = ("org.apache.maven.plugins:maven-install-plugin:3.1.3:install-file",
                   "-Dfile=java/all/barry-all.jar", "-DpomFile=java/all/pom.xml",
                   "-Dsources=java/common/barry-sources.jar", "-Djavadoc=java/common/barry-javadoc.jar")
        mvn = maven_executable()
        missing = self.invoke(mvn, "-B", "-o", f"-Dmaven.repo.local={self.work / 'empty'}",
                              *install, successful=False)
        self.assertIn("offline", (missing.stdout + missing.stderr).lower())
        self.assertIn("maven-install-plugin", missing.stdout + missing.stderr)

        # Isolate all writes in a fresh head; Maven 3.9+ reads plugins from the prepared tail.
        repository = self.work / ".m2-desktop"
        options = ("-B", "-o", f"-Dmaven.repo.local={repository}", f"-Dmaven.repo.local.tail={maven_repository()}")
        self.invoke(mvn, *options, *install)
        base = repository / "de/firehead/barry/barry-all" / self.version
        for suffix, source in (("", "all/barry-all.jar"), ("-sources", "common/barry-sources.jar"),
                               ("-javadoc", "common/barry-javadoc.jar")):
            installed = base / f"barry-all-{self.version}{suffix}.jar"
            self.assertTrue(filecmp.cmp(installed, self.java / source, shallow=False))
        self.invoke(mvn, *options, "-f", "examples/desktop/pom.xml", "compile")
        app = "examples/desktop/target/classes"
        with (self.work / app / "example/ScanImages.class").open("rb") as stream:
            self.assertEqual(stream.read(8)[6:8], b"\0\x34")
        self.assertIn("CODE_39: BARRY", self.launch(app, "FirstScan", "examples/barry.gray").stdout)
