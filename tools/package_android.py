#!/usr/bin/env python3
# MIT License - see LICENSE file in the project root for details.
# Copyright (c) 2026 Barry contributors
# SPDX-License-Identifier: MIT
"""Package Java8 classes and an authenticated two-ABI native release as an AAR.

No compiler, Maven installation, SDK acquisition or native rewriting occurs here.
The caller first runs offline Maven clean compile with barry.native.scope=android.
Native resources are projected into jni/ and Prefab, never duplicated inside the
classes JAR. Both ZIP layers use fixed timestamps/order/permissions; publication
is an atomic replace after source, class and native evidence reauthentication.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile
import zipfile

import indexed_notices as notices
from java_product import ANDROID_CLASSES, AWT_CLASSES, java_product_version
from stage_java_natives import ANDROID_PLATFORMS, authenticate, notice_origins, regular, stage

ROOT = Path(__file__).resolve().parents[1]
ABIS = dict(zip(ANDROID_PLATFORMS, ("arm64-v8a", "x86_64")))
_ENUMS = ("Symbology", "EanUpcSubtype", "ItfSubtype", "QrSubtype", "Pdf417Subtype", "DataBarSubtype")
_FAMILY_OPTIONS = ("AztecOptions", "Code128Options", "Code39Options", "Code93Options",
                      "DataBarOptions", "DataMatrixOptions", "DotCodeOptions", "EanUpcOptions",
                      "HanXinOptions",
                      "ItfOptions", "MaxiCodeOptions", "Pdf417Options", "QrOptions",
                      "SubtypeSelection", "SymbologyOptions")
_RETIRED_INPUT = ("EanUpcOptions", "ItfOptions", "SupplementPolicy")



def add(archive: zipfile.ZipFile, name: str, data: bytes) -> None:
    """Write one deterministic regular ZIP entry, with no executable permission."""
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = 3
    info.external_attr = 0o100644 << 16
    archive.writestr(info, data)


def encoded(value: dict) -> bytes:
    """Serialize stable UTF-8 Prefab metadata without platform-dependent spacing."""
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def class_inputs(classes: Path) -> dict[str, bytes]:
    """Read the exact compiled input inventory; reject links and newer bytecode.

    Java API code has no external runtime resources. Only compiled classes and
    the explicitly staged license/native metadata/notices/R8 rules are admitted.
    The binary copies are authenticated separately.
    """
    result = {}
    for path in sorted(classes.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"symlink in compiled classes: {path}")
        if not path.is_file():
            continue
        name = path.relative_to(classes).as_posix()
        data = path.read_bytes()
        if name.startswith("META-INF/barry/native/"):
            continue
        if name in (notices.LICENSE, "META-INF/barry/native.properties", "META-INF/proguard/barry.pro") or name.startswith(notices.PREFIX):
            pass
        elif name.endswith(".class"):
            if (not name.startswith("de/firehead/barry/") or len(data) < 8
                    or data[:4] != b"\xca\xfe\xba\xbe" or int.from_bytes(data[6:8], "big") != 52):
                raise ValueError(f"expected Java8 Barry classfile: {name}")
        else:
            raise ValueError(f"unclassified compiled resource: {name}")
        result[name] = data
    required = {"de/firehead/barry/NativeLibrary.class", "de/firehead/barry/output/AztecDetails.class",
                "de/firehead/barry/output/MaxiCodeDetails.class", "de/firehead/barry/output/DataBarDetails.class"}
    required.update(f"de/firehead/barry/{name}.class" for name in
                    ("Scanner", "RegionDecoder", *ANDROID_CLASSES, "output/ExactPayloadDetails"))
    required.update(f"de/firehead/barry/output/{name}Details.class" for name in
                    ("DotCode", "EanUpc", "HanXin", "Itf", "QR", "Pdf417"))
    required.update(f"de/firehead/barry/symbologies/{name}.class" for name in _ENUMS)
    required.update(f"de/firehead/barry/input/symbologies/{name}.class" for name in _FAMILY_OPTIONS)
    required.add("de/firehead/barry/input/symbologies/EanUpcOptions$SupplementPolicy.class")
    retired = {f"de/firehead/barry/{name}" for name in (*_ENUMS, *AWT_CLASSES)}
    retired.update(f"de/firehead/barry/input/{name}" for name in _RETIRED_INPUT)
    if not required <= result.keys() or any(
            name.removesuffix(".class").split("$", 1)[0] in retired for name in result):
        raise ValueError("--classes must contain the current JNI12 Barry library and typed Java API")
    return result


def notice_resources(resources):
    """Select the AAR's license and indexed native notices from compiled resources."""
    return {name: data for name, data in resources.items()
            if name == notices.LICENSE or name.startswith(notices.PREFIX)}


def package(classes: Path, release: Path, output: Path) -> Path:
    """Atomically emit an AAR after authenticating classes, scoped metadata and ABIs.

    The native release can be the full matrix or exactly the Android pair. The
    compiled resources must be the exact Android projection of that same release,
    so stale/full metadata cannot be silently repackaged as an Android artifact.
    """
    classes = classes.absolute()
    release = release.absolute()
    output = output.absolute()
    if classes.is_symlink() or release.is_symlink() or output.is_symlink():
        raise ValueError("classes, release and output must not be symlinks")
    classes = classes.resolve(strict=True)
    release = release.resolve(strict=True)
    if not classes.is_dir() or not release.is_dir():
        raise ValueError("--classes and --release must be directories")
    # Keep output out of every input tree; source inventories must not absorb it.
    output = output.parent.resolve() / output.name
    if any(output == root or root in output.parents for root in (classes, release)):
        raise ValueError("AAR output must be outside classes and native release")
    if output.exists() and not output.is_file():
        raise ValueError("AAR output is not a regular file")
    output.parent.mkdir(parents=True, exist_ok=True)
    version = java_product_version(ROOT / "src/java/pom.xml")
    license_bytes = regular(ROOT, "LICENSE").read_bytes()
    before = class_inputs(classes)
    if before.get("META-INF/LICENSE") != license_bytes:
        raise ValueError("compiled classes must include the current project LICENSE at META-INF/LICENSE")
    with tempfile.TemporaryDirectory(prefix=".barry-aar-", dir=output.parent) as directory:
        work = Path(directory)
        resources = work / "resources"
        manifest = stage(release, resources, "android")
        expected_origins = notice_origins(release, manifest, ANDROID_PLATFORMS)
        # Every metadata/notice/rule byte must have survived Maven resource copying.
        expected_resources = {}
        for path in sorted(resources.rglob("*")):
            if path.is_file() and not path.relative_to(resources).as_posix().startswith("META-INF/barry/native/"):
                expected_resources[path.relative_to(resources).as_posix()] = path.read_bytes()
        actual_resources = {name: data for name, data in before.items()
                            if not name.startswith("de/firehead/barry/")}
        if actual_resources != expected_resources:
            raise ValueError("compiled resource scope/identity differs; run offline Maven clean compile with -Dbarry.native.scope=android")
        legal = notice_resources(actual_resources)
        notices.resolve(legal, expected_origins)
        classes_jar = work / "classes.jar"
        with zipfile.ZipFile(classes_jar, "w") as archive:
            add(archive, "META-INF/MANIFEST.MF",
                (f"Manifest-Version: 1.0\r\nImplementation-Version: {version}\r\n"
                 "Barry-API-Profile: android\r\n\r\n").encode("ascii"))
            for name, data in sorted(before.items()):
                if name in legal:
                    continue  # carry the canonical grant and indexed closure only in the AAR
                add(archive, name, data)
        headers = [regular(release, f"{key}/barry.h").read_bytes() for key in ANDROID_PLATFORMS]
        if headers[0] != headers[1] or headers[0] != regular(ROOT, "bindings/c/barry.h").read_bytes():
            raise ValueError("Android ABI headers differ from each other or current public header")
        aar = work / "barry.aar"
        with zipfile.ZipFile(aar, "w") as archive:
            add(archive, "AndroidManifest.xml", (
                '<?xml version="1.0" encoding="utf-8"?>\n'
                '<!-- MIT License - see LICENSE file in the project root for details. -->\n'
                '<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="de.firehead.barry">'
                '<uses-sdk android:minSdkVersion="24"/></manifest>\n').encode("utf-8"))
            add(archive, "classes.jar", classes_jar.read_bytes())
            add(archive, "consumer-rules.pro", before["META-INF/proguard/barry.pro"])
            # AGP's canonical AAR entry and the explicitly named source rules both
            # carry the same JNI callback retention contract.
            add(archive, "proguard.txt", before["META-INF/proguard/barry.pro"])
            add(archive, "R.txt", b"")
            add(archive, "prefab/prefab.json", encoded({"schema_version": 2, "name": "barry", "version": version, "dependencies": []}))
            add(archive, "prefab/modules/barry/module.json", encoded({"export_libraries": [], "library_name": "libbarry"}))
            add(archive, "prefab/modules/barry/include/barry.h", headers[0])
            for key, abi in ABIS.items():
                data = regular(resources, f"META-INF/barry/native/{key}/libbarry.so").read_bytes()
                artifact = manifest["artifacts"][key]
                if len(data) != artifact["size"] or hashlib.sha256(data).hexdigest() != artifact["sha256"]:
                    raise ValueError(f"native staged bytes changed before Android packaging: {key}")
                add(archive, f"jni/{abi}/libbarry.so", data)
                add(archive, f"prefab/modules/barry/libs/android.{abi}/libbarry.so", data)
                add(archive, f"prefab/modules/barry/libs/android.{abi}/abi.json", encoded(
                    {"abi": abi, "api": 24, "ndk": 27, "stl": "none", "static": False}))
            for name, data in sorted(legal.items()):
                add(archive, notices.aar_path(name), data)
        with zipfile.ZipFile(aar) as archive:
            notices.resolve(notices.read_aar(archive), expected_origins)
        if (class_inputs(classes) != before or authenticate(release, "android") != manifest
                or notice_origins(release, manifest, ANDROID_PLATFORMS) != expected_origins):
            raise ValueError("compiled classes or native release changed during Android packaging")
        if regular(ROOT, "LICENSE").read_bytes() != license_bytes:
            raise ValueError("project LICENSE changed during Android packaging")
        os.replace(aar, output)
    return output


def main() -> None:
    """Expose the orchestrator's explicit classes/release/output packaging seam."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--classes", type=Path, required=True)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        print(package(args.classes, args.release, args.output))
    except (ValueError, OSError, zipfile.BadZipFile) as error:
        parser.exit(1, f"Barry Android packaging failed: {error}\n")


if __name__ == "__main__":
    main()
