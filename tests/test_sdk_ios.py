# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Exercise the camera entry point on a detached, relocated iOS SDK."""
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import native_build as native
from native_test_fixtures import ar, macho
from native_tools import IOS_SLICES
import sdk_fixture
import sdk_ios


class DetachedIosTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="Barry detached ")
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name).resolve()
        self.root = self.work / "barry-ios-2.10.3"
        self.framework = self.root / "native/ios/Barry.xcframework"
        self.identity = {"schema_version": 1, "package": "ios", "version": "2.10.3",
                         "producer": "aarch64-apple-darwin", "publication_sha256": "a" * 64,
                         "status": "untested", "suites": [], "run_id": None}
        for name, content in (sdk_ios.files(self.identity["version"]) | sdk_fixture.files()).items():
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        self.framework.mkdir(parents=True)
        (self.framework / "SDK-BUILD.json").write_text(json.dumps(self.identity))
        self.settings = native.ios_link_settings({key: "-lSystem -lobjc -lSystem" for key in IOS_SLICES})
        settings = json.dumps(self.settings).encode()
        (self.framework / "link-settings.json").write_bytes(settings)
        self.example = self.root / "examples/ios"
        (self.example / "BarryNative.xcconfig").write_bytes(sdk_ios.xcconfig(settings))
        plist = native.xcframework_plist()
        (self.framework / "Info.plist").write_bytes(plistlib.dumps(plist))
        self.members = ["Info.plist", "link-settings.json", "SDK-BUILD.json"]
        for entry in plist["AvailableLibraries"]:
            name = entry["LibraryIdentifier"]
            directory = self.framework / name
            headers = directory / "Headers"
            headers.mkdir(parents=True)
            shutil.copyfile(ROOT / "bindings/c/barry.h", headers / "barry.h")
            (headers / "module.modulemap").write_text(native.MODULEMAP)
            # The consumer verifies sealed bytes; producer Mach-O and universal
            # archive validation is independent and covered by NativeFrameworkTests.
            platform = 7 if "simulator" in name else 2
            (directory / "libbarry.a").write_bytes(ar(*(macho(arch, platform=platform, kind=1)
                for arch in entry["SupportedArchitectures"])))
            self.members.extend(f"{name}/{part}" for part in ("libbarry.a", "Headers/barry.h", "Headers/module.modulemap"))
        shutil.copyfile(ROOT / "tools/verify_sdk.py", self.root / "verify.py")
        self.pin = self.seal()

    def seal(self):
        manifest = self.root / "MANIFEST.json"
        files = {}
        for path in self.root.rglob("*"):
            if path == manifest:
                continue
            mode = stat.S_IMODE(path.stat().st_mode)
            fact = {"mode": mode, "kind": "dir"}
            if path.is_file():
                content = path.read_bytes()
                fact.update(kind="file", size=len(content), sha256=hashlib.sha256(content).hexdigest())
            files[path.relative_to(self.root).as_posix()] = fact
        raw = json.dumps({**self.identity, "files": files}, sort_keys=True).encode()
        manifest.write_bytes(raw)
        return hashlib.sha256(raw).hexdigest()

    def invoke(self, *args, source=False):
        wrapper = (ROOT if source else self.root) / "examples/ios/build-example.sh"
        return subprocess.run(["sh", wrapper, *args, "--verify-only"], cwd=self.work,
                              env={**os.environ, "PYTHON": sys.executable}, text=True, capture_output=True)

    def verify(self, pin=None):
        return self.invoke("--consumer-sdk", self.root, "--manifest-sha256", pin or self.pin)

    def test_detached_camera_accepts_both_slices_but_not_as_a_full_release(self):
        result = self.verify()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["link_settings_sha256"],
                         hashlib.sha256((self.framework / "link-settings.json").read_bytes()).hexdigest())
        result = self.invoke("--xcframework", self.framework, source=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("native-manifest.json", result.stderr)
        result = self.invoke("--xcframework", self.framework, "--manifest-sha256", self.pin, source=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--consumer-sdk", result.stderr)

    def test_change_in_either_slice_or_build_record_is_detected_before_xcode(self):
        for name in self.members:
            with self.subTest(member=name):
                path = self.framework / name
                original = path.read_bytes()
                path.write_bytes(bytes([original[0] ^ 1]) + original[1:])
                result = self.verify()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(name, result.stderr)
                path.write_bytes(original)

    def test_forged_inventory_cannot_substitute_link_settings(self):
        result = self.invoke("--consumer-sdk", self.root)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--manifest-sha256", result.stderr)
        self.settings["link_flags"]["ios-device-arm64"] = "-lOther"
        (self.framework / "link-settings.json").write_text(json.dumps(self.settings))
        self.seal()
        result = self.verify()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("trusted digest", result.stderr)

    def test_changed_verifier_is_rejected_before_it_can_run(self):
        (self.root / "verify.py").write_text("raise SystemExit('untrusted script ran')")
        result = self.verify()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("untrusted SDK verifier", result.stderr)
        result = self.invoke("--consumer-sdk", self.root, "--manifest-sha256", self.pin, source=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("verify.py", result.stderr)

    def test_changed_project_permissions_are_not_trusted(self):
        project = self.root / "examples/ios/BarryExample.xcodeproj/project.pbxproj"
        project.chmod(project.stat().st_mode ^ stat.S_IXUSR)
        result = self.verify()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("project.pbxproj", result.stderr)

    def test_incomplete_sdk_and_conflicting_verdict_rejected_even_when_pinned(self):
        path = self.framework / "SDK-BUILD.json"
        path.write_text(json.dumps({**self.identity, "status": "passed"}))
        result = self.verify(self.seal())
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("verdict", result.stderr)
        path.write_text(json.dumps(self.identity))
        (self.framework / "ios-arm64/Headers/module.modulemap").unlink()
        result = self.verify(self.seal())
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("module.modulemap", result.stderr)

    def test_missing_extra_and_linked_headers_rejected(self):
        header = self.framework / "ios-arm64/Headers/barry.h"
        elsewhere = self.work / "copy.h"
        header.rename(elsewhere)
        result = self.verify()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("barry.h", result.stderr)
        header.symlink_to(elsewhere)
        result = self.verify()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("barry.h", result.stderr)
        header.unlink()
        elsewhere.rename(header)
        (header.parent / "extra.h").touch()
        result = self.verify()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("extra.h", result.stderr)

    def test_project_matches_selected_system_flags_even_with_framework_operand_and_repeated_libraries(self):
        key = "ios-simulator-arm64"
        self.settings["link_flags"][key] = "-lSystem -framework Security -lSystem"
        settings = json.dumps(self.settings).encode()
        (self.framework / "link-settings.json").write_bytes(settings)
        result = self.verify(self.seal())
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(key, result.stderr)
        path = self.example / "BarryNative.xcconfig"
        path.write_bytes(sdk_ios.xcconfig(settings))
        result = self.verify(self.seal())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.settings["link_flags"][key] = "-lSystem $(OTHER_LDFLAGS)"
        with self.assertRaises(ValueError):
            sdk_ios.xcconfig(json.dumps(self.settings).encode())

    def test_changed_fixture_and_project_linkage_rejected_before_output(self):
        for name in ("examples/barry.gray", "examples/ios/BarryNative.xcconfig", "examples/ios/Images.h"):
            with self.subTest(name=name):
                path = self.root / name
                original = path.read_bytes()
                path.write_bytes(original + b"bad")
                destination = self.work / "new output"
                result = subprocess.run(["sh", self.example / "build-example.sh",
                                         "--consumer-sdk", self.root, "--manifest-sha256", self.pin,
                                         "--sdk", "iphonesimulator", "--arch", "arm64", "--output", destination],
                                        env={**os.environ, "PYTHON": sys.executable}, text=True, capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(name, result.stderr)
                self.assertFalse(destination.exists())
                path.write_bytes(original)

    @unittest.skipUnless(shutil.which("swiftc"), "requires a Swift compiler")
    def test_aspect_fit_rotation_and_partial_records_survive_only_their_own_session(self):
        source = self.work / "main.swift"
        source.write_text(r'''import Foundation
#if canImport(CoreGraphics)
import CoreGraphics
#endif
var session = PreviewSession<String>()
let first = session.activate("landscape")
let wide = CGSize(width: 1280, height: 720)
let tall = CGRect(x: 10, y: 30, width: 320, height: 600)
let rect = previewRect(wide, in: tall)
precondition(rect == CGRect(x: 10, y: 240, width: 320, height: 180))
// A barcode right against the far edge must not disappear behind a crop.
let edge = CGRect(x: rect.minX + 1260 / 4, y: rect.minY, width: 20 / 4, height: 30)
precondition(tall.contains(edge) && edge.maxX == rect.maxX)
let resized = previewRect(wide, in: CGRect(x: 0, y: 0, width: 800, height: 180))
precondition(resized == CGRect(x: 240, y: 0, width: 320, height: 180))
precondition(session.activate("landscape") == first)
let rotated = session.activate("portrait")
precondition(!session.accepts(first) && session.accepts(rotated))
session.stop()
precondition(!session.accepts(rotated))
let restarted = session.activate("portrait")
precondition(!session.accepts(rotated) && session.accepts(restarted))

let reads: [[String: Any]] = [["text": NSNull(), "payload": "AP8="], ["text": "a\0b"], ["text": ""]]
let partial = ScanReport(complete: false, stop: 1, records: reads)
precondition(partial.summary.contains("deadline") && partial.summary.contains("3 committed"))
let json = try partial.json(frame: "new", width: 720, height: 1280)
let report = try JSONSerialization.jsonObject(with: json) as! [String: Any]
let saved = report["records"] as! [[String: Any]]
precondition((report["complete"] as? Bool) == false && report["stop"] as? Int == 1)
precondition(saved[0]["text"] is NSNull && saved[0]["payload"] as? String == "AP8=")
precondition(saved[1]["text"] as? String == "a\0b" && saved[2]["text"] as? String == "")
let empty = ScanReport(complete: true, stop: 0, records: [])
for stop: UInt32 in [1, 2, 3] {
    let incomplete = ScanReport(complete: false, stop: stop, records: [])
    precondition(incomplete.summary != empty.summary && incomplete.summary.contains("0 committed"))
}
''')
        executable = self.work / "preview"
        subprocess.run(["swiftc", self.example / "Presentation.swift", source, "-o", executable], check=True)
        subprocess.run([executable], check=True)

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires an Apple SDK")
    def test_real_image_bridge_preserves_binary_null_empty_text_and_unclipped_geometry(self):
        source = self.work / "read.m"
        source.write_text(r'''#import "Images.h"
#include <assert.h>
#include <stdlib.h>
int main(int argc, char **argv) {
    @autoreleasepool {
        uint32_t width, height;
        NSData *pixels = readGrayImage([NSString stringWithUTF8String:argv[1]], &width, &height);
        assert(width == 405 && height == 100);
        assert([pixels isEqualToData:[NSData dataWithContentsOfFile:[NSString stringWithUTF8String:argv[2]]]]);
        BarryBarcode *record = calloc(1, sizeof *record);
        record->symbology = BARRY_DATA_MATRIX;
        record->dm_payload[1] = 255;
        record->dm_payload_length = 2;
        record->corners[0] = -2.5;
        record->right = width;
        NSDictionary *binary = copyRead(record);
        record->dm_info.has_text = 1;
        NSDictionary *empty = copyRead(record);
        record->text_length = 3;
        record->text[0] = 'a';
        record->text[2] = 'b';
        NSDictionary *nul = copyRead(record);
        free(record);
        assert(binary[@"text"] == NSNull.null && [binary[@"payload"] isEqual:@"AP8="]);
        assert([binary[@"corners"][0] doubleValue] == -2.5 && [binary[@"bounds"][2] intValue] == 405);
        assert([empty[@"text"] isEqual:@""] && [nul[@"text"] length] == 3);
    }
}
''')
        headers = self.framework / "ios-arm64/Headers"
        executable = self.work / "image reader"
        subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-fmodules", "-fobjc-arc",
                        "-I", headers, "-I", self.example, source, "-o", executable,
                        "-framework", "Foundation", "-framework", "CoreGraphics", "-framework", "ImageIO"], check=True)
        subprocess.run([executable, self.root / "examples/barry.png", self.root / "examples/barry.gray"], check=True)

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires full Xcode")
    def test_simulator_app_and_file_clients_import_the_selected_module(self):
        sdk = subprocess.run(["xcrun", "--sdk", "iphonesimulator", "--show-sdk-path"],
                             text=True, capture_output=True)
        if sdk.returncode:
            self.skipTest("iOS simulator SDK not installed")
        headers = self.framework / "ios-arm64_x86_64-simulator/Headers"
        target = os.uname().machine + "-apple-ios14.0-simulator"
        for main in ("Images.swift", "AppDelegate.swift"):
            with self.subTest(main=main):
                subprocess.run(["xcrun", "--sdk", "iphonesimulator", "swiftc", "-typecheck", "-parse-as-library",
                                "-target", target, "-sdk", sdk.stdout.strip(), "-I", headers,
                                "-import-objc-header", self.example / "Images.h", self.example / "Presentation.swift",
                                self.example / "NativeScan.swift", self.example / main], check=True)
        subprocess.run(["xcrun", "--sdk", "iphonesimulator", "clang", "-fsyntax-only", "-fobjc-arc", "-fmodules",
                        "-isysroot", sdk.stdout.strip(), "-target", target, "-I", headers,
                        self.example / "Images.m"], check=True)

    @unittest.skipUnless(shutil.which("swift"), "requires an installed Swift toolchain")
    def test_offline_swiftpm_application_resolves_relocated_product(self):
        app = self.work / "Application"
        app.mkdir()
        (app / "Package.swift").write_text('''// swift-tools-version: 5.7
import PackageDescription
let package = Package(name: "Application", platforms: [.iOS(.v14)],
    dependencies: [.package(name: "Barry", path: "../barry-ios-2.10.3")],
    targets: [.executableTarget(name: "Application",
        dependencies: [.product(name: "Barry", package: "Barry")])])
''')
        source = app / "Sources/Application"
        source.mkdir(parents=True)
        (source / "main.swift").write_text("import Barry\nprint(barry_abi_version())\n")
        result = subprocess.run(["swift", "package", "show-dependencies", "--format", "json"],
                                cwd=app, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(result.returncode, 0, result.stderr)
        dependency, = json.loads(result.stdout)["dependencies"]
        self.assertEqual(Path(dependency["path"]).resolve(), self.root)
        self.assertEqual(dependency["dependencies"], [])
