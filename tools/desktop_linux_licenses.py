# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Collect notices for exact frozen Linux library inputs, without network access.

Debian ownership is established from package file inventories, comparing both
lexical absolute names and resolved names (including merged-/usr aliases), never
from a library basename. Installed package records are provenance, not proof of
the origin, authenticity or license compliance of a downloaded archive. Copyright
files and their referenced common licenses are retained verbatim; no legal
classification is inferred from words appearing in a multi-license package.

Non-dpkg libraries require BARRY_DESKTOP_SYSTEM_NOTICES pointing to JSON:
{"schema": 1, "libraries": [{"path": "/absolute/lib.so", "sha256": "...",
"size": 123, "owner": "vendor:version"}], "owners": {"vendor:version":
{"metadata": {"version": "exact version", "source": "exact upstream source"},
"source_instructions": "Exact corresponding source retrieval and build/replacement instructions",
"notices": [{"path": "/absolute/COPYING", "sha256": "...", "size": 123}]}}}.
Paths must be absolute; library records bind their resolved regular-file bytes.
Every supplied record is authenticated even if not selected. Only selected owner
notices are copied. Metadata must describe the actual dependency; this explicit
prerequisite does not fabricate a license grant or establish LGPL compliance.
Consumers must separately supply the applicable corresponding source and usable
replacement/relinking mechanism for the actual distributed configuration.
Manifest authors must enumerate the complete applicable copyright/license and
source-embedded notice inventory, including exceptions; listing one top-level
license is not an assertion that all dependency attribution has been covered.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
from urllib.parse import quote_from_bytes

import rust_build_proof as proof


def _facts(path: Path) -> dict:
    """Hash actual file bytes rather than the text of a symlink target."""
    return proof.facts(path.resolve(strict=True))


def _path(value: str) -> Path:
    """Require explicit absolute paths, preserving lexical identity separately."""
    path = Path(value)
    if not path.is_absolute():
        raise ValueError(f"desktop notice paths must be absolute: {value}")
    path.resolve(strict=True)
    return path


def _unique(pairs):
    """Reject duplicate manifest keys rather than silently choosing a grant."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate desktop notice manifest key: {key}")
        result[key] = value
    return result


def _authenticate(record: dict) -> Path:
    """Bind a manifest record to exact resolved file bytes and size."""
    path = _path(record["path"])
    actual = _facts(path)
    if (type(record.get("size")) is not int or record["size"] != actual["size"]
            or record.get("sha256") != actual["sha256"]):
        raise ValueError(f"desktop notice manifest byte identity mismatch: {path}")
    return path


def _manifest() -> tuple[dict, dict, dict | None]:
    """Authenticate the entire explicit fallback before selecting any owners."""
    name = os.environ.get("BARRY_DESKTOP_SYSTEM_NOTICES")
    if not name:
        return {}, {}, None
    path = _path(name)
    before = _facts(path)
    data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique)
    if type(data.get("schema")) is not int or data["schema"] != 1:
        raise ValueError("BARRY_DESKTOP_SYSTEM_NOTICES requires schema 1")
    owners = data["owners"]
    if not isinstance(owners, dict) or not isinstance(data["libraries"], list):
        raise ValueError("desktop notice manifest requires owners and libraries")
    for owner, entry in owners.items():
        if (not isinstance(owner, str) or not owner or not isinstance(entry.get("metadata"), dict)
                or not entry["metadata"].get("version") or not entry["metadata"].get("source")
                or not isinstance(entry.get("source_instructions"), str)
                or not entry["source_instructions"].strip() or not entry.get("notices")):
            raise ValueError(f"incomplete explicit desktop owner: {owner}")
        if not isinstance(entry["notices"], list):
            raise ValueError(f"desktop owner notices must be a list: {owner}")
        for notice in entry["notices"]:
            _authenticate(notice)
    libraries = {}
    for record in data["libraries"]:
        resolved = str(_authenticate(record).resolve(strict=True))
        if record["owner"] not in owners or resolved in libraries:
            raise ValueError(f"unknown owner or duplicate desktop library: {resolved}")
        libraries[resolved] = record
    if _facts(path) != before:
        raise ValueError(f"desktop notice manifest changed while reading: {path}")
    return libraries, owners, {"path": str(path), "resolved_path": str(path.resolve()), **before}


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


def _portable_component(value: str) -> str:
    """Encode source spelling without introducing Windows filename aliases."""
    escaped = quote_from_bytes(os.fsencode(value), safe="+")
    if proof.confined_posix(escaped) and escaped.casefold() != ".git":
        return escaped
    return "".join(f"%{byte:02X}" for byte in os.fsencode(value))



def collect(sources: list[Path], destination: Path) -> dict:
    """Copy exact applicable notices and return deterministic per-source coverage.

    Missing or ambiguous installed ownership is a release blocker unless the
    explicit authenticated manifest binds that exact file. This collector does
    not fetch source, modify installed documentation, or assert legal compliance.
    """
    inputs = {}
    wanted = set()
    for source in sources:
        lexical = Path(os.path.abspath(source))
        resolved = lexical.resolve(strict=True)
        identity = _facts(resolved)
        inputs.setdefault(str(resolved), {"paths": set(), "facts": identity})["paths"].add(str(lexical))
        wanted.update((str(lexical), str(resolved)))
    explicit, owners, manifest = _manifest()
    matches, packages = _debian_inventory(wanted) if inputs else ({}, {})
    output = {"sources": {}, "packages": {}}
    destination.mkdir(parents=True, exist_ok=True)

    def copy(path: Path, owner: str, role: str) -> tuple[str, dict]:
        """Copy one notice inside its owner namespace and recheck both byte sets."""
        resolved = path.resolve(strict=True)
        before = _facts(resolved)
        # Full original path avoids basename collisions; original names remain
        # in the receipt, including Debian's architecture-qualified spellings.
        relative = Path(_portable_component(owner), role, *map(_portable_component, path.parts[1:]))
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(resolved, target)
        if _facts(resolved) != before or _facts(target) != before:
            raise ValueError(f"desktop notice changed during copy: {path}")
        return relative.as_posix(), {"path": str(path), "resolved_path": str(resolved),
                                    **before, "copied": relative.as_posix(),
                                    "copied_facts": _facts(target)}

    for resolved, entry in sorted(inputs.items()):
        candidates = set().union(*(matches.get(p, set()) for p in entry["paths"] | {resolved}))
        if resolved in explicit:
            owner = explicit[resolved]["owner"]
            kind = "explicit-manifest"
        elif len(candidates) == 1:
            owner = next(iter(candidates))
            kind = "dpkg-installed-state"
        else:
            raise ValueError(f"desktop library has {'ambiguous' if candidates else 'missing'} dpkg ownership: {resolved}; "
                             "supply exact byte-bound BARRY_DESKTOP_SYSTEM_NOTICES schema 1 coverage")
        if owner not in output["packages"]:
            records = []
            notices = []
            if kind == "explicit-manifest":
                metadata = dict(owners[owner]["metadata"])
                metadata.update({"source_instructions": owners[owner]["source_instructions"], "manifest": manifest})
                notice_paths = [_authenticate(n) for n in owners[owner]["notices"]]
            else:
                metadata = dict(packages[owner])
                package = metadata["binary_package"]
                notice_paths = debian_notices(package)
                metadata["source_instructions"] = (
                    "Enable the matching distribution's deb-src repositories and retrieve the exact installed source with: "
                    + "apt-get source " + shlex.quote(metadata["source_package"] + "=" + metadata["source_version"])
                    + ". Preserve distribution patches/build rules; consult that source and the copied license terms for "
                    "applicable corresponding-source and replacement/relinking obligations. This command is an instruction, "
                    "not evidence that source was acquired or that a frozen application is replaceable.")
                metadata["control_record"] = _run("-s", metadata["binary_identity"])
                metadata["provenance_limit"] = "Installed dpkg state does not authenticate archive download origin or prove license compliance."
                for control in debian_control_files(owner, metadata["binary_identity"]):
                    _, record = copy(control, owner, "installed-control")
                    records.append(record)
            for path in sorted(set(notice_paths)):
                relative, record = copy(path, owner, "notices")
                if kind == "explicit-manifest":
                    expected = next(n for n in owners[owner]["notices"] if n["path"] == str(path))
                    if record["sha256"] != expected["sha256"] or record["size"] != expected["size"]:
                        raise ValueError(f"explicit desktop notice changed: {path}")
                notices.append(relative)
                records.append(record)
            output["packages"][owner] = {"provenance_kind": kind, "metadata": metadata,
                                           "notices": sorted(notices), "files": records}
        if _facts(Path(resolved)) != entry["facts"]:
            raise ValueError(f"desktop library changed during notice collection: {resolved}")
        output["sources"][resolved] = {"owner": owner,
                                        "notices": output["packages"][owner]["notices"],
                                        "source_facts": entry["facts"], "original_paths": sorted(entry["paths"])}
    output["packages"] = dict(sorted(output["packages"].items()))
    return output
