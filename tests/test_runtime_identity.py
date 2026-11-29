# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Measure real fixture files; only the JVM settings probe is substituted.

These tests authenticate layout/byte ownership, not a pretend JVM execution.
Actual Java8/current-JDK consumers remain separate integration evidence.
"""
from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import runtime_identity


class JavaRuntimeIdentityTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="barry-runtime-layout-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def home(self, relative):
        home = self.root / relative
        (home / "bin").mkdir(parents=True)
        launcher = home / "bin/java"
        launcher.write_text("#!/bin/sh\nexit 99\n")
        launcher.chmod(0o755)
        (home / "lib/security").mkdir(parents=True)
        (home / "lib/security/java.security").write_bytes(b"security-one")
        return home

    def identity(self, home, version):
        properties = {"java.home": str(home), "java.version": version,
                      "java.runtime.version": version, "java.vendor": "fixture",
                      "java.vm.name": "fixture", "java.vm.version": version,
                      "java.vm.vendor": "fixture", "java.specification.version": version,
                      "os.arch": "fixture"}
        with patch.object(runtime_identity, "_java_properties",
                          side_effect=lambda *_args: dict(properties)):
            return runtime_identity.java_runtime_identity(home / "bin/java", [])

    def test_java8_nested_jre_binds_parent_release_and_actual_runtime_bytes(self):
        home = self.home("jdk/jre")
        release = home.parent / "release"
        release.write_bytes(b"release-one")
        runtime = home / "lib/rt.jar"
        runtime.write_bytes(b"code-one")
        original = self.identity(home, "1.8")
        runtime.write_bytes(b"code-two")
        changed_code = self.identity(home, "1.8")
        self.assertNotEqual(original, changed_code)
        release.write_bytes(b"release-two")
        changed_release = self.identity(home, "1.8")
        self.assertNotEqual(changed_code, changed_release)
        (home / "lib/security/java.security").write_bytes(b"security-two")
        self.assertNotEqual(changed_release, self.identity(home, "1.8"))

    def test_java8_own_release_precedes_parent_and_broken_own_link_fails(self):
        home = self.home("jdk/jre")
        parent = home.parent / "release"
        parent.write_bytes(b"parent-one")
        own = home / "release"
        own.write_bytes(b"runtime-one")
        original = self.identity(home, "1.8")
        parent.write_bytes(b"parent-two")
        self.assertEqual(original, self.identity(home, "1.8"))
        own.write_bytes(b"runtime-two")
        self.assertNotEqual(original, self.identity(home, "1.8"))
        own.unlink()
        own.symlink_to("missing-release")
        with self.assertRaises(ValueError):
            self.identity(home, "1.8")

    def test_modular_jdk_still_requires_module_image_and_configuration(self):
        home = self.home("jdk")
        (home / "release").write_bytes(b"release")
        modules = home / "lib/modules"
        modules.write_bytes(b"module-image")
        (home / "conf").mkdir()
        self.identity(home, "25")
        modules.unlink()
        with self.assertRaises(ValueError):
            self.identity(home, "25")
        modules.write_bytes(b"module-image")
        (home / "conf").rmdir()
        with self.assertRaises(ValueError):
            self.identity(home, "25")


if __name__ == "__main__":
    unittest.main()
