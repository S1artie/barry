#!/usr/bin/env python3
# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Prepare a fresh Flutter consumer outside the Barry checkout."""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
from flutter_sdk import MIN_DART, MIN_FLUTTER, require_supported_sdk

HERE = Path(__file__).resolve().parent
PLATFORMS = {"android", "ios", "macos", "linux", "windows", "web"}

# Independently encoded witness banks from tools/browser_process_consumer.mjs.
DOTCODE = (
    "10100000101000001", "01010000010101000", "10001010001010101", "01010100000000000",
    "10001010000000001", "00010000000101010", "10000010101010000", "01000101000101000",
    "10101010101010100", "01010001010100010", "00100000000010001", "00000001000100010",
    "00000000001000100", "01010101000001010", "00101010101010100", "00010101010100010",
    "10001000100000101", "01000101010001010", "10000010100000001", "01010000000001010",
)
MICROPDF = "c8a18c9af7cc8bd1627238ce5d17b2848f75f43b2e650c648632665dca2fb1e5b0dcbbd4f10a7ee9bd73af64e798bb3af754f10f236775"
QR_MODEL_2 = "fe5bfc10106ea4bb7535dbaaaec17907faafe01800be13e44af3f0eada533c306c91004493f8d2d05436bad4a5d7f22ea2c1043cafe8920"
# Segno 1.6.6, Model 2 V1/M, byte segments containing b'' and b'\\0A\\0'.
QR_EMPTY = "fe9bfc12d06e94bb7585dbacaec15907faafe01b008bb7cda1cacce4f8998d44b8e380671ffbb0104b28bad3fdd0caee8cf9048d4fece28"
QR_NUL = "feabfc14506eb6bb7465dbaeaec11d07faafe003009f8cbf465565d9af18a0cf3e27806c9ffb3ed05fb6ba9b6dd4c72e989f040d7feb020"
DATABAR_LIMITED = ("3c5b14c7d33ba79dd340", "27c695c7bd7a7b9dd740", "26681587237bde51d640",
                   "3c541485dbf399c9d440", "0182a6756a6578b34e00", "2e7d598a959a874cb0a0")
DATABAR_UPPER = ((0xf5dc, 0xf9a2, 0xc0b9), (0x9c0b, 0x8e2c, 0x9ea0),
                 (0xb9f7, 0xd38f, 0xa050), (0xe273, 0xbede, 0xfddb))


def fixtures(directory):
    directory.mkdir()
    manifest = {}

    def stage(name, width, height, raster, quad):
        if len(raster) != width * height or len(quad) != 8:
            raise ValueError(f"malformed independent raster {name}")
        (directory / f"{name}.gray").write_bytes(raster)
        manifest[name] = {"width": width, "height": height, "corners": quad}

    def quad(left, top, right, bottom):
        return [left, top, right, top, right, bottom, left, bottom]

    def dark(raster, width, x, y, w, h, value):
        run = bytes([value]) * w
        for row in range(y, y + h):
            offset = row * width + x
            raster[offset:offset + w] = run

    sys.path.insert(0, str(ROOT / "tests"))
    from fixtures import hanxin_app_witnesses, render
    ean, corners = render("4006381333931", ppm=3, size=(640, 480), center=(236, 176))
    with ean:
        stage("ean", ean.width, ean.height, ean.tobytes(), corners)
    for witness, image, corners in hanxin_app_witnesses():
        with image:
            stage(witness["case_id"], image.width, image.height, image.tobytes(), corners)

    pitch, quiet = 6, 24
    width, height = len(DOTCODE[0]) * pitch + 2 * quiet, len(DOTCODE) * pitch + 2 * quiet
    raster = bytearray([255]) * (width * height)
    for row, line in enumerate(DOTCODE):
        for column, bit in enumerate(line):
            if bit == "1":
                for y in range(pitch):
                    for x in range(pitch):
                        distance = math.hypot(x + 0.5 - pitch / 2, y + 0.5 - pitch / 2)
                        coverage = max(0, min(1, 0.4 * pitch + 0.5 - distance))
                        raster[(quiet + pitch * row + y) * width + quiet + pitch * column + x] = int(255 * (1 - coverage) + 0.5)
    stage("dotcode", width, height, raster, quad(quiet, quiet, width - quiet, height - quiet))

    for name, bits, columns, rows, pitch, row_pitch in (
            ("micropdf417", MICROPDF, 55, 8, 3, 6), ("qr", QR_MODEL_2, 21, 21, 8, 8),
            ("qr-empty", QR_EMPTY, 21, 21, 8, 8), ("qr-nul", QR_NUL, 21, 21, 8, 8)):
        width, height = max(320, (columns + 8) * pitch), 256
        left, top = (width - columns * pitch) // 2, (height - rows * row_pitch) // 2
        pixels = bytearray([255]) * (width * height)
        for i in range(columns * rows):
            if int(bits[i // 4], 16) & (8 >> (i % 4)):
                dark(pixels, width, left + (i % columns) * pitch, top + (i // columns) * row_pitch, pitch, row_pitch, 0)
        stage(name, width, height, pixels, quad(left, top, left + columns * pitch, top + rows * row_pitch))

    # Literal CC-A secondary: empty ordinary segment plus separate ]e1=2112.
    width, height, y = 412, 172, 48
    pixels = bytearray([252]) * (width * height)
    for row, (bits, row_pitch) in enumerate(zip(DATABAR_LIMITED, (8, 8, 8, 8, 4, 40), strict=True)):
        for column in range(79):
            bit = column + 1
            draw = int(bits[bit // 4], 16) & (8 >> (bit % 4))
            if row < len(DATABAR_UPPER):
                for start, code in zip((1, 28, 45), DATABAR_UPPER[row], strict=True):
                    if 0 <= column - start <= 16:
                        draw = (code << 1) & (1 << (16 - (column - start)))
            if draw:
                dark(pixels, width, (12 + column) * 4, y, 4, row_pitch, 17)
        y += row_pitch
    stage("databar", width, height, pixels, quad(52, 48, 344, 124))
    (directory / "index.json").write_text(json.dumps(manifest, sort_keys=True) + "\n", encoding="utf-8")


def prepare(flutter, package, destination, platforms, ndk):
    if not destination.is_absolute() or destination != destination.resolve() or destination.is_relative_to(ROOT.parent):
        raise ValueError("consumer destination must be a fresh absolute path outside Barry")
    if destination.exists() or destination.is_symlink():
        raise ValueError("consumer destination already exists")
    if package.is_symlink() or not (package / "pubspec.yaml").is_file():
        raise ValueError("select a staged Barry package or its verified pub-set copy")
    flutter = flutter.resolve(strict=True)
    package = package.resolve(strict=True)
    env = dict(os.environ, FLUTTER_SUPPRESS_ANALYTICS="true")
    version = json.loads(subprocess.check_output([flutter, "--version", "--machine"], env=env))
    require_supported_sdk(version)
    subprocess.run([flutter, "create", "--empty", "--no-pub", "--project-name", "barry_consumer",
                    "--org", "de.firehead.barry.smoke", "--platforms", ",".join(platforms), destination],
                   cwd=destination.parent, env=env, check=True)
    # Generated app, not library source; regenerate the whole fresh manifest.
    (destination / "pubspec.yaml").write_text(f"""name: barry_consumer
publish_to: none
version: 0.1.0+1
environment:
  sdk: '>={MIN_DART} <4.0.0'
  flutter: '>={MIN_FLUTTER}'
dependencies:
  ffi: ^2.1.4
  flutter:
    sdk: flutter
  barry:
    path: {json.dumps(package.as_posix())}
flutter:
  uses-material-design: true
  assets:
    - fixtures/
""", encoding="utf-8")
    for file in (HERE / "app").glob("*.dart"):
        shutil.copyfile(file, destination / "lib" / file.name)
    fixtures(destination / "fixtures")
    if "ios" in platforms:
        for mode in ("Debug", "Release"):
            config = destination / "ios/Flutter" / f"{mode}.xcconfig"
            with config.open("a", encoding="utf-8") as stream:
                stream.write("ARCHS[sdk=iphonesimulator*] = arm64\n")
    if "android" in platforms:
        gradle = destination / "android/app/build.gradle.kts"
        original = gradle.read_text(encoding="utf-8")
        marker = "        minSdk = flutter.minSdkVersion\n"
        if original.count(marker) != 1:
            raise ValueError("unexpected Flutter Android template; cannot set exact ABI and SDK floor")
        changed = original.replace(marker, '        minSdk = 24\n        ndk { abiFilters.clear(); abiFilters.add("arm64-v8a") }\n')
        if ndk is not None:
            marker = "    ndkVersion = flutter.ndkVersion\n"
            if original.count(marker) != 1:
                raise ValueError("unexpected Flutter Android template; cannot select the provisioned app NDK")
            installed = ndk.resolve(strict=True)
            revisions = [line.split("=", 1)[1].strip() for line in (installed / "source.properties").read_text(
                encoding="utf-8").splitlines() if line.startswith("Pkg.Revision") and "=" in line]
            if len(revisions) != 1:
                raise ValueError("could not read the provisioned NDK revision")
            changed = changed.replace(marker, f"    ndkVersion = {json.dumps(revisions[0])}\n"
                                              f"    ndkPath = {json.dumps(installed.as_posix())}\n")
        gradle.write_text(changed, encoding="utf-8")
    subprocess.run([flutter, "pub", "get"], cwd=destination, env=env, check=True)
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--flutter", required=True, type=Path)
    parser.add_argument("--package", required=True, type=Path)
    parser.add_argument("--app", required=True, type=Path)
    parser.add_argument("--platforms", required=True)
    parser.add_argument("--android-ndk", type=Path, help="an explicitly installed consumer NDK")
    args = parser.parse_args()
    platforms = args.platforms.split(",")
    if set(platforms) - PLATFORMS or len(set(platforms)) != len(platforms):
        parser.error("select distinct Android, iOS, macOS, Linux, Windows or web (lowercase)")
    if args.android_ndk and "android" not in platforms:
        parser.error("--android-ndk needs the Android app platform")
    try:
        print(prepare(args.flutter, args.package, args.app, platforms, args.android_ndk))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    main()
