# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Resolve Debian package ownership and license records for host tools."""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess


def _run(*args: str) -> str:
    """Read local dpkg state only; a failed query is never guessed around."""
    run = subprocess.run(["dpkg-query", *args], capture_output=True, text=True,
                         env={**os.environ, "LC_ALL": "C"})
    if run.returncode:
        raise ValueError(f"dpkg-query {' '.join(args)} failed: {run.stderr.strip()}")
    return run.stdout


def _debian_inventory(wanted: set[str]) -> tuple[dict, dict]:
    """Map exact lexical/resolved paths using architecture-qualified packages.

    Reading installed .list files avoids one process per system package. Their
    contents are the same installed file inventory used by dpkg-query -L; only
    candidate owners are then confirmed with that public query interface.
    """
    if not shutil.which("dpkg-query"):
        return {}, {}
    fields = "${binary:Package}\t${Package}\t${Architecture}\t${Version}\t${source:Package}\t${source:Version}\t${db:Status-Status}\n"
    packages = {}
    for line in _run("-W", f"--showformat={fields}").splitlines():
        values = line.split("\t")
        if len(values) != 7 or values[-1] != "installed":
            continue
        binary, package, arch, version, source, sourceversion, _ = values
        owner = f"{package}:{arch}"
        packages[owner] = {"binary_package": package, "binary_identity": binary,
                           "architecture": arch, "binary_version": version,
                           "source_package": source or package,
                           "source_version": sourceversion or version}
    matches = {path: set() for path in wanted}
    for owner, metadata in sorted(packages.items()):
        base = Path("/var/lib/dpkg/info")
        candidates = [base / f"{owner}.list", base / f"{metadata['binary_identity']}.list"]
        inventory = next((p for p in candidates if p.is_file()), None)
        if inventory is None:
            continue
        found = set()
        for value in inventory.read_text(encoding="utf-8").splitlines():
            path = Path(value)
            # A development package can own an unversioned linker symlink to
            # another package's runtime library. That alias is not ownership of
            # the resolved binary payload. Parent-directory usr-merge aliases
            # remain supported because the file itself is still regular.
            if value.startswith("/") and path.is_file() and not path.is_symlink():
                names = {value, str(path.resolve())}
                found.update(names & wanted)
        if found:
            confirmed = set()
            for value in _run("-L", metadata["binary_identity"]).splitlines():
                path = Path(value)
                if value.startswith("/") and path.is_file() and not path.is_symlink():
                    confirmed.update({value, str(path.resolve())} & wanted)
            for value in found & confirmed:
                matches[value].add(owner)
    return matches, packages


def debian_notices(package):
    """Return the installed copyright and recursively referenced common licenses."""
    copyright_path = Path("/usr/share/doc") / package / "copyright"
    if not copyright_path.is_file():
        raise ValueError(f"missing installed copyright for {package}: {copyright_path}")
    notices = [copyright_path]
    seen = set()
    for notice in notices:
        actual = notice.resolve(strict=True)
        if actual in seen:
            continue
        seen.add(actual)
        text = actual.read_text(encoding="utf-8", errors="replace")
        for reference in re.findall(r"/usr/share/common-licenses/[A-Za-z0-9_.+\-]+", text):
            linked = Path(reference.rstrip("."))
            if not linked.is_file():
                raise ValueError(f"missing referenced license {linked} in {notice}")
            if linked not in notices:
                notices.append(linked)
    return notices


def debian_control_files(owner, binary):
    """Read the architecture-qualified installed package's per-package metadata."""
    base = Path("/var/lib/dpkg/info")
    for suffix in ("list", "md5sums", "shlibs", "symbols", "triggers", "conffiles"):
        path = next((base / f"{name}.{suffix}" for name in (owner, binary)
                     if (base / f"{name}.{suffix}").is_file()), None)
        if path is not None:
            yield path
