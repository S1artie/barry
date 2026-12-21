# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Exercise version changes against disposable copies of the shipped metadata."""
from contextlib import redirect_stderr
import importlib.util
from io import StringIO
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import build_clean
import release_version
import rust_build_proof


class ReleaseVersionTests(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.outside = Path(temporary).resolve()
        self.root = self.outside / "source"
        self.old_seals = {path.relative_to(ROOT).as_posix() for path in (ROOT / "src/java/api").glob("*.txt")}
        self.version = release_version.library_version(ROOT)
        patch_number = 3
        while f"src/java/api/2.10.{patch_number}.txt" in self.old_seals:
            patch_number += 1
        self.next_version = f"2.10.{patch_number}"
        self.manifests = {"Cargo.toml", "Cargo.lock", "examples/rust/Cargo.lock", "pyproject.toml",
                          release_version.GUI_PYTHON, release_version.NPM, release_version.PUBSPEC,
                          release_version.LICENSE_INDEX, *release_version.CARGO_MEMBERS,
                          *release_version.JAVA_POMS, *release_version.FLUTTER_LOCKS}
        for name in self.manifests | self.old_seals | {"tools/release_version.py", "tools/build_clean.py"}:
            dest = self.root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, dest)
        (self.root / release_version.CHANGELOG).write_text(
            "# Changelog\n\n## Next\n\n- Unrelated pending change\n\n"
            f"## v{self.next_version}\n\n- Next release fixture\n\n"
            f"## v{self.version}\n\n- Previous release fixture\n",
            encoding="utf-8",
        )

    def cli(self, *args, success=True):
        env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
        completed = subprocess.run([sys.executable, self.root / "tools/release_version.py", *args],
                                   cwd=self.outside, env=env, text=True, capture_output=True)
        if success:
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertFalse(completed.stderr)
            return completed.stdout.strip()
        self.assertNotEqual(completed.returncode, 0, completed.stdout)
        self.assertNotIn("Traceback", completed.stderr)
        return completed.stderr

    def snapshot(self, *, file_identity=False):
        files = {}
        for path in self.root.rglob("*"):
            name = path.relative_to(self.root).as_posix()
            if path.is_symlink():
                files[name] = ("symlink", os.readlink(path))
            elif path.is_file():
                info = path.stat()
                files[name] = ((path.read_bytes(), info.st_ino, info.st_mtime_ns, info.st_mode)
                               if file_identity else path.read_bytes())
        return files

    def test_bump_preserves_other_bytes_and_previous_seals(self):
        self.assertEqual(self.cli("check"), self.version)
        pin, next_pin = self.version.encode(), self.next_version.encode()
        # Keep a real nested version in one POM that matches the old release by coincidence.
        example = self.root / "examples/java/pom.xml"
        original = example.read_bytes()
        example.write_bytes(original.replace(b"</project>", b"  <profiles><profile><id>version-decoy</id>"
                                            b"<properties><version>" + pin + b"</version></properties>"
                                            b"</profile></profiles>\n</project>"))
        prior = self.snapshot()
        self.assertEqual(self.cli("set", self.next_version), self.next_version)
        self.assertEqual(self.cli("check"), self.next_version)
        changed = self.snapshot()
        expected = dict(prior)
        for name in ("Cargo.toml", "pyproject.toml", release_version.GUI_PYTHON):
            expected[name] = prior[name].replace(b'\"' + pin + b'\"', b'\"' + next_pin + b'\"', 1)
        name = release_version.GUI_PYTHON
        expected[name] = expected[name].replace(b'barry-scanner==' + pin + b'\"', b'barry-scanner==' + next_pin + b'\"', 1)
        name = release_version.NPM
        expected[name] = prior[name].replace(b'\"version\": \"' + pin + b'\"', b'\"version\": \"' + next_pin + b'\"', 1)
        name = release_version.PUBSPEC
        expected[name] = prior[name].replace(b'version: ' + pin + b'\n', b'version: ' + next_pin + b'\n', 1)
        for name, packages in (("Cargo.lock", b"barry|barry-consumer|barry-wasm"), ("examples/rust/Cargo.lock", b"barry")):
            expected[name] = re.sub(rb'(\[\[package\]\]\nname = "(?:' + packages + rb')"\nversion = ")' + re.escape(pin) + b'"',
                                    rb'\g<1>' + next_pin + b'"', prior[name])
        for name in release_version.JAVA_POMS:
            expected[name] = prior[name].replace(b"<version>" + pin + b"</version>", b"<version>" + next_pin + b"</version>", 1)
        for name in release_version.FLUTTER_LOCKS:
            expected[name] = re.sub(rb'(\n  barry:\n(?:(?:    [^\n]*)\n)*?    version: ")' + re.escape(pin) + b'"',
                                    rb'\g<1>' + next_pin + b'"', prior[name])
        previous_seal = release_version._seal_path(self.version)
        new_seal = f"src/java/api/{self.next_version}.txt"
        expected[new_seal] = prior[previous_seal].replace(b":barry-all:" + pin + b"\n", b":barry-all:" + next_pin + b"\n", 1)
        index_name = release_version.LICENSE_INDEX
        prior_metadata = json.loads(prior[index_name])["entries"][previous_seal]
        new_index = json.loads(changed[index_name])
        self.assertEqual(new_index["entries"].pop(new_seal), prior_metadata)
        self.assertEqual(new_index, json.loads(prior[index_name]))
        # Removing just the new license entry restores the index bytes, not merely the parse tree.
        entry = rb',\n    "' + re.escape(new_seal.encode()) + rb'": \{[\s\S]*?\n    \}'
        changed[index_name] = re.sub(entry, b"", changed[index_name], count=1)
        self.assertEqual(changed, expected)
        with patch.object(rust_build_proof, "ROOT", self.root):
            python_roles = rust_build_proof.artifact_roles("python")
            android_roles = rust_build_proof.artifact_roles("android")
        self.assertEqual(python_roles["python_wheel_macos-arm64"],
                         f"python/barry_scanner-{self.next_version}-py3-none-macosx_11_0_arm64.whl")
        self.assertEqual(python_roles["python_sdist"], f"python/barry_scanner-{self.next_version}.tar.gz")
        self.assertEqual(android_roles["android_aar"], f"android/barry-{self.next_version}.aar")
        stamped = self.snapshot(file_identity=True)
        self.assertEqual(self.cli("set", self.next_version), self.next_version)
        self.assertEqual(self.snapshot(file_identity=True), stamped)

    def test_same_version_set_uses_headings_outside_fences(self):
        changelog = self.root / release_version.CHANGELOG
        changelog.write_bytes(
            ("# Changelog\r\n### Examples\r\n ## Indented heading\r\n"
             "See ## v0.0.0 in the example.\r\n"
             "````markdown\r\n```\r\n## Short fence\r\n"
             "````` not a close\r\n## Trailing text\r\n````` \t\r\n"
             "~~~markdown\r\n`````\r\n## Wrong fence character\r\n~~~\r\n"
             f"##\t Next \t\r\n\r\n## \tv{self.version}\t \r\n").encode()
        )
        prior = self.snapshot(file_identity=True)
        self.assertEqual(self.cli("set", self.version), self.version)
        self.assertEqual(self.snapshot(file_identity=True), prior)
        self.assertFalse((self.root / "build").exists())

    def test_invalid_changelogs_never_write(self):
        changelog = self.root / release_version.CHANGELOG
        target, older = f"## v{self.next_version}\n", f"## v{self.version}\n"
        cases = (
            ("missing", None, "missing release input"),
            ("empty", b"", target.strip()),
            ("older first", f"## Next\n{older}{target}".encode(), target.strip()),
            ("no v prefix", f"## Next\n## {self.next_version}\n".encode(), target.strip()),
            ("fenced example", f"## Next\n```md\n{target}```\n{older}".encode(), target.strip()),
            ("no release heading", f"## Next\n### v{self.next_version}\n".encode(), target.strip()),
            ("no Next heading", target.encode(), target.strip()),
            ("invalid UTF-8", b"\xff", "expected UTF-8"),
        )
        for name, contents, diagnostic in cases:
            with self.subTest(case=name):
                if contents is None:
                    changelog.unlink()
                else:
                    changelog.write_bytes(contents)
                prior = self.snapshot(file_identity=True)
                for requested in (self.next_version, self.version) if name == "missing" else (self.next_version,):
                    message = self.cli("set", requested, success=False)
                    self.assertIn(release_version.CHANGELOG, message)
                    self.assertIn(diagnostic, message)
                self.assertEqual(self.cli("check"), self.version)
                self.assertEqual(self.snapshot(file_identity=True), prior)
                self.assertFalse((self.root / "build").exists())
                self.assertFalse((self.root / "dist").exists())

    def test_changelog_must_be_a_regular_non_symlinked_file(self):
        changelog = self.root / release_version.CHANGELOG
        foreign = self.outside / release_version.CHANGELOG
        contents = changelog.read_bytes()
        changelog.rename(foreign)
        changelog.symlink_to(foreign)
        for diagnostic in ("non-symlinked", "regular"):
            with self.subTest(diagnostic=diagnostic):
                if diagnostic == "regular":
                    changelog.unlink()
                    changelog.mkdir()
                prior = self.snapshot(file_identity=True)
                message = self.cli("set", self.next_version, success=False)
                self.assertIn(release_version.CHANGELOG, message)
                self.assertIn(f"expected a {diagnostic} release input", message)
                self.assertEqual(self.snapshot(file_identity=True), prior)
                self.assertEqual(foreign.read_bytes(), contents)
                self.assertFalse((self.root / "build").exists())

    def test_changelog_edit_after_plan_prevents_staging(self):
        _, old, replacements = release_version._plan(self.root, self.next_version)
        changelog = self.root / release_version.CHANGELOG
        with changelog.open("ab") as stream:
            stream.write(b"\n- Maintainer edit after planning\n")
        prior = self.snapshot(file_identity=True)
        with patch.object(release_version, "_temporary", side_effect=AssertionError("staging before input recheck")):
            with self.assertRaisesRegex(ValueError, r"^CHANGELOG\.md: release input changed during update$"):
                release_version._replace(self.root, old, replacements)
        self.assertEqual(self.snapshot(file_identity=True), prior)

    def test_invalid_versions_never_write(self):
        prior = self.snapshot(file_identity=True)
        for version in ("1.2", "01.2.3", "1.2.3-rc.1", "1.2.3+5", "v1.2.3", "１.2.3", "1.2147483648.0"):
            with self.subTest(version=version):
                self.assertIn("major.minor.patch", self.cli("set", version, success=False))
                self.assertEqual(self.snapshot(file_identity=True), prior)
                self.assertFalse((self.root / "dist").exists())

    def test_narrow_preflight_rejects_drift_before_tool_access(self):
        npm = self.root / release_version.NPM
        npm.write_text(npm.read_text().replace(f'"version": "{self.version}"', f'"version": "{self.next_version}"'))
        prior = self.snapshot(file_identity=True)
        for args in (("check",), ("set", self.next_version)):
            message = self.cli(*args, success=False)
            self.assertIn("src/wasm/package.json: version", message)
            self.assertIn(f"expected {self.version!r}", message)
        spec = importlib.util.spec_from_file_location("barry_build_release_test", ROOT / "tools/build.py")
        build = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(build)
        with patch.object(build, "ROOT", self.root), \
                patch.object(build.proof, "host_triple", side_effect=AssertionError("tool access before version check")):
            with self.assertRaisesRegex(ValueError, r"src/wasm/package\.json: version.*" + re.escape(self.version)):
                build.Build(self.root / "build/releases/drift").preflight(("python",))
        self.assertEqual(self.snapshot(file_identity=True), prior)

    def test_rejects_duplicate_local_package_and_conflicting_seal(self):
        lock = self.root / "Cargo.lock"
        old_lock = lock.read_bytes()
        lock.write_bytes(old_lock + f'\n[[package]]\nname = "barry"\nversion = "{self.version}"\n'.encode())
        duplicate = self.snapshot(file_identity=True)
        self.assertIn("Cargo.lock: package.barry.version", self.cli("set", self.next_version, success=False))
        self.assertEqual(self.snapshot(file_identity=True), duplicate)
        lock.write_bytes(old_lock)
        conflict = self.root / f"src/java/api/{self.next_version}.txt"
        conflict.write_bytes(b"a separately reviewed future contract")
        conflicting = self.snapshot(file_identity=True)
        self.assertIn("refusing to overwrite", self.cli("set", self.next_version, success=False))
        self.assertEqual(self.snapshot(file_identity=True), conflicting)

    def test_rejects_symlink_even_when_projection_bytes_match(self):
        npm = self.root / release_version.NPM
        foreign = self.outside / "package.json"
        npm.rename(foreign)
        npm.symlink_to(foreign)
        before = self.snapshot(file_identity=True)
        message = self.cli("set", self.next_version, success=False)
        self.assertIn("src/wasm/package.json", message)
        self.assertIn("non-symlinked", message)
        self.assertEqual(self.snapshot(file_identity=True), before)
        self.assertEqual(json.loads(foreign.read_bytes())["version"], self.version)

    def test_cooperating_build_lock_and_rollback_on_replacement_failure(self):
        before = self.snapshot()
        with build_clean.build_lock(self.root, "test build"):
            self.assertIn("another build or clean owns", self.cli("set", self.next_version, success=False))
        self.assertEqual(self.snapshot(), before)
        real_replace = Path.replace
        failed = False

        def replace(path, target):
            nonlocal failed
            if target == self.root / "pyproject.toml" and not failed:
                # This failure occurs after several actual replacements, including Cargo.lock.
                self.assertIn(f'"{self.next_version}"'.encode(), (self.root / "Cargo.lock").read_bytes())
                failed = True
                raise OSError("test replacement failure")
            return real_replace(path, target)

        stderr = StringIO()
        with patch.object(release_version, "ROOT", self.root), \
                patch.object(sys, "argv", ["release_version", "set", self.next_version]), \
                patch.object(Path, "replace", replace), redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as error:
                release_version.main()
        self.assertEqual(error.exception.code, 1)
        self.assertIn("test replacement failure", stderr.getvalue())
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.cli("check"), self.version)


if __name__ == "__main__":
    unittest.main()
