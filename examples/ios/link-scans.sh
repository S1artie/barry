#!/bin/sh
# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
# Run only from a trusted SDK. Each output directory must be new.
set -eu
if [ "$#" -lt 1 ] || [ "$#" -gt 4 ]; then
    echo 'usage: sh link-scans.sh OUTPUT [ARCH [SDK [DEPLOYMENT_TARGET]]]' >&2
    exit 2
fi
here=$(CDPATH= cd -P -- "$(dirname -- "$0")" && pwd)
root=$(CDPATH= cd -P -- "$here/../.." && pwd)
arch=${2:-$(uname -m)}
sdk=${3:-iphonesimulator}
case "$sdk:$arch" in
    iphonesimulator:arm64|iphonesimulator:x86_64) slice=ios-arm64_x86_64-simulator; suffix=-simulator ;;
    iphoneos:arm64) slice=ios-arm64; suffix= ;;
    *) echo "Unsupported iOS SDK and process: $sdk $arch" >&2; exit 2 ;;
esac
sdk_path=$(xcrun --sdk "$sdk" --show-sdk-path)
version=${4:-$(xcrun --sdk "$sdk" --show-sdk-version)}
target=$arch-apple-ios$version$suffix
lib="$root/native/ios/Barry.xcframework/$slice"
parent=$(CDPATH= cd -P -- "$(dirname -- "$1")" && pwd)
case "$parent/" in
    "$root/"*) echo 'Choose an output outside the verified SDK' >&2; exit 2 ;;
esac
out="$parent/$(basename -- "$1")"
mkdir -- "$out"
# Both compiler drivers accept a response file. Keep quoted operands, order
# and repeats exactly as recorded, without evaluating them as shell commands.
awk -v prefix="OTHER_LDFLAGS[sdk=$sdk*][arch=$arch] = \$(inherited) " '
    index($0, prefix) == 1 { count++; flags = substr($0, length(prefix) + 1) }
    END { if (count != 1 || !length(flags)) exit 1; print flags }
' "$here/BarryNative.xcconfig" > "$out/link.rsp" || {
    echo "Missing or ambiguous $sdk/$arch linkage; restore the verified SDK" >&2; exit 1
}
swift() {
    binary=$1; shift
    xcrun --sdk "$sdk" swiftc -O -sdk "$sdk_path" -target "$target" -I "$lib/Headers" \
        "$@" "$lib/libbarry.a" "@$out/link.rsp" -o "$out/$binary"
}
objc() {
    xcrun --sdk "$sdk" clang -O2 -isysroot "$sdk_path" -target "$target" -fmodules -fobjc-arc \
        -I "$lib/Headers" "$here/$1.m" "$lib/libbarry.a" "@$out/link.rsp" \
        -framework Foundation -framework CoreGraphics -framework ImageIO -o "$out/$1ObjC"
}
set -x
swift ScanSwift "$here/Scan.swift"
objc Scan
swift ImagesSwift -parse-as-library -import-objc-header "$here/Images.h" \
    "$here/Presentation.swift" "$here/NativeScan.swift" "$here/Images.swift"
objc Images
