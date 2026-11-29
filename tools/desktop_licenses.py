# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Bind frozen native members to their real owners and preserved notices.

PyInstaller's finalized TOC supplies source paths; basenames are not ownership
credentials. Wheel RECORD membership, the one sealed Barry library, and host
package metadata are separate ownership domains. The generated launcher combines
Barry's launcher with PyInstaller's bootloader and is identified accordingly.

macOS relocates/thins/signs binaries. Source and packaged identities are recorded
separately, never assumed equal. The outer app signature changes its launcher:
that final executable identity belongs to the external publication inventory,
not a self-referential notice manifest inside the signed executable's resources.
"""
from __future__ import annotations

import ast
import importlib.metadata
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sys
import sysconfig

import rust_build_proof as proof


_NATIVE_TYPES = frozenset(("BINARY", "EXTENSION", "EXECUTABLE"))
_MACHO = frozenset((b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe",
                    b"\xfe\xed\xfa\xcf", b"\xcf\xfa\xed\xfe",
                    b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca",
                    b"\xca\xfe\xba\xbf", b"\xbf\xba\xfe\xca"))


def _copy(source: Path, destination: Path) -> dict:
    """Copy a regular upstream notice verbatim and return its content identity."""
    source = source.resolve(strict=True)
    if not source.is_file():
        raise ValueError(f"desktop notice is not a regular file: {source}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
    return {"source": str(source), **proof.facts(source)}


def _relative(name: str) -> PurePosixPath:
    """Reject absolute/traversing TOC destinations before examining the bundle."""
    path = PurePosixPath(name)
    if not name or path.is_absolute() or ".." in path.parts:
        raise ValueError(f"unsafe frozen dependency destination: {name}")
    return path


def _final_entries(toc: Path, bundle: Path) -> list[tuple[str, str, str]]:
    """Reuse the pinned packager's pure macOS path transform, not a second rule."""
    if importlib.metadata.version("PyInstaller") != "6.16.0":
        raise ValueError("desktop notice mapping requires pinned PyInstaller6.16.0")
    value = ast.literal_eval(toc.read_text(encoding="utf-8"))
    if not isinstance(value, tuple) or len(value) != 1 or not isinstance(value[0], list):
        raise ValueError("unsupported finalized PyInstaller TOC schema")
    entries = value[0]
    if any(not isinstance(row, tuple) or len(row) != 3
           or not all(isinstance(field, str) for field in row) for row in entries):
        raise ValueError("unsupported finalized PyInstaller TOC entry")
    if sys.platform == "darwin":
        from PyInstaller.building.osx import BUNDLE
        # This pinned method only derives destination/symlink records. Do not
        # construct a Target (which would initiate build/collection work).
        entries = BUNDLE._process_bundle_toc(object.__new__(BUNDLE), entries)
        return [tuple(row) for row in entries if row[2] in _NATIVE_TYPES]
    return [(name if kind == "EXECUTABLE" else str(PurePosixPath("_internal") / _relative(name)),
             source, kind) for name, source, kind in entries if kind in _NATIVE_TYPES]


def _native(path: Path) -> bool:
    """Inspect file magic, including extensionless framework members/launchers."""
    with path.open("rb") as stream:
        magic = stream.read(4)
    return magic == b"\x7fELF" or magic in _MACHO


def _wheel_owners() -> tuple[dict[Path, set[str]], dict[str, object]]:
    """Index installed RECORD membership, retaining ambiguity rather than guessing."""
    owners: dict[Path, set[str]] = {}
    distributions = {}
    for distribution in importlib.metadata.distributions():
        name = distribution.metadata["Name"]
        if not name:
            continue
        distributions[name] = distribution
        for member in distribution.files or ():
            path = Path(distribution.locate_file(member))
            if path.is_file():
                owners.setdefault(path.resolve(), set()).add(name)
    return owners, distributions


def _wheel_notices(distribution, destination: Path) -> dict:
    """Preserve original notice paths, wheel provenance and available SBOMs."""
    files = {}
    for member in sorted(distribution.files or (), key=str):
        parts = member.parts
        notice = any(piece.lower() in ("licenses", "license", "copying")
                     or piece.upper().startswith(("LICENSE", "NOTICE", "COPYING", "COPYRIGHT"))
                     for piece in parts)
        metadata = member.name in ("METADATA", "WHEEL", "RECORD", "direct_url.json")
        sbom = any(piece.lower() in ("sboms", "sbom") for piece in parts)
        if not (notice or metadata or sbom):
            continue
        relative = _relative(str(member))
        source = Path(distribution.locate_file(member))
        if source.is_file():
            files[str(relative)] = _copy(source, destination / relative)
    return {"name": distribution.metadata["Name"], "version": distribution.version,
            "license_expression": distribution.metadata.get("License-Expression"),
            "license_metadata": distribution.metadata.get("License"),
            "files": files,
            "scope": "wheel metadata/SBOMs describe provenance; actual bundled membership is recorded separately"}


def collect(bundle: Path, toc: Path, destination: Path, *, native_source: Path,
            project_root: Path, upstream: dict) -> dict:
    """Copy dependency notices and prove coverage of every actual native member.

    ``upstream`` is the validated, separately provisioned Qt/Python/codec notice
    pack metadata. Its presence does not certify vendor binary/source equality.
    Host collectors must account for every non-wheel external source or fail.
    """
    bundle = bundle.resolve(strict=True)
    native_source = native_source.resolve(strict=True)
    wheel_sources, distributions = _wheel_owners()
    rows = []
    mapped = set()
    external = set()
    used_wheels = {importlib.metadata.distribution("PyInstaller").metadata["Name"]}
    for name, original, kind in _final_entries(toc, bundle):
        relative = _relative(name)
        target = bundle / relative
        if not target.is_file():
            raise ValueError(f"finalized frozen native member missing: {relative}")
        packaged = target.resolve(strict=True)
        if not packaged.is_relative_to(bundle):
            raise ValueError(f"frozen native member escapes bundle: {relative}")
        source = Path(original).resolve(strict=True)
        if not source.is_file():
            raise ValueError(f"frozen native source is not a regular file: {source}")
        mapped.add(packaged)
        matches = wheel_sources.get(source, set())
        if kind == "EXECUTABLE":
            owner = "generated:Barry+PyInstaller"
        elif source == native_source:
            owner = "Barry"
        elif len(matches) == 1:
            owner = "wheel:" + next(iter(matches))
            used_wheels.update(matches)
        elif matches:
            raise ValueError(f"ambiguous frozen wheel ownership: {source}")
        else:
            owner = "host-package"
            external.add(source)
        row = {"path": str(packaged.relative_to(bundle)), "toc_destination": str(relative),
               "source": str(source), "source_identity": proof.facts(source),
               "kind": kind, "owner": owner}
        if kind != "EXECUTABLE":
            row["packaged_identity"] = proof.facts(packaged)
        else:
            row["packaged_identity_scope"] = "final signed launcher identity is in external publication inventory"
        rows.append(row)
    actual = {path.resolve() for path in bundle.rglob("*")
              if path.is_file() and not path.is_symlink() and _native(path)}
    if actual != mapped:
        missing = sorted(str(path.relative_to(bundle)) for path in actual - mapped)
        surplus = sorted(str(path.relative_to(bundle)) for path in mapped - actual)
        raise ValueError(f"frozen native notice inventory differs: unmapped={missing}, non-native={surplus}")
    # The meta distribution has no native member of its own, but its provenance
    # identifies the PySide release selected alongside Essentials/Addons.
    used_wheels.add(importlib.metadata.distribution("PySide6").metadata["Name"])
    wheels = {}
    for name in sorted(used_wheels):
        distribution = distributions.get(name)
        if distribution is None:
            raise ValueError(f"missing installed frozen dependency metadata: {name}")
        wheels[name] = _wheel_notices(distribution, destination / "python" / name)
    if sys.platform == "darwin":
        from desktop_macos_licenses import collect as host_collect
    else:
        from desktop_linux_licenses import collect as host_collect
    host = host_collect(sorted(external), destination / "host")
    if set(host["sources"]) != {str(path) for path in external}:
        raise ValueError("host notice collector did not cover the exact frozen source set")
    for row in rows:
        if row["owner"] == "host-package":
            row["host"] = host["sources"][row["source"]]
    python_license = Path(os.environ.get("BARRY_PYTHON_LICENSE", str(Path(sysconfig.get_path("stdlib")) / "LICENSE.txt")))
    if not python_license.is_file():
        python_license = Path(sys.base_prefix) / "LICENSE.txt"
    _copy(python_license, destination / "python/LICENSE-Python.txt")
    _copy(project_root / "LICENSE", destination / "LICENSE-Barry-MIT")
    _copy(project_root / "docs/gui-distribution.md", destination / "GUI-SOURCE-AND-REPLACEMENT.md")
    result = {"schema_version": 1, "pyinstaller": "6.16.0", "toc": proof.facts(toc),
              "native_members": sorted(rows, key=lambda row: row["path"]),
              "wheels": wheels, "host_packages": host, "upstream_notices": upstream,
              "legal_scope": "content/ownership/provenance evidence, not legal certification or proof of exact vendor binary/source correspondence"}
    (destination / "dependency-notices.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result
