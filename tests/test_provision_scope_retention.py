# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Smaller provisioning scopes retain only still-authenticated native evidence."""
from copy import deepcopy
from contextlib import ExitStack
import ctypes
import errno
import hashlib
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import llvm_lipo
import provision_native as provision
import rust_build_proof as proof


class PythonProducerTests(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory(prefix="Barry's $HOME ; space "))
        self.root = Path(temporary).resolve()

    def test_linux_linkers_preserve_interpreter_tool_and_argument_boundaries(self):
        import native_tools

        tools = object.__new__(native_tools.HostTools)
        tools.definitions, tools.linkers = native_tools.targets(), {}
        interpreter = self.root / "env '$(exit 1)'/bin/python"
        interpreter.parent.mkdir(parents=True)
        interpreter.symlink_to(sys.executable)
        (self.root / "tools").mkdir()
        shutil.copyfile(proof.ROOT / "tools/zig_link.py", self.root / "tools/zig_link.py")
        work = self.root / "work $PWD ; 'foo'"
        work.mkdir()
        tools.zig = self.root / "compiler with spaces"
        tools.zig.symlink_to(sys.executable)
        builder = SimpleNamespace(environment=lambda channel, lane: {"PATH": os.defpath})
        with patch.object(native_tools, "ROOT", self.root), patch.object(sys, "executable", str(interpreter)):
            env = tools.environment(builder, work, "linux-x86_64")

        args = ["a b", "$HOME", "quote's", '"; echo injected', "$(pwd)", "", "*"]
        run = subprocess.run([env["CARGO_ZIGBUILD_ZIG_PATH"], "-c",
                              "import json,sys; print(json.dumps(sys.argv[1:]))", *args],
                             env=env, cwd=self.root, capture_output=True, check=True, timeout=10)
        self.assertEqual(json.loads(run.stdout), args)
        cache = work / "zigbuild-cache/cargo-zigbuild/0.20.1"
        cache.mkdir(parents=True)
        wrapper = cache / "zigcc-x86_64-unknown-linux-gnu.2.17-f1.sh"
        wrapper.write_text('#!/bin/sh\nprintf "%s\\000" "$@"\nexit 17\n')
        wrapper.chmod(0o755)
        env["CC_x86_64_unknown_linux_gnu"] = str(wrapper)
        run = subprocess.run([env["CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER"], *args],
                             env=env, cwd=self.root, capture_output=True, timeout=10)
        self.assertEqual(run.returncode, 17, run.stderr)
        self.assertEqual(run.stdout.split(b"\0"), [*(os.fsencode(s) for s in args), b""])

    def test_fresh_linux_setup_requires_real_exclusive_publication_before_acquisition(self):
        import android_ndk

        prefix = self.root / ".tools/native"
        self.enterContext(patch.object(provision, "PREFIX", prefix))
        self.enterContext(patch.object(sys, "prefix", str(self.root / ".venv")))
        self.enterContext(patch.object(provision, "host_key", return_value="linux-x86_64"))
        self.enterContext(patch("platform.system", return_value="Linux"))
        self.enterContext(patch.dict(os.environ, {"BARRY_ZIG": "", "BARRY_CARGO_ZIGBUILD": ""}))
        self.enterContext(patch.object(provision, "provision_rust", side_effect=AssertionError("early acquisition")))
        for scope in ("rust-host-only", "python"):
            for code in (None, errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP):
                def unsupported(*args):
                    ctypes.set_errno(code)
                    return -1

                libc = object() if code is None else SimpleNamespace(renameat2=unsupported)
                with (self.subTest(scope=scope, code=code),
                      patch.object(android_ndk.ctypes, "CDLL", return_value=libc),
                      patch.object(sys, "argv", ["provision_native.py", "--scope", scope]),
                      self.assertRaisesRegex(ValueError, "Linux.*renameat2.*RENAME_NOREPLACE")):
                    provision.main()
                self.assertEqual(list(self.root.iterdir()), [])

    def test_installed_scope_needs_no_rename_and_collision_preserves_both_names(self):
        import android_ndk

        args = SimpleNamespace(scope="rust-host-only", record=True, install_tools=False, rust_std=False,
                               python=False, browser=False, ndk_archive=None, maven=False)
        with (patch.object(provision, "host_key", return_value="linux-x86_64"),
              patch.object(provision, "PREFIX", self.root / "cache"),
              patch.object(android_ndk, "check_exclusive_install", side_effect=AssertionError("unnecessary probe"))):
            self.assertEqual(provision.preflight(args.scope, args, {}), (("linux-x86_64",), None))

        staged = self.root / "staged"
        current = self.root / "current"
        staged.write_bytes(b"fresh")
        current.write_bytes(b"installed")
        with self.assertRaisesRegex(ValueError, "conflicting setup destination"):
            android_ndk.publish_exclusive(staged, current)
        self.assertEqual((staged.read_bytes(), current.read_bytes()), (b"fresh", b"installed"))


class ProvisionScopeRetentionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.members = {}
        for name in ("llvm-lipo", "source-evidence.json", "LLVM-LICENSE", "compiler-notice",
                     "darwin-header.h", "libLLVM.so"):
            member = self.root / name
            member.write_text(name + " owned fixture bytes")
            self.members[name] = member
        alias = self.root / "llvm-lipo-24"
        alias.symlink_to("llvm-lipo")
        self.members[alias.name] = alias
        self.document = self.root / llvm_lipo.DOCUMENT
        self.document.parent.mkdir(parents=True)
        self.files = llvm_lipo.file_inventory(self.members.values())
        binary, evidence, notice, general, declaration, dependency = map(str, list(self.members.values())[:6])
        custody = {
            "schema_version": 1, "version": "24.2.3", "version_output": "LLVM version 24.2.3\n",
            "selection_path": str(alias), "resolved_path": binary,
            "aliases": {name: self.files[name] for name in (str(alias), binary)},
            "producer_host": "darwin-arm64", "architecture": "arm64", "origin": "explicit",
            "source_url": "https://example.invalid/llvm-source", "packages": [],
            "dependencies": {dependency: self.files[dependency]},
            "metadata": {evidence: self.files[evidence]}, "notices": {notice: self.files[notice]},
        }
        self.document.write_bytes(llvm_lipo.document_bytes(custody))
        packaging = llvm_lipo.packaging(custody)
        self.files[llvm_lipo.DOCUMENT] = packaging["provenance"]
        ios = {str(path): self.files[str(path)] for path in llvm_lipo.projected_files(custody)}
        ios[llvm_lipo.DOCUMENT] = self.files[llvm_lipo.DOCUMENT]
        self.previous = {
            "files": deepcopy(self.files), "notices": [general], "versions": {"llvm-lipo": "24.2.3"},
            "targets": {"ios-device-arm64": ios},
            "darwin_declarations": {declaration: self.files[declaration]},
            "packaging_source": packaging,
        }

    def current(self, *extra):
        files = llvm_lipo.file_inventory(path for path in (*self.members.values(), *extra)
                                        if path.is_file() or path.is_symlink())
        if self.document.is_file():
            files[llvm_lipo.DOCUMENT] = proof.facts(self.document)
        return files

    def test_python_addition_preserves_existing_exact_native_scope(self):
        package = self.root / "python-build.py"
        package.write_text("new unrelated Python packaging tool")
        current = self.current(package)
        retained = provision.retained_scope(self.previous, current)
        self.assertEqual(self.previous["targets"], retained["targets"])
        self.assertEqual(self.previous["packaging_source"], retained["packaging_source"])
        self.assertEqual(self.previous["notices"], retained["notices"])
        self.assertEqual(self.previous["darwin_declarations"], retained["darwin_declarations"])

    def test_absolute_notice_paths_match_project_relative_file_inventory(self):
        current = self.current()
        for name in ("compiler-notice", "darwin-header.h"):
            current[name] = current.pop(str(self.members[name]))
        previous = deepcopy(self.previous)
        previous["files"] = current
        previous["darwin_declarations"] = {"darwin-header.h": current["darwin-header.h"]}
        with patch.object(provision, "ROOT", self.root):
            retained = provision.retained_scope(previous, current)
        self.assertEqual(previous["notices"], retained["notices"])
        self.assertEqual(previous["packaging_source"], retained["packaging_source"])

        self.assertEqual(previous["darwin_declarations"], retained["darwin_declarations"])

    def test_changed_or_missing_lipo_cannot_keep_its_old_scope_or_provenance(self):
        binary = self.members["llvm-lipo"]
        for content in (b"changed binary", None):
            with self.subTest(content=content):
                if content is None:
                    binary.unlink()
                else:
                    binary.write_bytes(content)
                current = self.current()
                retained = provision.retained_scope(self.previous, current)
                self.assertEqual({}, retained["targets"])
                self.assertIsNone(retained["packaging_source"])
                self.assertEqual(self.previous["notices"], retained["notices"])

    def test_dependency_alias_document_and_notice_drift_drop_ios_not_unrelated_scope(self):
        previous = deepcopy(self.previous)
        other = str(self.members["darwin-header.h"])
        previous["targets"]["macos-arm64"] = {other: self.files[other]}
        for member in (self.document, *(self.members[name] for name in
                       ("source-evidence.json", "LLVM-LICENSE", "libLLVM.so", "llvm-lipo-24"))):
            with self.subTest(path=member):
                if member.is_symlink():
                    original = os.readlink(member)
                    member.unlink()
                    member.symlink_to("libLLVM.so")
                else:
                    original = member.read_bytes()
                    member.write_bytes(b"replacement")
                retained = provision.retained_scope(previous, self.current())
                self.assertIsNone(retained["packaging_source"])
                self.assertEqual({"macos-arm64": previous["targets"]["macos-arm64"]}, retained["targets"])
                self.assertEqual(previous["notices"], retained["notices"])
                if member.is_symlink():
                    member.unlink()
                    member.symlink_to(original)
                else:
                    member.write_bytes(original)

    def test_android_compatibility_retention_rejects_membership_configuration_and_notice_drift(self):
        from test_native_build import AndroidHostTests

        with AndroidHostTests().compatibility_fixture() as fixture:
            custody = fixture.host.inspect()
            previous = deepcopy(self.previous)
            previous["android_host_execution"] = custody
            previous["files"].update(custody["files"])
            previous["targets"]["android-arm64"] = deepcopy(custody["files"])
            current = deepcopy(previous["files"])
            retained = provision.retained_scope(previous, current)
            self.assertEqual(custody, retained["android_host_execution"])
            self.assertIn("android-arm64", retained["targets"])
            added = fixture.runtime / "added-runtime-member"
            added.write_bytes(b"new unrecorded runtime membership")
            retained = provision.retained_scope(previous, current)
            self.assertIsNone(retained["android_host_execution"])
            self.assertNotIn("android-arm64", retained["targets"])
            self.assertIn("ios-device-arm64", retained["targets"])
            added.unlink()
            for path in (fixture.handler, fixture.notice):
                original = path.read_bytes()
                path.write_bytes(original + b"\ndrift\n")
                retained = provision.retained_scope(previous, current)
                self.assertIsNone(retained["android_host_execution"])
                self.assertNotIn("android-arm64", retained["targets"])
                path.write_bytes(original)
            # A narrower non-Android scope discards unavailable compatibility
            # custody instead of making QEMU a new prerequisite for that scope.
            with patch.object(fixture.host, "inspect", side_effect=ValueError("missing QEMU")):
                retained = provision.retained_scope(previous, current)
            self.assertIsNone(retained["android_host_execution"])
            self.assertIn("ios-device-arm64", retained["targets"])

    def test_narrow_record_preserves_unchanged_android_directory_links(self):
        from test_native_build import AndroidHostTests

        with AndroidHostTests().compatibility_fixture() as fixture, ExitStack() as patches:
            alias = fixture.runtime / "lib"
            alias.symlink_to("lib64", target_is_directory=True)
            custody = fixture.host.inspect()
            prefix = fixture.root / "native-tools"
            prefix.mkdir()
            destination = prefix / "provisioned.json"
            previous = {
                "host": "linux-arm64", "files": custody["files"],
                "targets": {"android-arm64": custody["files"]},
                "android_host_execution": custody,
            }
            destination.write_text(json.dumps(previous))
            (fixture.root / "tools").mkdir()
            (fixture.root / "tools/native-provision.json").write_text("{}")
            patches.enter_context(patch.object(provision, "ROOT", fixture.root))
            patches.enter_context(patch.object(provision, "PREFIX", prefix))
            patches.enter_context(patch.object(provision, "host_pins", return_value={}))
            patches.enter_context(patch.object(proof, "find_java_home", side_effect=AssertionError("unselected JDK lookup")))
            patches.enter_context(patch.dict(os.environ, {"BARRY_NATIVE_TOOL_LOCK": str(destination)}))
            pins = {"declaration_provenance": {}}

            provision.record(pins, "python", ())
            recorded = json.loads(destination.read_text())
            self.assertEqual(custody, recorded["android_host_execution"])
            self.assertEqual(previous["targets"], recorded["targets"])

            alias.unlink()
            alias.symlink_to(".", target_is_directory=True)
            provision.record(pins, "python", ())
            changed = json.loads(destination.read_text())
            self.assertIsNone(changed["android_host_execution"])
            self.assertNotIn("android-arm64", changed["targets"])

    def test_browser_record_inventories_local_receipt_and_retains_only_matching_custody(self):
        import browser_runtime
        from test_native_build import ProvisioningTests

        with ProvisioningTests()._browser_fixture() as fixture, ExitStack() as patches:
            browser_runtime.provision_browser()
            prefix = fixture.root / ".tools/native"
            destination = prefix / "provisioned.json"
            patches.enter_context(patch.object(provision, "ROOT", fixture.root))
            patches.enter_context(patch.object(provision, "PREFIX", prefix))
            patches.enter_context(patch.object(proof, "ROOT", fixture.root))
            patches.enter_context(patch.object(provision, "host_pins", return_value={}))
            patches.enter_context(patch.object(proof, "find_java_home", return_value=None))
            patches.enter_context(patch.dict(os.environ, {"BARRY_NATIVE_TOOL_LOCK": str(destination)}))
            pins = {"declaration_provenance": {}}
            provision.record(pins, "wasm", (), browser=True)
            recorded = json.loads(destination.read_bytes())
            recipe_name = "tools/browser_runtime_pins.json"
            receipt_name = ".tools/browser-runtime/receipt.json"
            for name, member in ((recipe_name, fixture.recipe), (receipt_name, fixture.receipt)):
                self.assertEqual(recorded["files"][name], proof.facts(member))
            original = destination.read_bytes()
            acquisition_count = fixture.run.call_count
            provision.record(pins, "native", ())
            narrower = json.loads(destination.read_bytes())
            for name in (recipe_name, receipt_name):
                self.assertEqual(narrower["files"][name], recorded["files"][name])
            self.assertEqual(fixture.run.call_count, acquisition_count)
            self.assertIn(original, [path.read_bytes() for path in prefix.glob("provisioned-*.json")])

            fixture.receipt.write_bytes(fixture.receipt.read_bytes() + b"\n")
            provision.record(pins, "native", ())
            changed = json.loads(destination.read_bytes())
            self.assertNotIn(receipt_name, changed["files"])
            self.assertEqual(changed["files"][recipe_name], recorded["files"][recipe_name])
            fixture.recipe.unlink()
            provision.record(pins, "native", ())
            self.assertNotIn(recipe_name, json.loads(destination.read_bytes())["files"])


class InstalledToolInventoryTests(unittest.TestCase):
    def test_optional_jdk_source_links_preserve_identity_with_or_without_sources(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            jdk = root / "usr/lib/jvm/java-25-openjdk-amd64"
            library = jdk / "lib"
            library.mkdir(parents=True)
            modules = library / "modules"
            modules.write_bytes(b"installed runtime modules")
            source_link = library / "src.zip"
            source_link.symlink_to("../../openjdk-25/src.zip")
            source_home = jdk.parent / "openjdk-25"
            source_home.mkdir()
            (source_home / "src.zip").symlink_to("lib/src.zip")
            source_archive = source_home / "lib/src.zip"

            for enumerate_files in (provision.installed_files, proof.installed_files):
                with self.subTest(inventory=enumerate_files.__module__, sources=False):
                    inventory = proof.inventory(enumerate_files(jdk), root)
                    self.assertEqual(set(inventory), {
                        str(path.relative_to(root)) for path in (modules, source_link)})
                    link = inventory[str(source_link.relative_to(root))]
                    self.assertEqual(link["type"], "symlink")
                    self.assertEqual(link["target"], "../../openjdk-25/src.zip")

            source_archive.parent.mkdir()
            source_archive.write_bytes(b"optional JDK sources")
            for enumerate_files in (provision.installed_files, proof.installed_files):
                with self.subTest(inventory=enumerate_files.__module__, sources=True):
                    inventory = proof.inventory(enumerate_files(jdk), root)
                    self.assertEqual(inventory[str(source_link.relative_to(root))], link)
                    self.assertEqual(inventory[str(source_archive.relative_to(root))]["sha256"],
                                     hashlib.sha256(b"optional JDK sources").hexdigest())


class PythonInterpreterRuntimeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.launcher = self.root / "bin/python"
        self.launcher.parent.mkdir()
        self.launcher.write_bytes(b"interpreter launcher")
        self.enterContext(patch.object(proof.sys, "executable", str(self.launcher)))
        self.enterContext(patch.object(proof.sys, "base_prefix", str(self.root)))

    def test_framework_runtime_is_bound_not_the_nonexistent_libdir_concatenation(self):
        framework = self.root / "Python"
        framework.write_bytes(b"actual framework runtime")
        configuration = {"PYTHONFRAMEWORK": "Python", "LIBDIR": str(self.root / "lib"),
                         "LDLIBRARY": "Python.framework/Versions/3.14/Python"}
        with patch("sysconfig.get_config_var", side_effect=configuration.get):
            records = proof.inventory(proof.python_interpreter_paths())
            self.assertEqual(proof.facts(framework), records[str(framework)])
            framework.unlink()
            with self.assertRaisesRegex(ValueError, "configured Python runtime library missing"):
                proof.python_interpreter_paths()

    def test_linux_runtime_uses_installed_soname_not_the_development_linker_file(self):
        library = self.root / "lib/libpython3.14.so.1.0"
        library.parent.mkdir()
        library.write_bytes(b"installed shared Python runtime")
        linker_file = library.parent / "libpython3.14.so"
        configuration = {"Py_ENABLE_SHARED": 1, "LIBDIR": str(library.parent),
                         "LDLIBRARY": linker_file.name, "INSTSONAME": library.name}
        with patch("sysconfig.get_config_var", side_effect=configuration.get):
            for development_file in (False, True):
                with self.subTest(development_file=development_file):
                    if development_file:
                        linker_file.write_bytes(b"development linker script, not the runtime")
                    records = proof.inventory(proof.python_interpreter_paths())
                    self.assertEqual(set(records), {str(self.launcher), str(library)})
                    self.assertEqual(records[str(library)]["sha256"],
                                     hashlib.sha256(b"installed shared Python runtime").hexdigest())
            library.unlink()
            with self.assertRaisesRegex(ValueError, "configured Python runtime library missing"):
                proof.python_interpreter_paths()

    def test_shared_runtime_is_required_but_static_interpreter_needs_only_launcher(self):
        library = self.root / "lib/libpython.so"
        library.parent.mkdir()
        library.write_bytes(b"configured shared Python runtime")
        configuration = {"Py_ENABLE_SHARED": 1, "LIBDIR": str(library.parent),
                         "LDLIBRARY": library.name}
        with patch("sysconfig.get_config_var", side_effect=configuration.get):
            self.assertIn(library, proof.python_interpreter_paths())
            library.unlink()
            with self.assertRaisesRegex(ValueError, "configured Python runtime library missing"):
                proof.python_interpreter_paths()
        with patch("sysconfig.get_config_var", return_value=None):
            self.assertEqual((self.launcher,), proof.python_interpreter_paths())


if __name__ == "__main__":
    unittest.main()
