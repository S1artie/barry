# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Explicitly acquire upstream desktop sources and notices; never build archive code.

CLI: --destination PATH [--python-version X.Y.Z]. The default is the running
interpreter's exact version, not the latest Python release. Canonical final
CPython releases >=3.12.0 resolve official HTTPS checksum metadata at acquisition.
Only provision() performs network I/O. Normal builds call copy(pack, destination,
versions=None), which checks installed Python/PySide/shiboken versions offline.
versions maps package keys (e.g. ffmpeg, qtbase, python-3.14.4) to exact versions.

Schema 2 binds each package to its retained archive, metadata and legal material.
Non-Python pins remain checked in; Python pins derive from retained official
Sigstore bundle SHA256 metadata, without verifying its publisher signature.
files is the complete relative-path -> {sha256,size} inventory, excluding the
manifest itself. load rejects extra/missing files, symlinks, altered pins and bytes.
This is unsigned consistency evidence, not a publisher signature. Archives remain
available for corresponding-source investigation. Version equality is explicitly
NOT proof that these unmodified upstream sources correspond to wheel/distro builds.
All copyright-bearing source files are retained as notices, conservatively; their
presence does not assert every optional component is linked or choose a GPL grant.
"""
from __future__ import annotations

import argparse
import hashlib
import base64
import json
import importlib.metadata
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import tarfile
import urllib.parse
import urllib.request

PINS = Path(__file__).with_name("desktop-notice-pins.json")


def identity(path: Path) -> dict:
    """Return exact bytes and length, rejecting links rather than following them."""
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected regular notice/source file: {path}")
    with path.open("rb") as stream:
        return {"sha256": hashlib.file_digest(stream, "sha256").hexdigest(), "size": path.stat().st_size}


def _pins() -> dict:
    """Read the maintained public acquisition pins without any network lookup."""
    return json.loads(PINS.read_text(encoding="utf-8"))["packages"]


def _python_urls(python_version: str) -> tuple[str, str]:
    """Resolve only canonical final CPython releases, never a nearby version."""
    if (not isinstance(python_version, str)
            or not re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", python_version)
            or tuple(map(int, python_version.split("."))) < (3, 12, 0)):
        raise ValueError(f"Canonical final Python version >=3.12.0 required: {python_version!r}")
    archive = f"https://www.python.org/ftp/python/{python_version}/Python-{python_version}.tar.xz"
    return archive, archive + ".sigstore"


def _python_pin(python_version: str, metadata: bytes) -> dict:
    """Read an official HTTPS checksum, not verify a Sigstore signature."""
    archive_url, metadata_url = _python_urls(python_version)

    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Duplicate metadata key: {key}")
            result[key] = value
        return result

    try:
        bundle = json.loads(metadata, object_pairs_hook=unique_object)
        if not isinstance(bundle, dict) or not isinstance(bundle.get("messageSignature"), dict):
            raise ValueError("Expected messageSignature object")
        digest = bundle["messageSignature"].get("messageDigest")
        if not isinstance(digest, dict) or digest.get("algorithm") != "SHA2_256":
            raise ValueError("Expected SHA2_256 messageDigest")
        if not isinstance(digest.get("digest"), str):
            raise ValueError("Expected base64 digest string")
        decoded = base64.b64decode(digest["digest"], validate=True)
        if len(decoded) != 32:
            raise ValueError("Expected 32-byte SHA256 digest")
    except ValueError as error:
        raise ValueError(f"Invalid Python {python_version} metadata at {metadata_url}: {error}") from error
    return {"version": python_version, "url": archive_url,
            "metadata_url": metadata_url, "sha256": decoded.hex()}


def _recovery(python_version: str) -> str:
    return (f"Acquire a new pack using tools/provision_desktop_notices.py "
            f"--destination /absolute/fresh-pack --python-version {python_version}, "
            "then select it with BARRY_DESKTOP_NOTICES=/absolute/fresh-pack; "
            "preserve the old pack.")


def _inventory(root: Path) -> dict:
    """Bind every payload byte and reject symlinked directory escapes."""
    rows = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"Symlink in desktop notice pack: {path}")
        if path.is_file() and path != root / "manifest.json":
            rows[path.relative_to(root).as_posix()] = identity(path)
    return rows


def load(pack: Path, versions: dict[str, str] | None = None) -> dict:
    """Authenticate a provisioned pack offline; require supplied exact versions.

    Returns its JSON manifest. Missing version coverage raises an actionable error;
    callers must separately authenticate wheel ownership and actual codec config.
    """
    required_python = next((version for key, version in (versions or {}).items()
                            if key.startswith("python-")), platform.python_version())
    try:
        pack = Path(pack).resolve(strict=True)
        manifest = json.loads((pack / "manifest.json").read_text(encoding="utf-8"))
        if not isinstance(manifest, dict):
            raise ValueError("Expected desktop notice manifest object")
        if manifest.get("schema") == 1:
            raise ValueError("Desktop notice source-pack schema1 is obsolete; schema2 requires explicit acquisition")
        if manifest.get("schema") != 2 or manifest.get("files") != _inventory(pack):
            raise ValueError("Desktop notice pack inventory mismatch or unsupported schema")
        pins = _pins()
        packages = manifest.get("packages", {})
        if not isinstance(packages, dict):
            raise ValueError("Expected desktop notice packages object")
        package_keys = set(packages)
        python_keys = {key for key in package_keys if key.startswith("python-")}
        if len(python_keys) != 1 or package_keys - python_keys != set(pins):
            raise ValueError("Desktop notice pack must contain the complete pinned Qt/FFmpeg/zstd closure and one exact Python release")
        for key, row in packages.items():
            if not isinstance(row, dict):
                raise ValueError(f"Expected upstream package object: {key}")
            if key in python_keys:
                python_version = key.removeprefix("python-")
                archive_url, _ = _python_urls(python_version)
                expected_archive = f"{key}/{PurePosixPath(archive_url).name}"
            else:
                expected_archive = f"{key}/{PurePosixPath(pins[key]['url']).name}"
            expected_metadata = f"{key}/acquisition-metadata.txt"
            if row["archive"] != expected_archive or row["metadata"] != expected_metadata:
                raise ValueError(f"Invalid upstream provenance paths: {key}")
            if expected_metadata not in manifest["files"] or row.get("binary_correspondence") != "not-established":
                raise ValueError(f"Missing provenance or unsupported correspondence claim: {key}")
            pin = (_python_pin(python_version, (pack / expected_metadata).read_bytes())
                   if key in python_keys else pins[key])
            if row["pin"] != pin:
                raise ValueError(f"Unrecognized desktop upstream pin: {key}")
            if manifest["files"].get(expected_archive, {}).get("sha256") != pin["sha256"]:
                raise ValueError(f"Upstream archive identity mismatch: {key}")
            if not row["notices"] or any(name not in manifest["files"] for name in row["notices"]):
                raise ValueError(f"Incomplete upstream notices: {key}")
            expected_notices = _notices(pack / expected_archive, None)
            expected_paths = []
            for member, expected in expected_notices.items():
                relative = f"{key}/notices/{member}"
                expected_paths.append(relative)
                if manifest["files"].get(relative) != expected:
                    raise ValueError(f"Notice does not match authenticated upstream source: {relative}")
            if sorted(expected_paths) != row["notices"]:
                raise ValueError(f"Incomplete upstream legal/source-header coverage: {key}")
        for key, version in sorted((versions or {}).items()):
            if packages.get(key, {}).get("pin", {}).get("version") != version:
                raise ValueError(f"Missing {key} {version}")
    except (OSError, ValueError, KeyError, TypeError, tarfile.TarError) as error:
        raise ValueError(f"Cannot load desktop notice pack {pack}: {error}. {_recovery(required_python)}") from error
    return manifest


def copy(pack: Path, destination: Path, versions: dict[str, str] | None = None) -> dict:
    """Copy authenticated notices/provenance, never the retained source archives.

    Require the running Python and all four installed PySide/shiboken distribution
    versions to match the pack. Return schema 2 packages/source archive identities
    and a destination-relative ``files`` byte-identity map. The output manifest is
    metadata, not an independently loadable source pack. No network or Qt code runs.
    Source archives remain in the acquisition pack; distribution of these notices
    alone does not fulfill any corresponding-source delivery obligation.
    """
    python_version = platform.python_version()
    required_versions = {"python-" + python_version: python_version}
    wheel_versions = {}
    for name in ("PySide6", "PySide6_Essentials", "PySide6_Addons", "shiboken6"):
        try:
            wheel_versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError as error:
            raise ValueError(f"Install the pinned desktop dependency {name} before packaging") from error
    if len(set(wheel_versions.values())) != 1:
        raise ValueError(f"Mixed PySide/shiboken versions cannot use one notice pack: {wheel_versions}")
    qt_version = wheel_versions["PySide6"]
    required_versions.update({key: qt_version for key in ("pyside-setup", "qtbase", "qtmultimedia", "qtsvg", "qtimageformats")})
    for key, version in (versions or {}).items():
        if key in required_versions and required_versions[key] != version:
            raise ValueError(f"Requested {key} {version} disagrees with the installed runtime")
        required_versions[key] = version
    pack = Path(pack)
    manifest = load(pack, required_versions)
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    selected = {"SOURCE-AND-REPLACEMENT.txt"}
    sources = {}
    for key, row in sorted(manifest["packages"].items()):
        selected.update(row["notices"])
        selected.add(row["metadata"])
        sources[key] = {"pin": row["pin"], "archive": row["archive"], "identity": manifest["files"][row["archive"]], "binary_correspondence": "not-established"}
    copied = {}
    for name in sorted(selected):
        source = pack / name
        target = destination / name
        if identity(source) != manifest["files"][name]:
            raise ValueError(f"Source notice changed during copy: {name}")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        if identity(target) != manifest["files"][name] or identity(source) != manifest["files"][name]:
            raise ValueError(f"Notice identity changed during copy: {name}")
        copied[name] = manifest["files"][name]
    result = {"schema": 2, "packages": manifest["packages"], "sources": sources, "files": copied, "required_versions": required_versions, "installed_versions": {"python": python_version, **wheel_versions}, "source_pack_manifest": identity(pack / "manifest.json")}
    (destination / "manifest.json").write_text(json.dumps(result, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return result


def _download(url: str, path: Path, *, allowed_host: str | None = None) -> None:
    """Acquire HTTPS bytes; optionally confine requested/final URLs to one host."""
    def validate(candidate):
        if not candidate.startswith("https://"):
            raise ValueError(f"Only HTTPS acquisition is permitted: {candidate}")
        if allowed_host is not None:
            parsed = urllib.parse.urlsplit(candidate)
            if (parsed.hostname != allowed_host or parsed.username is not None
                    or parsed.password is not None or parsed.port not in (None, 443)):
                raise ValueError(f"Expected official HTTPS origin {allowed_host}: {candidate}")

    validate(url)
    with urllib.request.urlopen(url, timeout=180) as response:
        validate(response.url)
        with path.open("xb") as out:
            shutil.copyfileobj(response, out)


def _embedded_notices(data: bytes) -> bytes | None:
    """Retain complete legal comment blocks, not megabytes of unrelated source.

    Unknown textual layouts conservatively retain the original file. Binary
    assets with an incidental copyright string are not source-header notices.
    Full authenticated source archives remain available separately in the pack.
    """
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    blocks = re.findall(
        r"/\*[\s\S]*?\*/|(?:^[ \t]*//[^\n]*(?:\n|$))+|"
        r"(?:^[ \t]*\#[^\n]*(?:\n|$))+|<!--[\s\S]*?-->|"
        r'"""[\s\S]*?"""|' + r"'''[\s\S]*?'''",
        text, re.MULTILINE)
    legal = [block for block in blocks if any(word in block.lower() for word in (
        "copyright", "spdx-license", "permission", "redistribut", "warranty",
        "licensed", "license", "acknowledg"))]
    return ("\n\n".join(legal) + "\n").encode("utf-8") if legal else data


def _notices(archive: Path, destination: Path | None) -> list[str] | dict[str, dict]:
    """Read safe regular tar members, never extracting or executing archive code.

    Keep full legal documents, REUSE/attribution metadata, LICENSES trees and
    complete copyright/license-bearing comment blocks. Unknown textual layouts
    retain the whole file rather than risk truncating a legal grant. Original
    complete sources remain in the separately retained authenticated archives.
    """
    names = set()
    copied = []
    expected = {}
    with tarfile.open(archive) as source:
        for member in source:
            path = PurePosixPath(member.name)
            if path.is_absolute() or ".." in path.parts or member.name in names:
                raise ValueError(f"Unsafe/duplicate source member: {member.name}")
            names.add(member.name)
            if not member.isfile():
                continue
            data = source.extractfile(member).read()
            lower = member.name.lower()
            name = path.name.lower()
            legal = name.startswith(("license", "copying", "notice", "copyright", "authors", "patents"))
            metadata = name in ("reuse.toml", "qt_attribution.json", "readme.ijg") or "/licenses/" in lower or lower.endswith("doc/license.rst")
            # Preserve source-embedded grants even when no separate LICENSE exists.
            embedded = b"copyright" in data.lower() or b"spdx-license-identifier" in data.lower()
            if not (legal or metadata or embedded):
                continue
            if not (legal or metadata):
                data = _embedded_notices(data)
                if data is None:
                    continue
            expected[member.name] = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
            if destination is not None:
                target = destination.joinpath(*path.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                copied.append(target.as_posix())
    if not expected:
        raise ValueError(f"No legal material in {archive}")
    return expected if destination is None else copied


def provision(destination: Path, python_version: str) -> Path:
    """Download exact upstream sources/metadata into a new inspectable source pack.

    Failures deliberately retain partial acquisition evidence; choose a new path
    for retry. No package, configure script, compiler or archive executable runs.
    """
    archive_url, metadata_url = _python_urls(python_version)
    pins = _pins()
    python_key = "python-" + python_version
    destination = Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=False)
    python_root = destination / python_key
    python_root.mkdir()
    metadata = python_root / "acquisition-metadata.txt"
    try:
        _download(metadata_url, metadata, allowed_host="www.python.org")
        python_pin = _python_pin(python_version, metadata.read_bytes())
    except (OSError, ValueError) as error:
        raise ValueError(f"Cannot acquire Python {python_version} metadata at {metadata_url}: {error}") from error
    packages = {}
    for key, pin in {python_key: python_pin, **pins}.items():
        root = destination / key
        root.mkdir(exist_ok=key == python_key)
        archive = root / PurePosixPath(pin["url"]).name
        if key == python_key:
            try:
                _download(archive_url, archive, allowed_host="www.python.org")
                if identity(archive)["sha256"] != pin["sha256"]:
                    raise ValueError("Upstream archive SHA256 authentication failed")
            except (OSError, ValueError) as error:
                raise ValueError(f"Cannot acquire Python {python_version} archive at {archive_url}: {error}") from error
        else:
            _download(pin["url"], archive)
            if identity(archive)["sha256"] != pin["sha256"]:
                raise ValueError(f"Upstream archive authentication failed: {key}")
            metadata = root / "acquisition-metadata.txt"
            _download(pin["metadata_url"], metadata)
        notices = _notices(archive, root / "notices")
        packages[key] = {"pin": pin, "archive": archive.relative_to(destination).as_posix(), "metadata": metadata.relative_to(destination).as_posix(), "notices": sorted(Path(p).relative_to(destination).as_posix() for p in notices), "binary_correspondence": "not-established"}
    instructions = """DESKTOP DEPENDENCY SOURCE AND REPLACEMENT\n
This pack contains version-bound upstream sources and notices, not a legal\nclearance or proof of exact binary correspondence. See manifest.json for versions,\nURLs, archive hashes and every notice's byte identity. The Python version is\nselected explicitly; it is not an instruction to upgrade the runtime.\n
Qt/PySide/shiboken: use the retained pyside-setup and Qt module archives with\ntheir upstream build instructions. Before distributing, obtain the wheel\nproducer's exact configuration, patches and incorporated-component selection.\nFFmpeg: use the retained archive, LICENSE.md, COPYING.LGPLv2.1 and codec\nacknowledgements; compare the separately captured binary configure/version audit.\nVersion equality does not establish corresponding source or absence of patches.\nPython: the retained release is upstream, not Homebrew or distro-patched source.\nObtain the exact formula/distro source package, patch series and build recipe\nidentified by the separate host provenance before claiming correspondence.\n
For frozen applications retain a replaceable shared-library layout. Replace\nPySide6/Qt libraries/plugins and shiboken with ABI-compatible builds at the same\npaths recorded by the frozen distribution inventory; replace Qt's FFmpeg shared\nlibraries with compatible builds. Preserve plugin search layout and validate\nloading after replacement. On macOS local replacement may require removing and\nre-applying local code signatures; do not impose publisher-only signing as a\nreplacement requirement. Recipients can instead rebuild the public Barry GUI\nagainst their modified dependencies and refreeze it with PyInstaller. Provide\nthat public source/build recipe with the actual application distribution.\n
Do not prohibit reverse engineering for debugging modifications to LGPL\ncomponents. Static linking, nonreplaceable signing/runtime restrictions, missing\ninstallation information or a modified dependency may require additional\nrelinking materials or corresponding source. Copying these files alone does NOT\nestablish LGPL compliance. A distributor must resolve these obligations and\ntrue binary/source correspondence before publication. GPL license texts in\nsource archives do not imply the whole bundled binary selected a GPL alternative.\n"""
    (destination / "SOURCE-AND-REPLACEMENT.txt").write_text(instructions, encoding="utf-8")
    manifest = {"schema": 2, "packages": packages, "files": _inventory(destination)}
    (destination / "manifest.json").write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return destination


def main() -> None:
    """Prepare only explicitly requested upstream material, with no build fallback."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", required=True, type=Path)
    parser.add_argument("--python-version", default=platform.python_version())
    args = parser.parse_args()
    print(provision(args.destination, args.python_version))


if __name__ == "__main__":
    main()
