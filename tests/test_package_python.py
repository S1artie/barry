# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Filesystem contracts for platform wheels; native execution is tested separately."""
import base64
import csv
from email.parser import BytesHeaderParser
import hashlib
from io import StringIO
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import package_python


VERSION = "2.10.3"
PLATFORMS = {
    "macos-x86_64": ("macosx_11_0_x86_64", "libbarry.dylib"),
    "macos-arm64": ("macosx_11_0_arm64", "libbarry.dylib"),
    "linux-x86_64": ("manylinux_2_17_x86_64", "libbarry.so"),
    "linux-arm64": ("manylinux_2_17_aarch64", "libbarry.so"),
    "windows-x86_64": ("win_amd64", "barry.dll"),
    "windows-arm64": ("win_arm64", "barry.dll"),
}


def _record_row(name, data):
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
    return [name, f"sha256={digest}", str(len(data))]


def _write_zip(path, members, version, *, refresh_record=True):
    record = f"barry_scanner-{version}.dist-info/RECORD"
    if refresh_record:
        out = StringIO(newline="")
        writer = csv.writer(out)
        writer.writerows(_record_row(name, data) for name, data in members.items() if name != record)
        writer.writerow([record, "", ""])
        members = {**members, record: out.getvalue().encode()}
    with ZipFile(path, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)


def write_template(root, version=VERSION):
    """Make the minimal setuptools-style pure template without invoking a backend."""
    root.mkdir(parents=True, exist_ok=True)
    dist = f"barry_scanner-{version}.dist-info"
    wheel = root / f"barry_scanner-{version}-py3-none-any.whl"
    _write_zip(wheel, {
        "barry/__init__.py": b"from . import native\n",
        "barry/native.py": b"import ctypes\n",
        f"{dist}/METADATA": (f"Metadata-Version: 2.4\nName: barry-scanner\nVersion: {version}\n"
                             "License-File: LICENSE\n\nTest description.\n").encode(),
        f"{dist}/WHEEL": b"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n\n",
        f"{dist}/licenses/LICENSE": b"Python source license\n",
    }, version)
    return wheel


def write_native(root):
    """Populate the complete target matrix using distinct binary and notice bytes."""
    for key, (_, library) in PLATFORMS.items():
        target = root / key
        notices = target / "notices"
        (notices / "crates/a-1.0.0").mkdir(parents=True, exist_ok=True)
        (notices / "crates/a-1.0.0/COPYING,MIT").write_bytes(b"dependency notice\r\n\xff\n")
        (notices / "toolchain.txt").write_bytes(f"notice for {key}\n".encode())
        (target / library).write_bytes(b"\x00\xff" + key.encode() + b"\x00\x96")
        (target / "link-settings.json").write_bytes(b"not wheel data\n")
    return root


def _members(wheel):
    with ZipFile(wheel) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


class ImageDependencyTests(unittest.TestCase):
    def test_offline_pip_rejects_missing_hash_and_substituted_pillow_wheel(self):
        import sdk_python

        with tempfile.TemporaryDirectory(prefix="Python kit ") as directory:
            root = Path(directory)
            lock = root / "pillow.txt"
            shipped = sdk_python.files(VERSION)["examples/pillow.txt"].decode()
            pin = next(line.split()[0] for line in shipped.splitlines() if line.startswith("Pillow=="))
            version = pin.removeprefix("Pillow==")
            wheel = root / f"pillow-{version}-py3-none-any.whl"
            # A matching project and version must not authorize different bytes.
            with ZipFile(wheel, "w") as archive:
                metadata = f"pillow-{version}.dist-info"
                archive.writestr(f"{metadata}/METADATA", f"Metadata-Version: 2.1\nName: Pillow\nVersion: {version}\n")
                archive.writestr(f"{metadata}/WHEEL", "Wheel-Version: 1.0\nTag: py3-none-any\n")
            for command, requirements, diagnostic in (
                (["download", "--dest", "prepared"], shipped, "do not match"),
                (["install", "--target", "installed"], shipped, "do not match"),
                (["install", "--target", "installed"], pin, "hashes are required"),
            ):
                with self.subTest(command=command, diagnostic=diagnostic):
                    lock.write_text(requirements)
                    result = subprocess.run(
                        [sys.executable, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check",
                         *command, "--no-index", "--only-binary=:all:", "--require-hashes",
                         "--find-links", ".", "-r", lock.name],
                        cwd=root, capture_output=True, text=True, timeout=15)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(diagnostic, result.stderr.lower())
                    self.assertFalse((root / "prepared" / wheel.name).exists())
                    self.assertFalse((root / "installed" / metadata).exists())


class PlatformWheelTests(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(temporary)
        self.template = write_template(self.root / "template")
        self.native = write_native(self.root / "native")
        self.products = self.root / "products"
        self.dist = f"barry_scanner-{VERSION}.dist-info"
        self.key = "linux-arm64"

    def assemble(self):
        package_python.assemble(self.template, self.native, self.products, VERSION)
        return self.products / package_python.wheel_filenames(VERSION)[self.key]

    def test_six_wheels_with_exact_target_payloads_and_reproducible_records(self):
        original = self.template.read_bytes()
        self.assemble()
        filenames = {key: f"barry_scanner-{VERSION}-py3-none-{platform}.whl"
                     for key, (platform, _) in PLATFORMS.items()}
        self.assertEqual(list(package_python.WHEEL_TAGS.items()),
                         [(key, platform) for key, (platform, _) in PLATFORMS.items()])
        self.assertEqual(package_python.wheel_filenames(VERSION), filenames)
        self.assertEqual({path.name for path in self.products.iterdir()}, set(filenames.values()))
        self.assertEqual(self.template.read_bytes(), original)
        again = self.root / "again"
        package_python.assemble(self.template, self.native, again, VERSION)
        template = _members(self.template)

        for key, (platform, library) in PLATFORMS.items():
            with self.subTest(key=key):
                path = self.products / filenames[key]
                self.assertEqual(path.read_bytes(), (again / path.name).read_bytes())
                package_python.verify_wheel(path, key, VERSION, native_directory=self.native)
                contents = _members(path)
                target = self.native / key
                lib_member = f"barry/_native/{key}/{library}"
                self.assertEqual(contents[lib_member], (target / library).read_bytes())
                license_prefix = f"{self.dist}/licenses/native/"
                notices = {f"{license_prefix}{relative}": (target / "notices" / relative).read_bytes()
                           for relative in ("crates/a-1.0.0/COPYING,MIT", "toolchain.txt")}
                self.assertEqual({name: data for name, data in contents.items() if name.startswith(license_prefix)},
                                 notices)
                self.assertEqual(set(contents), template.keys() | notices.keys() | {lib_member})
                for name in ("barry/__init__.py", "barry/native.py", f"{self.dist}/licenses/LICENSE"):
                    self.assertEqual(contents[name], template[name])
                wheel = BytesHeaderParser().parsebytes(contents[f"{self.dist}/WHEEL"])
                self.assertEqual(wheel.get_all("Root-Is-Purelib"), ["false"])
                self.assertEqual(wheel.get_all("Tag"), [f"py3-none-{platform}"])
                metadata = contents[f"{self.dist}/METADATA"]
                self.assertTrue(metadata.endswith(b"\n\nTest description.\n"))
                self.assertEqual(BytesHeaderParser().parsebytes(metadata).get_all("License-File"),
                                 ["LICENSE", "native/crates/a-1.0.0/COPYING,MIT", "native/toolchain.txt"])
                record = f"{self.dist}/RECORD"
                rows = list(csv.reader(StringIO(contents.pop(record).decode(), newline="")))
                self.assertCountEqual(rows, [_record_row(name, data) for name, data in contents.items()]
                                      + [[record, "", ""]])

    def test_rejects_wrong_tags_and_native_layout_even_with_valid_record(self):
        path = self.assemble()
        members = _members(path)
        wheel = f"{self.dist}/WHEEL"
        metadata = f"{self.dist}/METADATA"
        library = f"barry/_native/{self.key}/libbarry.so"
        for changed, message in (
            ({**members, wheel: members[wheel].replace(b"manylinux_2_17_aarch64", b"any")}, "Tag"),
            ({**members, wheel: members[wheel].rstrip() + b"\nTag: py3-none-any\n"}, "Tag"),
            ({**members, wheel: members[wheel].replace(b"false", b"true")}, "Root-Is-Purelib"),
            ({**members, "barry/_native/linux-x86_64/libbarry.so": members[library]}, "library location"),
            ({**members, "barry/extension.pyd": b"unused"}, "library location"),
            ({name: data for name, data in members.items() if name != library}, "missing or empty packaged library"),
            ({**members, metadata: members[metadata].replace(b"native/toolchain.txt", b"native/other.txt")},
             "License-File"),
        ):
            with self.subTest(message=message):
                _write_zip(path, changed, VERSION)
                with self.assertRaisesRegex(ValueError, message):
                    package_python.verify_wheel(path, self.key, VERSION)
        bad_name = path.with_name(self.template.name)
        path.rename(bad_name)
        with self.assertRaisesRegex(ValueError, "expected wheel filename"):
            package_python.verify_wheel(bad_name, self.key, VERSION)

    def test_structural_and_native_input_verification_are_distinct(self):
        path = self.assemble()
        original = _members(path)
        library = f"barry/_native/{self.key}/libbarry.so"
        notice = f"{self.dist}/licenses/native/toolchain.txt"
        for member in (library, notice):
            with self.subTest(member=member):
                changed = {**original, member: original[member] + b"modified"}
                _write_zip(path, changed, VERSION, refresh_record=False)
                with self.assertRaisesRegex(ValueError, "wrong hash or size"):
                    package_python.verify_wheel(path, self.key, VERSION)
                _write_zip(path, changed, VERSION)
                package_python.verify_wheel(path, self.key, VERSION)
                with self.assertRaisesRegex(ValueError, "bytes differ from selected native file"):
                    package_python.verify_wheel(path, self.key, VERSION, native_directory=self.native)
        _write_zip(path, original, VERSION)
        (self.native / self.key / "notices/additional.txt").write_text("missing notice\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "notice inventory"):
            package_python.verify_wheel(path, self.key, VERSION, native_directory=self.native)

    def test_non_pure_or_unreadable_template_never_becomes_a_deliverable(self):
        contents = _members(self.template)
        wheel = f"{self.dist}/WHEEL"
        contents[wheel] = contents[wheel].replace(b"true", b"false")
        _write_zip(self.template, contents, VERSION)
        with self.assertRaisesRegex(ValueError, "Root-Is-Purelib"):
            self.assemble()
        self.template.write_bytes(b"not a ZIP")
        with self.assertRaisesRegex(ValueError, "not a zip file"):
            self.assemble()
        self.assertFalse(self.products.exists())


if __name__ == "__main__":
    unittest.main()
