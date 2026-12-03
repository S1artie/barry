# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Binary/receipt behavior with tiny real binary encodings; no compiler execution."""
from contextlib import ExitStack, contextmanager
from copy import deepcopy
import base64
import io
import hashlib
import os
import json
import plistlib
from pathlib import Path
import struct
import sys
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import native_audit as audit
import native_build as native
from native_tools import JNI_PLATFORMS, IOS_SLICES, HostTools, targets
import rust_build_proof as proof
from release_version import library_version
from native_test_fixtures import EXPORTS, macho, elf, pe, ar, coff, coff_imports, create_native_release



class NativeBinaryTests(unittest.TestCase):
    def test_current_header_and_jni10_exports_are_required_by_real_binary_audit(self):
        c_exports = native.required_exports(False)
        required = native.required_exports(True)
        self.assertTrue({"barry_abi_version", "barry_options_contract_version",
                         "barry_supported_symbologies", "barry_clock_now"} <= set(c_exports))
        self.assertNotIn("barry_barcode_pdf417", c_exports)
        self.assertNotIn("barry_barcode_aztec", c_exports)
        self.assertTrue(set(c_exports) <= set(required))
        self.assertIn("Java_de_firehead_barry_internal_NativeBridge_supportedSymbologyMask", required)
        self.assertIn("Java_de_firehead_barry_internal_NativeBridge_optionsContractVersion", required)
        with tempfile.TemporaryDirectory() as temporary:
            binary = Path(temporary) / "libbarry.dylib"
            binary.write_bytes(macho(exports=required))
            audit.inspect(binary, targets()["macos-arm64"], required)
            for missing in required:
                with self.subTest(missing=missing):
                    binary.write_bytes(macho(exports=[name for name in required if name != missing]))
                    with self.assertRaises(ValueError):
                        audit.inspect(binary, targets()["macos-arm64"], required)

    def inspect(self, key, content, **kwargs):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / targets()[key]["output"]
            path.write_bytes(content)
            return audit.inspect(path, targets()[key], EXPORTS if key in JNI_PLATFORMS else EXPORTS[:1], **kwargs)

    def test_real_headers_exports_dependencies_and_no_runtime_claim(self):
        cases = (("macos-arm64", macho()), ("linux-x86_64", elf()), ("windows-x86_64", pe()),
                 ("ios-device-arm64", ar(macho(platform=2, minimum=(13, 0, 0), exports=EXPORTS[:1], kind=1))))
        for key, content in cases:
            with self.subTest(key=key):
                result = self.inspect(key, content)
                self.assertEqual(result["runtime_verification"], "not-executed")
                self.assertTrue(set(EXPORTS if key in JNI_PLATFORMS else EXPORTS[:1]) <= set(result["exports"]))

    def test_wrong_architecture_export_or_external_runtime_is_rejected(self):
        cases = (("macos-arm64", macho("x86_64")), ("linux-arm64", elf()), ("windows-arm64", pe()),
                 ("macos-arm64", macho(exports=())), ("linux-x86_64", elf(dependencies=("libgcc_s.so.1",))),
                 ("windows-x86_64", pe(dependencies=("libunwind.dll",))),
                 ("macos-arm64", macho(dependencies=("@rpath/libjvm.dylib",))))
        for key, content in cases:
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.inspect(key, content)

    def test_os_floor_and_ios_platform_cannot_be_renamed(self):
        cases = (("linux-x86_64", elf(glibc="2.18")), ("macos-arm64", macho(minimum=(12, 0, 0))),
                 ("macos-arm64", macho(minimum=(10, 0, 0))),
                 ("ios-device-arm64", ar(macho(platform=2, minimum=(12, 0, 0), exports=EXPORTS[:1], kind=1))),
                 ("ios-device-arm64", ar(macho(platform=7, minimum=(13, 0, 0), exports=EXPORTS[:1], kind=1))),
                 ("ios-simulator-arm64", ar(macho(platform=2, minimum=(14, 0, 0), exports=EXPORTS[:1], kind=1))))
        for key, content in cases:
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.inspect(key, content)

    def test_legacy_x86_ios_metadata_identifies_only_the_simulator(self):
        obj = macho("x86_64", minimum=(13, 0, 0), exports=EXPORTS[:1], legacy_command=0x25, kind=1)
        result = self.inspect("ios-simulator-x86_64", ar(obj))
        self.assertEqual(result["members"][0]["apple_platform"], 7)
        self.assertEqual(result["members"][0]["apple_version_command"], 0x25)
        cases = (
            ("ios-simulator-arm64", macho(minimum=(14, 0, 0), exports=EXPORTS[:1], legacy_command=0x25, kind=1)),
            ("ios-simulator-x86_64", macho("x86_64", platform=2, minimum=(13, 0, 0), exports=EXPORTS[:1], kind=1)),
            ("ios-simulator-x86_64", macho("x86_64", minimum=(13, 0, 0), exports=EXPORTS[:1], legacy_command=0x24, kind=1)),
        )
        for key, obj in cases:
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.inspect(key, ar(obj))

    def test_android_alignment_and_api_imports_are_inspected(self):
        content = elf("arm64", glibc=None, dependencies=("libc.so",), undefined=("malloc",), android_api=24)
        self.inspect("android-arm64", content, android_symbols={"malloc"})
        for content, symbols in ((content, set()), (elf("arm64", glibc=None, dependencies=("libc.so",), alignment=4096, android_api=24), set())):
            with self.assertRaises(ValueError):
                self.inspect("android-arm64", content, android_symbols=symbols)

    def test_android_optional_weak_imports_preserve_the_api_floor(self):
        options = dict(architecture="arm64", glibc=None, dependencies=("libc.so",), android_api=24)
        with self.assertRaises(ValueError):
            self.inspect("android-arm64", elf(**options, undefined=("getrandom",)), android_symbols=set())
        result = self.inspect("android-arm64", elf(**options, weak_undefined=("getrandom",)), android_symbols=set())
        self.assertEqual(result["weak_undefined"], ["getrandom"])
        with self.assertRaises(ValueError):
            self.inspect("android-arm64", elf(**options, undefined=("malloc",), weak_undefined=("getrandom",)), android_symbols=set())
        with self.assertRaises(ValueError):
            self.inspect("android-arm64", elf(**options, undefined=("getrandom",), weak_undefined=("getrandom",)), android_symbols=set())

    def test_both_android_abis_require_api24_and_page_ended_contained_relro(self):
        for key in ("android-arm64", "android-x86_64"):
            options = dict(architecture=targets()[key]["architecture"], glibc=None,
                           dependencies=("libc.so",), android_api=24)
            result = self.inspect(key, elf(**options), android_symbols={"malloc"})
            self.assertEqual(result["android_api"], 24)
            self.assertTrue(result["relro"])
            for change in ({"android_api": None}, {"android_api": 25}, {"alignment": 4096},
                           {"alignment": 24576}, {"load_address": 1}, {"relro": False},
                           {"relro_end": 32767}, {"relro_end": 49152}, {"relro_end": 0}):
                with self.subTest(key=key, change=change), self.assertRaises(ValueError):
                    self.inspect(key, elf(**{**options, **change}), android_symbols={"malloc"})

    def test_loader_ids_search_paths_and_dynamic_lookup_are_rejected(self):
        self.inspect("macos-arm64", macho(dependencies=("/usr/lib/libSystem.B.dylib",),
                                         undefined=(("malloc", 1),)))
        for options in ({"install_id": None}, {"install_id": "/producer/libbarry.dylib"},
                        {"two_level": False}, {"rpaths": ("/producer/lib",)},
                        {"undefined": (("malloc", 0),)}, {"undefined": (("malloc", 1),)}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.inspect("macos-arm64", macho(**options))
        for options in ({"soname": None}, {"soname": "/producer/libbarry.so"},
                        {"rpaths": ("/producer/lib",)}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.inspect("linux-x86_64", elf(**options))

    def test_static_archives_require_implementation_objects_not_imports_or_bitcode(self):
        exports = native.required_exports(True)
        for key, content in (
                ("linux-x86_64", ar(elf(exports=exports))),
                ("macos-arm64", ar(macho(exports=exports))),
                ("linux-arm64", ar(coff("arm64", exports=exports))),
                ("windows-x86_64", coff_imports(exports=exports)),
                ("linux-x86_64", ar(b"BC\xc0\xde" + bytes(16)))):
            with self.subTest(key=key), tempfile.TemporaryDirectory() as temporary:
                path = Path(temporary) / "libbarry.a"
                path.write_bytes(content)
                with self.assertRaises(ValueError):
                    native.inspect(path, key, static=True)

    def test_coff_system_references_do_not_supply_implementation_exports(self):
        exports = native.required_exports(True)
        for architecture in ("x86_64", "arm64"):
            key = "windows-" + architecture
            implementation = ar(coff(architecture, exports))
            references = coff_imports(architecture, ("ProcessPrng",), dll="bcryptprimitives.dll")[8:]
            with self.subTest(architecture=architecture), tempfile.TemporaryDirectory() as temporary:
                path = Path(temporary) / "barry-static.lib"
                path.write_bytes(implementation + references)
                result = native.inspect(path, key, static=True)
                self.assertEqual(result["dependencies"], ["bcryptprimitives.dll"])
                self.assertEqual(set(result["exports"]), set(exports))
                # A system import cannot fill an absent Barry definition, and
                # dependency references still obey machine and DLL allowlists.
                wrong_machine = "arm64" if architecture == "x86_64" else "x86_64"
                invalid = (
                    ar(coff(architecture, ())) + coff_imports(architecture, exports, dll="bcryptprimitives.dll")[8:],
                    implementation + coff_imports(wrong_machine, ("ProcessPrng",), dll="bcryptprimitives.dll")[8:],
                    implementation + coff_imports(architecture, ("foreign",), dll="unapproved-runtime.dll")[8:],
                )
                for content in invalid:
                    path.write_bytes(content)
                    with self.assertRaises(ValueError):
                        native.inspect(path, key, static=True)

    def test_mixed_archives_and_malformed_input_fail(self):
        with self.assertRaises(ValueError):
            self.inspect("ios-device-arm64", ar(macho(platform=2, minimum=(13, 0, 0), exports=EXPORTS[:1], kind=1), macho("x86_64", platform=2, minimum=(13, 0, 0), exports=EXPORTS[:1], kind=1)))
        for key in ("macos-arm64", "linux-x86_64", "windows-x86_64", "ios-device-arm64"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.inspect(key, b"not a native binary")

    def test_windows_import_architecture_exports_and_dll_identity(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "barry.lib"
            path.write_bytes(coff_imports())
            self.assertEqual(audit.import_library(path, "x86_64", EXPORTS)["imports"], sorted(EXPORTS))
            for content in (coff_imports("arm64"), coff_imports(exports=EXPORTS[:1]), coff_imports(dll="foreign.dll")):
                path.write_bytes(content)
                with self.assertRaises(ValueError):
                    audit.import_library(path, "x86_64", EXPORTS)



class NativeReleaseTests(unittest.TestCase):
    """Exercise portable receipts against real parsers, without producer tools."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.version = library_version(native.ROOT)
        self.inputs = {"library_version": self.version, "sources": {"fixture.py": {"sha256": "1" * 64, "size": 1}},
                       "assets": {}, "configuration": {"fixture": 2}}
        self.identity = proof.digest(self.inputs)
        self.sources = self.stack.enter_context(patch.object(native, "source_inputs", return_value=(self.inputs, self.identity)))
        self.exports = native.required_exports(True)
        self.manifest = create_native_release(self.directory, self.inputs, self.identity, self.exports)

    def read_receipt(self, key):
        return json.loads((self.directory / key / "build.json").read_text())

    def receipt(self, key, value, *, refresh_inventory=False):
        """Reseal deliberately changed evidence, leaving semantic audits intact."""
        value = deepcopy(value)
        if refresh_inventory:
            product = self.directory / key
            value["inventory"] = proof.inventory((p for p in proof.files(product) if p != product / "build.json"), product)
        value["receipt_identity"] = proof.digest({k: v for k, v in value.items() if k != "receipt_identity"})
        (self.directory / key / "build.json").write_text(json.dumps(value))

    def publish(self):
        (self.directory / "native-manifest.json").write_text(json.dumps(self.manifest))

    def test_portable_native_root_readme_is_authenticated(self):
        native.authenticate_release(self.directory)
        (self.directory / "README.md").write_text("changed documentation", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "documentation changed"):
            native.authenticate_release(self.directory)

    def test_resealed_wrong_release_in_native_guides_is_rejected(self):
        key = "macos-arm64"
        root_readme = self.directory / "README.md"
        platform_readme = self.directory / key / "README.md"
        for readme in (root_readme, platform_readme):
            with self.subTest(guide=readme):
                original, original_receipt = readme.read_bytes(), self.read_receipt(key)
                readme.write_bytes(original.replace(self.version.encode(), b"8.4.2"))
                self.manifest["documentation"]["README.md"] = proof.facts(root_readme)
                self.publish()
                self.receipt(key, original_receipt, refresh_inventory=True)
                with self.assertRaisesRegex(ValueError, self.version.replace(".", r"\.")):
                    native.authenticate_release(self.directory, expected_version=self.version)
                readme.write_bytes(original)
                self.manifest["documentation"]["README.md"] = proof.facts(root_readme)
                self.publish()
                self.receipt(key, original_receipt)

    def test_full_eight_platform_release_is_portable_without_producer_tools(self):
        with patch.object(native, "HostTools", side_effect=AssertionError("consumer must not discover tools")), \
             patch.object(native, "android_symbols", side_effect=AssertionError("consumer must use recorded API24 symbols")), \
             patch("subprocess.run", side_effect=AssertionError("consumer must not execute tools")):
            result = native.authenticate_release(self.directory)
        self.assertEqual(self.version, result["library_version"])
        with self.assertRaisesRegex(ValueError, r"library_version must be 8\.4\.2"):
            native.authenticate_release(self.directory, expected_version="8.4.2")
        self.assertEqual(result["target_scope"], list(JNI_PLATFORMS))
        self.assertEqual(tuple(result["artifacts"]), JNI_PLATFORMS)
        self.assertIn("android-x86_64", result["artifacts"])
        self.assertFalse((self.directory / "ios").exists())
        with self.assertRaisesRegex(ValueError, "target_scope"):
            native.authenticate_release(self.directory, required=JNI_PLATFORMS + ("ios",))

    def test_explicit_android_and_host_subsets_cannot_impersonate_full_java(self):
        for scope in (("android-arm64", "android-x86_64"), ("macos-arm64",)):
            with self.subTest(scope=scope), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                create_native_release(directory, self.inputs, self.identity, self.exports, keys=scope)
                self.assertEqual(native.authenticate_release(directory, required=scope)["target_scope"], list(scope))
                with self.assertRaisesRegex(ValueError, "target_scope"):
                    native.authenticate_release(directory)
        projected = native.authenticate_release(self.directory, required=("android-arm64", "android-x86_64"))
        self.assertEqual(projected["target_scope"], list(JNI_PLATFORMS))

    def test_scope_must_be_known_nonempty_unique_and_fixed_order(self):
        original = deepcopy(self.manifest)
        for scope in ([], ["macos-arm64", "macos-arm64"], ["invented"], list(reversed(JNI_PLATFORMS)),
                      list(JNI_PLATFORMS) + ["invented"], "macos-arm64"):
            with self.subTest(scope=scope):
                self.manifest = deepcopy(original)
                self.manifest["target_scope"] = scope
                self.publish()
                with self.assertRaisesRegex(ValueError, "target_scope"):
                    native.authenticate_release(self.directory, required=("macos-arm64",))
        self.manifest = original
        self.publish()
        for required in ((), ("invented",), ("macos-arm64", "macos-arm64")):
            with self.subTest(required=required), self.assertRaisesRegex(ValueError, "release scope"):
                native.authenticate_release(self.directory, required=required)

    def test_missing_mixed_or_corrupt_matrix_is_not_publishable(self):
        original = deepcopy(self.manifest)
        mutations = (
            lambda v: v.update(schema_version=1),
            lambda v: v.update(schema_version=2),
            lambda v: v.update(library_version="8.4.2"),
            lambda v: v.update(schema_version=True),
            lambda v: v["artifacts"].pop("windows-arm64"),
            lambda v: v["artifacts"].update(invented={}),
            lambda v: v.update(products={"ios": {}}),
            lambda v: v.update(source_identity="0" * 64),
            lambda v: v["artifacts"]["macos-arm64"].update(sha256="0" * 64),
            lambda v: v["artifacts"]["macos-arm64"].update(path="../outside"),
            lambda v: v["artifacts"]["macos-arm64"].update(receipt="../outside"),
            lambda v: v["artifacts"]["macos-arm64"].update(abi=16.0),
            lambda v: v["artifacts"]["macos-arm64"].update(abi=8),
            lambda v: v["artifacts"]["linux-arm64"].update(jni=4),
            lambda v: v["artifacts"]["android-arm64"].update(options_contract=1),
            lambda v: v["artifacts"]["windows-arm64"].update(supported_symbologies=16383))
        stale_contract = {"abi": 13, "jni": 9, "options_contract": 4, "supported_symbologies": 0x7fe70}
        mutations += tuple(
            lambda v, field=field, value=value: v["artifacts"]["macos-arm64"].update({field: value})
            for field, value in stale_contract.items()
        )
        for mutate in mutations:
            self.manifest = deepcopy(original)
            mutate(self.manifest)
            self.publish()
            with self.assertRaises(ValueError):
                native.authenticate_release(self.directory)

    def test_receipt_fingerprint_and_resealed_scope_source_and_feature_tampering(self):
        key = "macos-arm64"
        original = self.read_receipt(key)
        path = self.directory / key / "build.json"
        corrupt = deepcopy(original)
        corrupt["receipt_identity"] = "0" * 64
        path.write_text(json.dumps(corrupt))
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            native.authenticate_release(self.directory)
        mutations = (
            lambda r: r.update(schema_version=1),
            lambda r: r.update(schema_version=2),
            lambda r: r.update(library_version="8.4.2"),
            lambda r: r.update(target="macos-x86_64"),
            lambda r: r.update(target_scope=[key]),
            lambda r: r.update(features=["c-abi"]),
            lambda r: r.update(source_identity="0" * 64),
            lambda r: r.update(sources={}),
            lambda r: r.update(assets={"forged": {}}),
            lambda r: r.update(configuration={"fixture": 1}),
            lambda r: r["artifact"].update(sha256="0" * 64))
        for mutate in mutations:
            receipt = deepcopy(original)
            mutate(receipt)
            self.receipt(key, receipt)
            with self.assertRaises(ValueError):
                native.authenticate_release(self.directory)
        self.receipt(key, original)
        changed = deepcopy(self.inputs)
        changed["configuration"]["fixture"] = 3
        self.sources.return_value = (changed, proof.digest(changed))
        with self.assertRaisesRegex(ValueError, "source identity"):
            native.authenticate_release(self.directory)

    def test_producer_provenance_requires_exact_pins_inventory_and_success(self):
        key = "macos-arm64"
        original = self.read_receipt(key)
        mutations = (
            lambda r: r.update(tool_inventories={}),
            lambda r: r["tool_inventories"].update(invented=r["tools"]),
            lambda r: r["tools"].clear(),
            lambda r: r["provisioning"][key]["versions"].update(zig="0.14.0"),
            lambda r: r["provisioning"][key].update(files_identity="0" * 64),
            lambda r: r.update(notice_sources={}),
            lambda r: r["notice_sources"][next(iter(r["notice_sources"]))].update(sha256="0" * 64),
            lambda r: r["commands"][0].update(exit_code=1),
            lambda r: r.update(commands=[]),
            lambda r: r.update(link_flags={}),
            lambda r: r["link_flags"].update({key: " "}))
        for mutate in mutations:
            receipt = deepcopy(original)
            mutate(receipt)
            self.receipt(key, receipt)
            with self.assertRaises(ValueError):
                native.authenticate_release(self.directory)

    def test_sdk_or_unresolved_import_escape_cannot_be_resealed(self):
        key = "macos-arm64"
        original = self.read_receipt(key)
        for environment, tokens in (
                ({"SDKROOT": "/producer/Apple.sdk"}, []),
                ({"DEVELOPER_DIR": "/producer/Xcode"}, []),
                ({"RUSTFLAGS": "-C link-arg=-undefined,dynamic_lookup"}, []),
                ({}, ["-isysroot", "/producer/Apple.sdk"]),
                ({}, ["--sysroot=/producer/Apple.sdk"]),
                ({}, ["xcrun"]), ({}, ["xcodebuild"])):
            with self.subTest(environment=environment, tokens=tokens):
                receipt = deepcopy(original)
                receipt["commands"][0]["environment"] = environment
                receipt["commands"][0]["command"] += tokens
                self.receipt(key, receipt)
                with self.assertRaisesRegex(ValueError, "SDK|unresolved-import"):
                    native.authenticate_release(self.directory)
        receipt = deepcopy(original)
        receipt["sdks"] = {"macosx": {"path": "/producer/Apple.sdk"}}
        self.receipt(key, receipt)
        with self.assertRaises(ValueError):
            native.authenticate_release(self.directory)

    def test_resealed_consumer_headers_notices_and_link_settings_must_match(self):
        key = "macos-arm64"
        product = self.directory / key
        original_receipt = self.read_receipt(key)
        for relative in ("barry.h", "LICENSE", "notices/barry/NOTICE-PDF417",
                         "notices/barry/NOTICE-MaxiCode", "notices/barry/NOTICE-DotCode",
                         "notices/barry/NOTICE-HanXin",
                         "notices/toolchains/fixture/LICENSE", "link-settings.json"):
            with self.subTest(relative=relative):
                path = product / relative
                original = path.read_bytes()
                if relative == "link-settings.json":
                    value = json.loads(original)
                    value["native_static_libs"] = "-lmissing"
                    path.write_text(json.dumps(value))
                else:
                    path.write_bytes(original + b"\nforged\n")
                self.receipt(key, original_receipt, refresh_inventory=True)
                with self.assertRaises(ValueError):
                    native.authenticate_release(self.directory)
                path.write_bytes(original)
                self.receipt(key, original_receipt)

    def test_resealed_wrong_machine_static_archive_and_extra_payload_rejected(self):
        key = "macos-arm64"
        product = self.directory / key
        original_receipt = self.read_receipt(key)
        binary = product / "libbarry.dylib"
        original_binary = binary.read_bytes()
        binary.write_bytes(macho("x86_64", exports=self.exports))
        receipt = deepcopy(original_receipt)
        receipt["artifact"] = {"path": binary.name, **proof.facts(binary)}
        self.receipt(key, receipt, refresh_inventory=True)
        self.manifest["artifacts"][key].update(proof.facts(binary))
        self.publish()
        with self.assertRaisesRegex(ValueError, "architecture"):
            native.authenticate_release(self.directory)
        binary.write_bytes(original_binary)
        self.manifest["artifacts"][key].update(proof.facts(binary))
        self.publish()
        static = product / "libbarry.a"
        original_static = static.read_bytes()
        for content in (ar(macho("x86_64", exports=self.exports, kind=1)),
                        ar(macho(exports=self.exports[:1], kind=1)),
                        ar(macho(exports=self.exports))):
            static.write_bytes(content)
            self.receipt(key, original_receipt, refresh_inventory=True)
            with self.assertRaises(ValueError):
                native.authenticate_release(self.directory)
        static.write_bytes(original_static)
        self.receipt(key, original_receipt)
        (product / "surprise.dll").write_bytes(b"foreign")
        with self.assertRaisesRegex(ValueError, "inventory"):
            native.authenticate_release(self.directory)

    def test_android_recorded_api_inventory_must_be_nonempty_sorted_unique(self):
        for key in ("android-arm64", "android-x86_64"):
            original = self.read_receipt(key)
            for symbols in (None, [], ["malloc", "malloc"], ["z", "a"]):
                receipt = deepcopy(original)
                receipt["android_symbols"] = symbols
                self.receipt(key, receipt)
                with self.assertRaisesRegex(ValueError, "API24"):
                    native.authenticate_release(self.directory)
            self.receipt(key, original)

    def test_resealed_linux_a53_requires_exact_successful_final_replay(self):
        key = "linux-arm64"
        path = self.directory / key / "linker-commands/fixture.json"
        original = self.read_receipt(key)
        link = json.loads(path.read_text())
        for change in ({"final_exit_code": 1}, {"final_command": link["final_command"][:-1]},
                       {"driver_stderr": "ld.lld -o /unrelated-intermediate\n"}):
            path.write_text(json.dumps({**link, **change}))
            self.receipt(key, original, refresh_inventory=True)
            with self.assertRaises(ValueError):
                native.authenticate_release(self.directory)

    def test_resealed_linux_x86_requires_exact_normalization_and_work_lane(self):
        key = "linux-x86_64"
        path = self.directory / key / "linker-commands/fixture.json"
        original = self.read_receipt(key)
        link = json.loads(path.read_text())
        for field, value in (("effective_command", link["incoming_command"]),
                             ("incoming_command", [*link["incoming_command"], "@/forged-sysroot"]),
                             ("incoming_command", [*link["incoming_command"], "-m32"]),
                             ("driver_command", ["/rogue/zig", *link["driver_command"][1:]])):
            path.write_text(json.dumps({**link, field: value}))
            self.receipt(key, original, refresh_inventory=True)
            with self.assertRaises(ValueError):
                native.authenticate_release(self.directory)
        path.write_text(json.dumps(link))
        for name, value in (("BARRY_REAL_ZIG", "/rogue/zig"), ("CARGO_ZIGBUILD_ZIG_PATH", "/rogue/wrapper"),
                            ("BARRY_ZIG_LINK_TARGET", "aarch64-linux-gnu.2.17"),
                            ("CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER", "/rogue/clang"),
                            ("BARRY_ZIG_LINK_LOGS", "/stale/linker-logs")):
            receipt = deepcopy(original)
            receipt["commands"][0]["environment"][name] = value
            self.receipt(key, receipt, refresh_inventory=True)
            with self.assertRaisesRegex(ValueError, "pinned lane"):
                native.authenticate_release(self.directory)
        path.unlink()
        self.receipt(key, original, refresh_inventory=True)
        with self.assertRaisesRegex(ValueError, "link receipts"):
            native.authenticate_release(self.directory)

    def test_local_sealing_still_requires_live_unchanged_source_and_tools(self):
        tool = self.directory / "producer-tool"
        tool.write_bytes(b"before")
        build = object.__new__(native.NativeBuild)
        build.destination, build.inputs, build.identity = self.directory, self.inputs, self.identity
        build.version = self.version
        build.tools = object.__new__(HostTools)
        build.tools.paths, build.tools.lipo_paths = {tool}, set()
        build.tools.inventory = build.tools.current_inventory()
        binary = self.directory / "macos-arm64/libbarry.dylib"
        tool.write_bytes(b"after")
        with self.assertRaises(ValueError):
            build.receipt("macos-arm64", binary, {})
        tool.write_bytes(b"before")
        self.sources.return_value = ({**self.inputs, "configuration": {"fixture": 3}}, self.identity)
        with self.assertRaises(ValueError):
            build.receipt("macos-arm64", binary, {})

    def test_reproducible_archive_and_payload_integrity(self):
        framework = self.directory / "Barry.xcframework"
        framework.mkdir()
        (framework / "barry.h").write_bytes(b"header")
        first, second = self.directory / "a.tar.gz", self.directory / "b.tar.gz"
        native.reproducible_archive(framework, first)
        (framework / "barry.h").touch()
        native.reproducible_archive(framework, second)
        self.assertEqual(first.read_bytes(), second.read_bytes())
        native.validate_archive(first, framework)
        (framework / "barry.h").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            native.validate_archive(first, framework)

    def test_desktop_archive_preserves_executables_and_relative_internal_links(self):
        bundle = self.directory / "Barry"
        (bundle / "_internal").mkdir(parents=True)
        executable = bundle / "Barry"
        executable.write_bytes(b"owned executable fixture")
        executable.chmod(0o755)
        library = bundle / "_internal/library.so"
        library.write_bytes(b"owned library fixture")
        library.chmod(0o644)
        (bundle / "library-link").symlink_to("_internal/library.so")
        (bundle / "directory-link").symlink_to("_internal", target_is_directory=True)
        archive_path = self.directory / "desktop.tar.gz"
        native.reproducible_archive(bundle, archive_path, allow_internal_symlinks=True)
        extracted = self.directory / "extracted"
        extracted.mkdir()
        with tarfile.open(archive_path) as archive:
            archive.extractall(extracted, filter="data")
        restored = extracted / "Barry"
        self.assertEqual((restored / "Barry").stat().st_mode & 0o777, 0o755)
        self.assertEqual((restored / "_internal/library.so").stat().st_mode & 0o777, 0o644)
        self.assertTrue((restored / "library-link").is_symlink())
        self.assertEqual((restored / "library-link").resolve(), (restored / "_internal/library.so").resolve())
        self.assertTrue((restored / "directory-link").is_symlink())
        self.assertEqual((restored / "directory-link").resolve(), (restored / "_internal").resolve())

    def test_archive_link_policy_keeps_xcframework_strict_and_rejects_escapes(self):
        bundle = self.directory / "link-policy"
        bundle.mkdir()
        (bundle / "member").write_bytes(b"owned member")
        link = bundle / "link"
        link.symlink_to("member")
        with self.assertRaises(ValueError):
            native.reproducible_archive(bundle, self.directory / "strict.tar.gz")
        outside = self.directory / "outside"
        outside.write_bytes(b"must not be included")
        for index, target in enumerate(("../outside", str(bundle / "member"), "missing")):
            link.unlink()
            link.symlink_to(target)
            with self.subTest(target=target), self.assertRaises((OSError, ValueError)):
                native.reproducible_archive(bundle, self.directory / f"unsafe-{index}.tar.gz",
                                            allow_internal_symlinks=True)

    def test_android_host_execution_is_required_portable_and_inventory_bound(self):
        import android_host
        key = "android-arm64"
        original = self.read_receipt(key)
        missing = deepcopy(original)
        del missing["provisioning"][key]["host_execution"]
        self.receipt(key, missing)
        with self.assertRaisesRegex(ValueError, "host_execution"):
            native.authenticate_release(self.directory)
        with AndroidHostTests().compatibility_fixture() as fixture:
            custody = fixture.host.inspect()
        # The producer fixture has been deleted. Only opaque path identifiers and
        # their inventories survive portable consumption.
        recorded = deepcopy(original)
        recorded["tool_inventories"][key].update(custody["files"])
        recorded["tools"] = deepcopy(recorded["tool_inventories"][key])
        recorded["provisioning"][key]["files_identity"] = proof.digest(recorded["tools"])
        recorded["provisioning"][key]["host_execution"] = custody
        self.receipt(key, recorded)
        with patch.object(android_host, "inspect", side_effect=AssertionError("portable discovery")):
            native.authenticate_release(self.directory)
        for mutate in (
                lambda value: value.update(identity="0" * 64),
                lambda value: value.update(producer_host="linux-x86_64"),
                lambda value: value["environment"].update(QEMU_GDB="1234"),
                lambda value: value["emulator"]["files"].clear(),
                lambda value: value["runtime"]["files"].clear()):
            changed = deepcopy(recorded)
            mutate(changed["provisioning"][key]["host_execution"])
            self.receipt(key, changed)
            with self.assertRaises(ValueError):
                native.authenticate_release(self.directory)
        self.receipt(key, original)



class NativeRecipeTests(unittest.TestCase):
    """Inspect target environments and compiler notes without acquiring tools."""

    def test_target_recipes_require_exact_live_capability(self):
        import native_tools

        manifest = native.read_json(native_tools.MANIFEST)
        contract = {"abi": 16, "jni": 12, "options_contract": 6, "supported_symbologies": 0xfee70}
        self.assertEqual(contract, {field: manifest[field] for field in contract})
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "native-targets.json"
            with patch.object(native_tools, "MANIFEST", path):
                for field, value in (("abi", 13), ("abi", 14.0), ("jni", 9), ("options_contract", 4),
                                     ("supported_symbologies", 0x7fe70)):
                    path.write_text(json.dumps({**manifest, field: value}))
                    with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, "manifest inventory"):
                        targets()

    def test_canonical_hosts_preserve_full_matrix_and_native_selection(self):
        import build
        import browser_runtime
        import provision_native
        import rust_build_proof as proof

        matrix = ("macos-x86_64", "macos-arm64", "linux-x86_64", "linux-arm64",
                  "windows-x86_64", "windows-arm64", "android-arm64", "android-x86_64",
                  "ios-device-arm64", "ios-simulator-arm64", "ios-simulator-x86_64")
        for system, machine, triple, key in (
                ("Linux", "aarch64", "aarch64-unknown-linux-gnu", "linux-arm64"),
                ("Linux", "arm64", "aarch64-unknown-linux-gnu", "linux-arm64"),
                ("Linux", "amd64", "x86_64-unknown-linux-gnu", "linux-x86_64"),
                ("Linux", "AMD64", "x86_64-unknown-linux-gnu", "linux-x86_64"),
                ("Darwin", "arm64", "aarch64-apple-darwin", "macos-arm64"),
                ("Darwin", "aarch64", "aarch64-apple-darwin", "macos-arm64")):
            with self.subTest(system=system, machine=machine), \
                    patch.object(proof.platform, "system", return_value=system), \
                    patch.object(proof.platform, "machine", return_value=machine):
                self.assertEqual(proof.host_triple(), triple)
                self.assertEqual(build.host_key(), key)
                self.assertEqual(provision_native.host_key(), key.replace("macos-", "darwin-"))
                self.assertEqual(browser_runtime.host_key(), key.replace("macos-", "darwin-"))
                for scope in ("native", "all"):
                    self.assertEqual(provision_native.selected_targets(scope), matrix)
                self.assertEqual(provision_native.selected_targets("java"), matrix[:8])
                self.assertEqual(provision_native.selected_targets("rust"), matrix[:6])
                for scope in ("rust-host-only", "desktop"):
                    self.assertEqual(provision_native.selected_targets(scope), (key,))
        import android_host
        with patch.object(proof.platform, "system", return_value="Darwin"), \
                patch.object(proof.platform, "machine", return_value="x86_64"), \
                patch.object(proof, "toolchain_dir", side_effect=AssertionError("unexpected tool lookup")):
            for selector in (proof.host_triple, build.host_key, provision_native.host_key,
                             android_host.inspect, lambda: HostTools(IOS_SLICES)):
                with self.assertRaisesRegex(ValueError, "macOS x86_64 is a target/consumer only"):
                    selector()
            self.assertEqual(browser_runtime.host_key(), "darwin-x86_64")

        for system, machine in (("Linux", "riscv64"), ("Windows", "arm64"), ("FreeBSD", "x86_64")):
            with self.subTest(system=system, machine=machine), \
                    patch.object(proof.platform, "system", return_value=system), \
                    patch.object(proof.platform, "machine", return_value=machine):
                for selector in (proof.host_triple, build.host_key,
                                 provision_native.host_key, browser_runtime.host_key):
                    with self.assertRaises(ValueError):
                        selector()

    def test_redirected_ndk_compiler_alias_invalidates_existing_custody(self):
        import android_host
        import android_ndk
        import native_tools

        with tempfile.TemporaryDirectory() as temporary, ExitStack() as stack:
            root = Path(temporary).resolve()
            tc = root / "rust"
            ndk = root / ".tools/native/android-ndk-27.2.12479018"
            tools = ndk / "toolchains/llvm/prebuilt" / android_ndk.host_tag()
            for path in (tc / "bin/cargo", tc / "bin/rustc",
                         tc / "lib/rustlib/aarch64-linux-android/lib/std.rlib",
                         ndk / "source.properties", tools / "bin/aarch64-linux-android24-clang",
                         tools / "bin/clang18", tools / "bin/clang19",
                         tools / "lib/runtime", tools / "sysroot/stub"):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(path.name.encode())
                path.chmod(0o755)
            alias = tools / "bin/clang"
            alias.symlink_to("clang18")
            notice = ndk / "NOTICE"
            notice.write_text("Controlled tool notice\n")
            lock = root / ".tools/native/provisioned.json"
            execution = {"mode": "direct", "producer_host": "darwin-arm64"}
            stack.enter_context(patch.object(proof, "ROOT", root))
            stack.enter_context(patch.object(native_tools, "ROOT", root))
            stack.enter_context(patch.object(proof, "toolchain_dir", return_value=tc))
            stack.enter_context(patch.object(android_ndk, "discover", return_value=ndk))
            stack.enter_context(patch.object(android_host, "inspect", return_value=execution))
            stack.enter_context(patch.object(android_host, "probe_ndk"))
            stack.enter_context(patch.dict(os.environ, {"BARRY_NATIVE_TOOL_LOCK": str(lock)}))
            baseline = HostTools(("android-arm64",), require_lock=False)
            lock.write_text(json.dumps({
                "schema_version": 1, "android_host_execution": execution,
                "notices": [str(notice)], "versions": {"ndk": "27.2.12479018"},
                "files": proof.inventory(baseline.paths | {notice}),
            }))
            HostTools(("android-arm64",))
            # Both compiler targets were already inventoried. Only the alias
            # changes, so dereferencing away its identity would bless drift.
            alias.unlink()
            alias.symlink_to("clang19")
            with self.assertRaisesRegex(ValueError, "native tool.*changed"):
                HostTools(("android-arm64",))

    def test_linux_arm_overlays_use_native_tools_and_unchanged_official_ndk(self):
        import provision_native
        pins = json.loads((native.ROOT / "tools/native-provision.json").read_text())
        with patch.object(provision_native, "host_key", return_value="linux-arm64"):
            selected = provision_native.host_pins(pins)
        self.assertEqual(pins["hosts"]["linux-arm64"]["triple"], "aarch64-unknown-linux-gnu")
        for name, archive in (
                ("zig", "zig-aarch64-linux-0.14.1.tar.xz"),
                ("rustup-init", "aarch64-unknown-linux-gnu/rustup-init"),
                ("llvm-mingw", "llvm-mingw-20261104-ucrt-ubuntu-22.04-aarch64.tar.xz")):
            self.assertTrue(selected[name]["url"].endswith(archive), name)
            self.assertRegex(selected[name]["sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(selected["ndk"], pins["hosts"]["linux-x86_64"]["downloads"]["ndk"])
        self.assertNotIn("llvm-lipo", selected)
        self.assertNotIn("darwin-x86_64", pins["hosts"])

    def test_invalid_scope_cannot_resolve_tools(self):
        for keys, include_ios in ((("macos-arm64", "macos-arm64"), False),
                                  (("invented",), False), ((), False)):
            with self.subTest(keys=keys), patch.object(native, "HostTools", side_effect=AssertionError("invalid scope must fail first")):
                with self.assertRaises(ValueError):
                    native.NativeBuild(SimpleNamespace(), include_ios=include_ios, keys=keys)

    def test_compiler_link_flags_preserve_order_repetitions_and_last_note(self):
        flags = "-lgcc_eh -lpthread -lm -ldl -lc -lm"
        self.assertEqual(native.parse_static_link_flags("note: native-static-libs: " + flags + "\n"), flags)
        messages = "\n".join(json.dumps({"reason": "compiler-message", "message": {"rendered": text}})
                             for text in ("note: native-static-libs: -lold\n", "note: native-static-libs: " + flags + "\n"))
        self.assertEqual(native.parse_static_link_flags(messages), flags)
        for output in ("", "note: unrelated diagnostic\n", "note: native-static-libs:   \n"):
            with self.subTest(output=output), self.assertRaisesRegex(ValueError, "native-static-libs"):
                native.parse_static_link_flags(output)

    def test_sdk_free_apple_and_android_environments_preserve_unwinding_and_floors(self):
        tools = object.__new__(HostTools)
        tools.definitions, tools.linkers = targets(), {}
        tools.zig = Path("/nonexistent-fixture/zig")
        tools.android_execution = {"mode": "direct", "producer_host": "linux-x86_64"}
        inherited = {"PATH": "/fixture/bin", "SDKROOT": "/private/Apple.sdk", "DEVELOPER_DIR": "/private/Xcode",
                     "CMAKE_OSX_SYSROOT": "/private/Apple.sdk", "CPATH": "/private/includes",
                     "CFLAGS": "-isysroot /private/Apple.sdk", "LDFLAGS": "-undefined dynamic_lookup",
                     "RUSTFLAGS": "-C panic=abort", "MACOSX_DEPLOYMENT_TARGET": "99.0",
                     "IPHONEOS_DEPLOYMENT_TARGET": "99.0"}
        builder = SimpleNamespace(environment=lambda channel, work: dict(inherited))
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            for key in ("macos-x86_64", "macos-arm64") + IOS_SLICES + ("android-arm64", "android-x86_64"):
                with self.subTest(key=key):
                    environment = tools.environment(builder, work, key)
                    self.assertFalse(environment.get("SDKROOT"))
                    for name in ("DEVELOPER_DIR", "CMAKE_OSX_SYSROOT", "CPATH", "CFLAGS", "LDFLAGS"):
                        self.assertNotIn(name, environment)
                    self.assertEqual(environment["CARGO_PROFILE_RELEASE_PANIC"], "unwind")
                    self.assertIn("-C panic=unwind", environment["RUSTFLAGS"])
                    self.assertIn("--print=native-static-libs", environment["RUSTFLAGS"])
                    if key.startswith("macos-"):
                        self.assertEqual(environment["MACOSX_DEPLOYMENT_TARGET"], "11.0")
                        self.assertIn("-macos.11.0-none", environment["RUSTFLAGS"])
                        self.assertIn("@rpath/libbarry.dylib", environment["RUSTFLAGS"])
                    elif key in IOS_SLICES:
                        self.assertEqual(environment["IPHONEOS_DEPLOYMENT_TARGET"], targets()[key]["minimum"])
                    else:
                        self.assertIn("max-page-size=16384", environment["RUSTFLAGS"])
                        self.assertIn("-z,relro", environment["RUSTFLAGS"])
                        self.assertIn("-soname,libbarry.so", environment["RUSTFLAGS"])


class NativeFrameworkTests(unittest.TestCase):
    """Use independent thin/fat records to authenticate packaged iOS archives."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.framework = self.root / "Barry.xcframework"
        self.slices = self.root / "slices"
        exports = native.required_exports(False)
        for key in IOS_SLICES:
            target = targets()[key]
            directory = self.slices / key
            directory.mkdir(parents=True)
            minimum = tuple(map(int, target["minimum"].split("."))) + (0,)
            (directory / "libbarry.a").write_bytes(ar(macho(target["architecture"], platform=target["apple_platform"],
                                                           minimum=minimum, exports=exports, kind=1)))
        self.framework.mkdir()
        self.plist = native.xcframework_plist()
        (self.framework / "Info.plist").write_bytes(plistlib.dumps(self.plist))
        for item in self.plist["AvailableLibraries"]:
            directory = self.framework / item["LibraryIdentifier"]
            headers = directory / "Headers"
            headers.mkdir(parents=True)
            (headers / "barry.h").write_bytes((native.ROOT / "bindings/c/barry.h").read_bytes())
            (headers / "module.modulemap").write_text(native.MODULEMAP)
        (self.framework / "ios-arm64/libbarry.a").write_bytes((self.slices / "ios-device-arm64/libbarry.a").read_bytes())
        # Independent FAT_MAGIC records model llvm-lipo output; offsets are
        # aligned and each body is exactly one of the audited simulator archives.
        arm = (self.slices / "ios-simulator-arm64/libbarry.a").read_bytes()
        intel = (self.slices / "ios-simulator-x86_64/libbarry.a").read_bytes()
        arm_offset = 64
        intel_offset = (arm_offset + len(arm) + 7) & ~7
        self.fat = (struct.pack(">II", 0xcafebabe, 2)
                    + struct.pack(">IIIII", 0x100000c, 0, arm_offset, len(arm), 3)
                    + struct.pack(">IIIII", 0x1000007, 3, intel_offset, len(intel), 3))
        self.fat += bytes(arm_offset - len(self.fat)) + arm
        self.fat += bytes(intel_offset - len(self.fat)) + intel
        self.simulator = self.framework / "ios-arm64_x86_64-simulator/libbarry.a"
        self.simulator.write_bytes(self.fat)

    def test_exact_device_simulator_inventory_and_archive_members_are_audited(self):
        for key in IOS_SLICES:
            result = native.inspect(self.slices / key / "libbarry.a", key)
            self.assertEqual(result["runtime_verification"], "not-executed")
            self.assertFalse(any(name.startswith("Java_") for name in result["exports"]))
        native.validate_xcframework(self.framework, self.slices)
        archive = self.root / "Barry.xcframework.tar.gz"
        native.reproducible_archive(self.framework, archive)
        native.validate_archive(archive, self.framework)

    def test_framework_archive_preserves_the_stamp_in_each_detached_ios_guide(self):
        from artifact_readme import write_ios
        from product_versions import verify_archive_guide, verify_guide

        version = "2.10.3"
        flags = {key: "-lSystem" for key in IOS_SLICES}
        (self.framework / "link-settings.json").write_text(json.dumps(native.ios_link_settings(flags)))
        for key in IOS_SLICES:
            settings = {"target": key, "triple": targets()[key]["triple"], "native_static_libs": flags[key]}
            (self.slices / key / "link-settings.json").write_text(json.dumps(settings))
        write_ios(self.root, host="aarch64-apple-darwin", framework=self.framework, version=version)
        archive = self.root / "Barry.xcframework.tar.gz"
        native.reproducible_archive(self.framework, archive)
        native.validate_archive(archive, self.framework)
        for directory in (self.root, self.framework, *(self.slices / key for key in IOS_SLICES)):
            verify_guide(directory / "README.md", version)
        verify_archive_guide(archive, "Barry.xcframework/README.md", version)

    def test_fat_archive_cannot_duplicate_architectures_or_substitute_slice_bytes(self):
        duplicate = bytearray(self.fat)
        struct.pack_into(">I", duplicate, 28, 0x100000c)
        truncated = bytearray(self.fat)
        struct.pack_into(">I", truncated, 40, 1)
        for content in (bytes(duplicate), bytes(truncated), self.fat[:-1]):
            with self.subTest(size=len(content)):
                self.simulator.write_bytes(content)
                with self.assertRaises(ValueError):
                    native.validate_xcframework(self.framework, self.slices)

    def test_exact_plist_module_and_header_contract_cannot_be_relabelled(self):
        for mutate in (lambda p: p.update(XCFrameworkFormatVersion="2.0"),
                       lambda p: p["AvailableLibraries"].pop(),
                       lambda p: p["AvailableLibraries"][0].update(SupportedPlatformVariant="simulator"),
                       lambda p: p["AvailableLibraries"][1].update(SupportedArchitectures=["arm64"])):
            value = deepcopy(self.plist)
            mutate(value)
            (self.framework / "Info.plist").write_bytes(plistlib.dumps(value))
            with self.assertRaisesRegex(ValueError, "plist"):
                native.validate_xcframework(self.framework, self.slices)
        (self.framework / "Info.plist").write_bytes(plistlib.dumps(self.plist))
        for relative in ("Headers/barry.h", "Headers/module.modulemap"):
            path = self.framework / "ios-arm64" / relative
            original = path.read_bytes()
            path.write_bytes(b"forged")
            with self.assertRaises(ValueError):
                native.validate_xcframework(self.framework, self.slices)
            path.write_bytes(original)

    def test_archive_rejects_duplicate_escaping_and_missing_members(self):
        for names in (("Barry.xcframework/Info.plist",) * 2, ("../outside",), ()):
            with self.subTest(names=names):
                archive = self.root / "invalid.tar.gz"
                with tarfile.open(archive, "w:gz") as stream:
                    for name in names:
                        content = (self.framework / "Info.plist").read_bytes()
                        member = tarfile.TarInfo(name)
                        member.size = len(content)
                        stream.addfile(member, io.BytesIO(content))
                with self.assertRaises(ValueError):
                    native.validate_archive(archive, self.framework)


class ProvisioningTests(unittest.TestCase):
    def test_desktop_scope_acquires_exact_python_sources_and_reuses_them_offline(self):
        import provision_desktop_notices as notices
        import provision_native

        version = "3.14.4"
        python_key = "python-" + version
        legal = b"Copyright controlled upstream\nPermission to redistribute this fixture.\n"
        archive_buffer = io.BytesIO()
        with tarfile.open(fileobj=archive_buffer, mode="w:xz") as stream:
            member = tarfile.TarInfo("upstream/LICENSE")
            member.size = len(legal)
            stream.addfile(member, io.BytesIO(legal))
        archive_bytes = archive_buffer.getvalue()
        archive_digest = hashlib.sha256(archive_bytes).digest()
        archive_url = f"https://www.python.org/ftp/python/{version}/Python-{version}.tar.xz"
        metadata_url = archive_url + ".sigstore"
        metadata = json.dumps({"messageSignature": {"messageDigest": {
            "algorithm": "SHA2_256",
            "digest": base64.b64encode(archive_digest).decode("ascii"),
        }}}).encode("utf-8")
        pins = deepcopy(notices._pins())
        self.assertFalse(any(key.startswith("python-") for key in pins))
        payloads = {archive_url: archive_bytes, metadata_url: metadata}
        for pin in pins.values():
            pin["sha256"] = archive_digest.hex()
            payloads[pin["url"]] = archive_bytes
            payloads[pin["metadata_url"]] = b"Controlled non-Python acquisition metadata\n"

        def download(url, path, *, allowed_host=None):
            if url in (archive_url, metadata_url):
                self.assertEqual(allowed_host, "www.python.org")
            with path.open("xb") as output:
                output.write(payloads[url])

        with tempfile.TemporaryDirectory() as temporary, ExitStack() as stack:
            pack = Path(temporary) / "desktop-notices"
            stack.enter_context(patch.dict(os.environ, {"BARRY_DESKTOP_NOTICES": str(pack)}))
            stack.enter_context(patch.object(sys, "argv", ["provision_native.py", "--scope", "desktop"]))
            stack.enter_context(patch.object(provision_native, "preflight", return_value=((), None)))
            for name in ("provision_rust", "provision_native_tools", "provision_python"):
                stack.enter_context(patch.object(provision_native, name))
            record = stack.enter_context(patch.object(provision_native, "record"))
            stack.enter_context(patch.object(provision_native.platform, "python_version", return_value=version))
            stack.enter_context(patch.object(
                provision_native.importlib.metadata, "version",
                return_value=pins["pyside-setup"]["version"]))
            stack.enter_context(patch.object(notices, "_pins", return_value=pins))
            stack.enter_context(patch.object(
                notices.urllib.request, "urlopen", side_effect=AssertionError("network must not run")))
            required = {python_key: version, "pyside-setup": pins["pyside-setup"]["version"]}

            self.assertFalse(pack.exists())
            with patch.object(notices, "_download", side_effect=download) as acquisition:
                provision_native.main()
            self.assertEqual(acquisition.call_count, 2 * (len(pins) + 1))
            record.assert_called_once()
            baseline = {path.relative_to(pack).as_posix(): path.read_bytes()
                        for path in pack.rglob("*") if path.is_file()}

            with patch.object(notices, "_download", side_effect=AssertionError("offline reuse only")):
                manifest = notices.load(pack, required)
                self.assertEqual(manifest["schema"], 2)
                self.assertEqual(set(manifest["packages"]), set(pins) | {python_key})
                row = manifest["packages"][python_key]
                self.assertEqual(row["pin"], {
                    "version": version, "url": archive_url,
                    "metadata_url": metadata_url, "sha256": archive_digest.hex()})
                self.assertEqual(row["binary_correspondence"], "not-established")
                self.assertEqual(row["archive"], f"{python_key}/Python-{version}.tar.xz")
                self.assertEqual((pack / row["archive"]).read_bytes(), archive_bytes)
                self.assertEqual(manifest["files"][row["archive"]]["sha256"], archive_digest.hex())
                self.assertEqual((pack / row["metadata"]).read_bytes(), metadata)
                self.assertEqual(len(row["notices"]), 1)
                self.assertEqual((pack / row["notices"][0]).read_bytes(), legal)

                provision_native.main()
                self.assertEqual(notices.load(pack, required), manifest)
                with patch.object(provision_native.platform, "python_version", return_value="3.14.5"):
                    with self.assertRaises(ValueError):
                        provision_native.main()

                for selected in (pack, Path(temporary) / "record-only-missing"):
                    with self.subTest(record_path=selected), \
                            patch.dict(os.environ, {"BARRY_DESKTOP_NOTICES": str(selected)}), \
                            patch.object(sys, "argv", [
                                "provision_native.py", "--scope", "desktop", "--record"]):
                        record.reset_mock()
                        provision_native.main()
                        record.assert_called_once()
                self.assertFalse((Path(temporary) / "record-only-missing").exists())

            self.assertEqual(
                {path.relative_to(pack).as_posix(): path.read_bytes()
                 for path in pack.rglob("*") if path.is_file()}, baseline)

    def test_sdk_download_is_refused_before_network_or_filesystem(self):
        import provision_native
        with patch.object(provision_native.urllib.request, "urlopen", side_effect=AssertionError("network must not run")):
            with self.assertRaises(ValueError):
                provision_native.download({"sdk": True})

    def test_explicit_missing_node_is_not_replaced_or_executed(self):
        import browser_runtime
        with tempfile.TemporaryDirectory() as temporary:
            missing = Path(temporary) / "missing-node"
            with patch.dict(browser_runtime.os.environ, {"BARRY_NODE": str(missing)}):
                with patch.object(browser_runtime.subprocess, "check_output",
                                  side_effect=AssertionError("no alternate Node may execute")):
                    with self.assertRaises(ValueError):
                        browser_runtime.resolve_node()

    def test_node_path_selection_accepts_stable_minimum_and_newer_releases(self):
        import browser_runtime
        with tempfile.TemporaryDirectory() as temporary:
            node = Path(temporary).resolve() / "node"
            node.write_bytes(b"controlled Node executable")
            node.chmod(0o755)
            with patch.dict(os.environ, {}, clear=True), \
                    patch.object(browser_runtime.shutil, "which", return_value=str(node)) as which:
                for version in ("v20.0.0", "v22.11.0", "v26.12.0", "v30.1.2"):
                    with self.subTest(version=version), patch.object(
                            browser_runtime.subprocess, "check_output", return_value=version + "\n") as output:
                        self.assertEqual(browser_runtime.resolve_node(), node)
                        self.assertEqual(output.call_args.args[0], [str(node), "--version"])
                which.assert_called_with("node")
                for version in ("v19.9.0", "v20.0.0-rc.1", "v22.0.0+build", "20.0.0", "v20.0", ""):
                    with self.subTest(version=version), patch.object(
                            browser_runtime.subprocess, "check_output", return_value=version):
                        with self.assertRaisesRegex(ValueError, "Node 20.0.0 or newer required"):
                            browser_runtime.resolve_node()

    def test_node_override_precedence_and_launcher_agreement_never_fall_back(self):
        import browser_runtime
        with tempfile.TemporaryDirectory() as temporary:
            node = Path(temporary).resolve() / "node"
            other = node.with_name("other-node")
            for path in (node, other):
                path.write_bytes(b"controlled executable")
                path.chmod(0o755)
            with patch.object(browser_runtime.shutil, "which", side_effect=AssertionError("no fallback")), \
                    patch.object(browser_runtime.subprocess, "check_output", return_value="v22.11.0") as output:
                with patch.dict(os.environ, {"BARRY_NODE": str(node)}):
                    self.assertEqual(browser_runtime.resolve_node(node), node)
                    with self.assertRaisesRegex(ValueError, "Node launcher differs"):
                        browser_runtime.resolve_node(other)
                output.reset_mock()
                for selected in ("", str(node.with_name("missing")), str(node.parent)):
                    with patch.dict(os.environ, {"BARRY_NODE": selected}):
                        with self.assertRaisesRegex(ValueError, "Node 20.0.0 or newer required"):
                            browser_runtime.resolve_node()
                output.assert_not_called()

    @staticmethod
    def _browser_file_state(root, *, maintained_only=False):
        return {
            path.relative_to(root).as_posix(): (
                path.read_bytes(), path.stat().st_mode & 0o777, path.stat().st_mtime_ns)
            for path in root.rglob("*")
            if path.is_file() and (
                not maintained_only or not {".tools", "node_modules"}.intersection(
                    path.relative_to(root).parts))
        }

    @contextmanager
    def _browser_fixture(self, host="darwin-arm64"):
        import browser_runtime

        with tempfile.TemporaryDirectory() as temporary, ExitStack() as stack:
            root = Path(temporary).resolve()
            packages = root / "tools/browser"
            packages.mkdir(parents=True)
            recipe = root / "tools/browser_runtime_pins.json"
            recipe.write_bytes(browser_runtime.RECIPE_PATH.read_bytes())
            for path, content in (
                    (packages / "package.json", '{"private":true}\n'),
                    (packages / "package-lock.json", '{"lockfileVersion":3}\n'),
                    (root / "tools/native-provision.json", '{"node_minimum":"20.0.0"}\n'),
                    (root / "Cargo.toml", '[package]\nname = "fixture"\n'),
                    (root / "Cargo.lock", "# maintained fixture lock\n"),
                    (root / "tools/browser_process_consumer.mjs", "// maintained bridge fixture\n")):
                path.write_text(content)
            source = root / "source-tool"
            source.write_bytes(b"#!/bin/sh\nexit 0\n")
            source.chmod(0o755)
            receipt = root / ".tools/browser-runtime/receipt.json"
            cache = root / ".tools/playwright-browsers"
            node = root / ".tools/native/node"
            node.parent.mkdir(parents=True)
            node.write_bytes((host + " Node generation 1").encode())
            node.chmod(0o755)
            npm = node.with_name("npm-cli.js")
            npm.write_bytes((host + " npm launcher").encode())
            library = node.with_name("libnode")
            library.write_bytes((host + " shared library generation 1").encode())
            system, machine = host.split("-", 1)
            version = {"darwin-arm64": "v22.11.0", "darwin-x86_64": "v24.2.0",
                       "linux-x86_64": "v30.1.2", "linux-arm64": "v26.12.0"}[host]
            fixture = SimpleNamespace(
                root=root, packages=packages, recipe=recipe, receipt=receipt,
                cache=cache, node=node, npm=npm, library=library, generation=1,
                metadata={"node": {"version": version, "shared_objects": [str(library)]},
                          "playwright": browser_runtime.PLAYWRIGHT_VERSION, "engines": {}})
            for engine, (revision, engine_version) in browser_runtime.ENGINES.items():
                executable = cache / (engine + "-" + revision) / "browser"
                fixture.metadata["engines"][engine] = {
                    "revision": revision, "version": engine_version,
                    "executable": str(executable)}

            def acquire(command, **kwargs):
                if command[2] == "ci":
                    for package in ("playwright", "playwright-core"):
                        directory = packages / "node_modules" / package
                        directory.mkdir(parents=True, exist_ok=True)
                        (directory / "package.json").write_text(json.dumps(
                            {"version": browser_runtime.PLAYWRIGHT_VERSION}))
                    (packages / "node_modules/playwright/cli.js").write_bytes(b"fixture CLI")
                    support = packages / "node_modules/platform-fixture/support"
                    support.parent.mkdir(parents=True, exist_ok=True)
                    support.write_bytes(f"{host} package generation {fixture.generation}".encode())
                elif command[2] == "install":
                    for engine, item in fixture.metadata["engines"].items():
                        executable = Path(item["executable"])
                        executable.parent.mkdir(parents=True, exist_ok=True)
                        executable.write_bytes(
                            f"{host} {engine} generation {fixture.generation}".encode())
                        executable.chmod(0o755)
                        support = executable.parent / "resources/support"
                        support.parent.mkdir(exist_ok=True)
                        support.write_bytes(f"{host} {engine} supporting bytes".encode())
                else:
                    raise AssertionError("unexpected acquisition command: " + repr(command))
                return SimpleNamespace(returncode=0)

            fixture.acquire = acquire
            for name, value in (
                    ("ROOT", root), ("PACKAGES", packages), ("BROWSERS", cache),
                    ("RECIPE_PATH", recipe), ("RECEIPT_PATH", receipt)):
                stack.enter_context(patch.object(browser_runtime, name, value))
            for name, value in (
                    ("system", system.capitalize()), ("machine", machine),
                    ("release", host + "-release"), ("version", host + "-OS-build")):
                stack.enter_context(patch.object(browser_runtime.platform, name, return_value=value))
            stack.enter_context(patch.dict(os.environ, {"BARRY_NODE": str(node)}))
            fixture.which = stack.enter_context(patch.object(
                browser_runtime.shutil, "which", return_value=str(npm)))
            fixture.run = stack.enter_context(patch.object(
                browser_runtime.subprocess, "run", side_effect=acquire))
            fixture.node_output = stack.enter_context(patch.object(
                browser_runtime.subprocess, "check_output", return_value=version + "\n"))
            fixture.observed = stack.enter_context(patch.object(
                browser_runtime, "_runtime_metadata", return_value=fixture.metadata))
            yield fixture

    def test_explicit_browser_provision_creates_local_receipts_without_changing_sources(self):
        import browser_runtime

        closures = []
        for host in ("darwin-arm64", "darwin-x86_64", "linux-x86_64", "linux-arm64"):
            with self.subTest(host=host), self._browser_fixture(host) as fixture:
                maintained = self._browser_file_state(fixture.root, maintained_only=True)
                self.assertFalse(fixture.receipt.exists())
                self.assertFalse((fixture.packages / "node_modules").exists())
                record = browser_runtime.provision_browser()
                published = json.loads(fixture.receipt.read_bytes())
                self.assertEqual(published, {
                    "schema_version": 1, "host": host,
                    "recipe": browser_runtime.file_facts(fixture.recipe), "closure": record})
                self.assertEqual(browser_runtime._receipt(), published)
                self.assertEqual(browser_runtime._host_record(), record)
                self.assertEqual(record["closure_version"], 2)
                self.assertEqual(record["node"]["version"], fixture.metadata["node"]["version"])
                self.assertEqual(record["node"]["binary"], browser_runtime.file_facts(fixture.node))
                self.assertEqual(record["node"]["shared_objects"],
                                 {str(fixture.library): browser_runtime.file_facts(fixture.library)})
                self.assertEqual(record["node"]["host"], {
                    "system": host.split("-")[0].capitalize(), "machine": host.split("-")[1],
                    "release": host + "-release", "version": host + "-OS-build"})
                self.assertEqual(set(record["engines"]), set(browser_runtime.ENGINES))
                for engine, item in record["engines"].items():
                    self.assertEqual(item["files"]["browser"], browser_runtime.file_facts(
                        Path(fixture.metadata["engines"][engine]["executable"])))
                fixture.which.assert_called_once_with("npm")
                self.assertEqual(fixture.run.call_count, 2)
                self.assertEqual(fixture.run.call_args_list[0].args[0],
                                 [str(fixture.node), str(fixture.npm), "ci", "--no-audit", "--no-fund"])
                self.assertTrue(fixture.run.call_args_list[0].kwargs["env"]["PATH"].startswith(
                    str(fixture.node.parent) + os.pathsep))
                fixture.observed.assert_called_once_with(fixture.node, recording=True)
                self.assertEqual(
                    self._browser_file_state(fixture.root, maintained_only=True), maintained)
                closures.append(record)

                def offline_reuse():
                    before = self._browser_file_state(fixture.root)
                    fixture.observed.reset_mock()
                    with patch.object(browser_runtime.subprocess, "run",
                                      side_effect=AssertionError("offline reuse must not acquire")), \
                            patch.object(browser_runtime.subprocess, "check_output",
                                         side_effect=AssertionError("no version-only Node execution")):
                        for engine, (revision, version) in browser_runtime.ENGINES.items():
                            selected = browser_runtime.browser_recipe(engine)
                            self.assertEqual((selected["revision"], selected["version"]),
                                             (revision, version))
                            self.assertEqual(selected["executable"],
                                             Path(fixture.metadata["engines"][engine]["executable"]))
                    self.assertEqual(fixture.observed.call_count, 3)
                    self.assertEqual(self._browser_file_state(fixture.root), before)

                offline_reuse()
                previous = fixture.receipt.read_bytes()
                fixture.generation = 2
                fixture.node.write_bytes((host + " Node generation 2").encode())
                fixture.library.write_bytes((host + " shared library generation 2").encode())
                replacement = browser_runtime.provision_browser()
                self.assertNotEqual(fixture.receipt.read_bytes(), previous)
                self.assertEqual(json.loads(fixture.receipt.read_bytes())["closure"], replacement)
                self.assertNotEqual(replacement["node"]["binary"], record["node"]["binary"])
                self.assertNotEqual(replacement["packages"], record["packages"])
                self.assertNotEqual(replacement["engines"], record["engines"])
                self.assertEqual(
                    self._browser_file_state(fixture.root, maintained_only=True), maintained)
                offline_reuse()
        for field in ("binary", "shared_objects", "host"):
            self.assertEqual(len({json.dumps(row["node"][field], sort_keys=True)
                                  for row in closures}), 4)
        for engine in browser_runtime.ENGINES:
            self.assertEqual(len({row["engines"][engine]["files"]["browser"]["sha256"]
                                  for row in closures}), 4)

    def test_browser_receipts_require_explicit_local_preparation_before_node_execution(self):
        import browser_runtime

        with self._browser_fixture() as fixture:
            browser_runtime.provision_browser()
            original = json.loads(fixture.receipt.read_bytes())
            cases = {"missing": None}
            for name in ("obsolete-closure", "wrong-host", "stale-hash", "stale-size"):
                value = deepcopy(original)
                if name == "obsolete-closure":
                    value["closure"]["closure_version"] = 1
                elif name == "wrong-host":
                    value["host"] = "linux-x86_64"
                elif name == "stale-hash":
                    value["recipe"]["sha256"] = "0" * 64
                else:
                    value["recipe"]["size"] += 1
                cases[name] = json.dumps(value).encode()
            for name, content in cases.items():
                with self.subTest(receipt=name):
                    if content is None:
                        fixture.receipt.unlink()
                    else:
                        fixture.receipt.write_bytes(content)
                    fixture.observed.reset_mock()
                    fixture.node_output.reset_mock()
                    with patch.object(browser_runtime, "_node_path",
                                      side_effect=AssertionError("must reject before Node discovery")):
                        with self.assertRaisesRegex(ValueError, "tools/provision_native.py --browser"):
                            browser_runtime.browser_recipe()
                    fixture.observed.assert_not_called()
                    fixture.node_output.assert_not_called()
                    if content is None:
                        self.assertFalse(fixture.receipt.exists())
                    else:
                        self.assertEqual(fixture.receipt.read_bytes(), content)

    def test_changed_browser_recipe_requires_restart_before_acquisition_or_node_execution(self):
        import browser_runtime

        with self._browser_fixture() as fixture:
            browser_runtime.provision_browser()
            previous = fixture.receipt.read_bytes()
            fixture.recipe.write_bytes(fixture.recipe.read_bytes() + b"\n")
            fixture.run.reset_mock()
            fixture.node_output.reset_mock()
            fixture.observed.reset_mock()
            for operation in (browser_runtime.browser_recipe, browser_runtime.provision_browser):
                with self.subTest(operation=operation.__name__):
                    with self.assertRaisesRegex(ValueError, "restart"):
                        operation()
            fixture.run.assert_not_called()
            fixture.node_output.assert_not_called()
            fixture.observed.assert_not_called()
            self.assertEqual(fixture.receipt.read_bytes(), previous)

    def test_malformed_browser_receipts_fail_without_overwrite_or_acquisition(self):
        import browser_runtime

        with self._browser_fixture() as fixture:
            browser_runtime.provision_browser()
            original = json.loads(fixture.receipt.read_bytes())
            malformed = [b"{broken JSON", b"[]", b'{"schema_version":2,"hosts":{}}']
            for field, replacement in (
                    ("schema_version", 99), ("host", None), ("recipe", []), ("closure", [])):
                value = deepcopy(original)
                value[field] = replacement
                malformed.append(json.dumps(value).encode())
            for field in ("host", "recipe", "closure"):
                value = deepcopy(original)
                del value[field]
                malformed.append(json.dumps(value).encode())
            for field, replacement in (("sha256", "not-a-digest"), ("size", -1)):
                value = deepcopy(original)
                value["recipe"][field] = replacement
                malformed.append(json.dumps(value).encode())
            for field in ("sha256", "size"):
                value = deepcopy(original)
                del value["recipe"][field]
                malformed.append(json.dumps(value).encode())
            for field in ("node", "packages", "engines"):
                value = deepcopy(original)
                value["closure"][field] = []
                malformed.append(json.dumps(value).encode())
                del value["closure"][field]
                malformed.append(json.dumps(value).encode())
            for content in malformed:
                with self.subTest(receipt=content):
                    fixture.receipt.write_bytes(content)
                    fixture.run.reset_mock()
                    fixture.node_output.reset_mock()
                    fixture.observed.reset_mock()
                    for operation in (browser_runtime.browser_recipe, browser_runtime.provision_browser):
                        with self.subTest(operation=operation.__name__):
                            with self.assertRaisesRegex(ValueError, "tools/provision_native.py --browser"):
                                operation()
                            self.assertEqual(fixture.receipt.read_bytes(), content)
                    fixture.run.assert_not_called()
                    fixture.node_output.assert_not_called()
                    fixture.observed.assert_not_called()

    def test_explicit_browser_preparation_replaces_stale_or_foreign_local_receipts(self):
        import browser_runtime

        with self._browser_fixture() as fixture:
            browser_runtime.provision_browser()
            maintained = self._browser_file_state(fixture.root, maintained_only=True)
            original = json.loads(fixture.receipt.read_bytes())
            for reason in ("host", "recipe"):
                with self.subTest(reason=reason):
                    previous = deepcopy(original)
                    if reason == "host":
                        previous["host"] = "linux-x86_64"
                    else:
                        previous["recipe"]["sha256"] = "0" * 64
                    fixture.receipt.write_text(json.dumps(previous))
                    before = fixture.receipt.read_bytes()
                    record = browser_runtime.provision_browser()
                    self.assertNotEqual(fixture.receipt.read_bytes(), before)
                    self.assertEqual(json.loads(fixture.receipt.read_bytes()), {
                        "schema_version": 1, "host": "darwin-arm64",
                        "recipe": browser_runtime.file_facts(fixture.recipe), "closure": record})
                    self.assertEqual(
                        self._browser_file_state(fixture.root, maintained_only=True), maintained)

    def test_failed_browser_preparation_preserves_previous_receipt_bytes(self):
        import browser_runtime

        for existing in (False, True):
            for stage in ("npm", "engines", "metadata", "publish"):
                with self.subTest(existing=existing, stage=stage), self._browser_fixture() as fixture:
                    if existing:
                        browser_runtime.provision_browser()
                    before = fixture.receipt.read_bytes() if existing else None
                    maintained = self._browser_file_state(fixture.root, maintained_only=True)

                    def acquire(command, **kwargs):
                        if (stage == "npm" and command[2] == "ci" or
                                stage == "engines" and command[2] == "install"):
                            raise RuntimeError("controlled preparation failure")
                        return fixture.acquire(command, **kwargs)

                    with ExitStack() as stack:
                        fixture.run.side_effect = acquire
                        if stage == "metadata":
                            fixture.observed.side_effect = RuntimeError("controlled preparation failure")
                        if stage == "publish":
                            stack.enter_context(patch.object(
                                browser_runtime.os, "replace",
                                side_effect=RuntimeError("controlled preparation failure")))
                        with self.assertRaisesRegex(RuntimeError, "controlled preparation failure"):
                            browser_runtime.provision_browser()
                    if existing:
                        self.assertEqual(fixture.receipt.read_bytes(), before)
                    else:
                        self.assertFalse(fixture.receipt.exists())
                    self.assertEqual(
                        self._browser_file_state(fixture.root, maintained_only=True), maintained)

    def test_invalid_browser_acquisition_preserves_previous_receipt_bytes(self):
        import browser_runtime

        for existing in (False, True):
            for mutation in ("package-version", "playwright-version", "engine-revision", "engine-version"):
                with self.subTest(existing=existing, mutation=mutation), self._browser_fixture() as fixture:
                    if existing:
                        browser_runtime.provision_browser()
                    before = fixture.receipt.read_bytes() if existing else None
                    maintained = self._browser_file_state(fixture.root, maintained_only=True)
                    if mutation == "playwright-version":
                        fixture.metadata["playwright"] = "0.0.0"
                    elif mutation.startswith("engine-"):
                        field = mutation.removeprefix("engine-")
                        fixture.metadata["engines"]["chromium"][field] = "0"

                    def acquire(command, **kwargs):
                        result = fixture.acquire(command, **kwargs)
                        if mutation == "package-version" and command[2] == "ci":
                            (fixture.packages / "node_modules/playwright/package.json").write_text(
                                '{"version":"0.0.0"}')
                        return result

                    fixture.run.side_effect = acquire
                    with self.assertRaises(ValueError):
                        browser_runtime.provision_browser()
                    if existing:
                        self.assertEqual(fixture.receipt.read_bytes(), before)
                    else:
                        self.assertFalse(fixture.receipt.exists())
                    self.assertEqual(
                        self._browser_file_state(fixture.root, maintained_only=True), maintained)

    def test_browser_receipt_binds_actual_node_version_binary_libraries_and_host(self):
        import browser_runtime

        with self._browser_fixture() as fixture:
            browser_runtime.provision_browser()
            previous = fixture.receipt.read_bytes()
            maintained = self._browser_file_state(fixture.root, maintained_only=True)
            browser_runtime.browser_recipe()
            for mutation in ("version", "binary", "library", "host"):
                with self.subTest(mutation=mutation), ExitStack() as stack:
                    metadata = deepcopy(fixture.metadata)
                    node_bytes = fixture.node.read_bytes()
                    library_bytes = fixture.library.read_bytes()
                    if mutation == "version":
                        metadata["node"]["version"] = "v30.0.0"
                    elif mutation == "binary":
                        fixture.node.write_bytes(b"different supported Node bytes")
                    elif mutation == "library":
                        fixture.library.write_bytes(b"different library bytes")
                    else:
                        stack.enter_context(patch.object(
                            browser_runtime.platform, "version", return_value="another OS build"))
                    fixture.observed.reset_mock()
                    try:
                        with patch.object(browser_runtime, "_runtime_metadata", return_value=metadata):
                            with self.assertRaisesRegex(ValueError, "pinned Node"):
                                browser_runtime.browser_recipe()
                    finally:
                        fixture.node.write_bytes(node_bytes)
                        fixture.library.write_bytes(library_bytes)
                    self.assertEqual(fixture.receipt.read_bytes(), previous)
                    self.assertEqual(
                        self._browser_file_state(fixture.root, maintained_only=True), maintained)
            browser_runtime.browser_recipe()

    def test_browser_receipt_rejects_package_and_engine_membership_changes(self):
        import browser_runtime

        with self._browser_fixture() as fixture:
            browser_runtime.provision_browser()
            previous = fixture.receipt.read_bytes()
            maintained = self._browser_file_state(fixture.root, maintained_only=True)
            closures = [("packages", fixture.packages / "node_modules/platform-fixture", "chromium")]
            closures.extend((engine, Path(item["executable"]).parent / "resources", engine)
                            for engine, item in fixture.metadata["engines"].items())
            for name, directory, engine in closures:
                for mutation in ("added", "deleted", "changed"):
                    with self.subTest(closure=name, mutation=mutation):
                        member = directory / ("extra-member" if mutation == "added" else "support")
                        original = member.read_bytes() if member.exists() else None
                        if mutation == "deleted":
                            member.unlink()
                        else:
                            member.write_bytes(b"unrecorded installed closure bytes")
                        fixture.observed.reset_mock()
                        try:
                            with self.assertRaisesRegex(ValueError, "pinned (Node/npm|browser engine)"):
                                browser_runtime.browser_recipe(engine)
                            if name == "packages":
                                fixture.observed.assert_not_called()
                        finally:
                            if original is None:
                                member.unlink()
                            else:
                                member.write_bytes(original)
                        self.assertEqual(fixture.receipt.read_bytes(), previous)
                        self.assertEqual(
                            self._browser_file_state(fixture.root, maintained_only=True), maintained)
            for engine in browser_runtime.ENGINES:
                browser_runtime.browser_recipe(engine)

    def test_non_wasm_setup_preflight_does_not_discover_node(self):
        import browser_runtime
        import llvm_lipo
        import provision_native
        args = SimpleNamespace(scope="rust", rust_std=False, install_tools=False, maven=False,
                               python=False, browser=False, record=False, ndk_archive=None)
        with patch.object(browser_runtime, "resolve_node", side_effect=AssertionError("unrelated Node discovery")), \
                patch.object(provision_native, "host_key", return_value="darwin-arm64"), \
                patch.object(provision_native, "require_executable", return_value=Path("/compiler")), \
                patch.object(provision_native, "selected_targets", return_value=()), \
                patch.object(llvm_lipo, "select", side_effect=AssertionError("unrelated llvm-lipo discovery")):
            self.assertEqual(provision_native.preflight("rust", args, {}), ((), None))

    def test_pinned_archive_integrity_and_existing_tool_preservation(self):
        import provision_native
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            archive = directory / "tool.tar"
            with tarfile.open(archive, "w") as stream:
                member = tarfile.TarInfo("tool/bin/compiler")
                member.size = 8
                stream.addfile(member, io.BytesIO(b"compiler"))
            pin = proof.facts(archive)
            provision_native.verify(archive, pin)
            destination = directory / "installed"
            provision_native.extract(archive, destination)
            self.assertEqual((destination / "bin/compiler").read_bytes(), b"compiler")
            with self.assertRaisesRegex(ValueError, "overwrite"):
                provision_native.extract(archive, destination)
            archive.write_bytes(b"altered")
            with self.assertRaisesRegex(ValueError, "checksum"):
                provision_native.verify(archive, pin)


class AndroidHostTests(unittest.TestCase):
    """Synthetic local custody and real ELF audits; never claim native execution."""

    @contextmanager
    def compatibility_fixture(self):
        import android_host
        with ExitStack() as stack:
            root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
            stack.enter_context(patch.object(proof, "ROOT", root))
            stack.enter_context(patch.object(android_host.platform, "system", return_value="Linux"))
            stack.enter_context(patch.object(android_host.platform, "machine", return_value="aarch64"))
            stack.enter_context(patch.dict(os.environ, {}, clear=True))
            interpreter = root / "qemu-x86_64"
            interpreter.write_bytes(elf("arm64", dependencies=(), glibc=None))
            interpreter.chmod(0o755)
            runtime = root / "runtime"
            (runtime / "lib64").mkdir(parents=True)
            for name in ("ld-linux-x86-64.so.2", "libc.so.6"):
                (runtime / "lib64" / name).write_bytes(elf("x86_64", dependencies=(), glibc=None))
            notice = root / "COPYING"
            notice.write_text("Synthetic host-only source/license evidence, not a redistribution grant")
            document = root / "source-license.json"
            document.write_text(json.dumps({
                "emulator": {"sha256": proof.facts(interpreter)["sha256"],
                             "source_url": "https://example.invalid/qemu-source", "notices": [str(notice)]},
                "runtime": {"source_url": "https://example.invalid/runtime-source", "notices": [str(notice)]}}))
            os.environ.update(QEMU_LD_PREFIX=str(runtime), BARRY_ANDROID_HOST_PROVENANCE=str(document))
            binfmt = root / "binfmt"
            binfmt.mkdir()
            (binfmt / "status").write_text("enabled\n")
            handler = binfmt / "administrator-selected-name"
            handler.write_text("enabled\ninterpreter " + str(interpreter) + "\nflags: \noffset 0\n"
                               "magic 7f454c4602010100000000000000000002003e00\n"
                               "mask ffffffffffffff000000000000000000feffffff\n")
            stack.enter_context(patch.object(android_host, "BINFMT", binfmt))
            run = stack.enter_context(patch.object(android_host, "_run", return_value=SimpleNamespace(
                stdout="qemu-x86_64 version 10.1.0\n", stderr="")))
            yield SimpleNamespace(root=root, runtime=runtime, interpreter=interpreter, handler=handler,
                                  binfmt=binfmt, document=document, notice=notice, host=android_host, run=run)

    def ndk_fixture(self, fixture):
        ndk = fixture.root / "ndk"
        ndk.mkdir()
        (ndk / "source.properties").write_text("Pkg.Revision = 27.2.12479018\n")
        tools = ndk / "toolchains/llvm/prebuilt/linux-x86_64"
        for name in ("bin", "lib", "sysroot"):
            (tools / name).mkdir(parents=True)
        for triple in fixture.host.TRIPLES:
            driver = tools / "bin" / (triple + "24-clang")
            driver.write_bytes(b"synthetic driver; subprocess boundary replaced in this test")
            driver.chmod(0o755)
        return ndk

    def test_arm_spellings_capture_confined_runtime_and_portable_projection(self):
        with self.compatibility_fixture() as fixture:
            for machine in ("arm64", "aarch64"):
                with patch.object(fixture.host.platform, "machine", return_value=machine):
                    custody = fixture.host.inspect()
                    self.assertEqual(custody["producer_host"], "linux-arm64")
                    self.assertEqual(custody["mode"], "qemu")
                    fixture.host.validate(custody, custody["files"])
                    with patch.object(Path, "open", side_effect=AssertionError("portable producer path access")):
                        fixture.host.validate(custody, custody["files"])
            (fixture.runtime / "lib64/loader-alias").symlink_to("ld-linux-x86-64.so.2")
            custody = fixture.host.inspect()
            fixture.host.validate(custody, custody["files"])
            self.assertTrue(any(fact.get("type") == "symlink" for fact in custody["files"].values()))

    def test_handler_status_magic_mask_flags_and_interpreter_fail_closed(self):
        with self.compatibility_fixture() as fixture:
            original = fixture.handler.read_text()
            for content in (original.replace("enabled", "disabled"),
                            original.replace("3e00", "b700"), original.replace("feffffff", "feff0000"),
                            original.replace("flags: ", "flags: F"), original.replace("flags: ", "flags: P"),
                            original.replace("offset 0", "offset 1")):
                with self.subTest(content=content):
                    fixture.handler.write_text(content)
                    with self.assertRaises(ValueError):
                        fixture.host.inspect()
            fixture.handler.write_text(original)
            (fixture.binfmt / "status").write_text("disabled\n")
            with self.assertRaises(ValueError):
                fixture.host.inspect()
            (fixture.binfmt / "status").write_text("enabled\n")
            fixture.interpreter.write_bytes(elf("x86_64", dependencies=(), glibc=None))
            with self.assertRaises(ValueError):
                fixture.host.inspect()
            fixture.interpreter.unlink()
            with self.assertRaises(ValueError):
                fixture.host.inspect()

    def test_runtime_membership_source_license_and_environment_drift_fail_closed(self):
        with self.compatibility_fixture() as fixture:
            custody = fixture.host.inspect()
            for name in ("QEMU_SET_ENV", "QEMU_UNSET_ENV", "QEMU_GDB", "QEMU_CPU", "QEMU_PATH", "LD_PRELOAD"):
                with self.subTest(name=name), patch.dict(os.environ, {name: "conflict"}), self.assertRaises(ValueError):
                    fixture.host.inspect()
            outside = fixture.root / "outside"
            outside.write_bytes(b"unconfined")
            link = fixture.runtime / "escape"
            link.symlink_to(outside)
            with self.assertRaises(ValueError):
                fixture.host.inspect()
            link.unlink()
            added = fixture.runtime / "new-member"
            added.write_bytes(b"membership drift")
            with self.assertRaisesRegex(ValueError, "drift"):
                fixture.host.recheck(custody)
            added.unlink()
            fixture.notice.write_text("changed source/license evidence")
            with self.assertRaisesRegex(ValueError, "drift"):
                fixture.host.recheck(custody)
            fixture.document.unlink()
            with self.assertRaises(ValueError):
                fixture.host.inspect()

    def test_both_api24_probes_audit_child_linker_outputs_and_remove_temporary_files(self):
        with self.compatibility_fixture() as fixture:
            ndk = self.ndk_fixture(fixture)
            custody = fixture.host.inspect()
            api = 24
            alignment = 16384
            fail_link = False

            def execute(args, env):
                args = list(map(str, args))
                if "-o" in args:
                    if fail_link:
                        raise subprocess.CalledProcessError(1, args)
                    architecture = "arm64" if "aarch64" in args[0] else "x86_64"
                    Path(args[args.index("-o") + 1]).write_bytes(elf(
                        architecture, glibc=None, dependencies=(), exports=("barry_host_probe",),
                        android_api=api, alignment=alignment))
                return SimpleNamespace(stdout="qemu-x86_64 version 10.1.0", stderr="")

            fixture.run.side_effect = execute
            fixture.host.probe_ndk(ndk, custody)
            linked = [call.args[0] for call in fixture.run.call_args_list if "-o" in call.args[0]]
            self.assertEqual(len(linked), 2)
            self.assertEqual([Path(call[0]).name for call in linked], [triple + "24-clang" for triple in fixture.host.TRIPLES])
            self.assertTrue(all("-Wl,-z,max-page-size=16384" in call for call in linked))
            self.assertEqual(list((fixture.root / ".tools/android-host-probes").iterdir()), [])
            api = 25
            with self.assertRaisesRegex(ValueError, "API note"):
                fixture.host.probe_ndk(ndk, custody)
            self.assertEqual(list((fixture.root / ".tools/android-host-probes").iterdir()), [])
            api, alignment = 24, 4096
            with self.assertRaisesRegex(ValueError, "16KiB"):
                fixture.host.probe_ndk(ndk, custody)
            alignment, fail_link = 16384, True
            with self.assertRaises(subprocess.CalledProcessError):
                fixture.host.probe_ndk(ndk, custody)
            self.assertEqual(list((fixture.root / ".tools/android-host-probes").iterdir()), [])

    def test_app_preflight_executes_sdk_ninja_zipalign_cached_aapt2_and_cmake_children(self):
        with self.compatibility_fixture() as fixture:
            custody = fixture.host.inspect()
            sdk, gradle = fixture.root / "sdk", fixture.root / "gradle"
            archive = gradle / "caches/modules-2/files-2.1/com.android.tools.build/aapt2/8.7.3-12006047/hash/aapt2-8.7.3-12006047-linux.jar"
            archive.parent.mkdir(parents=True)
            with zipfile.ZipFile(archive, "w") as stream:
                stream.writestr("aapt2", b"unchanged cached fixture bytes")
            fixture.host.preflight_app(sdk, gradle, custody)
            commands = [list(map(str, call.args[0])) for call in fixture.run.call_args_list]
            for name in ("cmake", "ninja", "zipalign", "aapt2"):
                self.assertTrue(any(Path(command[0]).name == name for command in commands), name)
            self.assertEqual(sum("--build" in command for command in commands), 2)
            self.assertFalse((fixture.root / "build").exists())
            self.assertEqual(list((fixture.root / ".tools/android-host-probes").iterdir()), [])
            archive.unlink()
            with self.assertRaisesRegex(ValueError, "aapt2"):
                fixture.host.preflight_app(sdk, gradle, custody)


class AndroidSetupTests(unittest.TestCase):
    """Consumer-visible setup boundaries using authenticated tiny host archives."""

    def setUp(self):
        import android_ndk
        import provision_native
        self.ndk, self.provision = android_ndk, provision_native
        import android_host
        self.android_host = android_host
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        temporary = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.root = Path(temporary).resolve()
        self.prefix = self.root / "tools"
        self.archive = self.root / "ndk.zip"
        self.raw = "\nSample  license\n\nJanuary 16, 2019\n"
        normalized = "Sample license\n\nJanuary 16, 2019"
        self.acceptance = hashlib.sha1(normalized.encode()).hexdigest()
        self.metadata = (
            '<repository><license id="android-sdk-license">' + self.raw
            + '</license><remotePackage path="ndk;27.2.12479018">'
            '<uses-license ref="android-sdk-license"/></remotePackage></repository>').encode()
        self.stack.enter_context(patch.dict(os.environ, {}, clear=True))
        os.environ["HOME"] = str(self.root / "home")
        self.stack.enter_context(patch.object(provision_native, "PREFIX", self.prefix))
        self.stack.enter_context(patch.object(proof, "ROOT", self.root))
        self.stack.enter_context(patch.object(android_ndk, "RAW_SHA256", hashlib.sha256(self.raw.encode()).hexdigest()))
        self.stack.enter_context(patch.object(android_ndk, "NORMALIZED_SHA256", hashlib.sha256(normalized.encode()).hexdigest()))
        self.stack.enter_context(patch.object(android_ndk, "ACCEPTANCE", self.acceptance))
        self.stack.enter_context(patch.object(android_ndk, "host_tag", return_value="linux-x86_64"))
        self.write_archive()
        self.pin = {"version": android_ndk.VERSION, "sdk": True,
                    "destination": "android-ndk-" + android_ndk.VERSION,
                    "url": "https://dl.google.com/android/repository/android-ndk-r27c-linux.zip",
                    "sha256": proof.facts(self.archive)["sha256"]}
        self.stack.enter_context(patch.object(provision_native, "host_pins", return_value={"ndk": self.pin}))
        self.network = self.stack.enter_context(patch.object(
            provision_native.urllib.request, "urlopen", side_effect=self.response))
        self.stack.enter_context(patch.object(provision_native.subprocess, "run",
                                             side_effect=AssertionError("setup must not execute downloaded tools")))
        self.execution = self.stack.enter_context(patch.object(
            android_host, "inspect", return_value={"mode": "direct", "producer_host": "linux-x86_64"}))
        self.probe = self.stack.enter_context(patch.object(android_host, "probe_ndk", return_value=None))

    def write_archive(self, *, members=None):
        tools = "android-ndk/toolchains/llvm/prebuilt/linux-x86_64/"
        members = members or {
            "android-ndk/source.properties": ("Pkg.Revision = 27.2.12479018\n", 0o644),
            "android-ndk/NOTICE": ("fixture notice", 0o644),
            tools + "bin/aarch64-linux-android24-clang": ("fixture executable", 0o755),
            tools + "bin/x86_64-linux-android24-clang": ("fixture executable", 0o755),
            tools + "lib/fixture": ("library", 0o644),
            tools + "sysroot/fixture": ("sysroot", 0o644)}
        with zipfile.ZipFile(self.archive, "w") as archive:
            for name, (content, mode) in members.items():
                member = zipfile.ZipInfo(name)
                member.external_attr = (0o100000 | mode) << 16
                archive.writestr(member, content)

    def response(self, url):
        if url == self.ndk.REPOSITORY:
            return io.BytesIO(self.metadata)
        if url == self.pin["url"]:
            return io.BytesIO(self.archive.read_bytes())
        raise AssertionError(f"unexpected network request: {url}")

    def setup(self, **kwargs):
        return self.ndk.ensure({}, ("android-arm64", "android-x86_64"), **kwargs)

    def test_missing_compatibility_precedes_ndk_and_license_mutation(self):
        self.execution.side_effect = ValueError("missing enabled binfmt/QEMU/runtime prerequisite")
        with self.assertRaisesRegex(ValueError, "prerequisite"):
            self.setup()
        self.assertFalse(self.prefix.exists())
        self.network.assert_not_called()
        self.probe.assert_not_called()
        self.assertIsNone(self.ndk.ensure({}, ("linux-arm64",)))

    def test_intel_producer_rejected_before_android_lock_or_acquisition(self):
        with patch.object(proof.platform, "system", return_value="Darwin"), \
                patch.object(proof.platform, "machine", return_value="AMD64"), \
                self.assertRaisesRegex(ValueError, "macOS x86_64 is a target/consumer only"):
            self.setup()
        self.assertFalse(self.prefix.exists())
        self.execution.assert_not_called()
        self.network.assert_not_called()
        self.probe.assert_not_called()

    def test_failed_child_linker_probe_never_publishes_ndk_or_acceptance(self):
        self.probe.side_effect = subprocess.CalledProcessError(1, "official API24 clang child ld.lld")
        with self.assertRaises(subprocess.CalledProcessError):
            self.setup()
        self.assertFalse((self.prefix / self.pin["destination"]).exists())
        self.assertFalse((self.prefix / "licenses").exists())
        self.assertFalse((self.prefix / "provisioned.json").exists())

    def test_compatibility_drift_cannot_be_authorized_by_ndk_continuation(self):
        self.prefix.mkdir()
        receipt = self.prefix / "provisioned.json"
        previous = {"android_host_execution": {"mode": "qemu", "identity": "prior-identity"}}
        receipt.write_text(json.dumps(previous))
        before = receipt.read_bytes()
        with self.assertRaisesRegex(ValueError, "compatibility drift"):
            self.setup(continue_receipt=True)
        self.assertEqual(receipt.read_bytes(), before)
        self.network.assert_not_called()
        self.assertFalse((self.prefix / "licenses").exists())

    def test_sdk_normalization_preserves_blank_lines_and_precedes_hashing(self):
        text = "\n  one \t two\nthree\n\n four  five \n"
        self.assertEqual(self.ndk.normalize_license(text), "one two three\n\nfour five")
        facts = self.ndk.agreement(self.metadata)
        self.assertEqual(facts["acceptance_sha1"], self.acceptance)
        self.assertNotEqual(facts["acceptance_sha1"], hashlib.sha1(self.raw.encode()).hexdigest())

    def test_package_reference_text_and_normalized_identity_fail_closed(self):
        for content in (
                self.metadata.replace(b"ndk;27.2.12479018", b"ndk;26.0"),
                self.metadata.replace(b'ref="android-sdk-license"', b'ref="unrelated-license"'),
                self.metadata.replace(b"Sample", b"Changed"),
                self.metadata.replace(b"</repository>", b'<remotePackage path="ndk;27.2.12479018"/></repository>')):
            with self.subTest(content=content), self.assertRaises(ValueError):
                self.ndk.agreement(content)
        with patch.object(self.ndk, "NORMALIZED_SHA256", "0" * 64), self.assertRaises(ValueError):
            self.ndk.agreement(self.metadata)

    def test_acquisition_acceptance_and_offline_reuse_preserve_existing_entries(self):
        sdk = self.root / "sdk"
        licenses = sdk / "licenses"
        licenses.mkdir(parents=True)
        accepted = licenses / "android-sdk-license"
        accepted.write_bytes(b"previous-hash")
        unrelated = licenses / "unrelated"
        unrelated.write_bytes(b"unchanged")
        os.environ["ANDROID_HOME"] = str(sdk)
        setup = self.setup()
        selected = Path(setup["installation"])
        self.assertTrue((selected / "source.properties").is_file())
        self.assertTrue(accepted.read_bytes().startswith(b"previous-hash"))
        self.assertEqual([line for line in accepted.read_bytes().splitlines() if line],
                         [b"previous-hash", self.acceptance.encode()])
        self.assertEqual(unrelated.read_bytes(), b"unchanged")
        before = {path: (path.read_bytes(), path.stat().st_mtime_ns)
                  for path in (accepted, unrelated, selected / "source.properties")}
        self.network.side_effect = AssertionError("cached reuse must stay offline")
        self.setup()
        self.assertEqual(before, {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in before})

    def test_sdk_manager_append_during_metadata_fetch_is_preserved(self):
        sdk = self.root / "sdk"
        accepted = sdk / "licenses/android-sdk-license"
        accepted.parent.mkdir(parents=True)
        accepted.write_bytes(b"previous-hash")
        os.environ["ANDROID_HOME"] = str(sdk)

        def concurrent_response(url):
            if url == self.ndk.REPOSITORY:
                with accepted.open("ab") as stream:
                    stream.write(b"\nconcurrent-sdk-hash\n")
            return self.response(url)

        self.network.side_effect = concurrent_response
        self.setup()
        self.assertTrue(accepted.read_bytes().startswith(b"previous-hash\nconcurrent-sdk-hash\n"))
        self.assertEqual([line for line in accepted.read_bytes().splitlines() if line],
                         [b"previous-hash", b"concurrent-sdk-hash", self.acceptance.encode()])

    def test_unterminated_sdk_append_during_acceptance_write_preserves_both_tokens(self):
        accepted = self.prefix / "licenses/android-sdk-license"
        accepted.parent.mkdir(parents=True)
        previous = b"1" * 40
        concurrent = b"2" * 40
        accepted.write_bytes(previous + b"\n")
        original_write = self.ndk.os.write

        def concurrent_write(descriptor, record):
            with accepted.open("ab") as stream:
                stream.write(b"\n" + concurrent)
            return original_write(descriptor, record)

        with patch.object(self.ndk.os, "write", side_effect=concurrent_write):
            self.ndk.append_acceptance(accepted)
        self.assertTrue(accepted.read_bytes().startswith(previous + b"\n"))
        self.assertEqual([line for line in accepted.read_bytes().splitlines() if line],
                         [previous, concurrent, self.acceptance.encode()])

    def test_whitespace_wrapped_token_needs_a_canonical_sdk_line(self):
        accepted = self.prefix / "licenses/android-sdk-license"
        accepted.parent.mkdir(parents=True)
        malformed = b" " + self.acceptance.encode() + b" \n"
        accepted.write_bytes(malformed)
        self.setup()
        self.assertTrue(accepted.read_bytes().startswith(malformed))
        self.assertEqual(accepted.read_bytes().splitlines().count(self.acceptance.encode()), 1)

    def test_agreement_uses_the_sdk_containing_the_selected_ndk(self):
        other = self.root / "other-sdk"
        other_license = other / "licenses/android-sdk-license"
        other_license.parent.mkdir(parents=True)
        other_license.write_bytes(b"other-sdk-existing-hash\n")
        selected_sdk = self.root / "selected-sdk"
        installed = selected_sdk / "ndk" / self.ndk.VERSION
        self.provision.extract(self.archive, installed, validate=self.ndk.validate)
        os.environ["ANDROID_HOME"] = str(other)
        os.environ["ANDROID_SDK_ROOT"] = str(selected_sdk)
        result = self.setup()
        expected = selected_sdk / "licenses/android-sdk-license"
        self.assertEqual(Path(result["agreement"]["acceptance_file"]), expected)
        self.assertEqual([line for line in expected.read_bytes().splitlines() if line],
                         [self.acceptance.encode()])
        self.assertEqual(other_license.read_bytes(), b"other-sdk-existing-hash\n")

    def test_explicit_ndk_root_is_reused_without_archive_download(self):
        installed = self.root / "explicit-ndk"
        self.provision.extract(self.archive, installed, validate=self.ndk.validate)
        os.environ["ANDROID_NDK_ROOT"] = str(installed)
        result = self.setup()
        self.assertEqual(Path(result["installation"]), installed)
        self.assertEqual([call.args[0] for call in self.network.call_args_list], [self.ndk.REPOSITORY])

    def test_android_studio_default_sdk_is_discovered_without_environment(self):
        installed = Path(os.environ["HOME"]) / "Library/Android/sdk/ndk" / self.ndk.VERSION
        self.provision.extract(self.archive, installed, validate=self.ndk.validate)
        with patch.object(self.ndk.sys, "platform", "darwin"):
            result = self.setup()
        self.assertEqual(Path(result["installation"]), installed)
        self.assertEqual([call.args[0] for call in self.network.call_args_list], [self.ndk.REPOSITORY])

    def test_concurrent_metadata_cache_creation_is_not_overwritten(self):
        cache = self.prefix / "downloads/ndk-repository.xml"

        def concurrent_response(url):
            if url == self.ndk.REPOSITORY:
                cache.parent.mkdir(parents=True, exist_ok=True)
                cache.write_bytes(b"preserve-concurrent-cache")
            return self.response(url)

        self.network.side_effect = concurrent_response
        with self.assertRaises(ValueError):
            self.setup()
        self.assertEqual(cache.read_bytes(), b"preserve-concurrent-cache")

    def test_incompatible_explicit_install_is_preserved_while_cache_is_acquired(self):
        older = self.root / "older"
        older.mkdir()
        properties = older / "source.properties"
        properties.write_text("Pkg.Revision = 26.0\n")
        os.environ["ANDROID_NDK_HOME"] = str(older)
        result = self.setup()
        self.assertNotEqual(Path(result["installation"]), older)
        self.assertEqual(properties.read_text(), "Pkg.Revision = 26.0\n")
        self.assertEqual(os.environ["ANDROID_NDK_HOME"], result["installation"])

    def test_valid_sdk_install_wins_without_archive_download(self):
        sdk = self.root / "sdk"
        installed = sdk / "ndk" / self.ndk.VERSION
        self.provision.extract(self.archive, installed, validate=self.ndk.validate)
        os.environ["ANDROID_HOME"] = str(sdk)
        result = self.setup()
        self.assertEqual(Path(result["installation"]), installed)
        self.assertEqual([call.args[0] for call in self.network.call_args_list], [self.ndk.REPOSITORY])

    def test_non_android_and_read_only_discovery_have_no_setup_side_effects(self):
        self.assertIsNone(self.ndk.ensure({}, ("linux-x86_64",)))
        self.assertIsNone(self.ndk.discover(self.prefix))
        self.assertFalse(self.prefix.exists())
        self.network.assert_not_called()
        with self.assertRaises(ValueError):
            self.ndk.ensure({}, ("linux-x86_64",), archive=self.archive)

    def test_checksum_failure_never_extracts_or_accepts(self):
        self.pin["sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            self.setup()
        self.assertFalse((self.prefix / ("android-ndk-" + self.ndk.VERSION)).exists())
        self.assertFalse((self.prefix / "licenses").exists())

    def test_conflicting_or_symlink_destination_is_never_overwritten(self):
        destination = self.prefix / ("android-ndk-" + self.ndk.VERSION)
        destination.mkdir(parents=True)
        sentinel = destination / "user-file"
        sentinel.write_bytes(b"preserve")
        with self.assertRaises(ValueError):
            self.setup()
        self.assertEqual(sentinel.read_bytes(), b"preserve")
        self.network.assert_not_called()
        sentinel.unlink()
        destination.rmdir()
        destination.symlink_to(self.root / "absent")
        with self.assertRaises(ValueError):
            self.setup()
        self.assertTrue(destination.is_symlink())

    def test_escaping_archive_and_missing_host_driver_never_publish(self):
        for members in ({"../outside": ("escape", 0o755)},
                        {"android-ndk/source.properties": ("Pkg.Revision = 27.2.12479018\n", 0o644)}):
            self.write_archive(members=members)
            self.pin["sha256"] = proof.facts(self.archive)["sha256"]
            with self.assertRaises(ValueError):
                self.setup(archive=self.archive)
            self.assertFalse((self.prefix / ("android-ndk-" + self.ndk.VERSION)).exists())
            self.assertFalse((self.root / "outside").exists())
        self.network.assert_not_called()

    def test_atomic_publication_rejects_even_an_empty_conflicting_directory(self):
        source = self.root / "source"
        destination = self.root / "destination"
        source.mkdir()
        destination.mkdir()
        with self.assertRaises(ValueError):
            self.ndk.publish_exclusive(source, destination)
        self.assertTrue(source.is_dir())
        self.assertEqual(list(destination.iterdir()), [])

    def test_concurrent_setup_rechecks_and_downloads_once(self):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(lambda _: self.setup(), range(2)))
        self.assertEqual(results[0]["installation"], results[1]["installation"])
        self.assertEqual([call.args[0] for call in self.network.call_args_list].count(self.pin["url"]), 1)
        accepted = self.prefix / "licenses/android-sdk-license"
        self.assertEqual(accepted.read_text().split(), [self.acceptance])

    def test_agreement_cache_corruption_and_license_symlinks_fail_closed(self):
        self.setup()
        cache = self.prefix / "downloads/ndk-repository.xml"
        cache.write_bytes(self.metadata.replace(b"Sample", b"forged"))
        self.network.side_effect = AssertionError("corrupt cache must not be silently replaced")
        with self.assertRaises(ValueError):
            self.setup()
        cache.write_bytes(self.metadata)
        accepted = self.prefix / "licenses/android-sdk-license"
        accepted.unlink()
        outside = self.root / "user-license"
        outside.write_bytes(b"preserve")
        accepted.symlink_to(outside)
        with self.assertRaises(ValueError):
            self.setup()
        self.assertEqual(outside.read_bytes(), b"preserve")

    def test_cached_archive_and_existing_sdk_acceptance_work_without_metadata_network(self):
        downloads = self.prefix / "downloads"
        downloads.mkdir(parents=True)
        (downloads / self.pin["url"].rsplit("/", 1)[1]).write_bytes(self.archive.read_bytes())
        licenses = self.prefix / "licenses"
        licenses.mkdir()
        accepted = licenses / "android-sdk-license"
        content = b"previous\n" + self.acceptance.encode() + b"\n"
        accepted.write_bytes(content)
        mtime = accepted.stat().st_mtime_ns
        self.network.side_effect = AssertionError("authenticated cache and acceptance must stay offline")
        result = self.setup()
        self.assertIsNone(result["agreement"]["metadata_file"])
        self.assertEqual(result["agreement"]["package"], self.ndk.PACKAGE)
        self.assertEqual(accepted.read_bytes(), content)
        self.assertEqual(accepted.stat().st_mtime_ns, mtime)
        self.assertTrue((Path(result["installation"]) / "source.properties").is_file())

    def test_unselected_jdk_receipt_members_retire_even_when_installation_is_absent(self):
        obsolete = self.root / "missing-prior-jdk"
        modern = self.root / "modern-jdk"
        previous = {"files": {str(home / "bin" / name): {}
                              for home in (obsolete, modern) for name in ("java", "javac")}}
        self.assertEqual(self.ndk.retired_jdk_roots(previous, self.root, modern), {obsolete})

    def test_provisioning_records_maven_dependencies_but_not_installed_barry_outputs(self):
        repository = self.root / "custom-m2"
        os.environ["BARRY_MAVEN_REPOSITORY"] = str(repository)
        artifact = repository / "de/firehead/barry/barry-consumers/0.3.0/barry-consumers-0.3.0.jar"
        plugin = repository / "de/firehead/barry-plugin/1/barry-plugin-1.jar"
        home = self.root / "jdk"
        launcher = self.prefix / "maven/bin/mvn"
        for path in (artifact, plugin, launcher, home / "lib/modules", self.root / "tools/native-provision.json"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"fixture")
        receipt = self.prefix / "provisioned.json"
        old = {"host": self.provision.host_key(), "files": {str(artifact): proof.facts(artifact)}}
        receipt.write_text(json.dumps(old))

        with patch.object(self.provision, "ROOT", self.root), \
                patch.object(self.provision, "maven_home", return_value=launcher.parent.parent), \
                patch.object(proof, "maven_executable", return_value=launcher), \
                patch.object(proof, "java_home", return_value=home), \
                patch.object(proof, "find_java_home", return_value=home):
            self.provision.record({"declaration_provenance": {}}, "android", (), java=True)

        files = json.loads(receipt.read_text())["files"]
        self.assertNotIn(str(artifact), files)
        self.assertNotIn(artifact.relative_to(self.root).as_posix(), files)
        self.assertEqual(proof.facts(plugin), files[plugin.relative_to(self.root).as_posix()])
        self.assertEqual(b"fixture", artifact.read_bytes())

    def test_receipt_continuation_retires_old_jdk_and_barry_outputs_but_rejects_tool_drift(self):
        import native_tools
        setup = self.setup()
        selected = Path(setup["installation"])
        compiler = self.root / "compiler"
        compiler.write_bytes(b"authenticated compiler")
        old_jdk = self.root / "historical-jdk"
        (old_jdk / "bin").mkdir(parents=True)
        (old_jdk / "release").write_text('JAVA_VERSION="1.8.0_402"\n')
        (old_jdk / "bin/java").write_bytes(b"preserved old runtime")
        old_ndk = self.root / "older-ndk"
        old_ndk.mkdir()
        (old_ndk / "source.properties").write_text("Pkg.Revision = 26.0\n")
        (old_ndk / "NOTICE").write_bytes(b"old notice")
        old_ndk_files = proof.inventory((old_ndk / "source.properties", old_ndk / "NOTICE"))
        repository = proof.maven_repository()
        installed = repository / "de/firehead/barry/barry-consumers/0.1.0/barry-consumers-0.1.0.jar"
        dependency = repository / "org/example/dependency/1/dependency-1.jar"
        for path in (installed, dependency):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"recorded artifact")
        files = proof.inventory((compiler, old_jdk / "release", old_jdk / "bin/java", installed, dependency))
        files.update(old_ndk_files)
        receipt = self.prefix / "provisioned.json"
        old = {"schema_version": 1, "host": self.provision.host_key(), "files": files,
               "versions": {"zig": "0.14.1", "ndk": "26.0"},
               "targets": {"android-arm64": old_ndk_files}, "notices": [str(old_ndk / "NOTICE")]}
        receipt.write_text(json.dumps(old))
        installed.write_bytes(b"new local build output")
        (old_ndk / "NOTICE").write_bytes(b"preserved incompatible installation")
        ndk_paths = [path for path in selected.rglob("*") if path.is_file()]
        current = proof.inventory((compiler, *ndk_paths))
        toolset = SimpleNamespace(inventory=current, inventories={"android-arm64": current})
        with patch.object(native_tools, "HostTools", return_value=toolset), \
                patch.object(proof, "find_java_home", return_value=None):
            self.ndk.continue_lock(self.provision, proof, ("android-arm64",), selected, setup)
            updated = json.loads(receipt.read_text())
            self.assertNotIn("historical-jdk/bin/java", updated["files"])
            self.assertEqual((old_jdk / "bin/java").read_bytes(), b"preserved old runtime")
            self.assertNotIn("older-ndk/NOTICE", updated["files"])
            self.assertEqual((old_ndk / "NOTICE").read_bytes(), b"preserved incompatible installation")
            self.assertNotIn(installed.relative_to(self.root).as_posix(), updated["files"])
            self.assertEqual(b"new local build output", installed.read_bytes())
            self.assertEqual(proof.facts(dependency), updated["files"][dependency.relative_to(self.root).as_posix()])
            self.assertEqual(updated["versions"]["zig"], "0.14.1")
            prior = receipt.read_bytes()
            self.ndk.continue_lock(self.provision, proof, ("android-arm64",), selected, setup)
            self.assertEqual(receipt.read_bytes(), prior)
            dependency.write_bytes(b"changed external dependency")
            with self.assertRaisesRegex(ValueError, "unrelated tool drift.*dependency-1.jar"):
                self.ndk.continue_lock(self.provision, proof, ("android-arm64",), selected, setup)
            self.assertEqual(receipt.read_bytes(), prior)
            dependency.write_bytes(b"recorded artifact")
            compiler.write_bytes(b"unexpected drift")
            toolset.inventory = proof.inventory((compiler, *ndk_paths))
            with self.assertRaises(ValueError):
                self.ndk.continue_lock(self.provision, proof, ("android-arm64",), selected, setup)
            self.assertEqual(receipt.read_bytes(), prior)
            compiler.write_bytes(b"authenticated compiler")
            driver = selected / "toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android24-clang"
            driver.write_bytes(b"changed cached driver")
            toolset.inventory = proof.inventory((compiler, *ndk_paths))
            with self.assertRaises(ValueError):
                self.ndk.continue_lock(self.provision, proof, ("android-arm64",), selected, setup)
            self.assertEqual(receipt.read_bytes(), prior)
        self.assertTrue(any(self.prefix.glob("provisioned-*.json")))

    def test_receipt_continuation_retains_the_path_selected_jdk(self):
        import native_tools
        setup = self.setup()
        selected = Path(setup["installation"])
        home = self.root / "path-jdk"
        (home / "bin").mkdir(parents=True)
        (home / "release").write_text('JAVA_VERSION="17"\n')
        for name in ("java", "javac"):
            path = home / "bin" / name
            path.write_text("#!/bin/sh\nexit 0\n")
            path.chmod(0o755)
        jdk_files = proof.inventory(path for path in home.rglob("*") if path.is_file())
        ndk_files = proof.inventory(path for path in selected.rglob("*") if path.is_file())
        receipt = self.prefix / "provisioned.json"
        receipt.write_text(json.dumps({
            "schema_version": 1, "host": self.provision.host_key(),
            "files": {**jdk_files, **ndk_files},
            "targets": {"java": jdk_files, "android-arm64": ndk_files},
            "notices": [], "versions": {},
        }))
        toolset = SimpleNamespace(inventory=ndk_files, inventories={"android-arm64": ndk_files})
        with patch.dict(os.environ, {"JAVA_HOME": "", "PATH": str(home / "bin")}), \
                patch.object(native_tools, "HostTools", return_value=toolset):
            self.ndk.continue_lock(self.provision, proof, ("android-arm64",), selected, setup)
        updated = json.loads(receipt.read_text())
        self.assertEqual(updated["targets"]["java"], jdk_files)
        for name, fact in jdk_files.items():
            self.assertEqual(updated["files"][name], fact)


if __name__ == "__main__":
    unittest.main()
