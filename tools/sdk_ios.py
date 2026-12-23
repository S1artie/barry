# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Local SwiftPM product and independent iOS application consumers."""
import json
from pathlib import Path
import shlex

from native_tools import IOS_SLICES, targets


_EXAMPLES = Path(__file__).resolve().parents[1] / "examples/ios"
_CAMERA = (
    "AppDelegate.swift", "NativeScan.swift", "Presentation.swift", "Images.h", "Info.plist",
    "BarryExample.xcodeproj/project.pbxproj",
    "BarryExample.xcodeproj/xcshareddata/xcschemes/BarryExample.xcscheme",
)
_FRAMEWORK = "native/ios/Barry.xcframework"


def app_files() -> dict[str, bytes]:
    """Only maintained app inputs, never a developer's Xcode workspace state."""
    return {name: (_EXAMPLES / name).read_bytes() for name in _CAMERA}


def xcconfig(settings: bytes) -> bytes:
    """Bind the ready-to-open project to this product's exact native linkage."""
    product = json.loads(settings)
    recipes = targets()
    if (product["deployment_minimums"] != {key: recipes[key]["minimum"] for key in IOS_SLICES}
            or set(product["link_flags"]) != set(IOS_SLICES)):
        raise ValueError("unexpected iOS deployment or link settings")
    lines = ["// Relative to examples/ios/BarryExample.xcodeproj; no framework embedding.",
             f"BARRY_XCFRAMEWORK = $(SRCROOT)/../../{_FRAMEWORK}"]
    for key in IOS_SLICES:
        recipe = recipes[key]
        condition = f"[sdk={recipe['sdk']}*][arch={recipe['architecture']}]"
        flags = shlex.split(product["link_flags"][key])
        if not flags or any(not token or '//' in token or any(c in token for c in '\n\r$\x00') for token in flags):
            raise ValueError(f"missing or unsafe system linkage for {key}")
        quoted = ' '.join('-Xlinker ' + json.dumps(token, ensure_ascii=False) for token in flags)
        lines.append(f"OTHER_LDFLAGS{condition} = $(inherited) {quoted}")
    return ('\n'.join(lines) + '\n').encode()


def files(version: str) -> dict[str, bytes]:
    recipes = targets()
    minimum = min(int(recipes[key]["minimum"].split(".")[0]) for key in IOS_SLICES)
    floors = "\n".join(
        f"| `{key}` | `{recipes[key]['sdk']}` | `{recipes[key]['architecture']}` | iOS {recipes[key]['minimum']} |"
        for key in IOS_SLICES
    )
    package = f'''// swift-tools-version: 5.7
// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
import PackageDescription

let package = Package(
    name: "Barry",
    platforms: [.iOS(.v{minimum})],
    products: [.library(name: "Barry", targets: ["Barry"])],
    targets: [.binaryTarget(name: "Barry", path: "{_FRAMEWORK}")]
)
'''
    guide = f'''# Barry {version} for iOS — first scan

Use macOS with full Xcode 14 or newer (Swift 5.7+), a licensed iOS SDK and
an installed iOS simulator runtime. Install/select these in Xcode before
working offline. No Python, registry, companion ZIP, camera or signing key
is required. Start at the [verified SDK root](../README.md); check the
[build verdict](../{_FRAMEWORK}/SDK-BUILD.json) and redistribution restrictions.
Do not execute unverified code. Keep the original unchanged for verification.

## Run the simulator app

```sh
ROOT="$PWD"
WORK=$(mktemp -d)
ditto "$ROOT" "$WORK/SDK"
open "$WORK/SDK/examples/ios/BarryExample.xcodeproj"
```

Choose scheme **BarryExample**, an installed **iOS Simulator** destination
and **Product → Run**. The demo targets iOS 15+ for current Xcode; raise
its deployment target if required by your installed SDK. This does not
change the library slice floors. Expect **`Code 39: BARRY`** in the app and console.
The target bundles [barry.gray](barry.gray) (405 × 100 Gray8, stride 405;
[PNG preview](barry.png)). A worker scans with all families, unlimited time
and no expected input hints, then checks the result and releases its owner.
A simulator scan does not demonstrate physical capture or device signing.

## Scan your files in Swift or Objective-C

Boot one matching simulator in Xcode. From the unchanged SDK root, list
booted devices and set `UDID` to the chosen simulator identifier. Use its
process architecture: `arm64` on Apple silicon or `x86_64` on Intel.

```sh
xcrun simctl list devices booted
ARCH=arm64
sh examples/ios/link-scans.sh "$WORK/cli" "$ARCH"
for lang in Swift ObjC; do
  xcrun simctl spawn "$UDID" "$WORK/cli/Scan$lang" "$ROOT/examples/barry.gray"
  xcrun simctl spawn "$UDID" "$WORK/cli/Images$lang" "$ROOT/examples/cases/other.png" "$ROOT/examples/cases/multiple.png" "$ROOT/examples/cases/binary.png" "$ROOT/examples/cases/blank.png"
done
```

Use a new output directory for each build. Both fixture scans print
`Code 39: BARRY`. Give [ImagesSwift](ios/Images.swift) or [ImagesObjC](ios/Images.m)
one or more absolute image paths visible to the simulator, for example:

```sh
xcrun simctl spawn "$UDID" "$WORK/cli/ImagesSwift" --deadline-ms 250 --qr-only "$HOME/Pictures/label.png"
```

Both accept `[--deadline-ms positive_integer] [--qr-only] image ...`.
Expect one JSON line per frame, even when empty. See [results, local SwiftPM,
link settings, pinned builds and device capture](ios/README.md).
'''
    reference = f'''# Barry {version} — iOS integration

[Simulator quick start](../README.md) · [SDK and restrictions](../../README.md)

## Read your results

[Swift](Images.swift) and [Objective-C](Images.m) reuse one heap-backed owner
synchronously on its creating thread, releasing it on exit. [Images.h](Images.h)
uses ImageIO to orient the first image at original resolution and composites
alpha over white in Gray8. Use a readable PNG or JPEG up to 65,535 pixels per
axis and 100 million pixels total. Each submission starts a fresh monotonic
budget **before** image conversion. Default: 5,000 ms and all formats. Set
`--deadline-ms 250` for a shorter budget or `--qr-only` to restrict the
family mask before recognition. Never restart a deadline to retry or resize.

`frame`, `width` and `height` identify the oriented input. `complete` is true
only for `stop` 0. Stops 1 (deadline), 2 (region limit) and 3 (work limit)
are **partial successes**, not errors. Consume every committed `records` entry
in order. Empty on a partial stop is inconclusive; even a complete empty scan
is not proof of absence. Inspect `symbology` using [barry.h](../../{_FRAMEWORK}/ios-arm64/Headers/barry.h).
`text` is counted UTF-8 including controls and NUL: JSON null means unavailable,
not the empty string. `payload` is independent Base64 when available; DataBar
`packets` carry identifiers and Base64 bytes. `corners` are four unclipped
clockwise x,y pairs; `bounds` are clipped left, top, **exclusive** right and
bottom. Use them only on this frame. Records are copied before buffer reuse.
A successful image batch exits 0 even if empty or partial. Bad input, owner
setup failure or processing failure stops the batch with a diagnostic and
exit 2. Only the [Swift](Scan.swift) and [Objective-C/C](Scan.m) fixture checks
compare exact expected bytes; their exit 1 means no matching committed read.

## Local Swift Package Manager and manual linkage

In your own Xcode project choose **File → Add Package Dependencies → Add Local**,
select the verified SDK copy containing [Package.swift](../../Package.swift)
and add product **Barry** to your app. No hosted package is involved. For a
sibling Swift package use `.package(name: "Barry", path: "../barry-ios-{version}")`
and `.product(name: "Barry", package: "Barry")` in its target dependencies.
Resolve locally from a working copy, with no sibling Barry product required:

```sh
swift package --package-path "$WORK/SDK" --scratch-path "$WORK/spm" resolve
```

Alternatively add [Barry.xcframework](../../{_FRAMEWORK}/) directly **once**,
as the example target does. This is a static archive: **Do Not Embed**.
Use `import Barry` in Swift, `@import Barry;` with Clang modules in Objective-C,
or `#include "barry.h"` in C. Do not mix arm64 device and simulator slices.

| Settings key | Xcode SDK | Architecture | Slice floor |
| --- | --- | --- | --- |
{floors}

For **either** route apply the conditional `OTHER_LDFLAGS` lines from
[BarryNative.xcconfig](BarryNative.xcconfig) to your final app target,
not its example-only `BARRY_XCFRAMEWORK` path. Preserve `$(inherited)`, set
deployment targets at or above both the slice and installed SDK floors and rebuild against matching
headers on upgrade. The package minimum alone cannot express per-architecture
floors. [link-scans.sh](link-scans.sh) demonstrates the manual link: match
`Headers/barry.h`, `Headers/module.modulemap` and `libbarry.a` in `ios-arm64`
(device) or `ios-arm64_x86_64-simulator` (both simulators). After the archive,
forward every selected [link-settings.json](../../{_FRAMEWORK}/link-settings.json)
`link_flags` token as `-Xlinker <token>` in order, preserving duplicates and
framework operands. For plain C compile `Scan.m` with `-x c`, omitting ARC and
Objective-C framework options; use `-x none` before the archive. A missing
module suggests the wrong headers or disabled modules. Undefined symbols
suggest a missing archive or ordered system flags. Use the same SDK version
as the booted runtime for the default CLI build; a compatible older runtime
can use `sh examples/ios/link-scans.sh "$WORK/older" "$ARCH" iphonesimulator 16.0`
with its supported deployment version above the applicable floor.

An optional URL-based binary target requires the **exact** independently
verified companion `barry-xcframework-{version}.zip` (including any snapshot
suffix) on an authorized immutable HTTPS artifact URL, not a package repository.
Follow the distribution overview's complete manifest recipe. Compare
`swift package compute-checksum "$ZIP"` with the trusted ZIP SHA-256, never
the inner manifest digest, a rezip or a `.tar.zst`. No hosting is assumed.

## Advanced: pinned out-of-tree builds

Python 3.12+ (`PYTHON` can point at your interpreter), Zstandard and tar are
needed only for this wrapper route. Authenticate the archive **before** running
code. In Bash or zsh, set `ARCHIVE` to that exact verified `.tar.zst` path.
Keep the manifest pin separately from the fresh extraction. Never replace the
pin to make an edited tree pass. From that unchanged SDK root:

```sh
set -eo pipefail
ROOT="$PWD"
WORK=$(mktemp -d)
PIN=$(zstd -dc -- "$ARCHIVE" | tar -xOf - barry-ios-{version}/MANIFEST.json | shasum -a 256 | cut -d' ' -f1)
example() {{
  sh "$ROOT/examples/ios/build-example.sh" --consumer-sdk "$ROOT" --manifest-sha256 "$PIN" "$@"
}}
example --verify-only
example --sdk iphonesimulator --arch arm64 --output "$WORK/cli"
```

Select `--arch x86_64` for an Intel simulator. Run the same four binaries with
`simctl spawn` as in the quick start. For an arm64 device **link only** use
`example --sdk iphoneos --arch arm64 --output "$WORK/device"`. The wrapper
checks the pinned manifest, directories, file modes, digests, framework inputs
and matching build identity without producer receipts. Xcode user state also
changes the inventory; use a fresh extraction if verification fails.

## Live camera on an authorized device

Use the copied Xcode project from the quick start or build an unsigned copy:

```sh
example --sdk iphoneos --destination 'generic/platform=iOS' --output "$WORK/camera"
open "$WORK/camera/Camera/BarryExample.xcodeproj"
```

The latter writes `xcodebuild.log` and `example-build.json` under `$WORK/camera`.
Choose your authorized team, bundle ID and provisioning profile in **Signing &
Capabilities**, select a trusted iPhone or iPad and Run. Allow rear camera access;
if denied, enable it in Settings. Aim even at the edge of a barcode. Unlike the
unlimited fixture, each live frame has **250 ms** including pending time. The
status shows completion or the partial stop reason and count, followed by all
committed records. Tap **Pause** to inspect and scroll; **Resume** starts a new
session. No scan is replayed.

[NativeScan.swift](NativeScan.swift) locks NV12 luma through the call and keeps
at most one pending frame. [The app](AppDelegate.swift) aspect-fits a snapshot
of the **same oriented capture** above the results, not a cropped or newer
preview. Blank bars are intentional. Live rotation and reactivation retire
old frames and callbacks. Leaving the app clears results and stops capture.
Simulator scans and unsigned links do not demonstrate physical capture.

Keep the [license](../../LICENSE) and [notices](../../{_FRAMEWORK}/notices/) with
applicable distributions. Signing does not clear redistribution restrictions.
'''
    result = {f"examples/ios/{name}": body for name, body in app_files().items()}
    for name in ("build-example.sh", "link-scans.sh", "Scan.swift", "Images.swift", "Scan.c", "Images.c"):
        result["examples/ios/" + name.replace(".c", ".m")] = (_EXAMPLES / name).read_bytes()
    result["Package.swift"] = package.encode()
    result["examples/README.md"] = guide.encode()
    result["examples/ios/README.md"] = reference.encode()
    return result
