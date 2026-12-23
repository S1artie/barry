# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Platform selection and native library discovery without loading a scanner."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from barry.native import platform_key, library_path


class PlatformTests(unittest.TestCase):
    def test_process_alias_matrix_and_rejection(self):
        for system, prefix in (("darwin", "macos"), ("linux", "linux"), ("win32", "windows")):
            for machine, suffix in (("AMD64", "x86_64"), ("x86_64", "x86_64"), ("aarch64", "arm64"), ("arm64", "arm64")):
                self.assertEqual(platform_key(system, machine, 64), f"{prefix}-{suffix}")
        for args in (("darwin", "arm64", 32), ("linux", "i686", 32), ("freebsd", "arm64", 64),
                     ("android", "AMD64", 32), ("android", "armv7l", 32)):
            with self.assertRaises(RuntimeError):
                platform_key(*args)
        for machine, suffix in (("AMD64", "x86_64"), ("x86_64", "x86_64"),
                                ("aarch64", "arm64"), ("arm64", "arm64")):
            self.assertEqual(platform_key("android", machine, 64), "android-" + suffix)

    def test_windows_emulated_process_uses_interpreter_target(self):
        with patch("barry.native.sysconfig.get_platform", return_value="win-amd64"), \
             patch("barry.native.platform.machine", return_value="ARM64"):
            self.assertEqual(platform_key("win32", pointer_bits=64), "windows-x86_64")

    def test_direct_runtime_source_discovers_its_own_checkout_release(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            module = root / "src/python/src/barry/native.py"
            module.parent.mkdir(parents=True)
            module.touch()
            manifest = root / "pyproject.toml"
            manifest.write_text("[project]\nname = 'barry-scanner'\n")
            release = root / "dist/native/macos-arm64/libbarry.dylib"
            release.parent.mkdir(parents=True)
            release.write_bytes(b"fixture-not-a-library")
            with patch.dict("os.environ", {}, clear=True), \
                 patch("barry.native.__file__", str(module)), \
                 patch("barry.native.platform_key", return_value="macos-arm64"), \
                 patch("barry.native.resources.files", return_value=module.parent):
                self.assertEqual(library_path(), release)
                release.unlink()
                legacy = root / "dist/rust/libbarry.dylib"
                legacy.parent.mkdir()
                legacy.write_bytes(b"stale-flat-library")
                self.assertEqual(library_path(), release)
                manifest.unlink()
                self.assertEqual(library_path(), module.parents[2] / "dist/native/macos-arm64/libbarry.dylib")
            installed = root / "venv/lib/python3.14/site-packages/barry/native.py"
            installed.parent.mkdir(parents=True)
            installed.touch()
            (installed.parents[4] / "pyproject.toml").write_text("[project]\nname = 'unrelated'\n")
            with patch.dict("os.environ", {}, clear=True), \
                 patch("barry.native.__file__", str(installed)), \
                 patch("barry.native.platform_key", return_value="macos-arm64"), \
                 patch("barry.native.resources.files", return_value=installed.parent):
                self.assertEqual(library_path(), installed.parents[2] / "dist/native/macos-arm64/libbarry.dylib")

    def test_wheel_resource_wins_and_unrelated_installed_app_is_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            packages = Path(directory)
            wheel = packages / "barry/_native/macos-arm64/libbarry.dylib"
            gui = packages / "barry_gui/native/macos-arm64/libbarry.dylib"
            for resource in (wheel, gui):
                resource.parent.mkdir(parents=True)
                resource.write_bytes(b"fixture-not-a-library")
            module = packages / "barry/native.py"
            with patch.dict("os.environ", {}, clear=True), \
                 patch("barry.native.__file__", str(module)), \
                 patch("barry.native.platform_key", return_value="macos-arm64"), \
                 patch("barry.native.resources.files", side_effect=lambda package: packages / package):
                self.assertEqual(library_path(), wheel)
                wheel.unlink()
                self.assertEqual(library_path(), module.resolve().parents[2] / "dist/native/macos-arm64/libbarry.dylib")

    def test_explicit_packaged_environment_path_does_not_fallback(self):
        with patch.dict("os.environ", {"BARRY_NATIVE_LIBRARY": "/missing/private/libbarry.dylib"}):
            self.assertEqual(library_path(), Path("/missing/private/libbarry.dylib"))


if __name__ == "__main__":
    unittest.main()
