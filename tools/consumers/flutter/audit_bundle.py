#!/usr/bin/env python3
# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Audit the actual Flutter app's native membership and ABI without loading it."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
import native_audit
from native_build import required_exports

CORE_EXPORTS = frozenset(required_exports(False))
BRIDGE_EXPORTS = frozenset(
    f"barry_owner_{name}" for name in ("open_abi16", "acquire", "submit", "release", "stop", "destroy"))


def audit_android(bundle):
    report = {}
    with ZipFile(bundle) as archive:
        names = archive.namelist()
        root = "base/lib/" if bundle.suffix == ".aab" else "lib/"
        assert not any("/packages/barry/assets/" in name for name in names), "Barry web payload in Android app"
        libs = [name for name in names if name.startswith(root) and name.endswith(".so")]
        assert libs and all(name.startswith(root + "arm64-v8a/") for name in libs), "wrong app ABI"
        assert all(not name.endswith("libc++_shared.so") for name in libs), "unexpected shared C++ runtime"
        for leaf, exports in (("libbarry.so", CORE_EXPORTS), ("libbarry_owner.so", BRIDGE_EXPORTS)):
            full = root + "arm64-v8a/" + leaf
            assert libs.count(full) == 1, f"missing or duplicate {full}"
            data = archive.read(full)
            meta = native_audit.elf(data)
            assert meta["architecture"] == "arm64" and meta["android_api"] == 24, (leaf, meta)
            assert exports <= set(meta["exports"]), f"missing {leaf} ABI exports"
            loads = [segment["alignment"] for segment in meta["loads"]]
            assert loads and all(segment["alignment"] >= 16384 and
                                 (segment["offset"] - segment["address"]) % 16384 == 0
                                 for segment in meta["loads"]), f"{leaf} is not 16 KiB compatible"
            member = archive.getinfo(full)
            archive_alignment = None
            if bundle.suffix == ".apk" and member.compress_type == 0:
                with bundle.open("rb") as fp:
                    fp.seek(member.header_offset + 26)
                    name_len, extra_len = struct.unpack("<HH", fp.read(4))
                archive_alignment = member.header_offset + 30 + name_len + extra_len
                assert archive_alignment % 16384 == 0, (leaf, archive_alignment)
            report[leaf] = {"architecture": "arm64", "api": 24, "load_alignments": loads,
                            "uncompressed_apk_entry_offset": archive_alignment, "exports": sorted(exports)}
    return report


def xcode(*args):
    return subprocess.check_output(["xcrun", *map(str, args)], text=True, stderr=subprocess.STDOUT)


def audit_apple(bundle, platform, signed):
    assert not any(member.is_file() and "/packages/barry/assets/" in member.as_posix()
                   for member in bundle.rglob("*")), "Barry web payload in Apple app"
    framework_root = bundle / ("Contents/Frameworks" if platform == "MACOS" else "Frameworks")
    arches = ("arm64", "x86_64") if platform == "MACOS" else ("arm64",)
    output = {}
    frameworks = {"barry_core": CORE_EXPORTS, "barry_owner": BRIDGE_EXPORTS}
    for logical, exports in frameworks.items():
        choices = ("barry", "libbarry", "barry_core") if logical == "barry_core" else ("barry_owner", "libbarry_owner")
        files = {file.resolve() for name in choices for file in (
            framework_root / f"{name}.dylib", framework_root / f"{name}.framework/{name}") if file.is_file()}
        assert len(files) == 1, (logical, str(framework_root), files)
        binary = files.pop()
        assert set(xcode("lipo", "-archs", binary).split()) == set(arches), logical
        sections = {}
        for arch in arches:
            load = xcode("vtool", "-arch", arch, "-show-build", binary)
            build_platform, minimum, sdk = re.search(r"platform\s+(\S+)\s+minos\s+(\S+)\s+sdk\s+(\S+)", load).groups()
            floor = (12, 0) if platform == "MACOS" else (15, 0)
            minimum_parts = tuple(map(int, minimum.split(".")))
            assert build_platform == platform and minimum_parts <= floor, (logical, arch, build_platform, minimum)
            exported = {line[1:] for line in xcode("nm", "-arch", arch, "-gUj", binary).splitlines() if line.startswith("_barry_")}
            assert exports <= exported, (logical, arch, sorted(exports - exported))
            sections[arch] = {"platform": platform, "deployment": minimum, "sdk": sdk, "exports": sorted(exported)}
        output[logical] = {"bundle_path": binary.relative_to(bundle).as_posix(), "slices": sections}
    if signed:
        subprocess.run(["codesign", "--verify", "--deep", "--strict", str(bundle)], check=True)
    return output


def audit_desktop(bundle, platform, arch):
    expected = {"core": ("barry.dll", CORE_EXPORTS), "bridge": ("barry_owner.dll", BRIDGE_EXPORTS)} if platform == "windows" else {
        "core": ("libbarry.so", CORE_EXPORTS), "bridge": ("libbarry_owner.so", BRIDGE_EXPORTS)}
    assert not any("/packages/barry/assets/" in p.as_posix() for p in bundle.rglob("*")), "Barry web payload in native app"
    results = {}
    for role, (name, exports) in expected.items():
        members = list(bundle.rglob(name))
        assert len(members) == 1, (role, members)
        data = members[0].read_bytes()
        meta = native_audit.pe(data) if platform == "windows" else native_audit.elf(data)
        assert meta["architecture"] == arch and exports <= set(meta["exports"]), (role, arch, meta)
        results[role] = {"file": members[0].relative_to(bundle).as_posix(), "architecture": arch,
                         "exports": sorted(exports)}
    return results


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("platform", choices=("android", "macos", "ios-device", "ios-simulator", "linux", "windows"))
    p.add_argument("bundle", type=Path)
    p.add_argument("--arch", choices=("arm64", "x86_64"))
    p.add_argument("--signed", action="store_true")
    a = p.parse_args()
    bundle = a.bundle.resolve(strict=True)
    if a.platform == "android":
        info = audit_android(bundle)
    elif a.platform in ("macos", "ios-device", "ios-simulator"):
        info = audit_apple(bundle, {"macos": "MACOS", "ios-device": "IOS", "ios-simulator": "IOSSIMULATOR"}[a.platform], a.signed)
    else:
        if not a.arch:
            p.error("Linux and Windows need the intended process architecture")
        info = audit_desktop(bundle, a.platform, a.arch)
    print(json.dumps({"bundle": str(bundle), "platform": a.platform, "assets": info, "signature_checked": a.signed}, sort_keys=True))


if __name__ == "__main__":
    main()
