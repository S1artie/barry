# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Prepare local inputs and inspect a final APK or one device's extracted split set."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
from zipfile import ZipFile


PLATFORMS = {"arm64-v8a": "android-arm64", "x86_64": "android-x86_64"}
PROPERTIES = "META-INF/barry/native.properties"
GRANT = "META-INF/LICENSE"
NOTICES = "META-INF/barry/notices/"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def resource(abi):
    return f"META-INF/barry/native/{PLATFORMS[abi]}/libbarry.so"


def safe_relative(name):
    require(isinstance(name, str) and not re.search(r"[\\:\x00-\x1f\x7f]", name)
            and not {"", ".", ".."}.intersection(name.split("/")), f"Unsafe notice path: {name!r}")
    return name


def notice_path(logical):
    """The index uses the same JAR names in both products; never use original_path as a filename."""
    if logical == GRANT:
        return "LICENSE"
    require(isinstance(logical, str) and logical.startswith(NOTICES), f"Unknown notice path: {logical!r}")
    return "notices/" + safe_relative(logical[len(NOTICES):])


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"Duplicate notice key: {key}")
        result[key] = value
    return result


def resolve_notices(licenses):
    """Check all documents once, then resolve every (platform, original_path) to verified bytes."""
    metadata = {"notices/README.md", "notices/index.json"}
    require(metadata <= licenses.keys(), "Missing notice inventory")
    index = json.loads(licenses["notices/index.json"], object_pairs_hook=unique_keys)
    require(isinstance(index, dict) and set(index) == {"schema_version", "documents", "origins"}
            and type(index["schema_version"]) is int and index["schema_version"] == 1
            and isinstance(index["documents"], list) and isinstance(index["origins"], list),
            "Invalid notice index")
    documents = {}
    for row in index["documents"]:
        require(isinstance(row, dict) and set(row) == {"path", "size", "sha256"}, "Invalid notice document")
        name = notice_path(row["path"])
        require(name not in metadata and name in licenses and row["path"] not in documents,
                f"Missing, duplicate or reserved document: {name}")
        data = licenses[name]
        require(type(row["size"]) is int and len(data) == row["size"]
                and hashlib.sha256(data).hexdigest() == row["sha256"], f"Changed notice: {name}")
        documents[row["path"]] = name
    require(set(documents.values()) == licenses.keys() - metadata, "Unindexed notice")
    origins = {}
    for row in index["origins"]:
        require(isinstance(row, dict) and set(row) == {"platform", "original_path", "document"}
                and all(isinstance(value, str) for value in row.values()), "Invalid notice origin")
        original = safe_relative(row["original_path"])
        key = row["platform"], original
        require(original.startswith("notices/") and key[0] in PLATFORMS.values() and key not in origins
                and row["document"] in documents, f"Unknown or duplicate notice origin: {key}")
        origins[key] = documents[row["document"]]
    require(set(origins.values()) == set(documents.values())
            and all(origins.get((platform, "notices/barry/LICENSE")) == "LICENSE"
                    for platform in PLATFORMS.values()), "Unreferenced document or missing grant origin")
    return {"documents": documents,
            "origins": [{"platform": platform, "original_path": original, "path": name}
                        for (platform, original), name in origins.items()]}


def selected(path, route):
    """Use a trusted, separately checksum-verified SDK; never use APK metadata as truth."""
    aar = path.suffix == ".aar"
    require((aar and route == "aar") or (path.suffix == ".jar" and route in ("packaged", "private")),
            "Choose exactly one matching product and loading route")
    with ZipFile(path) as product:
        require(len(product.namelist()) == len(set(product.namelist())), "Duplicate product entry")
        if aar:
            with ZipFile(io.BytesIO(product.read("classes.jar"))) as classes:
                metadata = classes.read(PROPERTIES)
            grant, prefix = "LICENSE", "notices/"
        else:
            metadata = product.read(PROPERTIES)
            grant, prefix = GRANT, NOTICES
        properties = dict(line.split("=", 1) for line in metadata.decode("ascii").splitlines()
                          if line and not line.startswith("#"))
        require(set(properties["platforms"].split(",")) == set(PLATFORMS.values()),
                "Use the Android-only product in this example")
        licenses = {"LICENSE": product.read(grant)}
        for entry in product.infolist():
            if not entry.is_dir() and entry.filename.startswith(prefix):
                require(entry.orig_filename == entry.filename and (entry.external_attr >> 16) & 0o170000
                        in (0, 0o100000), "Ambiguous or non-file notice")
                name = safe_relative(entry.filename.removeprefix(prefix))
                licenses["notices/" + name] = product.read(entry)
        mapping = resolve_notices(licenses)
        binaries = {}
        for abi, key in PLATFORMS.items():
            data = product.read(f"jni/{abi}/libbarry.so" if aar else resource(abi))
            require(len(data) == int(properties[key + ".size"]) > 0 and
                    hashlib.sha256(data).hexdigest() == properties[key + ".sha256"],
                    f"Wrong JNI bytes in product for {abi}")
            if aar:
                require(product.read(f"prefab/modules/barry/libs/android.{abi}/libbarry.so") == data,
                        f"Prefab and JNI disagree for {abi}")
            binaries[abi] = data
    return metadata, properties, licenses, binaries, mapping


def stage(path, route, destination):
    _, properties, licenses, binaries, _ = selected(path, route)
    files = {"assets/barry/" + name: data for name, data in licenses.items()}
    if route == "packaged":
        for abi, data in binaries.items():
            files[f"jniLibs/{abi}/libbarry.so"] = data
    if route == "aar":
        files["contract.h"] = "".join(f"#define EXPECTED_{key.upper()} {int(properties[key])}u\n"
                                       for key in ("abi", "options_contract", "supported_symbologies")).encode()
    for name, data in files.items():
        output = destination / name
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(data)


def check_elf(data, abi):
    """64-bit little-endian Android ELF: LOAD alignment plus the RELRO end boundary."""
    require(data[:6] == b"\x7fELF\x02\x01" and struct.unpack_from("<H", data, 18)[0] ==
            {"arm64-v8a": 183, "x86_64": 62}[abi], f"Wrong ELF for {abi}")
    start, = struct.unpack_from("<Q", data, 32)
    size, count = struct.unpack_from("<HH", data, 54)
    require(size == 56 and start + size * count <= len(data), "Invalid ELF program headers")
    loads = 0
    for n in range(count):
        kind, _, offset, address, _, _, memory, alignment = struct.unpack_from("<II6Q", data, start + size * n)
        if kind == 1:
            require(alignment >= 16384 and (address - offset) % 16384 == 0, f"Unaligned LOAD for {abi}")
            loads += 1
        elif kind == 0x6474E552:
            require((address + memory) % 16384 == 0, f"Unaligned RELRO for {abi}")
    require(loads, "Missing ELF LOAD segments")


def check_contents(path, route, apks, abis, prefab=False):
    require(not prefab or route == "aar", "Prefab requires the Android AAR")
    metadata, _, licenses, binaries, _ = selected(path, route)
    expected = {"assets/barry/" + name: data for name, data in licenses.items()}
    expected[PROPERTIES] = metadata
    if route == "private":
        expected.update({resource(abi): data for abi, data in binaries.items()})
    else:
        expected.update({f"lib/{abi}/libbarry.so": binaries[abi] for abi in abis})
    helpers = {f"lib/{abi}/libfirst_scan.so" for abi in abis} if prefab else set()
    for apk in apks:
        with ZipFile(apk) as archive:
            for entry in archive.infolist():
                name = entry.filename
                if entry.is_dir():
                    continue
                data = None
                if name.startswith("lib/") and name.endswith(".so"):
                    _, abi, _ = name.split("/")
                    require(abi in abis, f"Unexpected ABI: {abi}")
                    data = archive.read(entry)
                    check_elf(data, abi)
                    if name in helpers:
                        helpers.remove(name)
                        continue
                if (name == PROPERTIES or name.startswith(("assets/barry/", "META-INF/barry/native/"))
                        or name.endswith(("/libbarry.so", "/libfirst_scan.so"))):
                    require(name == entry.orig_filename and (entry.external_attr >> 16) & 0o170000
                            in (0, 0o100000), f"Ambiguous or non-file APK entry: {name}")
                    require(name in expected, f"Unexpected or duplicate entry: {name}")
                    if data is None:
                        data = archive.read(entry)
                    require(data == expected.pop(name), f"Changed bytes: {name}")
    require(not expected and not helpers, f"Missing entries: {sorted(expected.keys() | helpers)}")


def check_dex(dumps):
    """Check actual method declarations in dexdump output, not strings or a shrinker input file."""
    bridge = set()
    callbacks = False
    for dump in dumps:
        for group in re.split(r"Class #\d+\s+-", dump):
            descriptor = re.search(r"Class descriptor\s*:\s*'([^']+)'", group)
            if not descriptor:
                continue
            methods = re.findall(r"name\s*:\s*'([^']+)'\s+type\s*:\s*'\([^']+'\s+access\s*:\s*([^\n]+)", group)
            if descriptor[1] == "Lde/firehead/barry/internal/NativeBridge;":
                bridge.update(name for name, flags in methods if "NATIVE" in flags)
            if {"barcode", "region", "finish"} <= {
                    name for name, flags in methods if "PUBLIC" in flags and "ABSTRACT" not in flags}:
                callbacks = True
    require({"abiVersion", "bridgeVersion", "optionsContractVersion", "supportedSymbologyMask",
             "create", "executionInfo", "close", "process"} <= bridge and callbacks,
            "Missing JNI native declarations or result callbacks; check R8 rules")


def inspect(args):
    tools = Path(os.environ["ANDROID_HOME"]) / "build-tools/36.0.0"

    def tool(name):
        return tools / (name + ".exe" if os.name == "nt" else name)
    abis = set(PLATFORMS) if args.abi == "both" else {args.abi}
    check_contents(args.product, args.route, args.apk, abis, args.prefab)
    manifests = []
    with tempfile.TemporaryDirectory() as work:
        def dex_dumps():
            for apk in args.apk:
                subprocess.run([tool("zipalign"), "-c", "-P", "16", "4", apk], check=True)
                manifests.append(subprocess.check_output([tool("aapt2"), "dump", "xmltree", apk,
                                                          "--file", "AndroidManifest.xml"], encoding="utf-8"))
                with ZipFile(apk) as archive:
                    for entry in archive.infolist():
                        if re.fullmatch(r"classes\d*\.dex", entry.filename):
                            dex = Path(work) / "classes.dex"
                            dex.write_bytes(archive.read(entry))
                            yield subprocess.check_output([tool("dexdump"), dex], encoding="utf-8", errors="replace")
                        if args.prefab and entry.filename.endswith("/libfirst_scan.so"):
                            helper = Path(work) / "helper.so"
                            helper.write_bytes(archive.read(entry))
                            imports = subprocess.check_output([args.readelf, "-d", helper], text=True)
                            require(re.search(r"NEEDED.*\[libbarry\.so\]", imports), "Missing Prefab import")
        check_dex(dex_dumps())
    if args.route != "private":
        attributes = [line for text in manifests for line in text.splitlines() if ":extractNativeLibs(" in line]
        require(attributes and all(re.search(r"=\s*(?:true|0xffffffff)\b", line) for line in attributes),
                "Require android:extractNativeLibs=true in the final package")
    print("Package inspection passed; install and run separately on ART.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("product", type=Path)
    parser.add_argument("--route", choices=("aar", "packaged", "private"), default="aar")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("notices", help="verify and print document/origin paths relative to assets/barry/")
    prepare = commands.add_parser("stage")
    prepare.add_argument("destination", type=Path)
    verify = commands.add_parser("inspect")
    verify.add_argument("--abi", choices=("both", *PLATFORMS), required=True)
    verify.add_argument("--prefab", action="store_true")
    verify.add_argument("--readelf", default="llvm-readelf")
    verify.add_argument("apk", nargs="+", type=Path)
    args = parser.parse_args()
    if args.action == "notices":
        print(json.dumps(selected(args.product, args.route)[-1], indent=2))
    elif args.action == "stage":
        stage(args.product, args.route, args.destination)
    else:
        inspect(args)


if __name__ == "__main__":
    main()
