# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Project the reviewed Flutter native notice inventory; never open producer paths.

Run this module with --publication, --package, --proof and --output to generate
portable policy for review from an explicit producer selection. Staging is a
separate operation and uses only the policy, package and retained grant inputs.
"""
from __future__ import annotations

import argparse
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path, PurePosixPath
import re

import indexed_notices as indexed

DATA = Path(__file__).resolve().with_name("flutter_notice_data")
POLICY = "native-projection.json"
RUST_SOURCE = "rust-runtime-source.json"
RUST_GRANTS = {
    "compiler_builtins": "compiler-builtins-LICENSE.txt",
    "libm": "rust-libm-LICENSE.txt",
}
RUST_CHANNEL = "1.99.1"
RUSTC_SHA256 = "1ba7bb8e273bd64125f4048d2ecce530e0a6470e565ab1b3aecf0b82b532f7b1"
NDK_VERSION = "27.2.12479018"
NDK_GRANTS = {
    "NOTICE": "f96f763beb66a7ba7a667647fc64c0226ace875e590c831fdd9579ec1c1d91e1",
    "sysroot/NOTICE": "d5f5557f82bc42ce657d0513ba9a7d0c55e64eb99d4998994d92f2b5c2b1fb3c",
}
NATIVE_BINARIES = {
    "android-arm64": "libbarry.so", "ios-device-arm64": "libbarry.a",
    "ios-simulator-arm64": "libbarry.a", "linux-arm64": "libbarry.so",
    "linux-x86_64": "libbarry.so", "macos-arm64": "libbarry.dylib",
    "macos-x86_64": "libbarry.dylib", "windows-arm64": "barry.dll", "windows-x86_64": "barry.dll",
}
BARRY = {
    "LICENSE": ("barry", "Barry MIT grant"),
    "LICENSE-Code128": ("zxing", "ZXing 3.5.3 · Code 128 license"),
    "NOTICE-Code128": ("zxing", "ZXing 3.5.3 · Code 128 attribution"),
    "NOTICE-LinearFormats": ("zxing", "ZXing 3.5.3 · Linear-format tables attribution"),
    "NOTICE-DotCode": ("zint", "Zint 2.15.0 · DotCode attribution and terms"),
    "NOTICE-HanXin": ("hanxin", "Zint 2.15.0 and BWIPP · Han Xin attribution and terms"),
    "NOTICE-MaxiCode": ("zint", "Zint 2.15.0 · MaxiCode attribution and terms"),
    "NOTICE-PDF417": ("zint", "Zint 2.15.0 · PDF417 and MicroPDF417 attribution and terms"),
}
JNI_CRATES = frozenset(("jni-sys-0.3.1", "jni-sys-0.4.1", "proc-macro2-1.0.107",
                        "quote-1.0.47", "syn-2.0.119", "unicode-ident-1.0.27"))
TOOL_PREFIX = "notices/toolchains/"
RUST_HTML = "COPYRIGHT-library.html"
SHA256 = re.compile(r"[0-9a-f]{64}")


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _load(data):
    return json.loads(data, object_pairs_hook=indexed._unique_object)


def _regular(path):
    if not path.is_file() or any(part.is_symlink() for part in (path, *path.parents)):
        raise ValueError(f"required regular notice input missing or symlinked: {path}")
    return path


def _file_fact(path):
    with _regular(path).open("rb") as source:
        return {"sha256": hashlib.file_digest(source, "sha256").hexdigest(), "size": os.fstat(source.fileno()).st_size}


def _is_sha(value):
    return isinstance(value, str) and SHA256.fullmatch(value) is not None


def _is_fact(value):
    return (isinstance(value, dict) and set(value) == {"size", "sha256"} and _is_sha(value["sha256"])
            and type(value["size"]) is int and value["size"] >= 0)


def _binary_member(target):
    return f"runtime/{target}/{NATIVE_BINARIES[target]}"


def _notice_index(package, expected=None):
    members = indexed.read_prepared_aar(package)
    if indexed.INDEX not in members:
        raise ValueError("Flutter package lacks its native notice index")
    index = _load(members[indexed.INDEX])
    if (not isinstance(index, dict) or not isinstance(index.get("documents"), list)
            or not isinstance(index.get("origins"), list)):
        raise ValueError("invalid Flutter native notice index")
    documents = {}
    for row in index["documents"]:
        if not isinstance(row, dict) or set(row) != {"path", "sha256", "size"}:
            raise ValueError("malformed Flutter native notice document")
        path = row["path"]
        indexed.aar_path(path)
        fact = {key: row[key] for key in ("sha256", "size")}
        if path in documents or not _is_fact(fact):
            raise ValueError(f"invalid or duplicate Flutter native notice document: {path}")
        documents[path] = fact
    facts = {}
    slices = {}
    for row in index["origins"]:
        if (not isinstance(row, dict) or set(row) != {"platform", "document", "original_path"}
                or any(not isinstance(value, str) for value in row.values())):
            raise ValueError("malformed Flutter native notice origin")
        target, original, path = row["platform"], row["original_path"], row["document"]
        indexed._original_parts(original)
        if ((target, original) in facts or target not in NATIVE_BINARIES or path not in documents
                or (original == "notices/barry/LICENSE" and path != indexed.LICENSE)):
            raise ValueError(f"unknown, invalid or duplicate Flutter native notice origin: {target}/{original}")
        facts[target, original] = documents[path]
        slices.setdefault(target, {})[original] = {"document": path, **documents[path]}
    for target, rows in slices.items():
        if "notices/barry/LICENSE" not in rows:
            raise ValueError(f"native notice index missing canonical MIT origin: {target}")
    # This also verifies exact member bytes, path layout, local links, the generated
    # README, disallows unindexed files/symlinks, and rejects contradictory origins.
    indexed.resolve(members, facts if expected is None else expected)
    return members, slices


class _RustCopyrightParser(HTMLParser):
    """Retain visible body text, link targets and exact preformatted clauses."""

    BLOCKS = frozenset(("p", "div", "h1", "h2", "h3", "h4", "table", "tr", "pre", "summary"))

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_body = False
        self.closed_body = False
        self.ignored = []
        self.pre = False
        self.parts = []
        self.anchor = None
        self.pending_break = 0

    def _break(self, count):
        self.pending_break = max(self.pending_break, count)

    def _emit(self, text):
        if not text:
            return
        if self.pending_break:
            if self.parts:
                self.parts.append("\n" * self.pending_break)
            self.pending_break = 0
        if not self.pre:
            text = re.sub(r"[ \t\r\n\f]+", " ", text)
            if not self.parts or self.parts[-1].endswith((" ", "\n")):
                text = text.lstrip(" ")
        if text:
            self.parts.append(text)
            if self.anchor is not None:
                self.anchor[1].append(text)

    def handle_starttag(self, tag, attrs):
        if tag == "body":
            if self.in_body or self.closed_body:
                raise ValueError("Rust copyright requires one complete HTML body")
            self.in_body = True
            return
        if not self.in_body:
            return
        if tag in ("head", "style", "script"):
            self.ignored.append(tag)
            return
        if self.ignored:
            return
        if tag == "a":
            if self.anchor is not None:
                raise ValueError("nested Rust copyright links")
            self.anchor = (dict(attrs).get("href"), [])
        if self.pre:
            if tag == "br":
                self._emit("\n")
            return
        if tag in self.BLOCKS:
            self._break(2)
        if tag == "pre":
            self.pre = True
        elif tag == "li":
            self._break(1)
            self._emit("- ")
        elif tag == "br":
            self._break(1)

    def handle_endtag(self, tag):
        if tag == "body":
            if not self.in_body or self.ignored or self.pre or self.anchor is not None:
                raise ValueError("incomplete Rust copyright HTML body")
            self.in_body = False
            self.closed_body = True
            return
        if not self.in_body:
            return
        if self.ignored:
            if tag == self.ignored[-1]:
                self.ignored.pop()
            return
        if tag == "a" and self.anchor is not None:
            href, visible = self.anchor
            self.anchor = None
            if href and href not in "".join(visible):
                self._emit(f" ({href})")
        if tag == "pre":
            self.pre = False
        if self.pre:
            return
        if tag in self.BLOCKS:
            self._break(2)
        elif tag == "li":
            self._break(1)

    def handle_data(self, data):
        if self.in_body and not self.ignored and (self.pre or data.strip(" \t\r\n\f") or not self.pending_break):
            self._emit(data)


def render_rust_html(data):
    """Render one complete Rust publisher HTML inventory into offline UTF-8."""
    parser = _RustCopyrightParser()
    parser.feed(data.decode("utf-8"))
    parser.close()
    if not parser.closed_body or not parser.parts:
        raise ValueError("Rust copyright requires one complete nonempty UTF-8 HTML body")
    return ("".join(parser.parts) + "\n").encode("utf-8")


def _target_names(*systems):
    return [target for target in NATIVE_BINARIES if target.split("-")[0] in systems]


def _rules():
    """Reviewed decisions by source family and linked target, not imported DLLs."""
    all_targets = list(NATIVE_BINARIES)
    return {
        "jdk": ([], None, "Host JDK acquisition; not linked or distributed in the Barry runtime."),
        "maven": ([], None, "Host Maven acquisition; not linked or distributed in the Barry runtime."),
        "node": ([], None, "Node/browser tooling; not linked into these native runtime targets."),
        "python": ([], None, "Host Python packaging/desktop tool acquisition; not linked into the Barry runtime."),
        "cargo": ([], None, "Cargo registry acquisition outside this target's sealed compiled-crate closure."),
        "jni": (_target_names("android", "linux", "macos", "windows"),
                "A source notice for a crate in the target's compiled JNI closure.",
                "Cargo registry acquisition outside the iOS c-abi-only compiled-crate closure."),
        "cargo-zigbuild": ([], None, "Host cargo-zigbuild driver; not linked into the Barry runtime."),
        "zig-glibc": (_target_names("linux"),
                      "GNU Linux link support; keep full glibc/ABI source attribution for the selected Zig link.",
                      "GNU glibc link support not used by this non-Linux target."),
        "zig-runtime": (_target_names("linux", "macos"),
                        "Selected Zig link toolchain; retain complete candidate compiler/link-runtime grants without narrowing to dynamic imports.",
                        "Zig acquisition not used for this target's native link/staging."),
        "zig-other": ([], None, "Zig's separate musl, Windows or WASI libc sources; none of the selected Zig targets use them."),
        "wasm-bindgen": ([], None, "WebAssembly-only bindgen build/packaging tooling; not linked into native Barry."),
        "llvm-mingw": (_target_names("windows"),
                       "Selected LLVM-MinGW linker; complete upstream aggregate covers candidate statically linked runtime code.",
                       "LLVM-MinGW Windows toolchain not used by this target."),
        "mingw-arm64": (["windows-arm64"], "Target-matched MinGW runtime terms; static CRT linkage is enabled.",
                        "MinGW runtime for an architecture not used by this target."),
        "mingw-x86_64": (["windows-x86_64"], "Target-matched MinGW runtime terms; static CRT linkage is enabled.",
                         "MinGW runtime for an architecture not used by this target."),
        "mingw-other": ([], None, "MinGW runtime for an architecture not in these native compilations."),
        "mingw-tools": ([], None, "Host MinGW import/IDL generation utility source, not part of the linked runtime."),
        "android-runtime": (["android-arm64"], "Selected Barry NDK r27c: complete LLVM runtime or sysroot notice.",
                            "The Barry Android NDK is not linked into this non-Android target."),
        "android-build": ([], None, "NDK build tools, host Python packaging, tests or unused native helper sources."),
        "rust-library": (all_targets, "Publisher's complete stable Rust standard-library inventory.", None),
        "rust-compiler": ([], None, "Stable Rust compiler/tool acquisition inventory, not the publisher's standard-library inventory."),
        "rust-nightly": ([], None, "Nightly Rust for the threaded Wasm producer; native compiles use stable Rust."),
        "ios-packager": ([], None, "iOS-only host llvm-lipo packager and host dependencies; not linked into the iOS static slices."),
        "unknown": (all_targets, "Could not narrow this tool attribution to a non-distributed use; full source document retained.", None),
    }


def _tool_rule(origin, compiled_crates):
    if origin.startswith("jdk/"):
        return "jdk"
    if origin.startswith("maven/"):
        return "maven"
    if origin.startswith("node/"):
        return "node"
    if origin.startswith("python/"):
        return "python"
    if origin.startswith("cargo/"):
        return "jni" if origin.split("/")[1] in compiled_crates else "cargo"
    if origin.startswith("wasm-bindgen-cli/"):
        return "wasm-bindgen"
    if origin == "cargo-zigbuild/src/linux/LICENSES" or origin == "zig/lib/libc/glibc/LICENSES":
        return "zig-glibc"
    if origin.startswith("cargo-zigbuild/"):
        return "cargo-zigbuild"
    if origin.startswith(("zig/lib/libc/mingw/", "zig/lib/libc/musl/", "zig/lib/libc/wasi/")):
        return "zig-other"
    if origin == "zig/LICENSE" or origin.startswith(("zig/lib/libcxx/", "zig/lib/libcxxabi/", "zig/lib/libunwind/")):
        return "zig-runtime"
    if origin == "llvm-mingw/LICENSE.TXT":
        return "llvm-mingw"
    mingw = re.fullmatch(r"llvm-mingw/(aarch64|x86_64|armv7|i686)-w64-mingw32/share/mingw32/[^/]+", origin)
    if mingw:
        return {"aarch64": "mingw-arm64", "x86_64": "mingw-x86_64"}.get(mingw[1], "mingw-other")
    if origin in ("llvm-mingw/share/gendef/COPYING.txt", "llvm-mingw/share/widl/COPYING.txt"):
        return "mingw-tools"
    if origin.startswith(f"android-ndk-{NDK_VERSION}/"):
        suffix = origin.split("/", 1)[1]
        if re.fullmatch(r"toolchains/llvm/prebuilt/[^/]+/(?:NOTICE|sysroot/NOTICE)", suffix):
            return "android-runtime"
        if (suffix in ("NOTICE", "NOTICE.toolchain", "python-packages/NOTICE")
                or re.fullmatch(r"toolchains/llvm/prebuilt/[^/]+/python3/.+", suffix)
                or suffix.startswith(("sources/third_party/googletest/", "sources/android/cpufeatures/",
                                      "sources/android/native_app_glue/", "sources/android/ndk_helper/",
                                      "sources/cxx-stl/system/"))):
            return "android-build"
    if origin == f"rustup/{RUST_CHANNEL}-aarch64-apple-darwin/share/doc/rust/{RUST_HTML}":
        return "rust-library"
    if origin == f"rustup/{RUST_CHANNEL}-aarch64-apple-darwin/share/doc/rust/COPYRIGHT.html":
        return "rust-compiler"
    if re.fullmatch(r"rustup/nightly-2026-10-23-aarch64-apple-darwin/share/doc/rust/COPYRIGHT(?:-library)?\.html", origin):
        return "rust-nightly"
    if re.fullmatch(r"ios-packager/(?:llvm|z3|zstd)/[^/]+/(?:LICENSE\.[Tt][Xx][Tt]|LICENSE|COPYING|README\.md)", origin):
        return "ios-packager"
    return "unknown"


def _tool_label(source, rule):
    if rule == "rust-library":
        return f"Rust {RUST_CHANNEL} · Standard-library copyright and license inventory"
    if rule == "android-runtime":
        component = "sysroot" if source.endswith("/sysroot/NOTICE") else "LLVM runtime"
        return f"Barry Android NDK r27c ({NDK_VERSION}) · {component} NOTICE"
    family, detail = source.split("/", 1)
    if rule == "jni":
        return f"Rust JNI · {detail}"
    display = {"zig": "Zig 0.14.1", "cargo-zigbuild": "cargo-zigbuild 0.20.1",
               "llvm-mingw": "LLVM-MinGW 20261104"}.get(family, family)
    return f"{display} · {detail}"


def _rust_supplements(expected=None):
    raw = _regular(DATA / RUST_SOURCE).read_bytes()
    metadata = _load(raw)
    if (not isinstance(metadata, dict) or set(metadata) != {"schema_version", "rust_release", "rustc_sha256",
            "source_channel_sha256", "source_installer_sha256", "source", "scope", "components"}
            or type(metadata["schema_version"]) is not int or metadata["schema_version"] != 1
            or metadata["rust_release"] != RUST_CHANNEL or metadata["rustc_sha256"] != RUSTC_SHA256
            or not _is_sha(metadata["source_channel_sha256"]) or not _is_sha(metadata["source_installer_sha256"])
            or not isinstance(metadata["components"], dict) or set(metadata["components"]) != RUST_GRANTS.keys()
            or not all(isinstance(metadata[key], str) and metadata[key] for key in ("source", "scope"))):
        raise ValueError("malformed source-bound Rust runtime supplement custody")
    inputs, grants = {RUST_SOURCE: indexed._facts(raw)}, []
    for component, name in RUST_GRANTS.items():
        fact = metadata["components"][component]
        if (not isinstance(fact, dict) or set(fact) != {"grant_file", "grant_sha256", "manifest_sha256", "version", "declared_license"}
                or fact["grant_file"] != name or not _is_sha(fact["grant_sha256"]) or not _is_sha(fact["manifest_sha256"])
                or not all(isinstance(fact[key], str) and fact[key] for key in ("version", "declared_license"))):
            raise ValueError(f"malformed Rust runtime grant metadata: {component}")
        contents = _regular(DATA / name).read_bytes()
        inputs[name] = indexed._facts(contents)
        if inputs[name]["sha256"] != fact["grant_sha256"]:
            raise ValueError(f"changed source-bound Rust runtime grant: {name}")
        label = f"Rust {RUST_CHANNEL} · {component.replace('_', '-')} {fact['version']} ({fact['declared_license']})"
        grants.append((label, contents, name))
    if expected is not None and inputs != expected:
        raise ValueError("Rust runtime supplement inputs differ from reviewed policy")
    return metadata, inputs, grants


def _read_policy():
    policy = _load(_regular(DATA / POLICY).read_bytes())
    if (not isinstance(policy, dict) or set(policy) != {"schema_version", "identity", "proof", "targets", "rules",
                                                        "tool_origins", "supplements"}
            or type(policy["schema_version"]) is not int or policy["schema_version"] not in (1, 2)
            or policy["identity"] != _digest({k: v for k, v in policy.items() if k != "identity"})
            or not isinstance(policy["targets"], dict) or set(policy["targets"]) != NATIVE_BINARIES.keys()
            or not isinstance(policy["tool_origins"], dict)
            or not isinstance(policy["supplements"], dict) or set(policy["supplements"]) != {RUST_SOURCE, *RUST_GRANTS.values()}
            or not all(map(_is_fact, policy["supplements"].values()))
            or _digest(policy["rules"]) != _digest(_rules())):
        raise ValueError("malformed or unreviewed Flutter native selection policy")
    provenance = policy["proof"]
    if (not isinstance(provenance, dict) or set(provenance) != {"path", "publication", "proof", "index", "build_identity",
                                                               "execution_identity", "toolchain_identity"}
            or not all(_is_fact(provenance[key]) for key in ("publication", "proof", "index"))
            or not all(_is_sha(provenance[key]) for key in ("build_identity", "execution_identity", "toolchain_identity"))):
        raise ValueError("malformed Flutter native policy proof identity")
    proof_parts = indexed._parts(provenance["path"])
    if policy["schema_version"] == 2 and (len(proof_parts) != 5 or proof_parts[:2] != ["build", "releases"]
                                          or proof_parts[-2:] != ["flutter", "build.json"]):
        raise ValueError("malformed Flutter native policy producer path")
    seen_binaries = set()
    for target, row in policy["targets"].items():
        if (not isinstance(row, dict) or set(row) != {"binary", "index_sha256", "member_count", "tool_count", "compile"}
                or not _is_fact(row["binary"]) or not _is_sha(row["index_sha256"])
                or type(row["member_count"]) is not int or type(row["tool_count"]) is not int
                or not 0 < row["tool_count"] < row["member_count"]
                or row["binary"]["sha256"] in seen_binaries):
            raise ValueError(f"malformed or ambiguous Flutter native policy target: {target}")
        seen_binaries.add(row["binary"]["sha256"])
        compile = row["compile"]
        linux_link = target.startswith("linux-") and policy["schema_version"] == 2
        if (not isinstance(compile, dict)
                or set(compile) != ({"driver", "target", "features", "flags", "linker", "link_settings", "compiled_crates"}
                                    | ({"zig_link"} if linux_link else set()))
                or not all(isinstance(compile[key], str) for key in ("driver", "target", "flags", "linker"))
                or compile["features"] != (["c-abi"] if target.startswith("ios-") else ["c-abi", "jni"])
                or compile["compiled_crates"] != ([] if target.startswith("ios-") else sorted(JNI_CRATES))
                or not (_is_fact(compile["link_settings"]) if target.startswith("ios-") else compile["link_settings"] is None)):
            raise ValueError(f"malformed Flutter native compile policy: {target}")
        if linux_link:
            link = compile["zig_link"]
            if (not isinstance(link, dict) or set(link) != {"zig", "binary", "launcher", "target"}
                    or not _is_fact(link["binary"]) or not isinstance(link["zig"], str)
                    or not link["zig"].startswith("/") or not link["zig"].endswith("/.tools/native/zig/zig")
                    or link["launcher"] != _linux_launcher(link["zig"].removesuffix("/.tools/native/zig/zig"),
                                                           proof_parts[2], target)
                    or link["target"] != compile["target"].replace("-unknown-", "-", 1)):
                raise ValueError(f"malformed Flutter native Zig policy: {target}")
            indexed._parts(link["zig"][1:])
    for destination, row in policy["tool_origins"].items():
        if (not re.fullmatch(r"[0-9a-f]{12}/[^/]+", destination) or not isinstance(row, list) or len(row) != 2
                or not all(isinstance(part, str) for part in row) or row[1] not in policy["rules"]
                or len(indexed._parts(row[0])) < 2 or row[0].split("/")[-1] != destination.split("/")[-1]
                or _tool_rule(row[0], JNI_CRATES) != row[1]):
            raise ValueError(f"malformed Flutter native tool policy mapping: {destination}")
        indexed._parts(destination)
    return policy


def _native_label(path, reviewed):
    _, category, *parts = path.split("/")
    if category == "barry" and len(parts) == 1 and parts[0] in BARRY:
        group, label = BARRY[parts[0]]
        return group, label, False, "Barry source/data notice."
    if category == "rust":
        version = f" {RUST_CHANNEL}" if reviewed else ""
        is_html = parts == [RUST_HTML]
        detail = "Standard-library copyright and license inventory" if is_html else "/".join(parts)
        return "runtime", f"Rust{version} · {detail}", is_html, "Complete publisher runtime notice."
    if category == "crates":
        family = "Rust JNI" if len(parts) > 1 and parts[0] in JNI_CRATES else "Rust Cargo"
        return "runtime", f"{family} · {'/'.join(parts)}", False, "Publisher-projected compiled crate notice."
    return "runtime", f"Barry native runtime · {path.removeprefix('notices/')}", False, "Unclassified notice retained in full."


def native_notices(package, targets):
    """Return (group, label, UTF-8 bytes) documents, native audit and coverage gaps.

    Callers authenticate foreign packages against their selected publication.
    This boundary additionally checks the entire producer notice index and all
    referenced bytes before interpreting it, and independently binds reviewed
    exclusions to the exact runtime binary and complete target origin facts.
    """
    targets = tuple(targets)
    if not targets or len(set(targets)) != len(targets) or set(targets) - NATIVE_BINARIES.keys():
        raise ValueError("invalid Flutter native notice target scope")
    package = Path(package)
    policy = _read_policy()
    members, slices = _notice_index(package)
    retained, gaps = {}, []
    seen_original, rendered = {}, {}
    audit = {"proof": policy["proof"], "policy_identity": policy["identity"], "targets": {}, "supplements": []}
    reviewed_any = False
    binary_targets = {row["binary"]["sha256"]: target for target, row in policy["targets"].items()}
    for target in sorted(targets):
        if target not in slices:
            raise ValueError(f"Flutter package lacks native notice origins for {target}")
        origins = slices[target]
        binary = _file_fact(package / _binary_member(target))
        known_target = binary_targets.get(binary["sha256"])
        expected = policy["targets"][target]
        index_digest = _digest(origins)
        reviewed = known_target is not None
        if reviewed:
            if (known_target != target or binary != expected["binary"] or len(origins) != expected["member_count"]
                    or index_digest != expected["index_sha256"]
                    or sum(path.startswith(TOOL_PREFIX) for path in origins) != expected["tool_count"]
                    or (target.startswith("ios-") and _file_fact(package / f"runtime/{target}/link-settings.json")
                        != expected["compile"]["link_settings"])):
                raise ValueError(f"target notice index or binary changed under attested native identity: {target}")
            reviewed_any = True
        else:
            gaps.append(f"{target}: target-specific native notice pruning and source supplements were not verified; all indexed notices were retained.")
        target_audit = {"binary": binary, "index_sha256": index_digest, "selection": "reviewed" if reviewed else "unclassified",
                        "members": []}
        audit["targets"][target] = target_audit
        for original, fact in sorted(origins.items()):
            record = {"original_path": original, **fact}
            target_audit["members"].append(record)
            if original == "notices/barry/LICENSE":
                record.update(disposition="already-bundled", reason="Identical to the package-root Barry MIT grant.")
                continue
            group, label, render, reason = _native_label(original, reviewed)
            if original.startswith(TOOL_PREFIX) and reviewed:
                destination = original.removeprefix(TOOL_PREFIX)
                if destination not in policy["tool_origins"]:
                    raise ValueError(f"attested native tool notice lacks a decision: {target}/{original}")
                source, rule = policy["tool_origins"][destination]
                keep, include, exclude = policy["rules"][rule]
                record.update(source=source, rule=rule)
                if target not in keep:
                    record.update(disposition="excluded", reason=exclude)
                    continue
                label, render, reason = _tool_label(source, rule), rule == "rust-library", include
                if rule == "unknown":
                    gaps.append(f"{target}: full notice retained for {source}; runtime attribution could not be narrowed.")
            data = members[fact["document"]]
            key = (fact["sha256"], render)
            if key not in rendered:
                encoding = "verbatim"
                if render:
                    try:
                        data = render_rust_html(data)
                        encoding = "rust-html-body"
                    except (UnicodeDecodeError, ValueError):
                        if reviewed:
                            raise
                if encoding == "verbatim":
                    try:
                        data.decode("utf-8")
                    except UnicodeDecodeError:
                        data = data.decode("latin-1").encode("utf-8")
                        encoding = "iso-8859-1-to-utf-8"
                rendered[key] = (data, indexed._facts(data), encoding)
            data, rendered_fact, encoding = rendered[key]
            if render and encoding != "rust-html-body":
                if reviewed:
                    raise ValueError(f"attested Rust HTML rendering failed: {target}/{original}")
                gaps.append(f"{label}: unable to render the foreign HTML inventory; source retained verbatim.")
            if encoding == "iso-8859-1-to-utf-8":
                gaps.append(f"{label}: source was not UTF-8; every byte is represented as ISO-8859-1 text.")
            record.update(group=group, label=label, render=encoding, rendered=rendered_fact, reason=reason)
            previous = seen_original.get(key)
            if previous is None:
                record["disposition"] = "retained"
                seen_original[key] = f"{target}/{original}"
            else:
                record.update(disposition="exact-duplicate", duplicate_of=previous)
            retained.setdefault((group, label, rendered_fact["sha256"]), data)
    if reviewed_any:
        metadata, facts, supplements = _rust_supplements(policy["supplements"])
        for label, data, name in supplements:
            fact = facts[name]
            retained[("runtime", label, fact["sha256"])] = data
            audit["supplements"].append({"source": name, "label": label, **fact})
        audit["rust_source"] = metadata
    return [(group, label, data) for (group, label, _), data in retained.items()], audit, sorted(set(gaps))


def _publication_inputs(publication, package, build_path):
    """Read only explicit local evidence and match both independent inventories."""
    import rust_build_proof as proof
    from package_flutter import verify_commands
    from product_versions import verify_flutter
    from release_version import validate_version

    publication_data = _regular(publication).read_bytes()
    selection = _load(publication_data)
    if (not isinstance(selection, dict)
            or set(selection) != {"schema_version", "library_version", "target_scope", "products", "proofs"}
            or type(selection["schema_version"]) is not int or selection["schema_version"] != 3
            or not isinstance(selection["target_scope"], list) or "flutter" not in selection["target_scope"]
            or not isinstance(selection["products"], list) or not isinstance(selection["proofs"], list)):
        raise ValueError("expected a schema 3 publication selecting Flutter")
    version = validate_version(selection["library_version"], f"{publication}: library_version")
    products = [row for row in selection["products"] if isinstance(row, dict) and row.get("canonical") == "dist/flutter"]
    if len(products) != 1 or not isinstance(products[0].get("files"), dict):
        raise ValueError("publication does not select exactly one Flutter package inventory")
    manifest = products[0]["files"]
    for path, fact in manifest.items():
        indexed._parts(path)
        if not _is_fact(fact):
            raise ValueError(f"invalid published Flutter member identity: {path}")
    references = []
    for name in selection["proofs"]:
        parts = indexed._parts(name)
        if (len(parts) == 5 and parts[:2] == ["build", "releases"]
                and parts[-2:] == ["flutter", "build.json"]):
            references.append((name, parts))
    if len(references) != 1:
        raise ValueError("publication does not select exactly one Flutter producer proof")
    reference, parts = references[0]
    if (build_path.parts[-len(parts):] != tuple(parts)
            or products[0].get("source") != "/".join(parts[:-1] + ["products", "flutter"])):
        raise ValueError(f"explicit proof is not the producer named by publication: {reference}")
    build_data = _regular(build_path).read_bytes()
    build = _load(build_data)
    if (not isinstance(build, dict) or type(build.get("schema_version")) is not int or build["schema_version"] != 4
            or build.get("target") != "flutter" or build.get("target_scope") != ["flutter"]
            or build.get("build_identity") != proof.digest({k: v for k, v in build.items() if k != "build_identity"})
            or build.get("artifacts") != proof.artifact_roles("flutter", version=version)):
        raise ValueError("malformed or changed Flutter producer proof")
    if build.get("library_version") != version:
        raise ValueError(f"{build_path}: library_version differs from selected Flutter publication ({version})")
    tools = proof.producer_tools(build["toolchains"], "flutter")
    commands = proof.command_records(build, parts[2])
    verify_commands(commands)
    artifact_facts = {f"flutter/{path}": fact for path, fact in manifest.items()}
    if artifact_facts != build["artifact_inventory"]:
        raise ValueError("publication and Flutter build proof select different package bytes")
    execution = {"target": "flutter", "library_version": version,
                 **{k: build[k] for k in ("sources", "assets", "execution_config", "runtime", "embedded_inputs")},
                 "tools": tools, "artifacts": artifact_facts}
    if build["execution_identity"] != proof.digest(execution):
        raise ValueError("Flutter producer execution identity changed")
    actual = {path.relative_to(package).as_posix(): _file_fact(path) for path in indexed.tree_files(package)}
    if actual != manifest:
        raise ValueError("Flutter package members differ from the selected producer publication")
    verify_flutter(package, version)
    provenance = {"path": reference, "publication": indexed._facts(publication_data), "proof": indexed._facts(build_data),
                  "index": manifest["notices/index.json"], "build_identity": build["build_identity"],
                  "execution_identity": build["execution_identity"], "toolchain_identity": build["toolchains"]["identity"]}
    return build, commands, tools, provenance


def _producer_path(path, root):
    """Recreate the producer's lexical path; never resolve or open that path."""
    if path.startswith("/"):
        indexed._parts(path[1:])
        return path
    indexed._parts(path)
    return f"{root}/{path}"


def _portable_origin(path, root):
    relative = path.removeprefix(root + "/")
    # These were separately acquired in the producer's outer tools directory.
    # Preserve both opaque destinations even when their portable names coincide.
    if relative == path and path.startswith(str(PurePosixPath(root).parent / ".tools") + "/"):
        relative = ".tools/" + path.split("/.tools/", 1)[1]
    for prefix, family in ((".tools/native/sources/cargo-zigbuild/", "cargo-zigbuild/"),
                           (".tools/native/sources/wasm-bindgen-cli/", "wasm-bindgen-cli/"),
                           (".tools/native/", ""), (".tools/rustup/toolchains/", "rustup/"),
                           ("tools/browser/node_modules/", "node/")):
        if relative.startswith(prefix):
            return family + relative.removeprefix(prefix)
    cargo = re.fullmatch(r"\.tools/cargo/registry/src/[^/]+/([A-Za-z0-9_-]+-\d[^/]*)/(.+)", relative)
    if cargo:
        return f"cargo/{cargo[1]}/{cargo[2]}"
    jdk = re.fullmatch(r"(?:/Users/[^/]+)?/Library/Java/JavaVirtualMachines/([^/]+\.jdk)/Contents/Home/"
                       r"(legal/[^/]+/[^/]+|LICENSE[^/]*|NOTICE[^/]*)", path)
    if jdk:
        return f"jdk/{jdk[1]}/{jdk[2]}"
    python = re.fullmatch(r"\.venv/lib/(python[^/]+/site-packages/.+)", relative)
    if python:
        return f"python/{python[1]}"
    if path.startswith("/opt/homebrew/Cellar/"):
        return "ios-packager/" + path.removeprefix("/opt/homebrew/Cellar/")
    # Unknown origins never drive exclusion. Do not expose machine paths.
    return f"external-tool/{PurePosixPath(path).name}"


def _tool_destinations(tools, root):
    from rust_build_proof import digest

    by_path, destinations = {}, {}
    for name, fact in tools.items():
        absolute = _producer_path(name, root)
        if absolute in by_path and by_path[absolute] != fact:
            raise ValueError(f"contradictory records for producer path: {name}")
        by_path[absolute] = fact
        destination = f"{TOOL_PREFIX}{digest(absolute)[:12]}/{PurePosixPath(absolute).name}"
        if destination in destinations and destinations[destination][0] != absolute:
            raise ValueError(f"ambiguous opaque tool notice destination: {destination}")
        destinations[destination] = (absolute, fact)
    return by_path, destinations


def _linux_launcher(root, generation, target):
    return f"{root}/build/work/{generation}/{target}/zig-driver"


def _linux_zig_link(env, by_path, root, generation, target, recipe):
    zig = env.get("BARRY_REAL_ZIG")
    launcher = _linux_launcher(root, generation, target)
    triple = recipe["triple"].replace("-unknown-", "-", 1) + "." + recipe["minimum"]
    linker = "CARGO_TARGET_" + recipe["triple"].upper().replace("-", "_") + "_LINKER"
    linkers = {key: value for key, value in env.items() if key.startswith("CARGO_TARGET_") and key.endswith("_LINKER")}
    work = launcher.removesuffix("/zig-driver")
    if (zig != f"{root}/.tools/native/zig/zig" or not _is_fact(by_path.get(zig))
            or env.get("CARGO_ZIGBUILD_ZIG_PATH") != launcher
            or env.get("BARRY_ZIG_LINK_TARGET") != triple
            or linkers != {linker: f"{work}/zig-clang"}
            or env.get("BARRY_ZIG_LINK_LOGS") != f"{work}/linker-logs"):
        raise ValueError(f"unreviewed Zig linker for {target}")
    return {"zig": zig, "binary": by_path[zig], "launcher": launcher, "target": triple}


def _compile_inputs(build, commands, tools, package, rust):
    from native_tools import targets

    matrix = targets()
    definitions = {target: matrix[target] for target in NATIVE_BINARIES}
    if build["execution_config"]["native"] != definitions:
        raise ValueError("Flutter native target recipes differ from reviewed platform definitions")
    rows = {row["lane"]: row for row in commands if row["purpose"] == "compile" and row["lane"] in definitions}
    if set(rows) != NATIVE_BINARIES.keys():
        raise ValueError("missing Flutter native compilation provenance")
    cargo_homes = {row["environment"].get("CARGO_HOME") for row in rows.values()}
    if len(cargo_homes) != 1 or not all(isinstance(path, str) and path.endswith("/.tools/cargo") and path.startswith("/")
                                        for path in cargo_homes):
        raise ValueError("ambiguous producer checkout in native CARGO_HOME")
    root = cargo_homes.pop().removesuffix("/.tools/cargo")
    indexed._parts(root[1:])
    by_path, tool_destinations = _tool_destinations(tools, root)
    result = {}
    for target, row in rows.items():
        env, argv, recipe = row["environment"], row["command"], definitions[target]
        system, triple = target.split("-")[0], recipe["triple"]
        settings_fact = None
        entry = env.get("RUSTC")
        expected = f"{root}/.tools/rustup/toolchains/{RUST_CHANNEL}-aarch64-apple-darwin/bin/rustc"
        if (env.get("RUSTUP_TOOLCHAIN") != rust["rust_release"] or entry != expected
                or by_path.get(entry, {}).get("sha256") != rust["rustc_sha256"]
                or not _is_fact(by_path.get(argv[0])) or recipe["output"] != NATIVE_BINARIES[target]
                or any(env.get(key) for key in ("JAVA_HOME", "SDKROOT", "_JNI_SYS_TEST"))):
            raise ValueError(f"unreviewed compiler or host tool dependency: {target}")
        linkers = {key: value for key, value in env.items() if key.startswith("CARGO_TARGET_") and key.endswith("_LINKER")}
        flags = env["RUSTFLAGS"]
        if not isinstance(flags, str) or re.search(r"(?:^|[=, ])/|\\", flags):
            raise ValueError(f"unreviewed machine-dependent native linker flags: {target}")
        zig_link = None
        if system == "linux":
            zig_link = _linux_zig_link(env, by_path, root, PurePosixPath(row["log"]).parts[2], target, recipe)
            linker = _portable_origin(zig_link["zig"], root)
        elif system == "macos":
            zig = f"{root}/.tools/native/zig/zig"
            if env.get("CARGO_ZIGBUILD_ZIG_PATH") != zig or linkers or not _is_fact(by_path.get(zig)):
                raise ValueError(f"unreviewed Zig linker for {target}")
            linker = _portable_origin(zig, root)
        elif system in ("android", "windows"):
            if system == "android":
                pattern = (rf"{re.escape(root)}/\.tools/native/android-ndk-{re.escape(NDK_VERSION)}"
                           r"/toolchains/llvm/prebuilt/[^/]+/bin/aarch64-linux-android24-clang")
                linker_tools = [next(iter(linkers.values()), None)]
            else:
                arch = triple.split("-")[0]
                tool_root = f"{root}/.tools/native/llvm-mingw/bin"
                pattern = rf"{re.escape(tool_root)}/{arch}-w64-mingw32-clang"
                # Native provenance retains the resolved wrapper, compiler and
                # target configuration rather than their argv[0] symlink aliases.
                linker_tools = [f"{tool_root}/{name}" for name in (
                    "clang-target-wrapper", "clang-23", "lld", f"{arch}-w64-windows-gnu.cfg")]
                if "target-feature=+crt-static" not in flags.split():
                    raise ValueError(f"unreviewed Windows CRT link mode: {target}")
            linker = linkers.get(f"CARGO_TARGET_{triple.upper().replace('-', '_')}_LINKER", "")
            if (len(linkers) != 1 or not re.fullmatch(pattern, linker)
                    or not all(_is_fact(by_path.get(path)) for path in linker_tools)
                    or "CARGO_ZIGBUILD_ZIG_PATH" in env):
                raise ValueError(f"unreviewed native linker for {target}")
            linker = _portable_origin(linker, root)
        else:
            settings = package / f"runtime/{target}/link-settings.json"
            settings_data = _regular(settings).read_bytes()
            settings_fact = indexed._facts(settings_data)
            if (linkers or "CARGO_ZIGBUILD_ZIG_PATH" in env or argv[-2:] != ["--crate-type", "staticlib"]
                    or _load(settings_data) != {"target": target, "triple": triple, "native_static_libs": "-lSystem -lc -lm"}):
                raise ValueError(f"unreviewed iOS static linkage: {target}")
            linker = "Rust static archive; Apple system libraries at final link"
        result[target] = {"driver": PurePosixPath(argv[0]).name, "target": argv[argv.index("--target") + 1],
                          "features": argv[argv.index("--features") + 1].split(","), "flags": flags,
                          "linker": linker, "link_settings": settings_fact}
        if zig_link is not None:
            result[target]["zig_link"] = zig_link
    return root, by_path, tool_destinations, result


def generate_policy(publication, package, build_path):
    """Generate the closed projection of the nine runtimes in a selected proof."""
    build, commands, tools, provenance = _publication_inputs(publication, package, build_path)
    rust, supplement_facts, _ = _rust_supplements()
    root, by_path, destinations, compiles = _compile_inputs(build, commands, tools, package, rust)
    native = build["embedded_inputs"]["native"]
    if not isinstance(native, dict) or set(native) != NATIVE_BINARIES.keys():
        raise ValueError("Flutter producer does not bind all nine native runtimes")
    for target, row in native.items():
        fields = {"binary", "audit", "notices"} | ({"link_settings"} if target.startswith("ios-") else set())
        if (not isinstance(row, dict) or set(row) != fields or not _is_fact(row["binary"])
                or not isinstance(row["notices"], dict) or not isinstance(row["audit"], dict)
                or _file_fact(package / _binary_member(target)) != row["binary"]
                or row.get("link_settings") != compiles[target]["link_settings"]):
            raise ValueError(f"invalid or changed Flutter embedded native inputs: {target}")
        if target.startswith("ios-") and row["audit"].get("dependencies") != []:
            raise ValueError(f"iOS static archive unexpectedly records dynamic link dependencies: {target}")
    expected = indexed.receipt_origins({target: {"inventory": row["notices"]} for target, row in native.items()})
    if sum(len(row["notices"]) for row in native.values()) != len(expected):
        raise ValueError("unexpected member path in Flutter native producer notices")
    _, slices = _notice_index(package, expected)
    mapping, targets_by_origin, ndk, target_policy = {}, {}, set(), {}
    rules = _rules()
    for target, rows in sorted(slices.items()):
        compile = compiles[target]
        compiled = {path.split("/")[2] for path in rows if path.startswith("notices/crates/")}
        expected_crates = JNI_CRATES if "jni" in compile["features"] else frozenset()
        if compiled != expected_crates or {path for path in rows if path.startswith("notices/barry/")} != {
                f"notices/barry/{name}" for name in BARRY}:
            raise ValueError(f"unreviewed Barry source or compiled crate closure: {target}")
        if (f"notices/rust/{RUST_HTML}" not in rows
                or not any(path.startswith("notices/rust/licenses/") for path in rows)):
            raise ValueError(f"incomplete Rust publisher runtime inventory: {target}")
        target_policy[target] = {"binary": native[target]["binary"], "index_sha256": _digest(rows),
                                 "member_count": len(rows), "compile": {**compile, "compiled_crates": sorted(compiled)}}
        tool_count = 0
        for original, fact in native[target]["notices"].items():
            if not original.startswith(TOOL_PREFIX):
                continue
            tool_count += 1
            if original not in destinations or destinations[original][1] != fact:
                raise ValueError(f"unjoined producer tool notice facts: {target}/{original}")
            absolute = destinations[original][0]
            portable = _portable_origin(absolute, root)
            rule = _tool_rule(portable, JNI_CRATES)
            if rule == "rust-library" and fact != expected[target, f"notices/rust/{RUST_HTML}"]:
                raise ValueError(f"stable Rust tool inventory differs from published library inventory: {target}")
            if rule == "android-runtime" and target == "android-arm64":
                kind = "sysroot/NOTICE" if portable.endswith("/sysroot/NOTICE") else "NOTICE"
                if fact["sha256"] != NDK_GRANTS[kind]:
                    raise ValueError(f"changed Barry NDK runtime notice: {kind}")
                ndk.add(kind)
            key = original.removeprefix(TOOL_PREFIX)
            decision = [portable, rule]
            if mapping.setdefault(key, decision) != decision:
                raise ValueError(f"contradictory tool origin or classification: {original}")
            targets_by_origin.setdefault(key, set()).add(target)
        if tool_count == 0:
            raise ValueError(f"native producer tool notice closure missing: {target}")
        target_policy[target]["tool_count"] = tool_count
    if ndk != NDK_GRANTS.keys():
        raise ValueError("missing Barry NDK LLVM runtime or sysroot notice")
    ios_targets = set(_target_names("ios"))
    packager_roots = set()
    for original, (source, rule) in mapping.items():
        if rule == "ios-packager":
            if targets_by_origin[original] != ios_targets:
                raise ValueError(f"iOS host packager notice is present outside its packaging lanes: {source}")
            packager_roots.add(source.split("/", 2)[1])
    if (packager_roots != {"llvm", "z3", "zstd"} or not any(
            re.fullmatch(r"/opt/homebrew/Cellar/llvm/[^/]+/bin/llvm-lipo", path)
            and _is_fact(fact) for path, fact in by_path.items())):
        raise ValueError("iOS host packager inventory differs from the selected producer")
    result = {"schema_version": 2, "proof": provenance, "targets": target_policy, "rules": rules,
              "tool_origins": mapping, "supplements": supplement_facts}
    return {**result, "identity": _digest(result)}


def _policy_bytes(policy):
    # Avoid repeating either the original path prefix or large per-target origin
    # tables. Keep the unique joined producer mapping reviewable, one entry per line.
    header = json.dumps({key: value for key, value in policy.items() if key != "tool_origins"},
                        sort_keys=True, ensure_ascii=False, indent=2)
    entries = [f"    {json.dumps(key)}: {json.dumps(value, ensure_ascii=False)}"
               for key, value in sorted(policy["tool_origins"].items())]
    return (header.removesuffix("\n}") + ',\n  "tool_origins": {\n' + ",\n".join(entries) + "\n  }\n}\n").encode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--publication", type=Path, required=True)
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--proof", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        policy = generate_policy(args.publication, args.package, args.proof)
        with args.output.open("xb") as destination:
            destination.write(_policy_bytes(policy))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"Cannot generate Flutter native notice projection: {error}\n")
    print(f"{args.output}: {policy['identity']}, {len(policy['tool_origins'])} distinct tool origins")


if __name__ == "__main__":
    main()
