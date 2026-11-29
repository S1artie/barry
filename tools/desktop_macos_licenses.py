# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Collect notices for actual, non-wheel native inputs without network access.

Ownership follows resolved Cellar paths, never a library basename or a formula's
runtime-dependency list. The audited Homebrew versions below include additional
source notices where the installed license is insufficient. Python incorporated
notices are supplied separately by the desktop collector; this module records
that boundary rather than claiming its top-level PSF license covers them.

Non-Homebrew inputs require BARRY_DESKTOP_SYSTEM_NOTICES, an absolute path to a
JSON manifest with this shared macOS/Linux schema (all file paths absolute)::

    {"schema": 1,
     "libraries": [{"path": "/actual/lib.dylib", "sha256": "...", "size": 123,
                    "owner": "vendor-package"}],
     "owners": {"vendor-package": {
         "metadata": {"version": "1.2", "source": {"url": "...", "sha256": "..."}},
         "source_instructions": "Exact corresponding source and replacement instructions ...",
         "notices": [{"path": "/provisioned/COPYRIGHT", "sha256": "...", "size": 456}]}}}

The provider must inventory all applicable copyrights, including incorporated
source-header notices, and preserve exact source/configuration provenance in
metadata. Hashes establish consistency, not authorship, a license grant, or LGPL
compliance. The collector preserves the manifest and source instructions.

For zstd 1.5.7_1 explicitly provision the upstream archive from ZSTD_SOURCE_URL,
then set BARRY_DESKTOP_ZSTD_SOURCE_ARCHIVE to its absolute local path. collect()
authenticates ZSTD_SOURCE_SHA256 and copies only the two MIT-bearing dictionary
builder source files. No source tree, unrelated directory, or archive is bundled.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import tarfile

import rust_build_proof as proof


ZSTD_SOURCE_URL = "https://github.com/facebook/zstd/archive/refs/tags/v1.5.7.tar.gz"
ZSTD_SOURCE_SHA256 = "37d7284556b20954e56e1ca85b80226768902e2edabd3b649e9e72c0c9012ee3"
_CELLARS = (Path("/opt/homebrew/Cellar"), Path("/usr/local/Cellar"))
# Version-specific coverage is intentional: a changed package can acquire new
# incorporated code, so a newer install needs an audit rather than silent reuse.
_AUDITED = {
    ("python@3.14", "3.14.8"): ("LICENSE",),
    ("openssl@3", "3.6.5"): ("LICENSE.txt", "AUTHORS.md", "README.md"),
    ("mpdecimal", "4.0.1"): ("COPYRIGHT.txt",),
    ("zstd", "1.5.7_1"): ("LICENSE", "COPYING"),
}
_NOTICE = re.compile(r"^(?:licen[cs]es?|copying|copyrights?|notices?|authors?|acknowledg(?:e)?ments?|contributors?)(?:[._-].*)?$", re.I)
_SHA256 = re.compile(r"[0-9a-f]{64}")


def _unique(pairs):
    """Reject duplicate JSON keys rather than accepting ambiguous evidence."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate field in desktop notice manifest: {key}")
        result[key] = value
    return result


def _json(path: Path) -> dict:
    """Read a JSON object whose bytes are subsequently included in evidence."""
    with path.open(encoding="utf-8") as stream:
        value = json.load(stream, object_pairs_hook=_unique)
    if not isinstance(value, dict):
        raise ValueError(f"desktop notice metadata must be a JSON object: {path}")
    return value


def _regular(path: Path) -> Path:
    """Resolve aliases once, requiring an existing ordinary source file."""
    resolved = path.resolve(strict=True)
    if not resolved.is_file():
        raise ValueError(f"desktop notice input is not a regular file: {path}")
    return resolved


def _inside(path: Path, root: Path) -> Path:
    """Keep package metadata and notices within their actual Cellar owner."""
    resolved = _regular(path)
    if not resolved.is_relative_to(root):
        raise ValueError(f"Homebrew notice/configuration escapes package {root}: {path}")
    return resolved


def _target(destination: Path, relative: str) -> Path:
    """Create only contained output parents and never traverse output symlinks."""
    part = PurePosixPath(relative)
    if part.is_absolute() or not part.parts or any(item in (".", "..") for item in part.parts):
        raise ValueError(f"unsafe desktop notice destination: {relative}")
    target = destination.joinpath(*part.parts)
    for parent in (destination, *target.relative_to(destination).parents):
        # Relative parents above are checked through the destination below.
        check = parent if parent.is_absolute() else destination / parent
        if check.is_symlink():
            raise ValueError(f"symlink in desktop notice output: {check}")
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink():
        raise ValueError(f"symlink at desktop notice output: {target}")
    return target


def _copy(source: Path, destination: Path, relative: str) -> dict:
    """Copy exact bytes exclusively and reject concurrent source modification."""
    before = proof.facts(source)
    target = _target(destination, relative)
    with source.open("rb") as src, target.open("xb") as dst:
        shutil.copyfileobj(src, dst)
    shutil.copystat(source, target)
    after = proof.facts(source)
    copied = proof.facts(target)
    if before != after or before != copied:
        raise ValueError(f"desktop notice changed while copying: {source}")
    return {"origin": str(source), "path": relative, "source": before, "copied": copied}


def _bytes(data: bytes, destination: Path, relative: str, origin: str) -> dict:
    """Preserve an archive member or generated provenance with explicit hashes."""
    target = _target(destination, relative)
    with target.open("xb") as stream:
        stream.write(data)
    original = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    copied = proof.facts(target)
    if original != copied:
        raise ValueError(f"desktop notice copy mismatch: {relative}")
    return {"origin": origin, "path": relative, "source": original, "copied": copied}


def _owner(source: Path, *, cellars=_CELLARS):
    """Recognize an actual Cellar formula/version after resolving opt aliases."""
    for cellar in cellars:
        if source.is_relative_to(cellar):
            parts = source.relative_to(cellar).parts
            if len(parts) < 3:
                raise ValueError(f"invalid Homebrew native source path: {source}")
            formula, version = parts[:2]
            root = cellar / formula / version
            if root.resolve(strict=True) != root or not source.is_relative_to(root):
                raise ValueError(f"invalid resolved Homebrew package root: {root}")
            return formula, version, root
    return None


def _notices(root: Path, required: tuple[str, ...]) -> list[Path]:
    """Collect notice files, not broad documentation or dependency directories."""
    selected = {root / item for item in required}
    # Include package-level acknowledgements and copyright-bearing README files;
    # README is deliberately included whole, not a potentially lossy excerpt.
    for child in root.iterdir():
        if child.is_file() and (_NOTICE.fullmatch(child.name) or child.name.lower().startswith("readme")):
            selected.add(child)
    for directory in (root / "share/doc", root / "LICENSES", root / "licenses"):
        if directory.exists():
            if directory.is_symlink() or not directory.is_dir():
                raise ValueError(f"invalid Homebrew notice directory: {directory}")
            for child in directory.rglob("*"):
                if child.is_symlink() and not child.resolve(strict=True).is_relative_to(root):
                    raise ValueError(f"escaping Homebrew notice symlink: {child}")
                if child.is_file() and (_NOTICE.fullmatch(child.name) or directory.name.lower() == "licenses"):
                    selected.add(child)
    for path in selected:
        _inside(path, root)
    return sorted(selected)


def _zstd(destination: Path, prefix: str, upstream: dict) -> tuple[list[dict], dict]:
    """Recover both MIT attribution headers from a pinned, locally supplied archive."""
    pack = Path(os.environ.get("BARRY_DESKTOP_NOTICES", str(Path(__file__).resolve().parents[1] / ".tools/desktop-notices")))
    value = os.environ.get("BARRY_DESKTOP_ZSTD_SOURCE_ARCHIVE", str(pack / "zstd/v1.5.7.tar.gz"))
    if not Path(value).is_absolute() or not Path(value).is_file():
        raise ValueError("zstd dictionary-builder MIT notices require explicit provisioning: "
                         "run tools/provision_desktop_notices.py --destination .tools/desktop-notices "
                         "or set BARRY_DESKTOP_ZSTD_SOURCE_ARCHIVE to the authenticated local archive; builds stay offline")
    archive = _regular(Path(value))
    identity = proof.facts(archive)
    if identity["sha256"] != ZSTD_SOURCE_SHA256 or upstream["url"] != ZSTD_SOURCE_URL or upstream["sha256"] != ZSTD_SOURCE_SHA256:
        raise ValueError("zstd source archive does not match the installed package's pinned upstream source")
    records = []
    wanted = {f"zstd-1.5.7/lib/dictBuilder/divsufsort.{suffix}" for suffix in ("c", "h")}
    with tarfile.open(archive, "r:gz") as stream:
        members = [member for member in stream.getmembers() if member.name in wanted]
        if len(members) != len(wanted) or {member.name for member in members} != wanted:
            raise ValueError("pinned zstd archive lacks unique dictionary-builder copyright sources")
        for member in sorted(members, key=lambda item: item.name):
            if not member.isfile() or member.size > 1024 * 1024:
                raise ValueError(f"invalid zstd notice source member: {member.name}")
            source = stream.extractfile(member)
            if source is None:
                raise ValueError(f"unreadable zstd notice source member: {member.name}")
            with source:
                data = source.read()
            if b"Yuta Mori" not in data or b"Permission is hereby granted" not in data:
                raise ValueError(f"zstd source lacks expected MIT copyright grant: {member.name}")
            relative = f"{prefix}/upstream/{member.name.split('/', 1)[1]}"
            records.append(_bytes(data, destination, relative, f"{ZSTD_SOURCE_URL}#{member.name}"))
    if proof.facts(archive) != identity:
        raise ValueError(f"zstd source archive changed during collection: {archive}")
    provenance = {"url": ZSTD_SOURCE_URL, "archive": str(archive), **identity,
                  "members": [record["origin"].split("#", 1)[1] for record in records]}
    records.append(_bytes(proof.canonical(provenance) + b"\n", destination,
                          f"{prefix}/upstream/source-provenance.json", "generated from authenticated zstd archive"))
    return records, provenance


def _homebrew(formula: str, version: str, root: Path, destination: Path) -> dict:
    """Bind audited notices to the installed recipe, receipt and source SBOM."""
    required = _AUDITED.get((formula, version))
    if required is None:
        raise ValueError(f"unaudited Homebrew desktop owner {formula}/{version}; audit its incorporated "
                         "copyright/source notices and extend desktop_macos_licenses before distribution")
    recipe = root / ".brew" / f"{formula}.rb"
    receipt_path = root / "INSTALL_RECEIPT.json"
    sbom_path = root / "sbom.spdx.json"
    for path in (recipe, receipt_path, sbom_path):
        _inside(path, root)
    initial = {path: proof.facts(path) for path in (recipe, receipt_path, sbom_path)}
    receipt, sbom = _json(receipt_path), _json(sbom_path)
    upstreams = [entry for entry in sbom.get("packages", []) if entry.get("name") == formula
                 and entry.get("SPDXID", "").startswith("SPDXRef-Archive-")
                 and entry.get("SPDXID", "").endswith("-src")]
    if len(upstreams) != 1:
        raise ValueError(f"Homebrew SBOM lacks unique exact upstream source identity: {sbom_path}")
    entry = upstreams[0]
    checksums = [item["checksumValue"] for item in entry.get("checksums", []) if item.get("algorithm") == "SHA256"]
    url = entry.get("downloadLocation", "")
    stable = receipt.get("source", {}).get("versions", {}).get("stable")
    if (len(checksums) != 1 or not isinstance(checksums[0], str) or not _SHA256.fullmatch(checksums[0])
            or not isinstance(url, str) or not url.startswith("https://")
            or stable != entry.get("versionInfo") or version.split("_", 1)[0] != stable):
        raise ValueError(f"inconsistent Homebrew version/source identity: {root}")
    # Compare only the primary stable recipe URL/hash; resource blocks are
    # retained verbatim but must not be mistaken for the package's source.
    text = recipe.read_text(encoding="utf-8")
    recipe_url = re.search(r'^  url "([^"\n]+)"', text, re.M)
    recipe_sha = re.search(r'^  sha256 "([0-9a-f]{64})"', text, re.M)
    if not recipe_url or not recipe_sha or recipe_url[1] != url or recipe_sha[1] != checksums[0]:
        raise ValueError(f"Homebrew recipe and SBOM disagree on upstream source: {root}")
    upstream = {"url": url, "sha256": checksums[0], "version": stable}
    prefix = f"homebrew/{formula}/{version}"
    selected = _notices(root, required)
    selected.extend((recipe, receipt_path, sbom_path))
    if formula == "python@3.14":
        python = root / "Frameworks/Python.framework/Versions/3.14"
        configs = sorted((python / "lib/python3.14").glob("_sysconfigdata*.py"))
        if len(configs) != 1:
            raise ValueError(f"Homebrew Python needs its exact sysconfig build configuration: {python}")
        selected.extend((*configs, python / "include/python3.14/pyconfig.h"))
    elif formula == "openssl@3":
        selected.append(root / "include/openssl/configuration.h")
    records = [_copy(_inside(path, root), destination, f"{prefix}/{path.relative_to(root).as_posix()}")
               for path in sorted(set(selected))]
    result = {"manager": "homebrew", "name": formula, "version": version, "root": str(root),
              "source": upstream, "license_expression": entry.get("licenseConcluded"),
              "configuration": receipt, "files": records,
              "source_identity_scope": "installed recipe/receipt/SBOM; not independent source-to-binary reproducibility proof"}
    if formula == "zstd":
        extra, result["incorporated_source"] = _zstd(destination, prefix, upstream)
        records.extend(extra)
        result["license_selection"] = "BSD-3-Clause for zstd library plus MIT dictionary-builder attribution; COPYING preserves the GPL alternative, not a GPL-only determination"
    elif formula == "python@3.14":
        result["incorporated_notices"] = "Required separately from version-bound CPython source by the desktop collector; the installed LICENSE delegates these notices"
    for path, identity in initial.items():
        if proof.facts(path) != identity:
            raise ValueError(f"Homebrew provenance changed during collection: {path}")
    return result


def _bound(record: dict, label: str) -> Path:
    """Authenticate one absolute, hash-and-size-bound manifest file."""
    if not isinstance(record, dict) or not isinstance(record.get("path"), str) or not Path(record["path"]).is_absolute():
        raise ValueError(f"{label} requires an absolute file path")
    if (not isinstance(record.get("sha256"), str) or not _SHA256.fullmatch(record["sha256"])
            or type(record.get("size")) is not int or record["size"] < 0):
        raise ValueError(f"{label} requires SHA256 and nonnegative integer size")
    path = _regular(Path(record["path"]))
    if proof.facts(path) != {"sha256": record["sha256"], "size": record["size"]}:
        raise ValueError(f"{label} hash/size mismatch: {path}")
    return path


def _fallback() -> tuple[Path | None, dict, dict]:
    """Validate the complete explicitly supplied shared system-notice manifest."""
    value = os.environ.get("BARRY_DESKTOP_SYSTEM_NOTICES")
    if not value:
        return None, {}, {}
    if not Path(value).is_absolute():
        raise ValueError("BARRY_DESKTOP_SYSTEM_NOTICES must be an absolute schema1 JSON manifest path")
    manifest = _regular(Path(value))
    identity = proof.facts(manifest)
    data = _json(manifest)
    if type(data.get("schema")) is not int or data["schema"] != 1 or not isinstance(data.get("libraries"), list) or not isinstance(data.get("owners"), dict):
        raise ValueError(f"BARRY_DESKTOP_SYSTEM_NOTICES needs schema1 libraries/owners: {manifest}")
    owners = data["owners"]
    for key, owner in owners.items():
        if not isinstance(key, str) or not key or not isinstance(owner, dict):
            raise ValueError("invalid system-notice owner")
        if (not isinstance(owner.get("metadata"), dict) or not owner["metadata"].get("version")
                or not owner["metadata"].get("source")
                or not isinstance(owner.get("source_instructions"), str) or not owner["source_instructions"].strip()
                or not isinstance(owner.get("notices"), list) or not owner["notices"]):
            raise ValueError(f"system-notice owner {key} needs provenance metadata, source instructions and all notices")
        for record in owner["notices"]:
            _bound(record, f"system-notice owner {key}")
    libraries = {}
    for record in data["libraries"]:
        path = _bound(record, "system-notice library")
        if path in libraries or not isinstance(record.get("owner"), str) or record["owner"] not in owners:
            raise ValueError(f"duplicate or unknown system-notice library owner: {path}")
        libraries[path] = record
    if proof.facts(manifest) != identity:
        raise ValueError(f"system-notice manifest changed while reading: {manifest}")
    return manifest, libraries, owners


def collect(sources: list[Path], destination: Path) -> dict:
    """Copy exact host-package evidence for every supplied native source.

    Inputs must be existing external native files after wheel/Barry filtering.
    opt/framework aliases resolve to actual owners. Returns deterministic source
    coverage and package metadata; any unowned file, missing incorporated notice,
    conflicting manifest or changing input fails with a provisioning diagnostic.
    destination is a caller-provided notice directory; existing outputs are never
    overwritten. This operation never downloads or executes package code.
    """
    destination = Path(destination).absolute()
    if any(parent.is_symlink() for parent in (destination, *destination.parents)):
        raise ValueError(f"symlink in desktop notice destination: {destination}")
    originals = {}
    for source in sources:
        resolved = _regular(Path(source))
        originals.setdefault(resolved, set()).add(str(source))
    identities = {source: proof.facts(source) for source in originals}
    manifest, external, owners = _fallback()
    manifest_identity = proof.facts(manifest) if manifest else None
    packages, covered = {}, {}
    for source in sorted(originals):
        homebrew = _owner(source)
        if homebrew:
            if source in external:
                raise ValueError(f"system-notice manifest conflicts with actual Homebrew owner: {source}")
            formula, version, root = homebrew
            key = f"homebrew:{formula}:{version}"
            if key not in packages:
                packages[key] = _homebrew(formula, version, root, destination)
        else:
            record = external.get(source)
            if record is None:
                raise ValueError(f"unowned macOS desktop native input: {source}; explicitly provision "
                                 "BARRY_DESKTOP_SYSTEM_NOTICES schema1 with exact library hashes, "
                                 "all applicable notices and corresponding-source/replacement instructions")
            name = record["owner"]
            key = f"system:{name}"
            if key not in packages:
                owner = owners[name]
                prefix = "system/" + hashlib.sha256(name.encode()).hexdigest()
                records = []
                for index, notice in enumerate(owner["notices"]):
                    path = _bound(notice, f"system-notice owner {name}")
                    copied = _copy(path, destination, f"{prefix}/{index:04d}/{path.name}")
                    if copied["source"] != {"sha256": notice["sha256"], "size": notice["size"]}:
                        raise ValueError(f"system notice changed after manifest authentication: {path}")
                    records.append(copied)
                records.append(_copy(manifest, destination, f"{prefix}/manifest.json"))
                instruction = owner["source_instructions"].encode("utf-8")
                records.append(_bytes(instruction, destination, f"{prefix}/source-instructions.txt", str(manifest) + f"#owners/{name}/source_instructions"))
                packages[key] = {"manager": "explicit-manifest", "name": name,
                                 "metadata": owner["metadata"], "source_instructions": owner["source_instructions"],
                                 "manifest": {"path": str(manifest), **manifest_identity}, "files": records}
        covered[str(source)] = {"owner": key, "notices": sorted(item["path"] for item in packages[key]["files"]),
                                "source": identities[source], "aliases": sorted(originals[source])}
    for source, identity in identities.items():
        if proof.facts(source) != identity:
            raise ValueError(f"desktop native input changed during notice collection: {source}")
    if manifest and proof.facts(manifest) != manifest_identity:
        raise ValueError(f"system-notice manifest changed during collection: {manifest}")
    return {"sources": dict(sorted(covered.items())), "packages": dict(sorted(packages.items()))}
