# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Exercise release membership independently of Git ignores or packaging tools."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import check_release


class PublicSourceBoundaryTests(unittest.TestCase):
    """Local Android/Git metadata must not weaken maintained-source licensing."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        # These tests isolate the real walk/classifier from whole-package notices.
        # Actual maintained-tree, exported-tree and sdist audits remain separate.
        self.enterContext(mock.patch.object(check_release, "ROOT", self.root))
        self.enterContext(mock.patch.object(check_release, "license_index", return_value={}))
        self.enterContext(mock.patch.object(check_release, "audit_notices"))

    def write_member(self, relative, content=b"unlicensed generated cache metadata\n"):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def test_android_cache_members_are_excluded(self):
        for base in ("examples/android", "examples/android/app"):
            for cache in (".cxx", ".externalNativeBuild"):
                self.write_member(f"{base}/{cache}/debug/hash_key.txt")
        self.assertEqual([], check_release.audit())

    def test_android_host_helpers_export_without_local_runtime_or_receipts(self):
        header = (f"# {check_release.SENTENCE}\n# SPDX-License-Identifier: MIT\n"
                  f"# {check_release.COPYRIGHT}\n").encode()
        self.write_member("tools/android_host.py", header)
        for relative in (".tools/android-x86-runtime/lib/libc.so.6", ".tools/native/provisioned.json",
                         ".tools/browser-runtime/receipt.json"):
            self.write_member(relative)
        self.assertEqual(["tools/android_host.py"], [member.relative for member in check_release.audit()])

    def test_identical_unlicensed_members_in_maintained_source_fail(self):
        content = b"unlicensed generated cache metadata\n"
        for cache in (".cxx", ".externalNativeBuild"):
            self.write_member(f"examples/android/app/{cache}/debug/hash_key.txt", content)
        for base in ("examples/android", "examples/android/app",
                     "src/python", "src/python/src/barry", "tools"):
            with self.subTest(base=base):
                path = self.write_member(f"{base}/hash_key.txt", content)
                with self.assertRaisesRegex(check_release.ReleaseError, "unclassified export entry"):
                    check_release.audit()
                path.unlink()

    def test_checkout_store_badge_is_audited_but_not_exported(self):
        relative = "assets/app-store.svg"
        content = b'<svg xmlns="http://www.w3.org/2000/svg"/>'
        check_release.license_index.return_value[relative] = {
            "sha256": hashlib.sha256(content).hexdigest(),
            "kind": "checkout-marketing-artwork",
        }
        badge = self.write_member(relative, content)
        with tempfile.TemporaryDirectory() as outside:
            destination = Path(outside).resolve() / "source"
            check_release.export(destination, check_release.audit())
            self.assertFalse((destination / relative).exists())
        badge.write_bytes(content + b"\n")
        with self.assertRaisesRegex(check_release.ReleaseError, "hash mismatch"):
            check_release.audit()

    def test_retired_research_is_not_exported(self):
        relative = "tools/prepare_java_fixtures.py"
        header = (f"# {check_release.SENTENCE}\n# SPDX-License-Identifier: MIT\n"
                  f"# {check_release.COPYRIGHT}\n").encode()
        self.write_member(relative, header)
        private = {
            "cnn/models/pointpose.pt": self.write_member("cnn/models/pointpose.pt", b"checkpoint"),
            "tools/developer/barry_developer/training.py": self.write_member(
                "tools/developer/barry_developer/training.py", header),
            "tools/rust_owned_numerical_fixture.rs": self.write_member(
                "tools/rust_owned_numerical_fixture.rs",
                header.replace(b"# ", b"// ")),
        }
        with tempfile.TemporaryDirectory() as outside:
            destination = Path(outside).resolve() / "source"
            check_release.export(destination, check_release.audit())
            self.assertEqual(header, (destination / relative).read_bytes())
            for name, path in private.items():
                with self.subTest(name=name):
                    self.assertFalse((destination / name).exists())
                    self.assertTrue(path.is_file())

    def test_git_directory_and_gitfile_are_excluded(self):
        for base in ("", "examples/android/app/"):
            with self.subTest(base=base, kind="directory"):
                metadata = self.write_member(f"{base}.git/config")
                self.assertEqual([], check_release.audit())
                metadata.unlink()
                metadata.parent.rmdir()
            with self.subTest(base=base, kind="gitfile"):
                gitfile = self.write_member(f"{base}.git", b"gitdir: ../private-metadata\n")
                self.assertEqual([], check_release.audit())
                gitfile.unlink()

    def test_generated_sdist_metadata_does_not_exempt_maintained_configuration(self):
        self.write_member("PKG-INFO", b"Metadata-Version: 2.4\nName: barry-scanner\n")
        setup = self.write_member("setup.cfg", b"[egg_info]\ntag_build = \ntag_date = 0\n\n")
        self.assertEqual([], check_release.audit())
        setup.write_bytes(b"[authored]\nvalue = unknown\n")
        with self.assertRaisesRegex(check_release.ReleaseError, "unclassified export entry"):
            check_release.audit()
        setup.unlink()
        self.write_member("tools/PKG-INFO")
        with self.assertRaisesRegex(check_release.ReleaseError, "unclassified export entry"):
            check_release.audit()

    def test_python_staging_export_is_explicit_confined_and_exclusive(self):
        source = self.write_member("examples/python/scan_image.py",
                                   ("# " + check_release.SENTENCE + "\n"
                                    "# SPDX-License-Identifier: MIT\n"
                                    "# " + check_release.COPYRIGHT + "\n").encode())
        members = check_release.audit()
        destination = self.root / "build/work/release-1/python/source"
        destination.parent.mkdir(parents=True)
        with self.assertRaisesRegex(check_release.ReleaseError, "outside the source tree"):
            check_release.export(destination, members)
        self.assertFalse(destination.exists())
        check_release.export(destination, members, staging=True)
        self.assertEqual(source.read_bytes(), (destination / members[0].relative).read_bytes())
        with self.assertRaisesRegex(check_release.ReleaseError, "already exists"):
            check_release.export(destination, members, staging=True)
        for relative in ("build/source", "build/releases/release-1/work/python/source",
                         "build/work/release-1/python", "build/work/release-1/python/nested/source"):
            with self.subTest(relative=relative):
                invalid = self.root / relative
                invalid.parent.mkdir(parents=True, exist_ok=True)
                with self.assertRaisesRegex(check_release.ReleaseError, "outside the source tree"):
                    check_release.export(invalid, members, staging=True)

    def test_python_staging_export_refuses_changed_audited_source(self):
        source = self.write_member("examples/python/scan_image.py",
                                   ("# " + check_release.SENTENCE + "\n"
                                    "# SPDX-License-Identifier: MIT\n"
                                    "# " + check_release.COPYRIGHT + "\n").encode())
        members = check_release.audit()
        source.write_bytes(source.read_bytes() + b"\n")
        destination = self.root / "build/work/release-1/python/source"
        destination.parent.mkdir(parents=True)
        with self.assertRaisesRegex(check_release.ReleaseError, "changed between audit and export"):
            check_release.export(destination, members, staging=True)
        self.assertFalse(destination.exists())

    def test_python_staging_export_rejects_parent_symlink_escape(self):
        destination = self.root / "build/work/release-1/python/source"
        destination.parent.parent.mkdir(parents=True)
        with tempfile.TemporaryDirectory() as outside:
            destination.parent.symlink_to(outside, target_is_directory=True)
            with self.assertRaisesRegex(check_release.ReleaseError, "must stay inside"):
                check_release.export(destination, [], staging=True)
            self.assertFalse((Path(outside) / "source").exists())

    def test_python_staging_export_rejects_alias_to_another_work_lane(self):
        intended = self.root / "build/work/release-1/python"
        actual = self.root / "build/work/release-2/python"
        intended.parent.mkdir(parents=True)
        actual.mkdir(parents=True)
        intended.symlink_to(actual, target_is_directory=True)
        with self.assertRaisesRegex(check_release.ReleaseError, "symlink"):
            check_release.export(intended / "source", [], staging=True)
        self.assertFalse((actual / "source").exists())

    def test_nested_example_and_tooling_products_are_excluded(self):
        for base in ("examples/c", "examples/cpp", "examples/rust", "examples/ios",
                     "tools/consumers/rust", "tools/consumers/java", "tools/consumers/android/app"):
            for generated in ("build", "target", ".cache", "DerivedData", "xcuserdata"):
                self.write_member(f"{base}/{generated}/nested/generated.json")
        self.assertEqual([], check_release.audit())

    def test_browser_recipe_is_exported_without_local_receipt(self):
        recipe = self.write_member("tools/browser_runtime_pins.json", json.dumps({
            "schema_version": 3,
            "playwright": "1.64.1",
            "engines": {
                "chromium": {"revision": "1248", "version": "156.0.8078.4"},
                "firefox": {"revision": "1555", "version": "157.0"},
                "webkit": {"revision": "2370", "version": "27.2"},
            },
        }).encode())
        receipt = self.write_member(".tools/browser-runtime/receipt.json",
                                    b'{"local_only": "recognizable installed host observation"}\n')
        with mock.patch.object(check_release, "license_index",
                               return_value={"tools/browser_runtime_pins.json": {"kind": "configuration"}}):
            members = check_release.audit()
        self.assertEqual(["tools/browser_runtime_pins.json"], [member.relative for member in members])
        with tempfile.TemporaryDirectory() as outside:
            destination = Path(outside).resolve() / "source"
            check_release.export(destination, members)
            self.assertEqual(recipe.read_bytes(), (destination / "tools/browser_runtime_pins.json").read_bytes())
            self.assertFalse((destination / ".tools").exists())
            self.assertNotIn(receipt.read_bytes(), (destination / "tools/browser_runtime_pins.json").read_bytes())

    def test_docker_support_survives_audited_export(self):
        header = ("# " + check_release.SENTENCE + "\n"
                  "# SPDX-License-Identifier: MIT\n"
                  "# " + check_release.COPYRIGHT + "\n")
        contents = {
            "Dockerfile": (check_release.DOCKERFILE_SYNTAX + "\n" + header + "FROM scratch\n").encode(),
            ".dockerignore": (header + "**/.tools\n**/build\n").encode(),
        }
        for name, content in contents.items():
            self.write_member(name, content)
        members = check_release.audit()
        self.assertEqual(sorted(contents), [member.relative for member in members])
        with tempfile.TemporaryDirectory() as outside:
            destination = Path(outside).resolve() / "source"
            check_release.export(destination, members)
            for name, content in contents.items():
                with self.subTest(name=name):
                    self.assertEqual(content, (destination / name).read_bytes())
            with mock.patch.object(check_release, "ROOT", destination):
                self.assertEqual(sorted(contents), [member.relative for member in check_release.audit()])

    def test_docker_support_requires_owned_headers(self):
        mit = "# " + check_release.SENTENCE + "\n"
        spdx = "# SPDX-License-Identifier: MIT\n"
        copyright_notice = "# " + check_release.COPYRIGHT + "\n"
        header = mit + spdx + copyright_notice
        syntax = check_release.DOCKERFILE_SYNTAX + "\n"
        for name, prefix, body in (("Dockerfile", syntax, "FROM scratch\n"),
                                   (".dockerignore", "", "**/build\n")):
            variants = {
                "unlicensed": prefix + body,
                "missing MIT": prefix + spdx + copyright_notice + body,
                "wrong MIT": prefix + "# MIT License\n" + spdx + copyright_notice + body,
                "missing SPDX": prefix + mit + copyright_notice + body,
                "missing copyright": prefix + mit + spdx + body,
                "misplaced legal comments": prefix + "\n" + header + body,
                "statement before legal comments": prefix + body + header,
                "leading shebang": "#!/bin/sh\n" + prefix + header + body,
            }
            for variant, content in variants.items():
                with self.subTest(name=name, variant=variant):
                    path = self.write_member(name, content.encode())
                    with self.assertRaises(check_release.ReleaseError):
                        check_release.audit()
                    path.unlink()
        changed_digest = check_release.DOCKERFILE_SYNTAX[:-1] + (
            "0" if check_release.DOCKERFILE_SYNTAX[-1] != "0" else "1")
        docker_variants = {
            "missing directive": header + "FROM scratch\n",
            "misplaced directive": header + syntax + "FROM scratch\n",
            "duplicate leading directive": syntax + syntax + header + "FROM scratch\n",
            "duplicate later directive": syntax + header + syntax + "FROM scratch\n",
            "alternate directive": "# syntax=docker/dockerfile:1\n" + header + "FROM scratch\n",
            "changed digest": changed_digest + "\n" + header + "FROM scratch\n",
            "other leading directive": "# escape=`\n" + syntax + header + "FROM scratch\n",
        }
        for variant, content in docker_variants.items():
            with self.subTest(name="Dockerfile", variant=variant):
                path = self.write_member("Dockerfile", content.encode())
                with self.assertRaises(check_release.ReleaseError):
                    check_release.audit()
                path.unlink()
        for name in (".dockerignore", "tools/source.py"):
            with self.subTest(name=name, variant="Docker-only directive exemption"):
                path = self.write_member(name, (syntax + header).encode())
                with self.assertRaisesRegex(check_release.ReleaseError, "missing exact first MIT comment"):
                    check_release.audit()
                path.unlink()

    def test_unrelated_extensionless_root_remains_rejected(self):
        content = ("# " + check_release.SENTENCE + "\n"
                   "# SPDX-License-Identifier: MIT\n"
                   "# " + check_release.COPYRIGHT + "\n").encode()
        for name in ("Containerfile", "Makefile", "maintained-tool",
                     "tools/Dockerfile", "tools/.dockerignore"):
            with self.subTest(name=name):
                path = self.write_member(name, content)
                with self.assertRaisesRegex(check_release.ReleaseError, "unclassified export entry"):
                    check_release.audit()
                path.unlink()

    def test_source_state_rejects_changed_source_bytes(self):
        content = ("# " + check_release.SENTENCE + "\n"
                   "# SPDX-License-Identifier: MIT\n"
                   "# " + check_release.COPYRIGHT + "\nvalue = 1\n").encode()
        source = self.write_member("tools/source.py", content)
        source.chmod(0o644)
        expected = check_release.source_state()
        self.assertEqual({"tools/source.py": {
            "sha256": hashlib.sha256(content).hexdigest(), "size": len(content), "mode": 0o644,
        }}, expected)
        for changed in (content.replace(b"value = 1", b"value = 2"), content + b"\n"):
            with self.subTest(size=len(changed)):
                source.write_bytes(changed)
                with self.assertRaises(check_release.ReleaseError) as error:
                    check_release.verify_source_state(expected)
                self.assertEqual("source changed during build preparation/execution: tools/source.py",
                                 str(error.exception))
        source.write_bytes(b"missing required source header\n")
        with self.assertRaisesRegex(check_release.ReleaseError,
                                    "source changed during build preparation/execution: .*tools/source.py"):
            check_release.verify_source_state(expected)

    def test_source_state_rejects_added_and_deleted_sources_in_sorted_order(self):
        content = ("# " + check_release.SENTENCE + "\n"
                   "# SPDX-License-Identifier: MIT\n"
                   "# " + check_release.COPYRIGHT + "\n").encode()
        deleted = self.write_member("tools/z_deleted.py", content)
        expected = check_release.source_state()
        deleted.unlink()
        self.write_member("tools/a_added.py", content)
        with self.assertRaises(check_release.ReleaseError) as error:
            check_release.verify_source_state(expected)
        self.assertEqual("source changed during build preparation/execution: "
                         "tools/a_added.py, tools/z_deleted.py", str(error.exception))

    def test_source_state_rejects_executable_mode_changes(self):
        source = self.write_member("tools/source.py",
                                   ("# " + check_release.SENTENCE + "\n"
                                    "# SPDX-License-Identifier: MIT\n"
                                    "# " + check_release.COPYRIGHT + "\n").encode())
        source.chmod(0o644)
        expected = check_release.source_state()
        source.chmod(0o755)
        with self.assertRaises(check_release.ReleaseError) as error:
            check_release.verify_source_state(expected)
        self.assertEqual("source changed during build preparation/execution: tools/source.py",
                         str(error.exception))

    def test_source_state_ignores_local_receipts_outputs_and_timestamps(self):
        source = self.write_member("tools/source.py",
                                   ("# " + check_release.SENTENCE + "\n"
                                    "# SPDX-License-Identifier: MIT\n"
                                    "# " + check_release.COPYRIGHT + "\n").encode())
        receipt = self.write_member(".tools/browser-runtime/receipt.json", b"old local observation\n")
        output = self.write_member("build/test-runs/result.json", b"old generated output\n")
        expected = check_release.source_state()
        source.touch()
        receipt.write_bytes(b"replacement installed host observation\n")
        output.unlink()
        self.write_member("dist/new-product.bin", b"new generated product\n")
        check_release.verify_source_state(expected)
        self.assertEqual(expected, check_release.source_state())


class ThirdPartySourceBoundaryTests(unittest.TestCase):
    """A pinned upstream header is not a general third-party code exemption."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.enterContext(mock.patch.object(check_release, "ROOT", self.root))
        # Small synthetic upstream bytes isolate the boundary from codec contents.
        self.content = b"/* Upstream copyright and license retained. */\nvoid decode(void);\n"
        self.digest = hashlib.sha256(self.content).hexdigest()
        self.enterContext(mock.patch.object(check_release, "THIRD_PARTY_SOURCE_SHA256", self.digest))
        self.name = check_release.THIRD_PARTY_SOURCE
        self.path = self.root / self.name
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(self.content)
        self.entry = {
            "license": "MIT OR Unlicense", "kind": "third-party-source",
            "sha256": self.digest,
            "notice": [self.name, "THIRD-PARTY-NOTICES.md"],
            "provenance": "Unmodified pinned upstream source; original embedded notices retained.",
        }

    def load_index(self, name=None, entry=None):
        (self.root / "LICENSE-ASSETS.json").write_text(
            json.dumps({"schema_version": 1, "entries": {
                name if name is not None else self.name:
                entry if entry is not None else self.entry,
            }}), encoding="utf-8")
        return check_release.license_index()

    def test_exact_indexed_source_accepts_retained_upstream_header(self):
        member = check_release.audit_file(self.path, self.name, self.load_index())
        self.assertEqual(self.digest, member.sha256)
        self.assertEqual(self.content, self.path.read_bytes())

    def test_changed_source_and_reindexed_replacement_are_rejected(self):
        entries = self.load_index()
        self.path.write_bytes(self.content + b"void replacement(void);\n")
        with self.assertRaisesRegex(check_release.ReleaseError, "hash mismatch"):
            check_release.audit_file(self.path, self.name, entries)
        replacement = dict(self.entry, sha256=hashlib.sha256(self.path.read_bytes()).hexdigest())
        with self.assertRaisesRegex(check_release.ReleaseError, "exact approved"):
            self.load_index(entry=replacement)

    def test_unindexed_or_wrong_kind_cannot_bypass_owned_header(self):
        for entries in ({}, {self.name: dict(self.entry, kind="metadata")}):
            with self.subTest(entries=entries):
                with self.assertRaisesRegex(check_release.ReleaseError, "exact indexed third-party-source"):
                    check_release.audit_file(self.path, self.name, entries)

    def test_exception_is_not_transferable_to_another_path(self):
        with self.assertRaisesRegex(check_release.ReleaseError, "exact approved"):
            self.load_index(name="examples/common/another.h")

    def test_index_requires_approved_grant_digest_provenance_and_notices(self):
        for key in ("license", "kind", "sha256", "provenance", "notice"):
            entry = dict(self.entry)
            del entry[key]
            with self.subTest(missing=key):
                with self.assertRaises(check_release.ReleaseError):
                    self.load_index(entry=entry)
        for changes in ({"license": "MIT"}, {"notice": ["THIRD-PARTY-NOTICES.md"]},
                        {"provenance": ["not a provenance string"]}):
            with self.subTest(changes=changes):
                with self.assertRaises(check_release.ReleaseError):
                    self.load_index(entry=dict(self.entry, **changes))

    def test_third_party_source_retains_credential_and_proprietary_scanning(self):
        entries = self.load_index()
        cases = ((b"ghp" + b"_" + b"a" * 36, "possible credential"),
                 (b"Dynam" + b"soft proprietary", "possible proprietary"))
        for marker, diagnostic in cases:
            with self.subTest(diagnostic=diagnostic):
                self.path.write_bytes(self.content + marker)
                with self.assertRaisesRegex(check_release.ReleaseError, diagnostic):
                    check_release.audit_file(self.path, self.name, entries)



if __name__ == "__main__":
    unittest.main()
