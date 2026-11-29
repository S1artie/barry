# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Assemble platform wheels from a pure PEP 517 template and native products."""
from __future__ import annotations

import base64
import csv
from email.parser import HeaderParser
import hashlib
import io
from pathlib import Path
import re
import stat
import zipfile
import zlib

from release_version import PYTHON_ARCHIVE_STEM, PYTHON_DISTRIBUTION, validate_version


WHEEL_TAGS = {
    "macos-x86_64": "macosx_11_0_x86_64",
    "macos-arm64": "macosx_11_0_arm64",
    "linux-x86_64": "manylinux_2_17_x86_64",
    "linux-arm64": "manylinux_2_17_aarch64",
    "windows-x86_64": "win_amd64",
    "windows-arm64": "win_arm64",
}
_LIBRARY_NAMES = {"macos": "libbarry.dylib", "linux": "libbarry.so", "windows": "barry.dll"}
_NATIVE_BINARY = re.compile(r"\.(?:so(?:\.[^/]+)?|dll|dylib|pyd|a|lib)$", re.IGNORECASE)
_HEADER_SEPARATOR = re.compile(rb"\r?\n\r?\n")
_PACKAGE_ERRORS = (OSError, EOFError, RuntimeError, ValueError, csv.Error, zipfile.BadZipFile,
                   zipfile.LargeZipFile, zlib.error)


def wheel_filenames(version: str) -> dict[str, str]:
    """Return the six public wheel basenames, keyed by native product."""
    stem = _stem(version)
    return {key: f"{stem}-py3-none-{platform}.whl" for key, platform in WHEEL_TAGS.items()}


def _stem(version):
    return f"{PYTHON_ARCHIVE_STEM}-{validate_version(version)}"


def _library_name(key):
    return _LIBRARY_NAMES[key.split("-", 1)[0]]


def _library_member(key):
    return f"barry/_native/{key}/{_library_name(key)}"


def _license_prefix(dist_info):
    return f"{dist_info}/licenses/native/"


def _check_names(names):
    folded = set()
    for name in names:
        if (any(part in ("", ".", "..") or part.endswith((".", " ")) for part in name.split("/"))
                or any(c in "\\:" or ord(c) < 32 for c in name)):
            raise ValueError(f"unsafe wheel member {name!r}")
        key = name.casefold()
        if key in folded:
            raise ValueError(f"duplicate or colliding wheel member {name!r}")
        folded.add(key)
    for name in folded:
        while "/" in name:
            name = name.rsplit("/", 1)[0]
            if name in folded:
                raise ValueError(f"wheel file also used as a directory: {name!r}")


def _headers(data, member):
    headers = HeaderParser().parsestr(data.decode("utf-8"))
    if headers.defects:
        raise ValueError(f"{member}: malformed headers")
    return headers


def _expect_header(headers, member, field, expected):
    actual = headers.get_all(field)
    if actual != [expected]:
        raise ValueError(f"{member}: expected {field} {expected!r}, got {actual!r}")


def _identity(data):
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode("ascii")
    return f"sha256={digest}", str(len(data))


def _record(members, record):
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerows((name, *_identity(members[name])) for name in sorted(members))
    writer.writerow((record, "", ""))
    return output.getvalue().encode("utf-8")


def _check_record(members, record):
    remaining = set(members)
    with io.StringIO(members[record].decode("utf-8"), newline="") as stream:
        for row in csv.reader(stream, strict=True):
            if len(row) != 3 or row[0] not in remaining:
                raise ValueError(f"{record}: invalid or repeated member row {row!r}")
            name, digest, size = row
            expected = ("", "") if name == record else _identity(members[name])
            if (digest, size) != expected:
                raise ValueError(f"{record}: wrong hash or size for {name!r}")
            remaining.remove(name)
    if remaining:
        raise ValueError(f"{record}: missing members {sorted(remaining)}")


def _read_wheel(path, version, key=None):
    dist_info = f"{_stem(version)}.dist-info"
    expected_library = None if key is None else _library_member(key)
    prefix = _license_prefix(dist_info)
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        _check_names(info.filename for info in entries)
        members = {}
        for info in entries:
            name = info.filename
            if (info.orig_filename != name or info.is_dir() or info.external_attr & 0x10
                    or stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFREG)):
                raise ValueError(f"non-regular wheel member {name!r}")
            if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise ValueError(f"unsupported wheel compression for {name!r}")
            if not name.startswith(("barry/", f"{dist_info}/")):
                raise ValueError(f"unexpected wheel layout: {name!r}")
            folded_name = name.casefold()
            if (folded_name == "barry/_native" or folded_name.startswith("barry/_native/")
                    or (_NATIVE_BINARY.search(name) and not name.startswith(f"{dist_info}/licenses/"))):
                if name != expected_library:
                    raise ValueError(f"unexpected native library location {name!r}")
            if folded_name == prefix[:-1] or (folded_name.startswith(prefix)
                                              and (key is None or not name.startswith(prefix))):
                raise ValueError(f"unexpected native license location {name!r}")
            members[name] = archive.read(info)

    metadata_name, wheel_name, record = (f"{dist_info}/{name}" for name in ("METADATA", "WHEEL", "RECORD"))
    required = {"barry/__init__.py", "barry/native.py", metadata_name, wheel_name, record}
    if missing := required - members.keys():
        raise ValueError(f"missing wheel members: {sorted(missing)}")
    wheel = _headers(members[wheel_name], wheel_name)
    _expect_header(wheel, wheel_name, "Wheel-Version", "1.0")
    _expect_header(wheel, wheel_name, "Root-Is-Purelib", "true" if key is None else "false")
    _expect_header(wheel, wheel_name, "Tag", "py3-none-any" if key is None else f"py3-none-{WHEEL_TAGS[key]}")
    if "Build" in wheel:
        raise ValueError(f"{wheel_name}: unexpected Build header")
    metadata = _headers(members[metadata_name], metadata_name)
    _expect_header(metadata, metadata_name, "Name", PYTHON_DISTRIBUTION)
    _expect_header(metadata, metadata_name, "Version", version)
    declared = sorted(name for name in metadata.get_all("License-File", []) if name.split("/", 1)[0] == "native")
    notices = sorted(f"native/{name.removeprefix(prefix)}" for name in members if name.startswith(prefix))
    if key is not None:
        if not members.get(expected_library):
            raise ValueError(f"missing or empty packaged library {expected_library!r}")
        if not notices:
            raise ValueError(f"missing native notices in {prefix}")
    if declared != notices:
        raise ValueError(f"{metadata_name}: native License-File headers must match the packaged notices")
    _check_record(members, record)
    return members


def _require_mode(path, mode):
    if stat.S_IFMT(path.lstat().st_mode) != mode:
        raise ValueError(f"not an ordinary {'directory' if mode == stat.S_IFDIR else 'file'}: {path}")


def _native_files(native_directory, key, dist_info):
    target = native_directory / key
    _require_mode(target, stat.S_IFDIR)
    library = target / _library_name(key)
    _require_mode(library, stat.S_IFREG)
    if not library.stat().st_size:
        raise ValueError(f"empty selected library: {library}")
    notices = target / "notices"
    _require_mode(notices, stat.S_IFDIR)

    def notice_files(directory):
        for source in sorted(directory.iterdir()):
            if stat.S_ISDIR(source.lstat().st_mode):
                yield from notice_files(source)
            else:
                _require_mode(source, stat.S_IFREG)
                yield source

    prefix = _license_prefix(dist_info)
    licensed = {prefix + source.relative_to(notices).as_posix(): source for source in notice_files(notices)}
    if not licensed:
        raise ValueError(f"no selected native notices: {notices}")
    _check_names(licensed)
    return {_library_member(key): library, **licensed}


def verify_wheel(path: Path, key: str, version: str, *, native_directory: Path | None = None) -> None:
    """Check wheel layout and RECORD; optionally match the selected native bytes."""
    filename = wheel_filenames(version).get(key)
    if filename is None:
        raise ValueError(f"unsupported Python wheel target {key!r}")
    if path.name != filename:
        raise ValueError(f"{path}: expected wheel filename {filename!r}")
    try:
        members = _read_wheel(path, version, key)
        if native_directory is not None:
            dist_info = f"{_stem(version)}.dist-info"
            prefix = _license_prefix(dist_info)
            selected = _native_files(native_directory, key, dist_info)
            if {name for name in members if name.startswith(prefix)} != selected.keys() - {_library_member(key)}:
                raise ValueError(f"packaged notices do not match the selected {key} notice inventory")
            for name, source in selected.items():
                if members[name] != source.read_bytes():
                    raise ValueError(f"{name}: bytes differ from selected native file {source}")
    except _PACKAGE_ERRORS as error:
        raise ValueError(f"{path}: {error}") from error


def _append_license_headers(metadata, names):
    headers = [f"License-File: {name}".encode("utf-8") for name in names]
    if boundary := _HEADER_SEPARATOR.search(metadata):
        separator = b"\r\n" if boundary[0].startswith(b"\r\n") else b"\n"
        return metadata[:boundary.start()] + separator + separator.join(headers) + metadata[boundary.start():]
    return metadata.rstrip(b"\r\n") + b"\n" + b"\n".join(headers) + b"\n"


def assemble(template: Path, native_directory: Path, products: Path, version: str) -> None:
    """Write six wheels without changing the pure template or the selected inputs."""
    stem = _stem(version)
    if template.name != f"{stem}-py3-none-any.whl":
        raise ValueError(f"{template}: expected the {version} pure wheel template")
    try:
        base = _read_wheel(template, version)
    except _PACKAGE_ERRORS as error:
        raise ValueError(f"{template}: {error}") from error

    dist_info = f"{stem}.dist-info"
    record = f"{dist_info}/RECORD"
    metadata = f"{dist_info}/METADATA"
    del base[record]
    try:
        selected = {key: _native_files(native_directory, key, dist_info) for key in WHEEL_TAGS}
        products.mkdir(parents=True, exist_ok=True)
        for key, filename in wheel_filenames(version).items():
            files = selected[key]
            members = {**base, **{name: source.read_bytes() for name, source in files.items()}}
            _check_names(members)
            members[metadata] = _append_license_headers(base[metadata], sorted(
                name.removeprefix(f"{dist_info}/licenses/") for name in files if name.startswith(_license_prefix(dist_info))))
            members[f"{dist_info}/WHEEL"] = (
                "Wheel-Version: 1.0\nGenerator: barry-package-python\nRoot-Is-Purelib: false\n"
                f"Tag: py3-none-{WHEEL_TAGS[key]}\n\n").encode("ascii")
            with zipfile.ZipFile(products / filename, "x", compression=zipfile.ZIP_DEFLATED) as archive:
                for name in sorted(members, key=lambda member: (member.startswith(f"{dist_info}/"), member)):
                    _write_member(archive, name, members[name])
                _write_member(archive, record, _record(members, record))
    except _PACKAGE_ERRORS as error:
        raise ValueError(f"could not assemble Python wheels in {products}: {error}") from error


def _write_member(archive, name, data):
    info = zipfile.ZipInfo(name)  # Fixed ZIP epoch, independent of the build host and input mtimes.
    info.create_system = 3
    info.external_attr = (stat.S_IFREG | 0o644) << 16
    archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
