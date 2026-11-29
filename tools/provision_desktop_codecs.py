#!/usr/bin/env python3
# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Explicit build-time, hash-pinned desktop codecs; never used by the application.

Requires C/C++ compilers, CMake, Ninja, Meson, pkg-config (and NASM on x86).
Run: python tools/provision_desktop_codecs.py --output .tools/desktop-codecs/install
No compiler's FetchContent/network fallback is permitted. Source and license bytes
and the resulting library hashes are retained in codec-build.json.

This command is the explicit acquisition boundary, not an offline application or
normal-build fallback. It constructs a host codec prefix containing headers, static
archives, build metadata and upstream notices; zlib may additionally install a shared
target. It does not produce Barry recognition libraries or a cross-platform codec
matrix. Compiler/platform/environment observations describe the actual host build.

JPEG/WebP/TIFF decoding and AVIF's dav1d/libyuv closure are selected below; optional
AVIF encoders and unrelated codec tools/tests are not provisioned. Sources and
intermediate builds remain in a sibling ``<output>-sources`` directory. Both paths
must be fresh, and failures retain their partial contents for inspection.

Only this orchestration code is MIT-covered by Barry's header. Acquired codec
implementations retain their upstream copyright, patent and license conditions;
collecting notices is provenance support, not a new license grant.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import tarfile
import urllib.request

SOURCES = {
    # Each entry fixes the release/commit, acquisition endpoint and expected bytes.
    # libyuv's digest is instead the canonical member manifest checked below,
    # because its Gitiles-generated compression envelope is not byte-stable.
    "jpeg": ("3.2.0", "https://github.com/libjpeg-turbo/libjpeg-turbo/releases/download/3.2.0/libjpeg-turbo-3.2.0.tar.gz", "6f30092cef9fb839779646608f4ee14ae3cbac989c47fa05e841b0841f09878e"),
    "webp": ("1.6.0", "https://storage.googleapis.com/downloads.webmproject.org/releases/webp/libwebp-1.6.0.tar.gz", "e4ab7009bf0629fd11982d4c2aa83964cf244cffba7347ecd39019a9e38c4564"),
    "avif": ("1.4.2", "https://github.com/AOMediaCodec/libavif/archive/refs/tags/v1.4.2.tar.gz", "2b645287340ba5a631d268b551dc2d72bd73ac33335962dd36dcdb6d8366921d"),
    "dav1d": ("1.5.1", "https://code.videolan.org/videolan/dav1d/-/archive/1.5.1/dav1d-1.5.1.tar.gz", "fa635e2bdb25147b1384007c83e15de44c589582bb3b9a53fc1579cb9d74b695"),
    "yuv": ("644251f252a84bf8ce91ff0aca86a9b16b069ab8", "https://chromium.googlesource.com/libyuv/libyuv/+archive/644251f252a84bf8ce91ff0aca86a9b16b069ab8.tar.gz", "8de8156cbab9b9fe10baacbb1a7818043f7315b5b4764805ea7be79b7c8ed8f4"),
    "tiff": ("4.7.1", "https://download.osgeo.org/libtiff/tiff-4.7.1.tar.gz", "f698d94f3103da8ca7438d84e0344e453fe0ba3b7486e04c5bf7a9a3fabe9b69"),
    "zlib": ("1.3.1", "https://zlib.net/fossils/zlib-1.3.1.tar.gz", "9a93b2b7dfdac77ceba5a558a580e74667dd6fede4585b91eefb60f03b72df23"),
    "lzma": ("5.8.1", "https://github.com/tukaani-project/xz/releases/download/v5.8.1/xz-5.8.1.tar.gz", "507825b599356c10dca1cd720c9d0d0c9d5400b9de300af00e4d1ea150795543"),
}
BUILD_COMMANDS = []
# Ordered command arguments retained in the receipt, including explicit feature
# choices; this is execution provenance rather than a shell script to replay.


def digest(path):
    """Return the SHA-256 identity of a source, notice or installed artifact."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def authenticate_yuv(archive_path, expected):
    """Authenticate libyuv member identities independently of tar/gzip metadata.

    Match both a canonical path/mode/content SHA-256 manifest and the pinned Git
    tree object. Executable bits and symlink targets participate in identity;
    traversal, duplicate names and unsupported member kinds fail before extraction.
    Return the observed archive hash as evidence, not as the acceptance criterion.
    """
    # Gitiles changes its tar/gzip envelope. Pin every path/mode/content instead,
    # and independently reconstruct the tree published by the immutable commit.
    tree, rows, names = {}, [], set()
    with tarfile.open(archive_path) as archive:
        for member in archive.getmembers():
            if member.isdir():
                continue
            parts = Path(member.name).parts
            if not parts or Path(member.name).is_absolute() or any(part in (".", "..") for part in parts) or member.name in names:
                raise SystemExit("Invalid libyuv source membership")
            names.add(member.name)
            node = tree
            for part in parts[:-1]:
                node = node.setdefault(part, {})
            if member.isfile():
                content = archive.extractfile(member).read()
                mode = "100755" if member.mode & 0o111 else "100644"
            elif member.issym():
                content, mode = member.linkname.encode(), "120000"
            else:
                raise SystemExit("Unsupported libyuv source member")
            node[parts[-1]] = (mode.encode(), hashlib.sha1(b"blob " + str(len(content)).encode() + b"\0" + content).digest())
            rows.append([member.name, mode, hashlib.sha256(content).hexdigest()])
    def git_tree(node):
        """Recreate Git tree hashing, including directory-aware name ordering."""
        entries = []
        for name, value in node.items():
            directory = isinstance(value, dict)
            mode, value_hash = (b"40000", git_tree(value)) if directory else value
            entries.append((name.encode() + (b"/" if directory else b""), mode + b" " + name.encode() + b"\0" + value_hash))
        body = b"".join(entry[1] for entry in sorted(entries))
        return hashlib.sha1(b"tree " + str(len(body)).encode() + b"\0" + body).digest()
    content_hash = hashlib.sha256(json.dumps(sorted(rows), separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()
    tree_hash = git_tree(tree).hex()
    if content_hash != expected or tree_hash != "ba22b636166dc16532fcc9d5a9524117432d1782":
        raise SystemExit("Source content authentication failed: libyuv")
    return {"hash_kind": "canonical-source-manifest-sha256", "archive_sha256": digest(archive_path), "git_tree_sha1": tree_hash, "members": len(rows)}


def run(args, env):
    """Run checked argument vectors and retain their order for the build receipt."""
    command = [str(a) for a in args]
    BUILD_COMMANDS.append(command)
    subprocess.run(command, check=True, env=env)


def main():
    """Provision a fresh codec prefix using explicitly installed host build tools.

    ``--output`` is required and resolved before checking existing destinations;
    an existing installation is never reused or replaced. ``--jobs`` defaults to
    the host CPU count (one if unavailable) and must be positive. Downloads happen
    only here; authenticated sources are then built with dependency fetching
    disabled. The final receipt hashes installed files, including copied notices,
    and records source, command, tool, compiler and environment identities.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    output = args.output.resolve()
    # Fresh output only: an old or interrupted installation never authenticates a new one.
    if output.exists():
        raise SystemExit(f"Refusing existing output {output}; choose a fresh path")
    for binary in ("cmake", "ninja", "meson", "pkg-config"):
        if not shutil.which(binary):
            raise SystemExit(f"Install build prerequisite {binary} before provisioning desktop codecs")
    output.mkdir(parents=True)
    work = output.parent / (output.name + "-sources")
    work.mkdir(exist_ok=False)
    env = dict(os.environ)
    # Restrict pkg-config dependency discovery to this prefix so dav1d and other
    # selected dependencies resolve against the closure built by this invocation.
    env["PKG_CONFIG_PATH"] = str(output / "lib/pkgconfig")
    env["PKG_CONFIG_LIBDIR"] = str(output / "lib/pkgconfig")
    sources = {}
    source_receipts = {}
    for name, (version, url, expected) in SOURCES.items():
        archive = work / (name + ".tar.gz")
        with urllib.request.urlopen(url, timeout=120) as response, archive.open("xb") as stream:
            shutil.copyfileobj(response, stream)
        if name == "yuv":
            source_receipts[name] = authenticate_yuv(archive, expected)
        elif digest(archive) != expected:
            raise SystemExit(f"Source authentication failed: {name} {version}")
        else:
            source_receipts[name] = {"hash_kind": "archive-sha256", "archive_sha256": expected}
        unpack = work / (name + "-unpack")
        unpack.mkdir()
        with tarfile.open(archive) as tar:
            tar.extractall(unpack, filter="data")
        children = list(unpack.iterdir())
        source = children[0] if len(children) == 1 and children[0].is_dir() else unpack
        sources[name] = source
        notices = output / "licenses" / name
        notices.mkdir(parents=True)
        # Keep all upstream copyright/license files, including codec dependencies.
        for path in source.rglob("*"):
            if path.is_file() and (path.name.lower().startswith(("license", "copying", "patents", "authors", "notice")) or path.name == "README.ijg"):
                dest = notices / path.relative_to(source)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, dest)

    def cmake(name, options, install=True, target=None):
        """Configure a PIC release build with disconnected dependency fetching.

        Most projects install into the selected install prefix. libyuv instead builds one
        named archive target, which is copied explicitly with its public headers.
        Feature options remain per-project because their dependency knobs differ.
        """
        build = work / (name + "-build")
        run(["cmake", "-S", sources[name], "-B", build, "-G", "Ninja",
             "-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_POSITION_INDEPENDENT_CODE=ON",
             "-DBUILD_SHARED_LIBS=OFF", "-DCMAKE_INSTALL_LIBDIR=lib",
             "-DCMAKE_NO_SYSTEM_FROM_IMPORTED=ON",
             f"-DCMAKE_INSTALL_PREFIX={output}", f"-DCMAKE_PREFIX_PATH={output}",
             "-DFETCHCONTENT_FULLY_DISCONNECTED=ON", *options], env)
        command = ["cmake", "--build", build, "--parallel", args.jobs]
        if target:
            command += ["--target", target]
        run(command, env)
        if install:
            run(["cmake", "--install", build], env)
        return build

    cmake("zlib", ["-DZLIB_BUILD_EXAMPLES=OFF"])
    # zlib's CMake also creates a shared target; consumers below use the static path explicitly.
    cmake("lzma", ["-DBUILD_TESTING=OFF", "-DXZ_NLS=OFF", "-DXZ_TOOL_XZ=OFF", "-DXZ_TOOL_XZDEC=OFF", "-DXZ_TOOL_LZMADEC=OFF", "-DXZ_TOOL_LZMAINFO=OFF", "-DXZ_DOC=OFF"])
    cmake("jpeg", ["-DENABLE_SHARED=OFF", "-DENABLE_STATIC=ON", "-DWITH_TURBOJPEG=OFF", "-DWITH_TOOLS=OFF", "-DWITH_TESTS=OFF"])
    cmake("webp", ["-DWEBP_BUILD_ANIM_UTILS=OFF", "-DWEBP_BUILD_CWEBP=OFF", "-DWEBP_BUILD_DWEBP=OFF", "-DWEBP_BUILD_GIF2WEBP=OFF", "-DWEBP_BUILD_IMG2WEBP=OFF", "-DWEBP_BUILD_VWEBP=OFF", "-DWEBP_BUILD_WEBPINFO=OFF", "-DWEBP_BUILD_WEBPMUX=OFF", "-DWEBP_BUILD_EXTRAS=OFF"])
    run(["meson", "setup", work / "dav1d-build", sources["dav1d"], f"--prefix={output}", "--libdir=lib", "--buildtype=release", "--default-library=static", "-Denable_tools=false", "-Denable_tests=false"], env)
    run(["meson", "compile", "-C", work / "dav1d-build", "-j", args.jobs], env)
    run(["meson", "install", "-C", work / "dav1d-build"], env)
    # Build only yuv, not its shared-library, JPEG tools or tests.
    yuv_build = cmake("yuv", ["-DCMAKE_DISABLE_FIND_PACKAGE_JPEG=ON", "-DUNIT_TEST=OFF"], install=False, target="yuv")
    shutil.copyfile(yuv_build / "libyuv.a", output / "lib/libyuv.a")
    shutil.copytree(sources["yuv"] / "include/libyuv", output / "include/libyuv")
    shutil.copyfile(sources["yuv"] / "include/libyuv.h", output / "include/libyuv.h")
    # LOCAL uses authenticated source, never FetchContent. Use the already-built archive.
    avif_yuv = sources["avif"] / "ext/libyuv"
    avif_yuv.mkdir(exist_ok=True)
    shutil.copytree(sources["yuv"] / "include", avif_yuv / "include")
    (avif_yuv / "build").mkdir()
    shutil.copyfile(yuv_build / "libyuv.a", avif_yuv / "build/libyuv.a")
    cmake("avif", ["-DAVIF_CODEC_DAV1D=SYSTEM", "-DAVIF_CODEC_AOM=OFF", "-DAVIF_CODEC_LIBGAV1=OFF", "-DAVIF_CODEC_RAV1E=OFF", "-DAVIF_CODEC_SVT=OFF", "-DAVIF_LIBYUV=LOCAL", "-DAVIF_BUILD_APPS=OFF", "-DAVIF_BUILD_TESTS=OFF", "-DAVIF_BUILD_EXAMPLES=OFF"])
    cmake("tiff", ["-Dtiff-tools=OFF", "-Dtiff-tests=OFF", "-Dtiff-contrib=OFF", "-Dtiff-docs=OFF", "-Dtiff-install=ON", "-Dtiff-static=ON", "-Dtiff-cxx=OFF", "-Dlzma=ON", "-Dzstd=OFF", "-Djbig=OFF", "-Dlerc=OFF", "-Dlibdeflate=OFF", "-Djpeg=ON", "-Dwebp=ON", "-Dzlib=ON", f"-DZLIB_LIBRARY={output}/lib/libz.a", f"-DLIBLZMA_LIBRARY={output}/lib/liblzma.a", f"-DJPEG_LIBRARY={output}/lib/libjpeg.a", f"-DWebP_LIBRARY={output}/lib/libwebp.a"])
    proof = {"schema_version": 1, "sources": {name: {"version": version, "url": url, "sha256": sha} for name, (version, url, sha) in SOURCES.items()}, "artifacts": {str(path.relative_to(output)): digest(path) for path in sorted(output.rglob("*")) if path.is_file()}, "tools": {name: subprocess.check_output([name, "--version"], text=True).splitlines()[0] for name in ("cmake", "ninja", "meson", "pkg-config")}}
    # Seal the installed bytes before writing the receipt itself, avoiding a
    # self-referential hash. These are unsigned local consistency/provenance
    # records, not proof that all hosts produce identical binary bytes.
    for name, receipt in source_receipts.items():
        proof["sources"][name].update(receipt)
    proof["commands"] = BUILD_COMMANDS
    proof["platform"] = {"system": platform.system(), "machine": platform.machine()}
    proof["build_environment"] = {name: env.get(name) for name in ("CC", "CXX", "CFLAGS", "CXXFLAGS", "CPPFLAGS", "LDFLAGS", "MACOSX_DEPLOYMENT_TARGET", "SDKROOT")}
    proof["compilers"] = {name: subprocess.check_output([*shlex.split(env.get(name, default)), "--version"], text=True).splitlines()[0] for name, default in (("CC", "cc"), ("CXX", "c++"))}
    (output / "codec-build.json").write_text(json.dumps(proof, indent=2) + "\n")
    print(output)


if __name__ == "__main__":
    main()
