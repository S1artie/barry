#!/usr/bin/env python3
# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Validate the selected Flutter package with bundled Dart; never publish it."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
from build import copy, write_json
from flutter_sdk import require_supported_sdk
import rust_build_proof as proof
from test import publication_products

RAW_CAP = 256_000_000
GZIP_CAP = 100_000_000
TREE_LINE = re.compile(r"^((?:│   |    )*)[├└]── (.+)$")
SIZE_SUFFIX = re.compile(r" \((?:<)?[0-9.]+ [A-Za-z]+\)$")


def pub_members(output, expected_version):
    """Parse pub's actual dry-run inventory, not a second ignore-file model."""
    member_rows = []
    started = False
    finished = False
    for line in output.splitlines():
        if line.startswith("Publishing barry "):
            if not line.startswith(f"Publishing barry {expected_version} to "):
                raise ValueError(f"pub dry-run package version differs from selected build ({expected_version})")
            if started:
                raise ValueError("duplicate pub upload inventory")
            started = True
        if started and line.startswith("Total compressed archive size:"):
            finished = True
            break
        match = TREE_LINE.fullmatch(line)
        if started and match:
            depth = len(match[1]) // 4
            filename = SIZE_SUFFIX.sub("", match[2])
            if not filename or "/" in filename or "\\" in filename or filename in (".", ".."):
                raise ValueError("invalid file name in actual pub inventory")
            member_rows.append((depth, filename))
    if not started or not finished or not member_rows:
        raise ValueError("no complete pub dry-run archive inventory in output")
    components = []
    members = set()
    for index, (depth, leaf) in enumerate(member_rows):
        if depth > len(components):
            raise ValueError("malformed directory nesting in pub inventory")
        del components[depth:]
        components.append(leaf)
        if index + 1 < len(member_rows) and member_rows[index + 1][0] > depth:
            continue
        name = "/".join(components)
        if name in members:
            raise ValueError(f"duplicate file in pub inventory: {name}")
        members.add(name)
    return members


def run(argv, cwd, log):
    env = dict(os.environ, FLUTTER_SUPPRESS_ANALYTICS="true", NO_COLOR="1", TERM="dumb")
    print("+", *argv, flush=True)
    p = subprocess.run(argv, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    with log.open("x", encoding="utf-8") as stream:
        stream.write(p.stdout)
    return p.returncode, p.stdout


def verify(flutter, publication, work):
    _, authenticated = publication_products(publication, required_products=("flutter",))
    selected = authenticated["flutter"]
    version = selected["library_version"]
    src = ROOT / "dist/flutter"
    expected = {name.removeprefix("flutter/"): fact for name, fact in selected["artifact_inventory"].items()}
    if proof.published_inventory(src, "flutter") != expected:
        raise ValueError("selected Flutter package differs from its publishable member inventory")
    if not work.is_absolute() or work != work.resolve() or work.is_relative_to(ROOT.parent):
        raise ValueError("supply a fresh, absolute work directory outside the Barry checkout")
    work.mkdir()
    staged = work / "validation-package"
    for name in sorted(expected):
        copy(src / name, staged / name)
    flutter = flutter.resolve(strict=True)
    dart = flutter.with_name("dart.bat" if os.name == "nt" else "dart")
    commands = {}
    commands["version"], raw_sdk = run([flutter, "--version", "--machine"], staged, work / "flutter-version.json")
    if commands["version"]:
        raise ValueError(f"Flutter version query failed; see {work / 'flutter-version.json'}")
    sdk = json.loads(raw_sdk)
    require_supported_sdk(sdk)
    commands["pub_get"], _ = run([flutter, "pub", "get"], staged, work / "pub-get.log")
    if commands["pub_get"]:
        raise ValueError(f"pub get failed; see {work / 'pub-get.log'}")
    commands["analyze"], _ = run([flutter, "analyze", "--no-pub"], staged, work / "analyze.log")
    commands["publish_dry_run"], output = run([dart, "pub", "publish", "--dry-run"], staged, work / "pub-dry-run.log")
    members = pub_members(output, version)
    if members != expected.keys():
        raise ValueError(f"pub upload members differ: missing={sorted(expected.keys() - members)}, extra={sorted(members - expected.keys())}")
    detached = work / "pub-set"
    for name in sorted(members):
        copy(staged / name, detached / name)
    if proof.published_inventory(detached, "flutter") != expected:
        raise ValueError("detached pub set bytes changed")
    archive = work / "pub-set.tar.gz"
    with tarfile.open(archive, "x:gz", compresslevel=6) as tar:
        for name in sorted(members):
            tar.add(detached / name, arcname=name, recursive=False)
    raw_size = sum(row["size"] for row in expected.values())
    gzip_size = archive.stat().st_size
    report = {"commands": commands, "sdk": sdk, "library_version": version, "package_sha256": proof.digest(expected),
              "package": str(detached), "members": len(members), "member_inventory": expected,
              "raw_bytes": raw_size, "gzip_tar_bytes": gzip_size,
              "below_limits": raw_size < RAW_CAP and gzip_size < GZIP_CAP,
              "upload_performed": False}
    report["passed"] = not any(commands.values()) and report["below_limits"]
    write_json(work / "registry.json", report)
    print(json.dumps({k: v for k, v in report.items() if k != "member_inventory"}, sort_keys=True))
    return report["passed"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--flutter", required=True, type=Path, help="explicit Flutter SDK bin/flutter")
    parser.add_argument("--work", required=True, type=Path, help="fresh detached verification directory")
    parser.add_argument("--publication", type=Path, default=ROOT / "dist/publication.json")
    args = parser.parse_args()
    try:
        return 0 if verify(args.flutter, args.publication, args.work) else 1
    except (OSError, ValueError) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
