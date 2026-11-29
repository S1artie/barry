# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Offline Android API archive controls; no JDK or dependency cache is needed."""
from contextlib import redirect_stderr
from io import BytesIO, StringIO
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import warnings
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import compile_java_android as compiler


def jar_bytes():
    stream = BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("META-INF/MANIFEST.MF", "Manifest-Version: 1.0\n")
    return stream.getvalue()


class CompileJavaAndroidTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="barry-android-compile-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.arguments = {name: self.root / name for name in
                          ("java_home", "repository", "classes", "work")}
        self.arguments["source_dir"] = self.root / "src"
        self.arguments["source_dir"].mkdir()
        for name in ("ScannerAndroid", "RegionDecoderAndroid", "AndroidGrayInput"):
            (self.arguments["source_dir"] / (name + ".java")).write_text("// Test-owned input.\n")
        self.arguments["classes"].mkdir()
        self.javac = self.arguments["java_home"] / "bin" / (
            "javac.exe" if sys.platform == "win32" else "javac")
        self.javac.parent.mkdir(parents=True)
        self.javac.write_bytes(b"test-owned tool path; never executed")
        self.dependencies = {name: self.arguments["repository"] / relative
                             for name, relative in compiler.ARTIFACTS.items()}
        for path in self.dependencies.values():
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.suffix == ".aar":
                self.write_aar(path, [("classes.jar", jar_bytes())])
            else:
                path.write_bytes(jar_bytes())

    @staticmethod
    def write_aar(path, entries):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            with zipfile.ZipFile(path, "w") as archive:
                for name, content in entries:
                    archive.writestr(name, content)

    def assert_rejected(self, expression):
        with patch.object(compiler.subprocess, "run") as invocation:
            with self.assertRaisesRegex(ValueError, expression):
                compiler.compile_adapters(**self.arguments)
            invocation.assert_not_called()
        self.assertFalse(self.arguments["work"].exists())

    def test_missing_android_owner_or_converter_is_not_implicitly_compiled(self):
        for name in ("ScannerAndroid", "RegionDecoderAndroid", "AndroidGrayInput"):
            source = self.arguments["source_dir"] / (name + ".java")
            source.unlink()
            with self.subTest(name=name):
                self.assert_rejected("missing compile dependency or input")
            source.write_text("// Test-owned input.\n")

    def test_each_missing_compile_dependency_fails_before_javac(self):
        for name, path in self.dependencies.items():
            original = path.read_bytes()
            path.unlink()
            with self.subTest(dependency=name):
                self.assert_rejected("missing compile dependency")
            path.write_bytes(original)

    def test_missing_and_duplicate_classes_jars_are_rejected(self):
        for name in ("camera-core", "annotation-experimental"):
            path = self.dependencies[name]
            original = path.read_bytes()
            for entries in ([], [("libs/classes.jar", jar_bytes())],
                            [("classes.jar", jar_bytes()), ("classes.jar", jar_bytes())]):
                self.write_aar(path, entries)
                with self.subTest(dependency=name, entries=len(entries)):
                    self.assert_rejected("exactly one classes.jar")
            path.write_bytes(original)

    def test_bad_aar_nested_jar_and_api_jar_are_rejected(self):
        for name in self.dependencies:
            path = self.dependencies[name]
            original = path.read_bytes()
            path.write_bytes(b"not a ZIP archive")
            with self.subTest(dependency=name):
                self.assert_rejected("bad compile API archive")
            if path.suffix == ".aar":
                self.write_aar(path, [("classes.jar", b"invalid nested JAR")])
                with self.subTest(nested=name):
                    self.assert_rejected("bad compile API archive")
            path.write_bytes(original)

    def test_corrupt_aar_member_checksum_fails_before_javac(self):
        path = self.dependencies["camera-core"]
        marker = b"test-owned manifest bytes"
        self.write_aar(path, [("classes.jar", jar_bytes()), ("AndroidManifest.xml", marker)])
        data = path.read_bytes()
        self.assertEqual(data.count(marker), 1)
        path.write_bytes(data.replace(marker, b"X" + marker[1:]))
        self.assert_rejected("bad archive entry")

    def test_linked_dependencies_and_archive_entries_are_rejected(self):
        path = self.dependencies["camera-core"]
        saved = path.with_suffix(".saved")
        path.rename(saved)
        path.symlink_to(saved)
        self.assert_rejected("symlink")
        path.unlink()
        saved.rename(path)
        entry = zipfile.ZipInfo("classes.jar")
        entry.create_system = 3
        entry.external_attr = (stat.S_IFLNK | 0o777) << 16
        self.write_aar(path, [(entry, "outside.jar")])
        self.assert_rejected("symlink archive entry")

    def test_linked_repository_directory_is_rejected(self):
        original = self.arguments["repository"]
        alias = self.root / "linked-repository"
        alias.symlink_to(original, target_is_directory=True)
        self.arguments["repository"] = alias
        self.assert_rejected("symlink")


    def test_compiler_failure_propagates_and_missing_input_has_provisioning_diagnostic(self):
        arguments = [argument for name, path in self.arguments.items()
                     for argument in ("--" + name.replace("_", "-"), str(path))]
        with patch.object(compiler.subprocess, "run",
                          side_effect=subprocess.CalledProcessError(7, ["javac"])):
            self.assertEqual(compiler.main(arguments), 7)
        self.dependencies["annotation"].unlink()
        errors = StringIO()
        with patch.object(compiler.subprocess, "run") as invocation, redirect_stderr(errors):
            self.assertEqual(compiler.main(arguments), 1)
            invocation.assert_not_called()
        self.assertIn("provision_native.py --maven", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
