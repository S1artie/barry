#!/usr/bin/env python3
# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Audit and optionally export the public source without consulting its parent.

Membership is an allowlist of maintained source locations plus exact licensed
non-code paths in LICENSE-ASSETS.json, not a Git or .gitignore decision. Build
outputs and local prerequisites never become source just because they exist.
The audit is intentionally fail-closed; it is not a license opinion, a secret
scanner certification, or authentication of a publisher's unsigned receipts.
"""
from __future__ import annotations

import argparse
import codecs
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tomllib
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
SENTENCE = "MIT License - see LICENSE file in the project root for details."
COPYRIGHT = "Copyright (c) 2026 Barry contributors"
# These names are excluded at *every* depth, including beneath allowed trees.
# The audit never reads sibling checkouts, Git history or machine credentials.
EXCLUDED = frozenset({
    ".git", ".hg", ".svn", ".tools", ".venv", "venv", "env", ".env",
    ".cache", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    ".tox", ".nox", "node_modules", "build", "dist", "target", ".gradle", ".dart_tool",
    ".cxx", ".externalnativebuild", "deriveddata", "xcuserdata", ".swiftpm",
    ".idea", ".vscode", "htmlcov", "site-packages", "evaluations", "barcodes",
    "reference", "openspec", "research", "corpus", "corpora", "sdk", "sdks",
    "agent", "agents", ".agents", ".claude", ".codex", ".omp",
})
EXCLUDED_FILES = frozenset({".DS_Store", ".coverage", "coverage.xml", "pyvenv.cfg"})
CHECKOUT_BADGES = frozenset({"assets/app-store.svg", "assets/google-play.svg"})
CHECKOUT_RESEARCH = frozenset({
    "cnn/models", "tools/developer", "tools/cnn_numerical_vectors.py",
    "tools/rust_owned_numerical_fixture.rs", "tools/rust_wasm_numerical_bridge.rs",
    "tools/rust_wasm_numerical_worker.mjs", "tools/rust_wasm_numerical_browser.mjs",
})
FLUTTER_APPS = frozenset({"barry-flutter-common", "barry-flutter-gui", "barry-flutter-mobile"})
FLUTTER_TEMPLATE = "apps/barry-flutter-common/LICENSE-Flutter"
GRADLE_TEMPLATE = "apps/barry-flutter-common/LICENSE-Gradle"
FLUTTER_GENERATED = frozenset({
    ".flutter-plugins-dependencies", "android/local.properties",
    "android/app/src/main/java/io/flutter/plugins/GeneratedPluginRegistrant.java",
    "ios/Flutter/Generated.xcconfig", "ios/Flutter/flutter_export_environment.sh",
    "ios/Flutter/.last_build_id", "ios/Runner/GeneratedPluginRegistrant.h",
    "ios/Runner/GeneratedPluginRegistrant.m", "macos/Flutter/GeneratedPluginRegistrant.swift",
    "linux/flutter/generated_plugin_registrant.cc", "linux/flutter/generated_plugin_registrant.h",
    "linux/flutter/generated_plugins.cmake", "windows/flutter/generated_plugin_registrant.cc",
    "windows/flutter/generated_plugin_registrant.h", "windows/flutter/generated_plugins.cmake",
    "assets/offline_notices.json", "web/still_worker.js", "web/still_worker.js.map",
    "web/still_worker.js.deps",
})
FLUTTER_GENERATED_DIRS = (
    "ios/Pods", "macos/Pods", "ios/Flutter/ephemeral", "macos/Flutter/ephemeral",
    "linux/flutter/ephemeral", "windows/flutter/ephemeral", ".widget_preview",
)
# Code is allowed only in maintained public source trees, never an arbitrary
# newly added root directory. Non-code membership is always an exact index key.
CODE_ROOTS = (
    "src/python/src/barry/", "src/rust/", "src/java/",
    "src/wasm/", "src/flutter/", "bindings/c/", "examples/rust/", "examples/c/",
    "examples/cpp/", "examples/java/", "examples/ios/", "examples/android/",
    "examples/browser/", "examples/common/", "examples/python/",
    *(f"apps/{app}/" for app in sorted(FLUTTER_APPS)),
    "tools/", "tests/", ".github/workflows/",
)
HASH_SUFFIXES = frozenset({".py", ".sh", ".toml", ".yaml", ".yml", ".properties", ".pro", ".cmake"})
SLASH_SUFFIXES = frozenset({".rs", ".c", ".h", ".cpp", ".hpp", ".cc", ".java",
                            ".js", ".mjs", ".ts", ".mts", ".gradle", ".swift", ".dart"})
KOTLIN_SUFFIXES = frozenset({".kt", ".kts"})
XML_SUFFIXES = frozenset({".xml", ".html"})
CODE_SUFFIXES = HASH_SUFFIXES | SLASH_SUFFIXES | KOTLIN_SUFFIXES | XML_SUFFIXES
ROOT_CODE = frozenset({"Cargo.toml", "pyproject.toml", "MANIFEST.in", "Dockerfile", ".dockerignore"})
DOCKERFILE_SYNTAX = (
    "# syntax=docker/dockerfile:1.20@sha256:"
    "26147acbda4f14c5add9946e2fd2ed543fc402884fd75146bd342a7f6271dc1d"
)
# The vendored image decoder retains its own digest-pinned source grant.
THIRD_PARTY_SOURCE = "examples/common/stb_image.h"
THIRD_PARTY_SOURCE_SHA256 = "deb4f18c9ca21b751a1323019031c94c0bf5ca1d2929ef5913cc56f00aab6e91"
# Independently pin the Rust example's complete lock (except Barry's release
# number) and its asset rows, including source digests, grants and supplements.
RUST_EXAMPLE_SOURCE = "tools/sdk_rust_crates/"
RUST_EXAMPLE_SHA256 = "f080d7864f308e794cbabedd3385ffeacbebe720834689138ee006c73f5f1d12"
# High-confidence signatures, not entropy heuristics that flag binary fixtures or
# generated arrays. Matches are never included in errors, logs or reports.
SECRET_PATTERNS = (
    re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED )?PRIVATE" + rb" KEY-----"),
    re.compile(rb"\bAKIA" + rb"[A-Z0-9]{16}\b"),
    re.compile(rb"\b(?:ghp|gho|ghu|ghs|ghr)_" + rb"[A-Za-z0-9]{36,255}\b"),
    re.compile(rb"\bgithub_pat_" + rb"[A-Za-z0-9_]{60,255}\b"),
    re.compile(rb"\bxox[baprs]-" + rb"[A-Za-z0-9-]{20,255}\b"),
    re.compile(rb"(?i)\b[A-Za-z_]*(?:password|passwd|client_secret|api_key|access_token|license_key|registration_key)"
               rb"\s*[:=]\s*(?:b|r|br|rb)?[\"'][A-Za-z0-9/+_=.-]{20,}[\"']"),
)
PROPRIETARY_PATTERNS = (
    re.compile(rb"(?i)All rights reserved"
               rb".{0,100}(?:Dynamsoft|Scandit|Cognex|Microblink)"),
    re.compile(rb"(?i)(?:Dynamsoft|Scandit|Cognex|Microblink)"
               rb".{0,100}(?:confidential|proprietary|license key)"),
    re.compile(rb"\b[A-Z][A-Z0-9]{2,}_?(?:registerCode|register_code|"
               rb"scanGrayscaleImage|scanImage)\s*\("),
)
CREDENTIAL_NAMES = frozenset({"id_rsa", "id_ed25519", "credentials", "credentials.json",
                              "service-account.json", ".netrc", ".npmrc", ".pypirc"})
CORE_NOTICE_NAMES = ("LICENSE-Code128", "NOTICE-Code128", "NOTICE-LinearFormats", "NOTICE-MaxiCode",
                     "NOTICE-PDF417", "NOTICE-DotCode", "NOTICE-HanXin")
REQUIRED_NOTICES = (
    "LICENSE", "LICENSE-ASSETS.json", "THIRD-PARTY-NOTICES.md",
    *("src/rust/" + name for name in CORE_NOTICE_NAMES), "src/python/src/barry/LICENSE-Code128",
    "tests/barry_testdata/LICENSE-Segno", "src/python/src/barry/NOTICE-Code128",
    "src/python/src/barry/NOTICE-LinearFormats", "tests/barry_testdata/NOTICE-SyntheticTestdata",
    FLUTTER_TEMPLATE, GRADLE_TEMPLATE, "apps/barry-flutter-common/NOTICE-Gradle",
)


class ReleaseError(ValueError):
    """A source-boundary failure; messages contain paths/reasons, never file text."""


@dataclass(frozen=True)
class Member:
    """One audited regular file, including metadata captured before reading it."""

    relative: str
    size: int
    mode: int
    mtime_ns: int
    atime_ns: int
    sha256: str


def reject(relative, reason):
    """Fail with a path and fixed diagnostic, never a matched secret value."""
    # Redact recognizable credentials even if one was embedded in a filename.
    safe = str(relative).encode("utf-8", errors="backslashreplace")
    for pattern in SECRET_PATTERNS:
        safe = pattern.sub(b"[redacted]", safe)
    raise ReleaseError(f"{safe.decode('utf-8', errors='replace')!r}: {reason}")


def unique_object(pairs):
    """Reject duplicate JSON keys, which otherwise hide classification changes."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ReleaseError("license index contains a duplicate object key")
        result[key] = value
    return result


def confined_name(name):
    """Accept a canonical portable project-relative path, not an alias or escape."""
    if not isinstance(name, str) or not name or "\\" in name:
        return False
    parts = PurePosixPath(name).parts
    return (not PurePosixPath(name).is_absolute() and PurePosixPath(name).as_posix() == name
            and all(part not in ("", ".", "..") for part in parts)
            and not any(ord(char) < 32 or ord(char) == 127 for char in name))


def excluded(parts):
    """Prune local products and non-source directories before descent."""
    return any(part.lower() in EXCLUDED or part.endswith(".egg-info") for part in parts)


def flutter_generated(name):
    """Exclude only known local Flutter outputs, not maintained runner metadata."""
    parts = PurePosixPath(name).parts
    if len(parts) < 3 or parts[0] != "apps" or parts[1] not in FLUTTER_APPS:
        return False
    leaf = "/".join(parts[2:])
    return (leaf in FLUTTER_GENERATED or leaf.endswith(".iml")
            or (parts[1] != "barry-flutter-common"
                and re.fullmatch(r"assets/offline-notice-[0-9a-f]{64}\.txt", leaf) is not None)
            or any(leaf == directory or leaf.startswith(directory + "/")
                   for directory in FLUTTER_GENERATED_DIRS))


def flutter_template_source(name):
    parts = PurePosixPath(name).parts
    return (len(parts) >= 3 and parts[0] == "apps"
            and parts[1] in {"barry-flutter-gui", "barry-flutter-mobile"}
            and parts[2] in {"android", "ios", "macos", "linux", "windows", "web",
                             ".gitignore", ".metadata", "analysis_options.yaml"})


def read_license_entries(root):
    """Read the exact source's asset map, rejecting ambiguous rows."""
    path = root / "LICENSE-ASSETS.json"
    if path.is_symlink() or not path.is_file():
        reject("LICENSE-ASSETS.json", "missing regular path-bound license index")
    try:
        value = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
    except (UnicodeError, json.JSONDecodeError):
        reject("LICENSE-ASSETS.json", "invalid UTF-8 JSON")
    if not isinstance(value, dict) or value.get("schema_version") != 1 or not isinstance(value.get("entries"), dict):
        reject("LICENSE-ASSETS.json", "expected schema_version 1 and entries mapping")
    return value["entries"]


def license_index():
    """Load exact license exceptions without executing any project imports.

    Header exceptions are limited to immutable Rust arrays, approved parse-only
    fixtures, the digest-pinned image decoder and identified Flutter runner files.
    """
    entries = read_license_entries(ROOT)
    for name, entry in entries.items():
        if not confined_name(name) or excluded(PurePosixPath(name).parts):
            reject("LICENSE-ASSETS.json", "invalid or excluded exception path")
        if not isinstance(entry, dict) or any(not entry.get(key) for key in ("license", "kind", "notice", "provenance")):
            reject(name, "license exception requires license, kind, notice and provenance")
        if not isinstance(entry["license"], str) or not isinstance(entry["kind"], str):
            reject(name, "license and kind must be nonempty strings")
        if not isinstance(entry["provenance"], str) or not entry["provenance"].strip():
            reject(name, "provenance must be a nonempty string")
        if re.search(r"\b(?:NOASSERTION|UNKNOWN|UNLICENSED)\b", entry["license"], re.IGNORECASE):
            reject(name, "unresolved redistribution grant blocks public source export")
        notices = entry["notice"]
        if (not isinstance(notices, list) or not notices
                or any(not confined_name(notice) for notice in notices)):
            reject(name, "notice must list exact project-relative notice paths")
        if (entry["kind"] == "checkout-marketing-artwork") != (name in CHECKOUT_BADGES):
            reject(name, "checkout marketing artwork requires an exact approved badge path")
        if entry["kind"] in ("generated-data", "generated-fixture", "third-party-source",
                             "checkout-marketing-artwork"):
            if not isinstance(entry.get("sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", entry["sha256"]):
                reject(name, "immutable indexed asset requires exact SHA256")
        if entry["kind"] == "third-party-source":
            if (name != THIRD_PARTY_SOURCE or entry["sha256"] != THIRD_PARTY_SOURCE_SHA256
                    or entry["license"] != "MIT OR Unlicense"
                    or not {THIRD_PARTY_SOURCE, "THIRD-PARTY-NOTICES.md"} <= set(notices)):
                reject(name, "third-party source must retain the exact approved path, bytes, grant and notices")
        if entry["kind"] == "flutter-template":
            if (not flutter_template_source(name) or FLUTTER_TEMPLATE not in notices
                    or entry["license"] not in ("BSD-3-Clause", "MIT AND BSD-3-Clause")):
                reject(name, "Flutter template source requires exact runner path and original grant")
        if entry["kind"] == "gradle-wrapper":
            if (name not in ("apps/barry-flutter-mobile/android/gradlew",
                             "apps/barry-flutter-mobile/android/gradlew.bat",
                             "apps/barry-flutter-mobile/android/gradle/wrapper/gradle-wrapper.jar")
                    or entry["license"] != "Apache-2.0" or GRADLE_TEMPLATE not in notices
                    or not re.fullmatch(r"[0-9a-f]{64}", entry.get("sha256", ""))):
                reject(name, "Gradle wrapper requires exact artifact and original grant")
    return entries


def code_style(name):
    """Return the language's exact first-comment syntax for maintained code."""
    if name not in ROOT_CODE and not name.startswith(CODE_ROOTS):
        return None
    suffix = PurePosixPath(name).suffix
    if suffix in HASH_SUFFIXES or name in ("MANIFEST.in", "Dockerfile", ".dockerignore"):
        return "# "
    if suffix in SLASH_SUFFIXES or suffix in KOTLIN_SUFFIXES:
        return "// "
    if suffix in XML_SUFFIXES:
        return "xml"
    if PurePosixPath(name).name == "CMakeLists.txt":
        return "# "
    return None


def audit_header(name, prefix, style):
    """Check the first legal comment, SPDX and exact project copyright spelling.

    Required shebangs, Python encoding declarations and XML declarations precede
    the header; the root Dockerfile requires its exact pinned syntax directive.
    No blank line, module prose or executable statement may precede the header.
    """
    try:
        text = codecs.getincrementaldecoder("utf-8")().decode(prefix, final=False)
    except UnicodeDecodeError:
        reject(name, "code must be UTF-8 text")
    lines = text.splitlines()
    index = 0
    if name == "Dockerfile":
        if not lines or lines[0] != DOCKERFILE_SYNTAX:
            reject(name, "missing exact leading Docker syntax directive")
        if any(re.match(r"#\s*syntax\s*=", line) for line in lines[1:]):
            reject(name, "duplicate or misplaced Docker syntax directive")
        index = 1
    elif name != ".dockerignore":
        if lines and lines[0].startswith("#!"):
            index += 1
        if name.endswith(".py") and index < len(lines) and re.match(r"#.*coding[:=]\s*[-\w.]+", lines[index]):
            index += 1
        if style == "xml" and index < len(lines) and lines[index].startswith("<?xml "):
            index += 1
    expected = "<!-- " + SENTENCE + " -->" if style == "xml" else style + SENTENCE
    if index >= len(lines) or lines[index] != expected:
        reject(name, "missing exact first MIT comment")
    # Notices must themselves be comments near the first comment, not matching
    # strings later in executable code (including this checker's own constants).
    notices = lines[index + 1:index + 7]
    def comment(line):
        """Recognize the selected language's leading notice-comment marker."""
        return line.startswith("<!-- ") if style == "xml" else line.startswith(style)
    # Modified upstream helpers and copied format constants keep conjunctive
    # SPDX grants; demanding MIT alone would erase their retained obligations.
    spdx = r"SPDX-License-Identifier: MIT(?: AND (?:Apache-2\.0|BSD-3-Clause))?(?:\s*-->)?$"
    if not any(comment(line) and re.search(spdx, line) for line in notices):
        reject(name, "missing nearby SPDX MIT or retained conjunctive grant")
    if not any(comment(line) and COPYRIGHT in line for line in notices):
        reject(name, "missing nearby exact copyright comment")


def audit_file(path, name, entries):
    """Classify, stream-scan and hash one file without altering its bytes/mtime."""
    before = path.stat(follow_symlinks=False)
    if not stat.S_ISREG(before.st_mode):
        reject(name, "only regular source files are exportable")
    leaf = path.name.lower()
    if (leaf in CREDENTIAL_NAMES or leaf.startswith(".env.") or
            path.suffix.lower() in (".pem", ".p12", ".pfx", ".key", ".keystore", ".jks", ".mobileprovision")):
        reject(name, "credential/signing-material filename is not releasable")
    if any(word in leaf for word in ("dynamsoft", "scandit", "microblink", "cognex")):
        reject(name, "proprietary SDK material is not releasable")
    style = code_style(name)
    entry = entries.get(name)
    if style is None and entry is None:
        reject(name, "unclassified export entry; add explicit license/provenance coverage")
    digest = hashlib.sha256()
    prefix = b""
    overlap = b""
    array = bool(style and entry and entry["kind"] == "generated-data"
                 and name.startswith("src/rust/src/assets/") and name.endswith(".rs"))
    fixture = bool(style and entry and entry["kind"] == "generated-fixture"
                   and name.startswith(("tests/fixtures/", "src/java/src/test/resources/")))
    third_party = bool(style and name == THIRD_PARTY_SOURCE and entry
                       and entry["kind"] == "third-party-source"
                       and entry.get("sha256") == THIRD_PARTY_SOURCE_SHA256)
    flutter_template = bool(entry and entry["kind"] in ("flutter-template", "gradle-wrapper"))
    if name == THIRD_PARTY_SOURCE and not third_party:
        reject(name, "vendored source requires its exact indexed third-party-source identity")
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
            if len(prefix) < 16384:
                prefix += chunk[:16384 - len(prefix)]
            scan = overlap + chunk
            if any(pattern.search(scan) for pattern in SECRET_PATTERNS):
                reject(name, "possible credential/private key detected; inspect locally")
            if any(pattern.search(scan) for pattern in PROPRIETARY_PATTERNS):
                reject(name, "possible proprietary SDK notice detected; inspect locally")
            overlap = scan[-1024:]
    if array:
        # Exporter syntax is intentionally bracket-only. Do not mutate these
        # immutable bits to satisfy headers or accept arbitrary Rust as data.
        if not prefix.lstrip().startswith(b"["):
            reject(name, "indexed Rust data is not a bracket-only array")
        with path.open("rb") as stream:
            stream.seek(max(0, before.st_size - 1024))
            if not stream.read().rstrip().endswith(b"]"):
                reject(name, "indexed Rust data has executable trailing content")
    elif style and not fixture and not third_party and not flutter_template:
        audit_header(name, prefix, style)
    elif not style and path.suffix in CODE_SUFFIXES and not flutter_template:
        reject(name, "indexed code lies outside maintained code locations")
    if entry and entry.get("sha256") and digest.hexdigest() != entry["sha256"]:
        reject(name, "indexed immutable data/source hash mismatch")
    after = path.stat(follow_symlinks=False)
    if (before.st_ino, before.st_dev, before.st_size, before.st_mtime_ns, before.st_mode) != (
            after.st_ino, after.st_dev, after.st_size, after.st_mtime_ns, after.st_mode):
        reject(name, "source changed during audit")
    return Member(name, before.st_size, stat.S_IMODE(before.st_mode), before.st_mtime_ns,
                  before.st_atime_ns, digest.hexdigest())


def rust_example_inputs(root, entries):
    """Authenticate the isolated Cargo graph and provenance before using any archive."""
    assets = {name: row for name, row in entries.items()
              if name.startswith(RUST_EXAMPLE_SOURCE) or name.endswith(".crate")
              or row["kind"] == "rust-example-crate"}
    lock = root / "examples/rust/Cargo.lock"
    if lock.resolve() != lock or not lock.is_file():
        reject("examples/rust/Cargo.lock", "missing regular Rust example lock")
    normalized = re.sub(rb'(?m)^name = "barry"\nversion = "\d+\.\d+\.\d+"$',
                        b'name = "barry"', lock.read_bytes())
    digest = hashlib.sha256(normalized)
    digest.update(json.dumps(assets, sort_keys=True, separators=(",", ":")).encode())
    if digest.hexdigest() != RUST_EXAMPLE_SHA256:
        reject(RUST_EXAMPLE_SOURCE, "Rust example lock, archives or grants differ from reviewed inputs")
    return normalized, assets


def audit_notices(names, entries):
    """Check source package notice inputs; generated products are not prerequisites."""
    rust_example_inputs(ROOT, entries)
    for name in REQUIRED_NOTICES:
        if name not in names:
            reject(name, "required source/package license or attribution is missing")
    for name, entry in entries.items():
        if name not in names and name not in CHECKOUT_BADGES:
            reject(name, "stale license exception does not name an exported file")
        for reference in entry["notice"]:
            if reference not in names:
                reject(name, "notice references a missing exported file")
    license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    if not all(piece in license_text for piece in (COPYRIGHT, "Permission is hereby granted, free of charge", "THE SOFTWARE IS PROVIDED")):
        reject("LICENSE", "canonical MIT grant or requested copyright is missing")
    for name in ("src/rust/Cargo.toml", "pyproject.toml"):
        value = tomllib.loads((ROOT / name).read_text(encoding="utf-8"))
        metadata = value["package"] if name.endswith("Cargo.toml") else value["project"]
        license_value = metadata.get("license")
        if license_value != "MIT" and license_value != {"text": "MIT"}:
            reject(name, "package must declare MIT metadata")
    crate = tomllib.loads((ROOT / "src/rust/Cargo.toml").read_text(encoding="utf-8"))["package"]
    if not {"LICENSE", *CORE_NOTICE_NAMES} <= set(crate.get("include", [])):
        reject("src/rust/Cargo.toml", "crate inclusion must retain MIT LICENSE and all core notices")
    if crate.get("license-file") != "../../LICENSE":
        reject("src/rust/Cargo.toml", "crate must use the canonical root license-file")
    python = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    python_notices = {"LICENSE", "LICENSE-ASSETS.json", "THIRD-PARTY-NOTICES.md",
                      *("src/rust/" + name for name in CORE_NOTICE_NAMES)}
    if not python_notices <= set(python.get("license-files", [])):
        reject("pyproject.toml", "Python distribution must include root license/index/notices and all core notices")
    package = json.loads((ROOT / "src/wasm/package.json").read_text(encoding="utf-8"))
    if package.get("license") != "MIT":
        reject("src/wasm/package.json", "npm package must declare MIT")
    if not {"LICENSE", "LICENSE-ASSETS.json", "THIRD-PARTY-NOTICES.md", "notices/"} <= set(package.get("files", [])):
        reject("src/wasm/package.json", "npm inclusion must retain license/index/notices")
    ns = {"m": "http://maven.apache.org/POM/4.0.0"}
    for name in ("src/java/pom.xml", "tools/consumers/java/pom.xml", "examples/java/pom.xml"):
        tree = ET.parse(ROOT / name)
        if not any(element.text == "MIT License" for element in tree.findall("m:licenses/m:license/m:name", ns)):
            reject(name, "Maven package must declare MIT License")
        if "LICENSE" not in {element.text for element in tree.findall(".//m:include", ns)}:
            reject(name, "Maven resource inclusion must retain LICENSE")


def unreadable_directory(error):
    """Fail closed if an included directory cannot be enumerated."""
    raise ReleaseError("included source directory cannot be read") from error


def audit():
    """Walk only this root, rejecting aliases and unknown files before export.

    Symlinks are not part of this source distribution, even internal ones: this
    conservative rule prevents an excluded directory being reintroduced through
    an alias and keeps the same boundary on Unix and Windows consumers.
    """
    entries = license_index()
    members = []
    for directory, dirs, files in os.walk(ROOT, topdown=True, followlinks=False, onerror=unreadable_directory):
        relative_dir = Path(directory).relative_to(ROOT)
        for child in sorted(dirs + files):
            path = Path(directory) / child
            relative = (relative_dir / child).as_posix()
            if not flutter_generated(relative) and path.is_symlink():
                # Inspect the link text only, never resolve/read a private target.
                target = os.readlink(path)
                if os.path.isabs(target) or ".." in PurePosixPath(target).parts:
                    reject(relative, "escaping/ambiguous symlink is forbidden")
                reject(relative, "source exports require regular files/directories, not symlinks")
        dirs[:] = sorted(child for child in dirs if not excluded((relative_dir / child).parts)
                         and (relative := (relative_dir / child).as_posix()) not in CHECKOUT_RESEARCH
                         and not flutter_generated(relative))
        for child in sorted(files):
            relative = (relative_dir / child).as_posix()
            # Setuptools adds root packaging metadata to an sdist. It is not
            # maintained source, like the already excluded *.egg-info tree.
            # Do not exempt an authored setup.cfg or same-named nested source.
            if relative == "PKG-INFO" or (
                    relative == "setup.cfg" and (ROOT / "PKG-INFO").is_file()
                    and (ROOT / relative).read_bytes() == b"[egg_info]\ntag_build = \ntag_date = 0\n\n"):
                continue
            if (excluded(PurePosixPath(relative).parts) or relative in CHECKOUT_RESEARCH
                    or flutter_generated(relative) or child in EXCLUDED_FILES
                    or child.endswith((".pyc", ".pyo"))):
                continue
            if not confined_name(relative):
                reject(relative, "nonportable source path")
            member = audit_file(Path(directory) / child, relative, entries)
            if relative not in CHECKOUT_BADGES:
                members.append(member)
    names = {member.relative for member in members}
    audit_notices(names, entries)
    return sorted(members, key=lambda member: member.relative)


def source_state() -> dict:
    """Capture audited source membership, bytes and modes, not access timestamps."""
    return {member.relative: {"sha256": member.sha256, "size": member.size, "mode": member.mode}
            for member in audit()}


def verify_source_state(expected: dict) -> None:
    """Reject maintained-source changes across preparation and execution."""
    try:
        actual = source_state()
    except ReleaseError as error:
        raise ReleaseError("source changed during build preparation/execution: " + str(error)) from error
    changed = sorted(name for name in expected.keys() | actual.keys()
                     if expected.get(name) != actual.get(name))
    if changed:
        raise ReleaseError("source changed during build preparation/execution: " + ", ".join(changed))


def export(destination, members, *, staging=False):
    """Create only a fresh absolute destination; copy bytes/mode/timestamps exactly.

    Internal packaging may explicitly select a private Python work lane.
    CLI exports remain outside the maintained source tree.
    Exclusive destination creation refuses existing files and broken symlinks;
    failure removes only this invocation's newly created directory. A concurrent
    source edit invalidates the copy.
    """
    if not destination.is_absolute() or destination != Path(os.path.normpath(destination)):
        raise ReleaseError("--export requires an absolute normalized fresh directory")
    parent = destination.parent
    if not parent.is_dir():
        raise ReleaseError("--export parent directory must already exist")
    # An explicit /tmp destination is usable on macOS even though /tmp itself
    # aliases /private/tmp. Resolve only that selected parent, not source links.
    destination = parent.resolve() / destination.name
    if ROOT.is_relative_to(destination):
        raise ReleaseError("--export must not be the source tree or its ancestor")
    if staging and not destination.is_relative_to(ROOT):
        raise ReleaseError("Python staging export must stay inside its private work lane")
    if staging and parent.resolve() != parent:
        raise ReleaseError("Python staging export must not traverse a symlink")
    if destination.is_relative_to(ROOT):
        parts = destination.relative_to(ROOT).parts
        if not (staging and len(parts) == 5 and parts[:2] == ("build", "work")
                and parts[3:] == ("python", "source")):
            raise ReleaseError("--export must be outside the source tree except explicit private Python staging")
    if os.path.lexists(destination):
        raise ReleaseError("--export destination already exists; refusing to merge or overwrite")
    destination.mkdir(mode=0o755, exist_ok=False)
    try:
        for member in members:
            source = ROOT / member.relative
            target = destination / member.relative
            target.parent.mkdir(parents=True, exist_ok=True)
            if os.path.lexists(target):
                reject(member.relative, "export member conflicts with an earlier path or case alias")
            before = source.stat(follow_symlinks=False)
            if (not stat.S_ISREG(before.st_mode) or before.st_size != member.size
                    or before.st_mtime_ns != member.mtime_ns or stat.S_IMODE(before.st_mode) != member.mode):
                reject(member.relative, "source changed between audit and export")
            shutil.copy2(source, target, follow_symlinks=False)
            if target.is_symlink():
                reject(member.relative, "source became a symlink during export")
            digest = hashlib.sha256()
            with target.open("rb") as stream:
                while chunk := stream.read(1024 * 1024):
                    digest.update(chunk)
            if digest.hexdigest() != member.sha256:
                reject(member.relative, "source bytes changed between audit and export")
            os.chmod(target, member.mode)
            os.utime(target, ns=(member.atime_ns, member.mtime_ns))
    except BaseException:
        shutil.rmtree(destination)
        raise


def main():
    """Audit only by default, or export with the exact --export ABSOLUTE_FRESH_DIR CLI."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path, metavar="ABSOLUTE_FRESH_DIR")
    args = parser.parse_args()
    try:
        members = audit()
        if args.export is not None:
            export(args.export, members)
        identity = hashlib.sha256()
        for member in members:
            identity.update((member.relative + "\0" + member.sha256 + "\n").encode("utf-8"))
        print(json.dumps({"schema_version": 1, "files": len(members), "source_sha256": identity.hexdigest(),
                          "export": str(args.export) if args.export is not None else None,
                          "scope": "public source only; no product/runtime verification"}, sort_keys=True))
    except (OSError, ValueError, KeyError, ET.ParseError) as error:
        # Do not echo parser exceptions that can include source/secret contents.
        message = str(error) if isinstance(error, ReleaseError) else "source audit failed; inspect paths/metadata locally"
        parser.exit(1, f"release check: {message}\n")


if __name__ == "__main__":
    main()
