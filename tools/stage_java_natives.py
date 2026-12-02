#!/usr/bin/env python3
# MIT License - see LICENSE file in the project root for details.
# Copyright (c) 2026 Barry contributors
# SPDX-License-Identifier: MIT
"""Stage authenticated JNI resources for Java runtime variants and Android AAR.

This is an offline consumer of a sealed native release, not a compiler. Scope
selects a fixed resource projection; it cannot turn an arbitrary partial release
into a full Java distribution. Reauthentication on both sides of copying binds
the staged binaries and notices to one source/configuration identity.
"""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import re
import shutil
import sys
import tempfile

import indexed_notices as notices
from release_version import validate_version

JNI_PLATFORMS = (
    "macos-x86_64", "macos-arm64", "linux-x86_64", "linux-arm64",
    "windows-x86_64", "windows-arm64", "android-arm64", "android-x86_64",
)
ANDROID_PLATFORMS = ("android-arm64", "android-x86_64")
SCOPES = {
    "full": JNI_PLATFORMS, "desktop": JNI_PLATFORMS[:6], "android": ANDROID_PLATFORMS,
    "linux": JNI_PLATFORMS[2:4], "macos": JNI_PLATFORMS[:2], "windows": JNI_PLATFORMS[4:6],
}


def platforms(scope: str) -> tuple[str, ...]:
    """Return the fixed-order resource keys; reject every unrecognized scope."""
    if scope not in SCOPES:
        raise ValueError(f"native scope must be one of: {', '.join(SCOPES)}")
    return SCOPES[scope]

MINIMUM = {
    "macos-x86_64": "macOS 11+", "macos-arm64": "macOS 11+",
    "linux-x86_64": "glibc 2.17+", "linux-arm64": "glibc 2.17+",
    "windows-x86_64": "Windows 10+ UCRT", "windows-arm64": "Windows 10+ UCRT",
    "android-arm64": "Android API24+ arm64-v8a; executable application-private directory or APK native library",
    "android-x86_64": "Android API24+ x86_64; executable application-private directory or APK native library",
}
HEX = re.compile(r"[0-9a-f]{64}\Z")


def authenticate(directory: Path, scope: str = "full") -> dict:
    """Authenticate portable release evidence and all resources required by scope."""
    # Producer tool identities remain provenance, not consumer filesystem paths.
    tools = str(Path(__file__).resolve().parent)
    if tools not in sys.path:
        sys.path.insert(0, tools)
    from native_build import authenticate_release
    required = platforms(scope) if scope == "android" else JNI_PLATFORMS
    return authenticate_release(directory, required=required)


def regular(root: Path, relative: str) -> Path:
    """Resolve a required non-symlink member without allowing path traversal."""
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute() or ".." in Path(relative).parts:
        raise ValueError(f"unsafe native release path: {relative!r}")
    path = root / relative
    for item in (path, *path.parents):
        if item == root.parent:
            break
        if item.is_symlink():
            raise ValueError(f"symlink in native release: {item}")
    if not path.is_file():
        raise ValueError(f"required native release file missing: {path}")
    return path


def checked_copy(source: Path, destination: Path, expected: dict) -> None:
    """Copy exclusively while hashing, rejecting a concurrently changed binary."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    size = 0
    with source.open("rb") as reader, destination.open("xb") as writer:
        while block := reader.read(1024 * 1024):
            writer.write(block)
            digest.update(block)
            size += len(block)
    if digest.hexdigest() != expected["sha256"] or size != expected["size"]:
        raise ValueError(f"native artifact changed during staging: {source}")


def _notice_receipts(release, manifest, keys):
    from native_build import read_json

    receipts = {}
    for platform in keys:
        path = manifest["artifacts"][platform].get("receipt")
        if path != f"{platform}/build.json":
            raise ValueError(f"invalid JNI receipt path: {platform}")
        receipts[platform] = read_json(regular(release, path))
    return receipts


def notice_origins(release, manifest, keys):
    """Read complete notice facts from authenticated native receipts."""
    return notices.receipt_origins(_notice_receipts(release, manifest, keys))


def _build_only_notice(producer_path: str) -> bool:
    """Classify only known acquisition paths; don't infer from a notice basename."""
    path = re.split(r"/(?=\.tools/|\.venv/|tools/browser/node_modules/)", producer_path, maxsplit=1)[-1]
    if path.startswith((".tools/cargo/registry/", ".tools/native/maven/",
                        ".tools/native/sources/wasm-bindgen-cli/", "tools/browser/node_modules/")):
        # The actual compiled Cargo closure is recorded independently under notices/crates.
        return True
    if path.startswith(".tools/native/sources/cargo-zigbuild/"):
        return path != ".tools/native/sources/cargo-zigbuild/src/linux/LICENSES"
    if path.startswith(".venv/lib/") and "/site-packages/" in path:
        return True
    if (re.match(r"^\.tools/rustup/toolchains/[^/]+/share/doc/rust/", path)
            and (path.split("/")[2].startswith("nightly-") or path.endswith("/COPYRIGHT.html"))):
        return True
    if re.search(r"/(?:JavaVirtualMachines/[^/]+/Contents/Home|lib/jvm/[^/]+)/(?:legal/|LICENSE|NOTICE)", path):
        return True
    if path.startswith(".tools/native/llvm-mingw/share/") and Path(path).parent.name in ("gendef", "widl"):
        return True
    ndk = re.fullmatch(r"\.tools/native/android-ndk-[^/]+/(.+)", path)
    if ndk:
        suffix = ndk[1]
        return (suffix in ("NOTICE", "NOTICE.toolchain", "python-packages/NOTICE")
                or re.fullmatch(r"toolchains/llvm/prebuilt/[^/]+/python3/.+", suffix) is not None
                or suffix.startswith(("sources/third_party/googletest/", "sources/android/cpufeatures/",
                                      "sources/android/native_app_glue/", "sources/android/ndk_helper/",
                                      "sources/cxx-stl/system/")))
    return False


def runtime_notice_origins(release, manifest):
    """Project the complete matrix's runtime and unclassified grants for JARs."""
    receipts = _notice_receipts(release, manifest, JNI_PLATFORMS)
    expected = notices.receipt_origins(receipts)
    for key, receipt in receipts.items():
        for destination, origin in receipt.get("notice_sources", {}).items():
            if destination.startswith("notices/toolchains/") and _build_only_notice(origin["producer_path"]):
                del expected[key, destination]
    return expected


def _notice_payloads(release, keys, expected, *, runtime_notices):
    originals = {}
    for platform in keys:
        root = release / platform
        for path in notices.tree_files(root / "notices"):
            origin = platform, path.relative_to(root).as_posix()
            if runtime_notices and origin not in expected:
                continue
            data = path.read_bytes()
            if expected.get(origin) != {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}:
                raise ValueError(f"native notice changed during staging: {path}")
            originals[origin] = data
    if originals.keys() != expected.keys():
        raise ValueError("authenticated native notice inventory is incomplete")
    canonical_license = originals[keys[0], "notices/barry/LICENSE"]
    return notices.render(originals, canonical_license)


def _output_owner(output):
    if output.is_symlink():
        raise ValueError("Java staging output must not be a symlink")
    if not output.exists():
        return None
    if not output.is_dir():
        raise ValueError("refusing to replace an output directory not owned by Java native staging")
    marker = regular(output, "META-INF/barry/native.properties")
    stat = output.stat()
    return stat.st_dev, stat.st_ino, stat.st_mtime_ns, marker.read_bytes()


def stage(release: Path, output: Path, scope: str = "full", *, runtime_notices: bool = False) -> dict:
    """Project an exact scope; runtime JARs omit classified build-only notices.

    Compile/test staging and the Android AAR still carry their full inventories.
    Java runtime JARs share a projection of the authenticated eight-slice release.
    """
    keys = platforms(scope)
    release = release.absolute()
    output = output.absolute()
    if release.is_symlink() or output.is_symlink():
        raise ValueError("release and output directories must not be symlinks")
    release = release.resolve(strict=True)
    output = output.resolve()
    if not release.is_dir():
        raise ValueError("native release is not a directory")
    if output == release or release in output.parents or output in release.parents:
        raise ValueError("Java staging output must be separate from the native release")
    authentication_scope = "full" if runtime_notices else scope
    manifest = authenticate(release, authentication_scope)
    artifacts = manifest.get("artifacts", {})
    source_identity = manifest.get("source_identity")
    if (type(manifest.get("schema_version")) is not int or manifest["schema_version"] != 3
            or not isinstance(source_identity, str) or not HEX.fullmatch(source_identity)):
        raise ValueError("invalid native release schema/source identity")
    validate_version(manifest.get("library_version"), "native manifest library_version")
    native_scope = tuple(manifest.get("target_scope", ()))
    artifact_keys = tuple(key for key in native_scope if key != "ios")
    if (set(artifacts) != set(artifact_keys)
            or native_scope not in (JNI_PLATFORMS, JNI_PLATFORMS + ("ios",), ANDROID_PLATFORMS)
            or (authentication_scope != "android" and artifact_keys != JNI_PLATFORMS)):
        raise ValueError("Java staging requires exactly all eight JNI products or the two Android products")
    notice_keys = ANDROID_PLATFORMS if authentication_scope == "android" else JNI_PLATFORMS

    def read_origins():
        if runtime_notices:
            return runtime_notice_origins(release, manifest)
        return notice_origins(release, manifest, notice_keys)

    expected_notices = read_origins()
    lines = ["# MIT License - see LICENSE file in the project root for details.",
             "# Copyright (c) 2026 Barry contributors; SPDX-License-Identifier: MIT",
             "# Generated from authenticated native receipts; do not edit.",
             "schema=2", "abi=16", "jni=12", "options_contract=6", "supported_symbologies=1044080",
             f"source_identity={source_identity}", f"platforms={','.join(keys)}"]
    selected = []
    for platform in keys:
        artifact = artifacts[platform]
        name = "barry.dll" if platform.startswith("windows-") else "libbarry.dylib" if platform.startswith("macos-") else "libbarry.so"
        if (artifact.get("path") != f"{platform}/{name}" or artifact.get("receipt") != f"{platform}/build.json"
                or any(type(artifact.get(field)) is not int or artifact[field] != expected
                       for field, expected in (("abi", 16), ("jni", 12), ("options_contract", 6),
                                               ("supported_symbologies", 1044080)))
                or type(artifact.get("size")) is not int or artifact["size"] <= 0
                or not isinstance(artifact.get("sha256"), str) or not HEX.fullmatch(artifact["sha256"])):
            raise ValueError(f"invalid JNI artifact metadata: {platform}")
        source = regular(release, artifact["path"])
        selected.append((platform, name, source, artifact))
        lines.extend((f"{platform}.file={name}", f"{platform}.sha256={artifact['sha256']}",
                      f"{platform}.size={artifact['size']}", f"{platform}.minimum={MINIMUM[platform]}"))
    output.parent.mkdir(parents=True, exist_ok=True)
    previous = _output_owner(output)
    temporary = Path(tempfile.mkdtemp(prefix=".barry-java-", dir=output.parent))
    backup = None
    try:
        for platform, name, source, artifact in selected:
            checked_copy(source, temporary / "META-INF/barry/native" / platform / name, artifact)
        for member, data in _notice_payloads(release, notice_keys, expected_notices,
                                             runtime_notices=runtime_notices).items():
            path = temporary / member
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                stream.write(data)
        target = temporary / "META-INF/barry/native.properties"
        target.write_text("\n".join(lines) + "\n", encoding="ascii")
        if scope in ("full", "android"):
            # R8 cannot infer methods reached by literal JNI GetMethodID lookups.
            # Android Gradle consumes META-INF/proguard rules from library JARs.
            rules = temporary / "META-INF/proguard/barry.pro"
            rules.parent.mkdir(parents=True)
            rules.write_text(
                "# MIT License - see LICENSE file in the project root for details.\n"
                "# Copyright (c) 2026 Barry contributors; SPDX-License-Identifier: MIT\n"
                "-keep,includedescriptorclasses class de.firehead.barry.internal.NativeBridge { native <methods>; }\n"
                "# Result and selection access register by reflective class initialization.\n"
                "-keep,allowobfuscation class de.firehead.barry.output.DecodingResult { <clinit>(); }\n"
                "-keep,allowobfuscation class de.firehead.barry.input.SymbologySelection { <clinit>(); }\n"
                "-keepclassmembers class * implements de.firehead.barry.internal.NativeBridge$ResultSink { "
                "public void barcode(...); public void region(...); public void finish(...); }\n",
                encoding="ascii")
        # Reauthenticate after copying: receipt/tool/source or notice changes must
        # not race into a JAR even if the selected binary itself stayed unchanged.
        if (authenticate(release, authentication_scope) != manifest
                or read_origins() != expected_notices):
            raise ValueError("native release changed during Java resource staging")
        if _output_owner(output) != previous:
            raise ValueError("output changed during Java resource staging")
        if previous is not None:
            backup = Path(tempfile.mkdtemp(prefix=".barry-java-old-", dir=output.parent))
            backup.rmdir()
            output.rename(backup)
        try:
            temporary.rename(output)
        except BaseException:
            if backup is not None:
                backup.rename(output)
                backup = None
            raise
        return manifest
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)
        if backup is not None:
            shutil.rmtree(backup)


def main() -> None:
    """Parse the explicit release/output/scope seam used by offline Maven."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--scope", choices=tuple(SCOPES), default="full")
    args = parser.parse_args()
    try:
        stage(args.release, args.output, args.scope)
    except (ValueError, OSError) as error:
        parser.exit(1, f"Barry native staging failed: {error}\n")


if __name__ == "__main__":
    main()
