# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Offline cleanup of compiler output or an explicit reset of both output trees.

All writers, including direct Cargo/Maven/pip invocations, must be idle. The
shared meta-build lock excludes cooperating builds, not arbitrary processes.
Ordinary clean preserves diagnostic history; clean-all discards it in build/ and dist/.
"""
from __future__ import annotations

from bisect import bisect_left
from contextlib import contextmanager, nullcontext
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys


_LOCK = "dist/.rust-first-build.lock"
# Old proof inventories remain protected from clean, never eligible as current targets.
RETIRED_PRODUCTS = ("desktop", "java-gui")
_PROOF_TARGETS = ("rust", "java", "android", "wasm", "wasm-threads", "flutter", "python", *RETIRED_PRODUCTS)
_LANES = ("rust", "macos-x86_64", "macos-arm64", "linux-x86_64", "linux-arm64",
          "windows-x86_64", "windows-arm64", "android-arm64", "android-x86_64",
          "ios-device-arm64", "ios-simulator-arm64", "ios-simulator-x86_64")
_DESKTOP_LANES = _LANES[1:7]
_BYTECODE_TREES = ("src/python", "examples/python", "tests", "tools")
_EXCLUDED = frozenset(("build", "dist", "target", "work", "logs", "transactions",
                       "releases", "products", "snapshot", "snapshots", "prior-dist", "node_modules", "vendor",
                       "third_party", "third-party", "dependencies", "site-packages",
                       "venv", "env", "__pypackages__", "generated", "generated-sources",
                       "testdata", "models", "assets", "installation", "install", "downloads"))
_RELATIVE_IO = all(fn in os.supports_dir_fd for fn in (os.open, os.stat, os.unlink, os.rmdir, os.readlink))
_DIRECTORY = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)


def _counts():
    return dict(files=0, directories=0, symlinks=0, logical_bytes=0)


class CleanError(RuntimeError):
    """A refused or interrupted cleanup, including its actual partial result."""

    def __init__(self, message, report):
        super().__init__(message)
        self.report = report


def _identity(value):
    return value.st_dev, value.st_ino, value.st_mode


def _stable(value):
    return (*_identity(value), value.st_size, value.st_mtime_ns, value.st_ctime_ns)


def _root(value):
    value = Path(value).absolute()
    if value != value.resolve(strict=True) or not value.is_dir():
        raise ValueError(f"checkout root must be a real, non-symlink directory: {value}")
    return value


def _guard(root, path, ancestors=None):
    """Validate every existing component without following checkout symlinks."""
    parts = path.relative_to(root).parts
    current = root
    device = root.stat().st_dev
    for index, part in enumerate(parts):
        current /= part
        if part == ".git":
            raise ValueError(f"Git metadata is not disposable: {current.relative_to(root)}")
        try:
            value = current.lstat()
        except FileNotFoundError:
            return None
        if stat.S_ISLNK(value.st_mode):
            raise ValueError(f"symlinked root or ancestor: {current.relative_to(root)}")
        if value.st_dev != device or os.path.ismount(current):
            raise ValueError(f"filesystem boundary: {current.relative_to(root)}")
        if index < len(parts) - 1 and not stat.S_ISDIR(value.st_mode):
            raise ValueError(f"non-directory ancestor: {current.relative_to(root)}")
        if stat.S_ISDIR(value.st_mode) and ancestors is not None:
            prior = ancestors.setdefault(current, _identity(value))
            if prior != _identity(value):
                raise ValueError(f"directory changed: {current.relative_to(root)}")
    return root.stat() if not parts else value


@contextmanager
def _parent(root, path, ancestors=None):
    """Hold a non-following parent descriptor where the platform supports it."""
    if not _RELATIVE_IO:
        _guard(root, path.parent, ancestors)
        yield None, path
        return
    descriptor = os.open(root, _DIRECTORY)
    try:
        current = root
        device = os.fstat(descriptor).st_dev
        for part in path.parent.relative_to(root).parts:
            current /= part
            child = os.open(part, _DIRECTORY, dir_fd=descriptor)
            try:
                value = os.fstat(child)
                if not stat.S_ISDIR(value.st_mode) or value.st_dev != device:
                    raise ValueError(f"unsafe directory: {current.relative_to(root)}")
                if ancestors is not None:
                    prior = ancestors.setdefault(current, _identity(value))
                    if prior != _identity(value):
                        raise ValueError(f"directory changed: {current.relative_to(root)}")
            except BaseException:
                os.close(child)
                raise
            os.close(descriptor)
            descriptor = child
        yield descriptor, path.name
    finally:
        os.close(descriptor)


def _kwargs(descriptor):
    return {} if descriptor is None else {"dir_fd": descriptor}


def _fact(root, path, ancestors):
    with _parent(root, path, ancestors) as (parent, name):
        kwargs = _kwargs(parent)
        value = os.stat(name, follow_symlinks=False, **kwargs)
        result = {"identity": _stable(value)}
        if value.st_dev != root.stat().st_dev or (not stat.S_ISLNK(value.st_mode) and os.path.ismount(path)):
            raise ValueError(f"filesystem boundary: {path.relative_to(root)}")
        if stat.S_ISREG(value.st_mode):
            result["type"] = "files"
            descriptor = os.open(name, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0), **kwargs)
            try:
                if _stable(os.fstat(descriptor)) != _stable(value):
                    raise ValueError(f"file changed: {path.relative_to(root)}")
                digest = hashlib.sha256()
                while chunk := os.read(descriptor, 1024 * 1024):
                    digest.update(chunk)
                if _stable(os.fstat(descriptor)) != _stable(value):
                    raise ValueError(f"file changed while hashing: {path.relative_to(root)}")
                result.update(sha256=digest.hexdigest(), size=value.st_size)
            finally:
                os.close(descriptor)
        elif stat.S_ISLNK(value.st_mode):
            result.update(type="symlinks", target=os.readlink(name, **kwargs))
        elif stat.S_ISDIR(value.st_mode):
            if os.path.ismount(path):
                raise ValueError(f"mounted directory: {path.relative_to(root)}")
            result["type"] = "directories"
        else:
            raise ValueError(f"special file: {path.relative_to(root)}")
        if _stable(os.stat(name, follow_symlinks=False, **kwargs)) != _stable(value):
            raise ValueError(f"entry changed: {path.relative_to(root)}")
        return result


def _children(root, path, ancestors):
    _guard(root, path, ancestors)
    with _parent(root, path / "_", ancestors) as (descriptor, _):
        location = descriptor if descriptor is not None and os.scandir in os.supports_fd else path
        with os.scandir(location) as entries:
            return sorted(entry.name for entry in entries)


def _snapshot(root, candidate, bytecode, ancestors):
    _guard(root, candidate, ancestors)
    records = {}

    def visit(path):
        if path.name == ".git":
            raise ValueError(f"nested Git metadata: {path.relative_to(root)}")
        record = _fact(root, path, ancestors)
        if bytecode and record["type"] != "directories":
            if record["type"] != "files" or path.suffix not in (".pyc", ".pyo"):
                raise ValueError(f"non-bytecode cache member: {path.relative_to(root)}")
        records[path] = record
        if record["type"] == "directories":
            for name in _children(root, path, ancestors):
                visit(path / name)
            if _fact(root, path, ancestors) != record:
                raise ValueError(f"directory changed during preflight: {path.relative_to(root)}")

    visit(candidate)
    return records


@contextmanager
def build_lock(root: Path, owner: str):
    """Acquire the existing exclusive lock and release only this exact inode."""
    root = _root(root)
    dist = root / "dist"
    value = _guard(root, dist)
    if value is None:
        dist.mkdir()
    elif not stat.S_ISDIR(value.st_mode):
        raise RuntimeError("build lock parent is not a directory: dist")
    ancestors = {}
    _guard(root, dist, ancestors)
    lock = root / _LOCK
    with _parent(root, lock, ancestors) as (parent, name):
        kwargs = _kwargs(parent)
        try:
            descriptor = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600, **kwargs)
        except FileExistsError as error:
            raise RuntimeError(f"another build or clean owns {_LOCK}; never remove a foreign lock") from error
        owned = None
        try:
            payload = (str(owner) + "\n").encode()
            offset = 0
            while offset < len(payload):
                offset += os.write(descriptor, payload[offset:])
            owned = _stable(os.fstat(descriptor))
            yield
        finally:
            failure = sys.exc_info()[1]
            try:
                # Keep the owned descriptor open, preventing inode reuse. A path
                # replacement, even in the same directory, is never our lock.
                current = os.stat(name, follow_symlinks=False, **kwargs)
                expected = owned if owned is not None else _stable(os.fstat(descriptor))
                _guard(root, dist, ancestors)
                if _stable(current) == expected:
                    os.unlink(name, **kwargs)
            except FileNotFoundError:
                pass
            except (OSError, ValueError) as error:
                if failure is None:
                    raise RuntimeError(f"cannot release owned build lock: {error}") from error
                failure.add_note(f"cannot release owned build lock: {error}")
            finally:
                os.close(descriptor)


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate metadata key: {key}")
        result[key] = value
    return result


def _declared(base, name, *, absolute=True):
    if not isinstance(name, str) or not name or "\\" in name or ":" in name or "\x00" in name:
        raise ValueError("invalid inventory path")
    path = PurePosixPath(name)
    if not path.name or path.as_posix() != name or path.anchor == "//" or ".." in path.parts:
        raise ValueError(f"unsafe inventory path: {name}")
    if path.is_absolute():
        if not absolute:
            raise ValueError(f"absolute product member: {name}")
        # A foreign absolute producer path on Windows has no local drive. It
        # cannot be relative to the checkout and must never be opened.
        return Path(name)
    return base.joinpath(*path.parts)


def _valid_fact(value, *, acquisition=False, manifest=False):
    if (not isinstance(value, dict)
            or not isinstance(value.get("sha256"), str) or not re.fullmatch("[0-9a-f]{64}", value["sha256"])):
        raise ValueError("malformed inventory fingerprint")
    if not (manifest and "size" not in value):
        if type(value.get("size")) is not int or value["size"] < 0:
            raise ValueError("malformed inventory size")
    if "type" in value:
        if value["type"] != "symlink" or not isinstance(value.get("target"), str):
            raise ValueError("malformed inventory symlink")
        if hashlib.sha256(os.fsencode(value["target"])).hexdigest() != value["sha256"]:
            raise ValueError("malformed inventory symlink fingerprint")
    if not acquisition:
        expected = {"sha256", "size", "type", "target"} if "type" in value else {"sha256", "size"}
        if set(value) != expected:
            raise ValueError("unexpected inventory fingerprint fields")


class _Inventories:
    """Read owner-anchored metadata, without current-source authentication."""

    def __init__(self, root, ancestors):
        self.root = root
        self.ancestors = ancestors
        self.protected = set()
        self.documents = set()
        self.fingerprints = {}

    def protect(self, path):
        if path.is_relative_to(self.root):
            self.protected.add(path)

    def inventory(self, records, base):
        if not isinstance(records, dict):
            raise ValueError("inventory must be a path/fingerprint object")
        for name, value in records.items():
            _valid_fact(value)
            path = _declared(base, name)
            self.protect(path)
            if value.get("type") == "symlink":
                target = Path(value["target"])
                destination = target if target.is_absolute() else path.parent / target
                self.protect(Path(os.path.normpath(destination)))

    def document(self, path, required=False, *, kind):
        key = (path, kind)
        if key in self.documents:
            return None  # Already validated for this metadata role.
        value = _guard(self.root, path, self.ancestors)
        if value is None:
            if required:
                raise ValueError(f"referenced metadata missing: {path.relative_to(self.root)}")
            return None
        if not stat.S_ISREG(value.st_mode):
            raise ValueError(f"metadata is not a regular file: {path.relative_to(self.root)}")
        before = _fact(self.root, path, self.ancestors)
        with _parent(self.root, path, self.ancestors) as (parent, name):
            descriptor = os.open(name, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0), **_kwargs(parent))
            with os.fdopen(descriptor, "r", encoding="utf-8") as stream:
                value = json.load(stream, object_pairs_hook=_unique)
        if before != _fact(self.root, path, self.ancestors):
            raise ValueError(f"metadata changed: {path.relative_to(self.root)}")
        if not isinstance(value, dict):
            raise ValueError(f"metadata must be an object: {path.relative_to(self.root)}")
        self.documents.add(key)
        self.fingerprints[path] = before
        self.protect(path)
        return value

    def publication(self, path):
        value = self.document(path, kind="publication")
        if value is None:
            return
        schema = value.get("schema_version")
        if type(schema) is not int or schema not in (2, 3) or (schema == 3 and not isinstance(value.get("library_version"), str)):
            raise ValueError(f"unsupported publication: {path.relative_to(self.root)}")
        if (not isinstance(value.get("products"), list) or not value["products"]
                or not isinstance(value.get("proofs"), list) or not value["proofs"]):
            raise ValueError("malformed publication products/proofs")
        scope = value.get("target_scope")
        if (not isinstance(scope, list) or not scope
                or any(not isinstance(key, str) or key not in _PROOF_TARGETS + ("native", "ios") for key in scope)
                or len(set(scope)) != len(scope)):
            raise ValueError("malformed publication scope")
        seen = set()
        for product in value["products"]:
            if not isinstance(product, dict) or set(product) != {"canonical", "source", "prior_product", "files"}:
                raise ValueError("malformed publication copy")
            if product["canonical"] in seen:
                raise ValueError("duplicate publication product")
            seen.add(product["canonical"])
            for key in ("canonical", "source", "prior_product"):
                if product[key] is None and key == "prior_product":
                    continue
                member = _declared(self.root, product[key], absolute=False)
                self.protect(member)
                records = product["files"]
                if isinstance(records, dict) and "sha256" in records and "size" in records:
                    _valid_fact(records)
                else:
                    self.inventory(records, member)
        seen.clear()
        for name in value["proofs"]:
            member = _declared(self.root, name, absolute=False)
            if member in seen:
                raise ValueError("duplicate publication proof")
            seen.add(member)
            if member.name == "native-manifest.json":
                self.native(member, required=True)
            else:
                self.proof(member, required=True)

    def proof(self, path, required=False):
        value = self.document(path, required, kind="proof")
        if value is None:
            return
        schema = value.get("schema_version")
        if (type(schema) is not int or schema not in (2, 3, 4, 5)
                or (schema >= 4 and not isinstance(value.get("library_version"), str))
                or (schema == 5 and value.get("target") != "rust")
                or value.get("target") not in _PROOF_TARGETS or value.get("target_scope") != [value["target"]]):
            raise ValueError(f"unsupported build proof: {path.relative_to(self.root)}")
        for key in ("sources", "assets"):
            self.inventory(value.get(key), self.root)
        tools = value.get("toolchains")
        if not isinstance(tools, dict):
            raise ValueError("missing build tool provenance")
        self.inventory(tools.get("files"), self.root)
        self.inventory(value.get("artifact_inventory"), path.parent / "products")
        if schema == 5:
            info = value.get("rust_build_info")
            if not isinstance(info, dict) or not isinstance(info.get("variants"), dict):
                raise ValueError("missing Rust desktop build inventories")
            keys = info.get("targets")
            if (not isinstance(keys, list) or not keys or any(key not in _DESKTOP_LANES for key in keys)
                    or len(set(keys)) != len(keys) or set(keys) != set(info["variants"])):
                raise ValueError("invalid Rust desktop build inventory scope")
            _valid_fact(info.get("native_manifest"))
            for key in keys:
                variant = info["variants"][key]
                if not isinstance(variant, dict):
                    raise ValueError("invalid Rust desktop build inventory")
                _valid_fact(variant.get("native_receipt"))
                self.inventory(variant.get("tools"), self.root)
        if schema == 2:
            self.inventory(value.get("build_snapshot"), path.parent / "snapshot")
        elif "build_snapshot" in value:
            raise ValueError(f"unexpected build snapshot: {path.relative_to(self.root)}")
        config = value.get("execution_config", {})
        if not isinstance(config, dict):
            raise ValueError("invalid execution configuration")
        if "cargo_config" in config:
            self.inventory(config["cargo_config"], self.root)

    def native(self, path, required=False):
        value = self.document(path, required, kind="native")
        if value is None:
            return
        scope = value.get("target_scope")
        schema = value.get("schema_version")
        if (type(schema) is not int or schema not in (2, 3)
                or (schema == 3 and not isinstance(value.get("library_version"), str))
                or not isinstance(scope, list) or not scope
                or any(not isinstance(key, str) or key not in _LANES[1:] + ("ios",) for key in scope)
                or len(set(scope)) != len(scope)):
            raise ValueError("malformed native manifest")
        if (not isinstance(value.get("artifacts"), dict) or not isinstance(value.get("products", {}), dict)
                or set(value["artifacts"]) != set(scope) - {"ios"}
                or set(value.get("products", {})) != ({"ios"} if "ios" in scope else set())):
            raise ValueError("native manifest inventory differs from scope")
        if "documentation" in value:
            documentation = value["documentation"]
            if not isinstance(documentation, dict) or set(documentation) != {"README.md"}:
                raise ValueError("invalid native documentation inventory")
            self.inventory(documentation, path.parent)
        for group in ("artifacts", "products"):
            records = value.get(group, {})
            if not isinstance(records, dict):
                raise ValueError("invalid native product declarations")
            for key, entry in records.items():
                if not isinstance(entry, dict):
                    raise ValueError("invalid native product entry")
                if entry.get("receipt") != f"{key}/build.json":
                    raise ValueError("native receipt does not match its product")
                receipt = _declared(path.parent, entry.get("receipt"), absolute=False)
                self.protect(_declared(path.parent, entry.get("path"), absolute=False))
                self.receipt(receipt)

    def receipt(self, path, required=True):
        value = self.document(path, required=required, kind="receipt")
        if value is None:
            return
        schema = value.get("schema_version")
        if type(schema) is not int or schema not in (2, 3) or (schema == 3 and not isinstance(value.get("library_version"), str)):
            raise ValueError("unsupported native receipt")
        for key in ("sources", "assets", "tools"):
            self.inventory(value.get(key), self.root)
        self.inventory(value.get("inventory"), path.parent)
        records = value.get("tool_inventories")
        if not isinstance(records, dict):
            raise ValueError("invalid native tool inventories")
        for inventory in records.values():
            self.inventory(inventory, self.root)
        origins = value.get("notice_sources", {})
        if not isinstance(origins, dict):
            raise ValueError("invalid native notice inventories")
        for origin in origins.values():
            if not isinstance(origin, dict):
                raise ValueError("invalid native notice origin")
            _valid_fact({key: origin[key] for key in ("sha256", "size")})
            self.protect(_declared(self.root, origin.get("producer_path")))

    def provisioning(self, path):
        value = self.document(path, kind="provisioning")
        if value is None:
            return
        if type(value.get("schema_version")) is not int or value["schema_version"] != 1:
            raise ValueError("unsupported provisioning inventory")
        self.inventory(value.get("files"), self.root)
        targets = value.get("targets", {})
        if not isinstance(targets, dict):
            raise ValueError("invalid provisioned target inventories")
        for records in targets.values():
            self.inventory(records, self.root)
        notices = value.get("notices", [])
        if not isinstance(notices, list):
            raise ValueError("invalid provisioning notices")
        for name in notices:
            self.protect(_declared(self.root, name))
        for key in ("archives", "rust_archives"):
            groups = value.get(key, {})
            if not isinstance(groups, dict):
                raise ValueError("invalid acquisition inventories")
            if key == "rust_archives":
                if any(not isinstance(group, dict) for group in groups.values()):
                    raise ValueError("invalid Rust acquisition inventory")
                groups = {f"{channel}/{name}": record for channel, group in groups.items() for name, record in group.items()}
            for name, record in groups.items():
                _valid_fact(record, acquisition=True, manifest=key == "rust_archives" and name.endswith("/manifest"))
                self.protect(_declared(self.root, record.get("path")))
        if "darwin_declarations" in value:
            self.inventory(value["darwin_declarations"], self.root)
        packaging = value.get("packaging_source")
        if packaging is not None:
            if not isinstance(packaging, dict):
                raise ValueError("invalid packaging provenance")
            self.inventory(packaging.get("notices"), self.root)
        setup = value.get("ndk_setup")
        if setup is not None:
            if not isinstance(setup, dict):
                raise ValueError("invalid NDK provisioning record")
            self.protect(_declared(self.root, setup.get("installation")))
            agreement = setup.get("agreement")
            if not isinstance(agreement, dict):
                raise ValueError("invalid NDK agreement record")
            for key in ("acceptance_file", "metadata_file"):
                if agreement.get(key) is not None:
                    self.protect(_declared(self.root, agreement[key]))


def _generations(root, ancestors):
    directory = root / "build/releases"
    value = _guard(root, directory, ancestors)
    if value is None:
        return []
    if not stat.S_ISDIR(value.st_mode):
        raise ValueError("release parent is not a directory: build/releases")
    result = []
    for name in _children(root, directory, ancestors):
        member = directory / name
        value = _guard(root, member, ancestors)
        if value is None or not stat.S_ISDIR(value.st_mode):
            raise ValueError(f"invalid release generation: {member.relative_to(root)}")
        result.append(member)
    return result


def _candidates(root, generations, ancestors):
    result = {root / name: False for name in ("target", "src/java/target", "tools/consumers/java/target",
                                             ".tools/pip/cache/http-v2", ".tools/npm/cache/_cacache")}
    for release in generations:
        # Only recognized compiler caches of an allocated release are disposable.
        # Retain both layouts' other work, logs, snapshots and rollback evidence.
        for work in (release / "work", root / "build/work" / release.name):
            for lane in (*_LANES, *(f"rust/{key}" for key in _DESKTOP_LANES)):
                for name in ("cargo", "zig-cache", "zigbuild-cache"):
                    result[work / lane / name] = False
            for lane in ("serial", "threads"):
                result[work / "wasm" / lane / "cargo"] = False
        private = root / "build/work" / release.name
        for relative in ("java/maven/src/java", "java/maven/tools/consumers/java", "android/maven/src/java"):
            result[private / relative] = False

    def bytecode(directory):
        value = _guard(root, directory, ancestors)
        if value is None:
            return
        if not stat.S_ISDIR(value.st_mode):
            raise ValueError(f"source tree is not a directory: {directory.relative_to(root)}")
        names = _children(root, directory, ancestors)
        if ".git" in names:
            return  # A nested checkout is not this checkout's maintained source.
        for name in names:
            member = directory / name
            if name == "__pycache__" or member.suffix in (".pyc", ".pyo"):
                result[member] = True
                continue
            if name.startswith(".") or name in _EXCLUDED or name.endswith((".egg-info", ".dist-info")):
                continue
            value = member.lstat()
            if stat.S_ISDIR(value.st_mode):
                bytecode(member)
            # Unrelated source symlinks are never traversed.

    for name in _BYTECODE_TREES:
        bytecode(root / name)
    return sorted(result.items(), key=lambda item: item[0].relative_to(root).as_posix())


def _remove(root, candidate, bytecode, records, ancestors, removed):
    if _snapshot(root, candidate, bytecode, ancestors) != records:
        raise ValueError(f"candidate changed since preflight: {candidate.relative_to(root)}")
    remaining = {}
    for path, record in records.items():
        if record["type"] == "directories":
            remaining[path] = set()
    for path in records:
        if path.parent in remaining:
            remaining[path.parent].add(path.name)

    def remove(path, record):
        with _parent(root, path, ancestors) as (parent, name):
            if path.parent in remaining and set(_children(root, path.parent, ancestors)) != remaining[path.parent]:
                raise ValueError(f"directory membership changed: {path.parent.relative_to(root)}")
            current = _fact(root, path, ancestors)
            if record["type"] == "directories":
                # Own unlinks change directory size/timestamps; identity and mode
                # must remain sealed, and rmdir never consumes a new child.
                if current["type"] != "directories" or current["identity"][:3] != record["identity"][:3]:
                    raise ValueError(f"directory replaced: {path.relative_to(root)}")
                if _children(root, path, ancestors):
                    raise ValueError(f"new directory entry: {path.relative_to(root)}")
                os.rmdir(name, **_kwargs(parent))
            else:
                if current != record:
                    raise ValueError(f"sealed leaf changed: {path.relative_to(root)}")
                os.unlink(name, **_kwargs(parent))
            removed[record["type"]] += 1
            if record["type"] == "files":
                removed["logical_bytes"] += record["size"]
            if path.parent in remaining:
                remaining[path.parent].remove(path.name)

    for path, record in sorted(records.items()):
        if record["type"] != "directories":
            remove(path, record)
    for path in sorted(remaining, key=lambda path: (-len(path.parts), path.as_posix())):
        remove(path, records[path])


def clean(root: Path, *, dry_run=False) -> dict:
    """Preflight the complete bounded batch, then remove only its sealed entries.

    Counts include candidate directories themselves. Logical bytes count regular
    files, not symlink targets or a promise of physical space reclamation.
    """
    report = {"dry_run": bool(dry_run), "roots": [], "already_absent": [], "planned": _counts(), "removed": _counts()}
    try:
        root = _root(root)
        ancestors = {}
        if dry_run:
            _preview_lock(root, ancestors)
        with nullcontext() if dry_run else build_lock(root, "clean"):
            generations = _generations(root, ancestors)
            candidates = _candidates(root, generations, ancestors)
            present = []
            for candidate, bytecode in candidates:
                relative = candidate.relative_to(root).as_posix()
                value = _guard(root, candidate, ancestors)
                if value is None:
                    report["already_absent"].append(relative)
                else:
                    directory = not bytecode or candidate.name == "__pycache__"
                    if directory and not stat.S_ISDIR(value.st_mode):
                        raise ValueError(f"candidate is not a directory: {relative}")
                    if bytecode and not directory and not stat.S_ISREG(value.st_mode):
                        raise ValueError(f"bytecode leaf is not a regular file: {relative}")
                    report["roots"].append(relative)
                    present.append((candidate, bytecode))
            fingerprints = _protected_inventories(root, generations, present, ancestors)
            sealed = []
            for candidate, bytecode in present:
                records = _snapshot(root, candidate, bytecode, ancestors)
                sealed.append((candidate, bytecode, records))
                for record in records.values():
                    report["planned"][record["type"]] += 1
                    if record["type"] == "files":
                        report["planned"]["logical_bytes"] += record["size"]
            if not dry_run:
                for path, fingerprint in fingerprints.items():
                    if _fact(root, path, ancestors) != fingerprint:
                        raise ValueError(f"required metadata changed since preflight: {path.relative_to(root)}")
                for candidate, bytecode, records in sealed:
                    _remove(root, candidate, bytecode, records, ancestors, report["removed"])
        return report
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, AttributeError) as error:
        if isinstance(error, CleanError):
            raise
        report["error"] = str(error)
        raise CleanError(str(error), report) from error


def _preview_lock(root, ancestors):
    lock = root / _LOCK
    if _guard(root, lock.parent, ancestors) is not None:
        with _parent(root, lock, ancestors) as (parent, name):
            try:
                os.stat(name, follow_symlinks=False, **_kwargs(parent))
            except FileNotFoundError:
                return
            raise RuntimeError(f"another build or clean owns {_LOCK}")


def _purge_mounts(root):
    # st_dev catches filesystem changes, but Linux bind mounts can share it.
    mounts = {}
    if sys.platform == "linux":
        outputs = (os.fsencode(root / "build"), os.fsencode(root / "dist"))
        with open("/proc/self/mountinfo", "rb") as source:
            for line in source:
                encoded = line.split(b" ", 5)[4]
                path = re.sub(rb"\\([0-7]{3})", lambda m: bytes((int(m[1], 8),)), encoded)
                if any(path == base or path.startswith(base + b"/") for base in outputs):
                    directory, name = os.path.split(os.fsdecode(path))
                    mounts.setdefault(directory, set()).add(name)
    return mounts


def _purge_directory(path, parent, expected, removed, mounts, uid, *, keep=False, skip=None):
    entry = None
    try:
        descriptor = os.open(path.name, _DIRECTORY, dir_fd=parent)
        try:
            value = os.fstat(descriptor)
            if not os.path.samestat(value, expected):
                raise ValueError(f"directory replaced: {path}")
            names = os.listdir(descriptor)
            if ".git" in names:
                raise ValueError(f"nested Git metadata: {path / '.git'}")
            mode = stat.S_IMODE(value.st_mode)
            writable = mode | stat.S_IWUSR | stat.S_IXUSR
            repair = not keep and value.st_uid == uid and mode != writable and bool(names)
            if repair:
                os.fchmod(descriptor, writable)
            try:
                mounted = mounts.get(os.fspath(path), ())
                for entry in names:
                    if entry == skip:
                        continue
                    child = os.stat(entry, dir_fd=descriptor, follow_symlinks=False)
                    if child.st_dev != value.st_dev or entry in mounted:
                        raise ValueError(f"filesystem boundary: {path / entry}")
                    if stat.S_ISDIR(child.st_mode):
                        _purge_directory(path / entry, descriptor, child, removed, mounts, uid)
                    elif stat.S_ISREG(child.st_mode) or stat.S_ISLNK(child.st_mode):
                        os.unlink(entry, dir_fd=descriptor)
                        if stat.S_ISREG(child.st_mode):
                            removed["files"] += 1
                            removed["logical_bytes"] += child.st_size
                        else:
                            removed["symlinks"] += 1
                    else:
                        raise ValueError(f"special file: {path / entry}")
                entry = None
                if not os.path.samestat(value, os.stat(path.name, dir_fd=parent, follow_symlinks=False)):
                    raise ValueError(f"directory replaced: {path}")
                if keep:
                    if any(name != skip for name in os.listdir(descriptor)):
                        raise ValueError(f"new directory entry: {path}")
                else:
                    os.rmdir(path.name, dir_fd=parent)
                    removed["directories"] += 1
            except BaseException as error:
                if repair:
                    try:
                        os.fchmod(descriptor, mode)
                    except OSError as restore_error:
                        location = path if entry is None else path / entry
                        raise RuntimeError(f"{location}: {error}; cannot restore mode of {path}: {restore_error}") from error
                raise
        finally:
            os.close(descriptor)
    except OSError as error:
        if error.filename is not None and os.path.isabs(error.filename):
            raise
        location = path if entry is None else path / entry
        raise OSError(error.errno, error.strerror, str(location)) from error


def clean_all(root: Path, *, dry_run=False) -> dict:
    """Validate only the output roots, then stream a locked purge unless previewing."""
    report = {"dry_run": bool(dry_run), "roots": [], "already_absent": [], "planned": None, "removed": _counts()}
    try:
        root = _root(root)
        lock = root / _LOCK
        mounts = _purge_mounts(root)
        root_mounts = mounts.get(os.fspath(root), ())
        if lock.parent.name in root_mounts:
            raise ValueError(f"filesystem boundary: {lock.parent}")
        ancestors = {}
        if dry_run:
            _preview_lock(root, ancestors)
        elif not (_RELATIVE_IO and os.listdir in os.supports_fd and hasattr(os, "O_NOFOLLOW")
                  and hasattr(os, "fchmod") and hasattr(os, "geteuid")):
            raise RuntimeError("clean-all requires descriptor-relative filesystem operations")
        with nullcontext() if dry_run else build_lock(root, "clean-all"):
            present = []
            for name in ("build", "dist"):
                path = root / name
                if name in root_mounts:
                    raise ValueError(f"filesystem boundary: {path}")
                value = _guard(root, path, ancestors)
                if value is None:
                    report["already_absent"].append(name)
                elif not stat.S_ISDIR(value.st_mode):
                    raise ValueError(f"purge root is not a directory: {path}")
                else:
                    report["roots"].append(name)
                    present.append((path, value))
            if not dry_run:
                uid = os.geteuid()
                with _parent(root, lock.parent, ancestors) as (parent, _):
                    for path, value in present:
                        skip = lock.name if path == lock.parent else None
                        _purge_directory(path, parent, value, report["removed"], mounts, uid, keep=True, skip=skip)
        return report
    except (OSError, ValueError, RuntimeError) as error:
        report["error"] = str(error)
        raise CleanError(str(error), report) from error


def _protected_inventories(root, generations, present, ancestors):
    inventories = _Inventories(root, ancestors)
    inventories.provisioning(root / ".tools/native/provisioned.json")
    provisioned = root / ".tools/native"
    if _guard(root, provisioned, ancestors) is not None:
        for name in _children(root, provisioned, ancestors):
            if re.fullmatch(r"provisioned-[0-9a-f]{64}\.json", name):
                inventories.provisioning(provisioned / name)
    inventories.publication(root / "dist/publication.json")
    inventories.native(root / "dist/native/native-manifest.json")
    for release in generations:
        inventories.publication(release / "publication.json")
        for target in _PROOF_TARGETS:
            inventories.proof(release / target / "build.json")
        inventories.native(release / "native/products/native/native-manifest.json")
    for directory in [root / "dist/native", *(release / "native/products/native" for release in generations)]:
        for key in _LANES[1:] + ("ios",):
            inventories.receipt(directory / key / "build.json", required=False)
    protected_names = sorted(member.as_posix() for member in inventories.protected)
    for candidate, _ in present:
        overlap = next((member for member in (candidate, *candidate.parents) if member in inventories.protected), None)
        prefix = candidate.as_posix() + "/"
        index = bisect_left(protected_names, prefix)
        if overlap is None and index < len(protected_names) and protected_names[index].startswith(prefix):
            overlap = Path(protected_names[index])
        if overlap is not None:
            raise ValueError(f"protected inventory overlap: {candidate.relative_to(root)} and {overlap.relative_to(root)}")
    return inventories.fingerprints
