# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Stream container deliveries and install one verified selection in the checkout."""
from __future__ import annotations

from collections.abc import Mapping
from contextlib import contextmanager, nullcontext
import csv
from functools import partial
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import unicodedata
import uuid

from build_clean import build_lock
from native_tools import DESKTOP_PLATFORMS, JNI_PLATFORMS
import release_packages
import sdk_contract
import sdk_delivery
from release_version import check_versions, validate_version
import rust_build_proof as proof
from test_support import TEST_RESULTS_HTML, read_json

ALL_SCOPE = ("rust", "native", "java", "android", "wasm", "python", "flutter")
_ARCHES = {"x86_64": "amd64", "arm64": "arm64"}
_RUST_TARGETS = {"linux-x86_64": "x86_64-unknown-linux-gnu", "linux-arm64": "aarch64-unknown-linux-gnu"}
_CHUNK = 1024 * 1024
_MAGIC = b"\x28\xb5\x2f\xfd"
_LOCK = ".rust-first-build.lock"
_PUBLICATION = "publication.json"
_TESTS = "tests"
_ATTEMPT = "attempt.json"
_RECEIPT = "build/container-build.json"


def raw_archive_name(version):
    return f"barry-distribution-raw-{validate_version(version)}.tar.zst"


def _zstd_backend():
    try:
        from compression import zstd
    except ImportError:
        command = shutil.which("zstd")
        if command is None:
            raise RuntimeError("Container delivery requires Python 3.14 Zstandard support or zstd on PATH") from None
        return None, command
    return zstd, None


@contextmanager
def zstd_writer(destination):
    zstd, command = _zstd_backend()
    with destination.open("xb") as raw:
        if zstd is not None:
            with zstd.ZstdFile(raw, "wb", level=3) as stream:
                yield stream
        else:
            with subprocess.Popen([command, "-q", "-3", "-c"], stdin=subprocess.PIPE, stdout=raw) as child:
                try:
                    with child.stdin as stream:
                        yield stream
                except BaseException:
                    child.kill()
                    raise
                if child.wait() != 0:
                    raise RuntimeError("zstd failed to compress the Docker delivery")


def _open_download(path, *, dir_fd=None):
    def nofollow(name, flags):
        return os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)

    stream = open(path, "rb", opener=nofollow)
    if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
        stream.close()
        raise ValueError("Docker download is not a regular file")
    return stream


@contextmanager
def zstd_reader(source):
    zstd, command = _zstd_backend()
    with _open_download(source) as raw:
        if os.pread(raw.fileno(), len(_MAGIC), 0) != _MAGIC:
            raise ValueError("not a Zstandard stream")
        if zstd is not None:
            try:
                with zstd.ZstdFile(raw, "rb") as stream:
                    yield stream
                    while stream.read(_CHUNK):
                        pass
            except zstd.ZstdError as error:
                raise ValueError("zstd failed to decompress the Docker delivery") from error
        else:
            with subprocess.Popen([command, "-q", "-d", "-c"], stdin=raw, stdout=subprocess.PIPE) as child:
                try:
                    with child.stdout as stream:
                        yield stream
                        while stream.read(_CHUNK):
                            pass
                except BaseException:
                    child.kill()
                    raise
                if child.wait() != 0:
                    raise ValueError("zstd failed to decompress the Docker delivery")


def write_archive(destination, base, paths, *, generated: Mapping[str, bytes | None] | None = None,
                  archive_names: Mapping[Path, str] | None = None, executable: frozenset[str] = frozenset()):
    from native_build import write_archive_members

    names = set()

    def register(name):
        alias = _alias(_name(name))
        if alias in names:
            raise ValueError(f"duplicate or case-alias archive member: {name}")
        names.add(alias)

    def portable_paths():
        for path in paths:
            name = path.relative_to(base).as_posix()
            register(name if archive_names is None else archive_names.get(path, name))
            yield path

    with zstd_writer(destination) as compressed, tarfile.open(
            fileobj=compressed, mode="w|", format=tarfile.PAX_FORMAT) as archive:
        for name, body in sorted((generated or {}).items()):
            register(name)
            info = tarfile.TarInfo(name)
            if body is None:
                info.mode, info.type = 0o755, tarfile.DIRTYPE
                archive.addfile(info)
            else:
                info.mode, info.size = (0o755 if name in executable else 0o644), len(body)
                archive.addfile(info, io.BytesIO(body))
        write_archive_members(archive, base, portable_paths(), preserve_modes=True,
                              store_hardlinks=False, archive_names=archive_names)


def write_package_archive(destination: Path, dist: Path, package: sdk_delivery.Package) -> None:
    """Stream copied and relocated products alongside small generated SDK files."""
    generated = {package.root: None}
    executable = set()
    archive_names = {}
    for relative, body in package.entries.items():
        name = f"{package.root}/{relative}"
        if isinstance(body, Path):
            if body in archive_names:
                raise ValueError(f"duplicate SDK source: {body}")
            archive_names[body] = name
        else:
            generated[name] = body
            if body is not None and package.records[relative][1] == 0o755:
                executable.add(name)
    write_archive(destination, dist, archive_names, generated=generated, archive_names=archive_names,
                  executable=frozenset(executable))
    if _read_archive(destination) != package.archive_records():
        raise ValueError(f"SDK changed during export: {destination.name}")


def _name(value):
    if not proof.confined_posix(value) or any(part.casefold() == ".git" for part in value.split("/")):
        raise ValueError(f"unsafe or noncanonical Docker archive path: {value!r}")
    return value


def _alias(name):
    return unicodedata.normalize("NFD", name).casefold()


class _EndOfTar(Exception):
    pass


class _Member(tarfile.TarInfo):
    @classmethod
    def fromtarfile(cls, archive):
        try:
            return super().fromtarfile(archive)
        except tarfile.EOFHeaderError:
            raise _EndOfTar from None

    def _proc_member(self, archive):
        # Only the producer's local PAX extensions are needed. Bound their
        # allocation before tarfile reads them and reject other extensions.
        if self.type == tarfile.XHDTYPE:
            if not 0 < self.size <= 64 * 1024:
                raise ValueError("oversized PAX header")
        elif self.type not in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE):
            raise ValueError("unsupported tar member type (including links and sparse files)")
        return super()._proc_member(archive)

    def _proc_gnusparse_10(self, *_):
        raise ValueError("sparse tar member")


def _read_archive(source, destination=None):
    records, aliases, directories = {}, set(), []
    try:
        with zstd_reader(source) as compressed, tarfile.open(
                fileobj=compressed, mode="r|", tarinfo=_Member) as archive:
            while True:
                try:
                    member = archive.next()
                except _EndOfTar:
                    break
                if member is None:
                    raise ValueError("missing or invalid tar end marker")
                name = _name(member.name)
                alias = _alias(name)
                if alias in aliases:
                    raise ValueError(f"duplicate or case-alias archive member: {name}")
                aliases.add(alias)
                mode = member.mode
                if mode < 0 or mode & ~0o777 or member.issparse() or member.size < 0:
                    raise ValueError(f"invalid mode or sparse tar member: {name}")
                path = None if destination is None else destination / name
                if member.isreg():
                    digest = hashlib.sha256()
                    with archive.extractfile(member) as stream:
                        if path is not None:
                            path.parent.mkdir(parents=True, exist_ok=True)
                            with path.open("xb") as target:
                                while chunk := stream.read(_CHUNK):
                                    digest.update(chunk)
                                    target.write(chunk)
                            path.chmod(mode)
                        else:
                            while chunk := stream.read(_CHUNK):
                                digest.update(chunk)
                    records[name] = ("file", mode, member.size, digest.hexdigest())
                elif member.isdir() and member.size == 0:
                    if path is not None:
                        path.mkdir(parents=True, exist_ok=True)
                        directories.append((path, mode))
                    records[name] = ("dir", mode)
                else:
                    raise ValueError(f"invalid tar member type or size: {name}")
            # tarfile stops at the first zero header. Check the rest through the
            # stream adapter as it can already hold decompressed padding.
            stream = archive.fileobj
            if stream.read(tarfile.BLOCKSIZE) != bytes(tarfile.BLOCKSIZE):
                raise ValueError("incomplete tar end marker")
            padding = 0
            while chunk := stream.read(_CHUNK):
                if chunk.count(0) != len(chunk):
                    raise ValueError("unexpected data after the tar end marker")
                padding += len(chunk)
            if padding % tarfile.BLOCKSIZE:
                raise ValueError("incomplete tar padding")
        for name in records:
            parent = name.rpartition("/")[0]
            if parent and records.get(parent, (None,))[0] != "dir":
                raise ValueError(f"archive member nested under a missing or non-directory parent: {name}")
        if directories:
            for path, mode in sorted(directories, key=lambda row: len(row[0].parts), reverse=True):
                path.chmod(mode)
        return records
    except (ValueError, OSError, EOFError, tarfile.TarError, _EndOfTar) as error:
        raise ValueError(f"invalid Docker archive {source.name}: {error}") from error


def _selection_closure(stage, records, *, version, host, suites, attempt_sha256):
    files = set()
    directories = {"dist", "build", "build/releases"}
    product_roots = set()

    def metadata_file(name):
        if records.get(name, (None,))[0] != "file":
            raise ValueError(f"missing regular raw metadata: {name}")
        files.add(name)

    def document(name):
        if records.get(name, (None,))[0] != "file":
            raise ValueError(f"missing regular raw receipt: {name}")
        files.add(name)
        value = read_json(stage / name)
        if not isinstance(value, dict):
            raise ValueError(f"invalid raw receipt: {name}")
        return value

    def leaves(base, inventory):
        if not isinstance(inventory, dict):
            raise ValueError(f"missing raw inventory: {base}")
        product_roots.add(base)
        files.update(f"{base}/{_name(name)}" for name in inventory)

    publication = document(f"dist/{_PUBLICATION}")
    if publication.get("target_scope") != list(ALL_SCOPE) or publication.get("library_version") != version:
        raise ValueError("raw publication is not the complete all scope at the checkout version")
    receipt = document(_RECEIPT)
    if (set(receipt) != {"schema_version", "host", "publication_sha256", "suites", "attempt_sha256",
                         "qualification", "flutter_obligations"}
            or type(receipt["schema_version"]) is not int or receipt["schema_version"] != 3
            or receipt["host"] != host or receipt["qualification"] is not False
            or receipt["suites"] != list(suites) or receipt["attempt_sha256"] != attempt_sha256
            or receipt["publication_sha256"] != records[f"dist/{_PUBLICATION}"][3]):
        raise ValueError("raw receipt producer, test state or publication fingerprint differs")

    paths = publication.get("proofs")
    if not isinstance(paths, list) or not paths or len(set(_name(path) for path in paths)) != len(paths):
        raise ValueError("raw publication requires unique exact proofs")
    generation = proof.selected_generation([stage / path for path in paths], stage)
    prefix = generation.relative_to(stage).as_posix()
    targets = (set(ALL_SCOPE) - {"native"}) | {"wasm-threads"}
    native = f"{prefix}/native/products/native"
    if set(paths) != {f"{native}/native-manifest.json", *(f"{prefix}/{key}/build.json" for key in targets)}:
        raise ValueError("raw publication proof layout differs from the full build")
    for name in ("README.md", "LICENSE"):
        metadata_file(f"{prefix}/{name}")
    document(f"{prefix}/{_PUBLICATION}")
    if records[f"{prefix}/{_PUBLICATION}"][2:] != records[f"dist/{_PUBLICATION}"][2:]:
        raise ValueError("generation publication differs from the selected distribution")

    manifest = document(f"{native}/native-manifest.json")
    scope = [*JNI_PLATFORMS, "ios"]
    if manifest.get("target_scope") != scope:
        raise ValueError("raw native proof does not select all eight platforms and iOS")
    files.add(f"{native}/README.md")
    for key in scope:
        lane = f"{native}/{key}"
        leaves(lane, document(f"{lane}/build.json").get("inventory"))

    documents = {key: document(f"{prefix}/{key}/build.json") for key in targets}
    inventories = {key: value.get("artifact_inventory") for key, value in documents.items()}
    if any(not isinstance(value, dict) for value in inventories.values()):
        raise ValueError("raw proof is missing an artifact inventory")
    rust = documents["rust"]
    rust_info = rust.get("rust_build_info")
    roles = proof.artifact_roles("rust", version=version, rust_keys=DESKTOP_PLATFORMS)
    if (type(rust.get("schema_version")) is not int or rust["schema_version"] != 5
            or not isinstance(rust_info, dict) or rust_info.get("producer") != _RUST_TARGETS[host]
            or rust_info.get("scope") != "desktop" or rust_info.get("targets") != list(DESKTOP_PLATFORMS)
            or rust.get("artifacts") != roles):
        raise ValueError("raw Rust proof does not select all six exact desktop variants from the Docker producer")

    def regular_fact(name, *, mode=None):
        member = records.get(name, (None,))
        if member[0] != "file" or (mode is not None and mode != member[1]):
            raise ValueError(f"missing regular Rust archive role or incorrect mode: {name}")
        return {"sha256": member[3], "size": member[2]}

    variants = rust_info.get("variants")
    if (not isinstance(variants, dict) or set(variants) != set(DESKTOP_PLATFORMS)
            or rust_info.get("native_manifest") != regular_fact(f"{native}/native-manifest.json")
            or any(not isinstance(variants[key], dict) or variants[key].get("native_receipt") !=
                   regular_fact(f"{native}/{key}/build.json") for key in DESKTOP_PLATFORMS)):
        raise ValueError("raw Rust native provenance differs from its selected sibling")
    rust_inventory = inventories["rust"]
    if {name for name in rust_inventory if not name.startswith("notices/")} != {
            *roles.values(), "LICENSE", "README.md"} or not any(name.startswith("notices/") for name in rust_inventory):
        raise ValueError("raw Rust product contains unexpected or missing variant members")
    for role, relative in roles.items():
        mode = 0o644 if role == "rust_source_crate" else proof.rust_variant_mode(role.partition("/")[2])
        for base in (f"{prefix}/rust/products", "dist/rust"):
            if proof.canonical(regular_fact(f"{base}/{relative}", mode=mode)) != proof.canonical(rust_inventory[relative]):
                raise ValueError(f"raw Rust role bytes differ from the receipt: {relative}")
    wasm = inventories["wasm"] | inventories["wasm-threads"]
    for key, inventory in inventories.items():
        leaves(f"{prefix}/{key}/products", wasm if key in ("wasm", "wasm-threads") else inventory)

    products = publication.get("products")
    if not isinstance(products, list):
        raise ValueError("raw publication requires a product inventory")
    metadata = {"dist/README.md", "dist/LICENSE"}
    expected = {*metadata, *(f"dist/{key}" for key in ALL_SCOPE)}
    for row in products:
        canonical = row.get("canonical") if isinstance(row, dict) else None
        if not isinstance(canonical, str) or canonical not in expected:
            raise ValueError("extra or duplicate raw distribution product")
        expected.remove(canonical)
        if canonical in metadata:
            metadata_file(canonical)
        else:
            leaves(canonical, row.get("files"))
    if expected:
        raise ValueError("raw publication is missing distribution products")

    for name in files | product_roots:
        directories.update(str(parent) for parent in PurePosixPath(name).parents if parent.parts)
    required_dirs = directories | product_roots
    rust_roots = (f"{prefix}/rust/products", "dist/rust")
    found_files, found_dirs = set(), set()
    for name, record in records.items():
        proof.check_product_name(name)
        if record[0] == "dir":
            found_dirs.add(name)
            if name not in required_dirs and any(name.startswith(base + "/") for base in rust_roots):
                raise ValueError(f"unexpected raw Rust archive directory: {name}")
            # Receipts inventory product leaves, not empty product directories.
            if name in required_dirs or any(name.startswith(base + "/") for base in product_roots):
                continue
        else:
            found_files.add(name)
            if name in files:
                continue
        raise ValueError(f"unexpected raw archive member: {name}")
    if files != found_files or not required_dirs <= found_dirs:
        raise ValueError("raw archive is missing declared members")
    return generation, receipt["flutter_obligations"]


def _mount_points():
    # ismount misses same-device Linux bind mounts. mountinfo identifies each
    # mounted path, including file bind mounts, without traversing it.
    if sys.platform != "linux":
        return set()
    with open("/proc/self/mountinfo", encoding=sys.getfilesystemencoding(), errors="surrogateescape") as stream:
        return {Path(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), line.split()[4])) for line in stream}


def _guard_directory(path, device, mounts):
    try:
        mode = path.lstat()
    except FileNotFoundError:
        return
    if not stat.S_ISDIR(mode.st_mode) or mode.st_dev != device or path in mounts or os.path.ismount(path):
        raise ValueError(f"Docker installation requires a real same-filesystem directory: {path}")
    return mode


def _tests_root(dist, device, mounts):
    parent = _guard_directory(dist, device, mounts)
    tests = dist / _TESTS
    if parent is not None and any(path.name != _TESTS and _alias(path.name) == _TESTS for path in dist.iterdir()):
        raise ValueError(f"noncanonical alias of the Docker test history: {tests}")
    _guard_directory(tests, device, mounts)
    return tests


@contextmanager
def _append_target(dist, run_id, device):
    tests = _tests_root(dist, device, _mount_points())
    target = tests / run_id
    created = False
    try:
        if tests.exists():
            alias = _alias(run_id)
            if os.path.lexists(target) or any(_alias(path.name) == alias for path in tests.iterdir()):
                raise ValueError(f"Docker test run already exists or has an alias: {target}")
        else:
            tests.mkdir()
            created = True
        yield target
    except BaseException as failure:
        if created and not os.path.lexists(target):
            try:
                tests.rmdir()
            except OSError as error:
                failure.add_note(f"could not remove empty Docker test history {tests}: {error}")
        raise


def _commit_directory(staged, target):
    # Reserve the name exclusively: POSIX rename can replace an empty directory.
    target.mkdir()
    try:
        staged.rename(target)
    except BaseException:
        if staged.exists():
            target.rmdir()
        raise


def check_docker_paths(root: Path):
    """Check canonical installation roots before opening the lock inside dist/."""
    if root != root.resolve(strict=True) or not root.is_dir():
        raise ValueError("Docker installation requires a canonical checkout directory")
    device, mounts = root.stat().st_dev, _mount_points()
    for name in ("dist", "build", "build/releases"):
        _guard_directory(root / name, device, mounts)
    _tests_root(root / "dist", device, mounts)


def _old_entries(dist, device):
    mounts = _mount_points()
    tests = _tests_root(dist, device, mounts)
    old = sorted((p for p in dist.iterdir() if p.name != _LOCK and p != tests),
                 key=lambda p: p.name != _PUBLICATION)
    pending = old.copy()
    readonly = []
    while pending:
        path = pending.pop()
        value = path.lstat()
        if (path.name.casefold() == ".git" or value.st_dev != device or path in mounts
                or (not stat.S_ISLNK(value.st_mode) and os.path.ismount(path))):
            raise ValueError(f"protected entry in the previous distribution: {path}")
        if stat.S_ISDIR(value.st_mode):
            if value.st_mode & stat.S_IRWXU != stat.S_IRWXU:
                readonly.append((path.relative_to(dist), stat.S_IMODE(value.st_mode)))
            pending.extend(path.iterdir())
        elif not (stat.S_ISREG(value.st_mode) or stat.S_ISLNK(value.st_mode)):
            raise ValueError(f"special file in the previous distribution: {path}")
    return old, readonly


def _snapshot(value):
    return (value.st_dev, value.st_ino, value.st_mode, value.st_size, value.st_mtime_ns, value.st_ctime_ns)


@contextmanager
def _delivery_directory(path, device, mounts, *, parent=None):
    value = _guard_directory(path, device, mounts)
    if value is None:
        raise ValueError(f"Docker delivery directory is missing: {path}")
    name = path if parent is None else path.name
    descriptor = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        before = _snapshot(value)
        if _snapshot(os.fstat(descriptor)) != before:
            raise ValueError(f"Docker delivery directory changed before reading: {path}")
        yield descriptor
        if (_snapshot(os.fstat(descriptor)) != before
                or _snapshot(os.stat(name, dir_fd=parent, follow_symlinks=False)) != before):
            raise ValueError(f"Docker delivery directory changed while reading: {path}")
    finally:
        os.close(descriptor)


def _delivery_file(path, device, mounts, *, parent=None):
    value = (path.lstat() if parent is None else os.stat(path.name, dir_fd=parent, follow_symlinks=False))
    if not stat.S_ISREG(value.st_mode) or value.st_dev != device or path in mounts:
        raise ValueError(f"Docker delivery requires a regular same-filesystem file: {path}")
    return value


def _stage_download(path, destination, *, parent, device, mounts):
    # The committed file must not share an inode with mutable transport input.
    before = _snapshot(_delivery_file(path, device, mounts, parent=parent))
    with _open_download(path.name, dir_fd=parent) as source, destination.open("xb") as output:
        if _snapshot(os.fstat(source.fileno())) != before:
            raise ValueError(f"Docker delivery file changed before copying: {path}")
        shutil.copyfileobj(source, output, _CHUNK)
        if (_snapshot(os.fstat(source.fileno())) != before
                or _snapshot(_delivery_file(path, device, mounts, parent=parent)) != before):
            raise ValueError(f"Docker delivery file changed while copying: {path}")


def _copy_attempt_file(path, destination, *, parent, device, mounts):
    _stage_download(path, destination, parent=parent, device=device, mounts=mounts)
    return proof.facts(destination)


def _validate_suites(suites):
    from test import resolve_suite

    if type(suites) is not tuple:
        raise ValueError("Docker delivery requires a tuple of suite selectors")
    resolve_suite(suites)


def _stage_attempt(output, work, *, entries, device, mounts, host, version, suites):
    from container_test_reports import ATTEMPT_STATUS, CONTAINER_PUBLICATION, REPORT_MEMBERS, validate_native_report
    from generated_evidence import valid_duration
    from test import validate_run_id

    allowed_files = {_ATTEMPT, "runner.log", *REPORT_MEMBERS}
    allowed_dirs = {str(parent) for name in allowed_files for parent in PurePosixPath(name).parents if parent.parts}
    facts = {}

    def copy_reports(path, destination, parent, prefix=""):
        with _delivery_directory(path, device, mounts, parent=parent) as source:
            names = os.listdir(source)
            if not names:
                raise ValueError(f"empty Docker test delivery directory: {path}")
            destination.mkdir()
            for name in names:
                relative = f"{prefix}{name}"
                if relative in allowed_dirs:
                    copy_reports(path / name, destination / name, source, relative + "/")
                elif relative in allowed_files:
                    facts[relative] = _copy_attempt_file(path / name, destination / name, parent=source,
                                                         device=device, mounts=mounts)
                else:
                    raise ValueError(f"unexpected Docker test delivery member: {relative}")

    tests = output / _TESTS
    with _delivery_directory(output, device, mounts) as source:
        if set(os.listdir(source)) != entries:
            raise ValueError("Docker delivery changed before copying its test attempt")
        with _delivery_directory(tests, device, mounts, parent=source) as reports:
            names = os.listdir(reports)
            if len(names) != 1:
                raise ValueError("Docker delivery requires exactly one test run directory")
            run_id = validate_run_id(names[0])
            run = work / run_id
            copy_reports(tests / run_id, run, reports)

    if not {_ATTEMPT, "runner.log"} <= facts.keys():
        raise ValueError("Docker test delivery requires attempt.json and runner.log")
    attempt_sha256 = facts.pop(_ATTEMPT)["sha256"]
    attempt = read_json(run / _ATTEMPT)
    if type(attempt) is not dict or type(schema := attempt.get("schema_version")) is not int or schema not in (1, 2):
        raise ValueError("invalid Docker test attempt metadata")
    keys = {"schema_version", "run_id", "host", "library_version", "publication_sha256",
            "suites", "exit_code", "status", "qualification", "files"}
    if schema == 2:
        keys.add("elapsed_ms")
    if attempt.keys() != keys:
        raise ValueError("invalid Docker test attempt metadata")
    if schema == 2 and not valid_duration(attempt["elapsed_ms"]):
        raise ValueError("invalid Docker test attempt elapsed_ms")
    exit_code, publication_sha256 = attempt["exit_code"], attempt["publication_sha256"]
    if (attempt["run_id"] != run_id or attempt["host"] != host or attempt["library_version"] != version
            or attempt["suites"] != list(suites) or attempt["qualification"] is not False
            or type(exit_code) is not int or exit_code not in ATTEMPT_STATUS
            or attempt["status"] != ATTEMPT_STATUS[exit_code]
            or not isinstance(publication_sha256, str) or re.fullmatch(r"[0-9a-f]{64}", publication_sha256) is None):
        raise ValueError("Docker test attempt producer, version, request, verdict or publication fingerprint differs")
    if proof.canonical(attempt["files"]) != proof.canonical(facts):
        raise ValueError("Docker test attempt file inventory or fingerprints differ")
    report = validate_native_report(run, suites=suites, exit_code=exit_code,
                                    publication=CONTAINER_PUBLICATION, publication_sha256=publication_sha256)
    return run, report, attempt, attempt_sha256


def _verify_selection(root, stage, expected_host, *, serial):
    from functional_workers import process_capacity
    from test import ROOT as verifier_root, publication_products

    if root != verifier_root:
        raise ValueError("Docker delivery must use the target checkout's tools and publication verifier")
    selection = stage / "dist" / _PUBLICATION
    try:
        _, authenticated = publication_products(selection, selection_root=stage, workers=1 if serial else process_capacity())
    except (ValueError, OSError, RuntimeError) as error:
        raise ValueError("Docker publication failed verification against this checkout's sources, Cargo "
                         f"configuration or product proofs: {error}") from error
    if authenticated["rust"]["rust_build_info"]["producer"] != _RUST_TARGETS[expected_host]:
        raise ValueError("authenticated Rust producer disagrees with the Docker receipt")


def _replace_selection(root, stage, generation, packages, expected_host, *, run=None, serial=False):
    dist = root / "dist"
    destination = root / generation.relative_to(stage)
    if os.path.lexists(destination):
        raise ValueError(f"Docker generation already exists: {destination}")
    old, readonly = _old_entries(dist, root.stat().st_dev)
    staged = stage / "dist"
    selection = staged / _PUBLICATION
    _verify_selection(root, stage, expected_host, serial=serial)
    destination.parent.mkdir(exist_ok=True)
    new = [(generation, destination)]
    new.extend((path, dist / path.name) for path in staged.iterdir() if path != selection)
    new.append((packages, dist / packages.name))
    attempt_target = _append_target(dist, run.name, root.stat().st_dev) if run is not None else nullcontext()

    with attempt_target as target:
        if target is not None:
            new.append((run, target))
        backup = Path(tempfile.mkdtemp(prefix=".docker-rollback-", dir=root / "build"))

        def discard_backup():
            # Only committed-away directories may need writable permission bits.
            # Never chmod an old file or a symlink to make cleanup succeed.
            try:
                for relative, mode in readonly:
                    (backup / relative).chmod(mode | stat.S_IRWXU)
                shutil.rmtree(backup)
            except OSError as error:
                raise RuntimeError(f"Docker distribution installed, but could not discard displaced dist: {backup}") from error

        try:
            for path in old:
                path.rename(backup / path.name)
            for source, target in new:
                if source == run:
                    _commit_directory(source, target)
                else:
                    source.rename(target)
            selection.rename(dist / _PUBLICATION)
        except BaseException as failure:
            if not os.path.lexists(selection):
                # The commit rename may have completed just before interruption.
                discard_backup()
                raise
            try:
                for source, target in reversed(new):
                    if not os.path.lexists(source):
                        target.rename(source)
                for target in reversed(old):
                    saved = backup / target.name
                    if os.path.lexists(saved):
                        if os.path.lexists(target):
                            raise RuntimeError(f"restore destination is occupied: {target}")
                        saved.rename(target)
            except BaseException as restore_error:
                raise RuntimeError(f"could not restore previous dist; remaining backup: {backup}; "
                                   f"installation error: {failure}; restoration error: {restore_error}") from failure
            backup.rmdir()
            raise
        discard_backup()


def _validate_product_report(transported, run, report, attempt, *, engine, serial):
    from test_report import write_container_report

    # Reproduce the view from validated evidence before retaining any download.
    html = run / TEST_RESULTS_HTML
    write_container_report(html, run=run, report=report, attempt=attempt, engine=engine, serial=serial)
    if transported != proof.facts(html):
        raise ValueError("Docker package test report differs from the verified attempt")


def _stage_packages(output, packages, raw, *, entries, device, mounts, version, host, flutter_obligations,
                    attempt, suffix, work):
    tested = attempt is not None
    source_dir = output / "packages"
    names, overview, report = release_packages.asset_names(version, tested=tested)
    expected = release_packages.downloads(version, tested=tested)
    framework, sums = release_packages.companions(version)
    final_framework, final_sums = release_packages.companions(version, suffix)
    final_names, final_overview, final_report = release_packages.asset_names(version, tested=tested, suffix=suffix)
    dist = {name.removeprefix("dist/"): record for name, record in raw.items() if name.startswith("dist/")}
    members = release_packages.package_members(dist, version=version)
    products = work / "raw/dist"
    sdk_contract.verify(products, version)
    build = sdk_delivery.identity(version, host, dist[_PUBLICATION][3], attempt)

    with _delivery_directory(output, device, mounts) as root:
        if set(os.listdir(root)) != entries:
            raise ValueError("Docker delivery changed before copying its package set")
        with _delivery_directory(source_dir, device, mounts, parent=root) as source:
            if set(os.listdir(source)) != expected:
                raise ValueError("Docker package filenames do not match the selected version and tests")
            packages.mkdir()
            copy_options = {"parent": source, "device": device, "mounts": mounts}
            zip_path = packages / final_framework
            _stage_download(source_dir / framework, zip_path, **copy_options)
            incoming = {framework: zip_path}
            sizes = {}
            flutter_evidence = {}
            for key, name in names.items():
                target = packages / final_names[key]
                _stage_download(source_dir / name, target, **copy_options)
                incoming[name] = target
                package = sdk_delivery.assemble(products, key, members[key], build, raw=dist,
                                                flutter_evidence=flutter_evidence)
                if key == "ios":
                    sdk_delivery.verify_framework(zip_path, package)
                    sizes['zip'] = (zip_path.stat().st_size, package.expanded_bytes(framework=True))
                sizes[key] = (target.stat().st_size, package.expanded_bytes())
                if _read_archive(target) != package.archive_records():
                    raise ValueError(f"Docker package {name} differs from its raw distribution projection "
                                     "(paths, bytes, modes or README)")

            if proof.canonical(flutter_evidence) != proof.canonical(flutter_obligations):
                raise ValueError("raw Flutter obligation evidence differs from the selected inputs")
            transported = work / overview if suffix else packages / overview
            facts = _copy_attempt_file(source_dir / overview, transported, **copy_options)
            incoming[overview] = transported
            overview_inputs = dict(build=build, sizes=sizes, framework_sha256=proof.facts(zip_path)['sha256'])
            text = release_packages.render_distribution_readme(**overview_inputs).encode("utf-8")
            if facts != {"size": len(text), "sha256": hashlib.sha256(text).hexdigest()}:
                raise ValueError("Docker package overview differs from the verified download set")
            if suffix:
                text = release_packages.render_distribution_readme(**overview_inputs, suffix=suffix)
                (packages / final_overview).write_text(text, encoding="utf-8", newline="\n")
            report_facts = None
            if report is not None:
                incoming[report] = packages / final_report
                report_facts = _copy_attempt_file(source_dir / report, incoming[report], **copy_options)
            received = (work if suffix else packages) / sums
            _stage_download(source_dir / sums, received, **copy_options)
            if received.read_bytes() != release_packages.checksums(incoming):
                raise ValueError("Docker checksum list differs from verified downloads")
            if suffix:
                (packages / final_sums).write_bytes(release_packages.checksums(
                    {p.name: p for p in packages.iterdir()}))
            return report_facts


def _announce_attempt(target, exit_code, html_error):
    verdict = ("PASSED", "FAILED", "ERROR / INCOMPLETE")[exit_code]
    if html_error is None:
        print(f"Retained test attempt: {target}", flush=True)
        print(f"Tests: {verdict} (exit {exit_code}) | HTML: {target / TEST_RESULTS_HTML}", flush=True)
    else:
        print(f"HTML report unavailable: {html_error}", file=sys.stderr, flush=True)
        print(f"Tests: {verdict} (exit {exit_code}) | Evidence: {target}", flush=True)


def _snapshot_destination(root, output, suites):
    if not suites:
        raise ValueError("snapshot delivery requires a test suite")
    output = Path(os.path.abspath(output))
    output = output.parent.resolve(strict=True) / output.name
    if (output.is_relative_to(root) or not output.parent.is_dir() or os.path.lexists(output)):
        raise ValueError("--snapshot-output requires a nonexistent directory outside the checkout with an existing parent")
    return output


def _snapshot_suffix(run_id, exit_code, commit):
    timestamp = run_id[:8] + run_id[9:13]
    revision = f"-{commit[:7]}" if commit else ""
    failure = "-testsFailed" if exit_code == 1 else ""
    return f"-{timestamp}{revision}{failure}"


def _deliver_snapshot(snapshot, output, run, exit_code, *, packages=None, html_error=None):
    _commit_directory(snapshot, output)
    if packages is not None:
        print(f"Snapshot packages: {output / packages.name}", flush=True)
    _announce_attempt(output / _TESTS / run.name, exit_code, html_error)
    return exit_code


def install_docker_delivery(root: Path, output: Path, *, expected_host: str, suites: tuple[str, ...],
                            engine: str, serial=False, snapshot_output: Path | None = None,
                            snapshot_commit: str | None = None) -> int:
    """Verify a delivery before installing it or committing a detached snapshot."""
    _validate_suites(suites)
    if snapshot_output is not None:
        snapshot_output = _snapshot_destination(root, snapshot_output, suites)
    if engine not in ("docker", "podman"):
        raise ValueError("container delivery requires the invoking engine (docker or podman)")
    check_docker_paths(root)
    if expected_host not in _RUST_TARGETS:
        raise ValueError("Docker delivery requires a supported Linux producer")
    version = check_versions(root)
    raw_name = raw_archive_name(version)
    if output != output.resolve(strict=True):
        raise ValueError("Docker delivery output must be a real canonical directory")
    device, mounts = output.parent.stat().st_dev, _mount_points()
    products = {"packages", raw_name}
    with _delivery_directory(output, device, mounts) as source:
        entries = set(os.listdir(source))
        allowed = ({_TESTS}, products | {_TESTS}) if suites else (products,)
        if entries not in allowed:
            raise ValueError("Docker delivery members do not match the requested package and test layout")
        if raw_name in entries:
            _delivery_file(output / raw_name, device, mounts, parent=source)
    build = root / "build"
    build.mkdir(exist_ok=True)
    snapshot_stage = (tempfile.TemporaryDirectory(prefix=".barry-snapshot-", dir=snapshot_output.parent)
                      if snapshot_output is not None else nullcontext())
    with tempfile.TemporaryDirectory(prefix=".docker-install-", dir=build) as temporary, snapshot_stage as staged:
        work = Path(temporary)
        snapshot = Path(staged) / "snapshot" if staged is not None else None
        reports = work if snapshot is None else snapshot / _TESTS
        if snapshot is not None:
            reports.mkdir(parents=True)
        run, attempt_sha256 = None, None
        exit_code = 0
        if suites:
            run, report, attempt, attempt_sha256 = _stage_attempt(
                output, reports, entries=entries, device=device, mounts=mounts, host=expected_host,
                version=version, suites=suites)
            exit_code, publication_sha256 = attempt["exit_code"], attempt["publication_sha256"]
            has_packages = exit_code == 0 or (snapshot is not None and exit_code == 1)
            if has_packages != (entries == products | {_TESTS}):
                raise ValueError("Docker delivery packages do not match the test attempt verdict")
            if not has_packages:
                try:
                    from test_report import write_container_report

                    write_container_report(run / TEST_RESULTS_HTML, run=run, report=report, attempt=attempt,
                                           engine=engine, serial=serial)
                except Exception as error:
                    # A view failure cannot change the verdict or prevent evidence installation.
                    html_error = f"{type(error).__name__}: {error}"
                else:
                    html_error = None
                if snapshot is not None:
                    return _deliver_snapshot(snapshot, snapshot_output, run, exit_code, html_error=html_error)
                with _append_target(root / "dist", run.name, root.stat().st_dev) as target:
                    _commit_directory(run, target)
                _announce_attempt(target, exit_code, html_error)
                return exit_code
        stage = work / "raw"
        stage.mkdir()
        raw = _read_archive(output / raw_name, stage)
        selection = raw.get(f"dist/{_PUBLICATION}", (None,))
        if run is not None and (selection[0] != "file" or selection[3] != publication_sha256):
            raise ValueError("Docker test attempt and raw publication fingerprints differ")
        generation, obligations = _selection_closure(stage, raw, version=version, host=expected_host,
                                                     suites=suites, attempt_sha256=attempt_sha256)
        packages = (work if snapshot is None else snapshot) / "packages"
        suffix = "" if snapshot is None else _snapshot_suffix(run.name, exit_code, snapshot_commit)
        transported = _stage_packages(output, packages, raw, entries=entries, device=device, mounts=mounts,
                                      version=version, host=expected_host, attempt=attempt if run else None,
                                      suffix=suffix, work=work, flutter_obligations=obligations)
        if run is not None:
            _validate_product_report(transported, run, report, attempt, engine=engine, serial=serial)
        if snapshot is not None:
            _verify_selection(root, stage, expected_host, serial=serial)
            return _deliver_snapshot(snapshot, snapshot_output, run, exit_code, packages=packages)
        _replace_selection(root, stage, generation, packages, expected_host, run=run, serial=serial)
        installed_generation = root / generation.relative_to(stage)
    print(f"Installed {expected_host} distribution: {root / 'dist' / _PUBLICATION}\n"
          f"Package downloads: {root / 'dist' / packages.name}\n"
          f"Release proof: {installed_generation}")
    if run is not None:
        _announce_attempt(root / "dist" / _TESTS / run.name, 0, None)
    return 0


def _engine_run(executable, root, engine, args, *, action, capture=False, merge_stderr=False):
    try:
        return subprocess.run([executable, *args], cwd=root, check=True,
                              stdout=subprocess.PIPE if capture else None,
                              stderr=subprocess.STDOUT if merge_stderr else None, text=capture).stdout
    except (OSError, subprocess.CalledProcessError) as error:
        reason = f"exit {error.returncode}" if isinstance(error, subprocess.CalledProcessError) else error.strerror
        label = "Docker/Buildx" if engine == "docker" else "Podman"
        raise RuntimeError(f"{label} could not {action}: {reason}") from error


def _build_with_docker(run, architecture, output, *, suites, serial, snapshot):
    builder = f"barry-{uuid.uuid4().hex}"
    create = ["buildx", "create", "--name", builder, "--driver", "docker-container"]
    if suites:
        # The default 2 MiB clips long suites before the terminal verdict.
        create.extend(("--driver-opt", f"env.BUILDKIT_STEP_LOG_MAX_SIZE={64 * _CHUNK}"))
    build = ["buildx", "build", "--builder", builder, "--platform", f"linux/{architecture}"]
    if architecture == "arm64":
        create.extend(("--buildkitd-flags", "--allow-insecure-entitlement security.insecure"))
        build.extend(("--allow", "security.insecure"))
    spec = io.StringIO()
    csv.writer(spec).writerow(("type=local", f"dest={output}"))
    build.extend(("--target", "delivery", "--no-cache-filter",
                  ",".join(f"{stage}-{architecture}" for stage in ("provision", "build")),
                  "--progress=plain", "--build-arg", f"TEST_SUITES_JSON={json.dumps(suites, separators=(',', ':'))}"))
    if serial:
        build.extend(("--build-arg", "SERIAL_BUILD=1"))
    if snapshot:
        build.extend(("--build-arg", "CI_SNAPSHOT=1"))
    if os.environ.get("BARRY_CI_GOOGLE_MAVEN_MIRROR") == "1":
        build.extend(("--build-arg", "BARRY_CI_GOOGLE_MAVEN_MIRROR=1"))
    build.extend(("--output", spec.getvalue().removesuffix("\r\n"), "."))
    run(create, action="create the invocation builder")
    try:
        run(build, action="build the full Linux distribution", merge_stderr=True)
    finally:
        failure = sys.exc_info()[1]
        try:
            run(["buildx", "rm", builder], action=f"remove builder {builder}")
        except RuntimeError as error:
            if failure is None:
                raise
            print(error, file=sys.stderr)


def _build_with_podman(run, architecture, output, *, suites, serial, snapshot):
    # Buildah can build the shared base, but does not implement BuildKit's
    # RUN --security=insecure. Grant equivalent privilege only to ARM phases.
    invocation = f"barry-{uuid.uuid4().hex}"
    base, prepared = f"localhost/{invocation}:base", f"localhost/{invocation}:prepared"
    online, offline = f"{invocation}-provision", f"{invocation}-build"
    platform = f"linux/{architecture}"
    phase = ["run", "--pull=never"]
    if architecture == "arm64":
        phase += ["--privileged", "--user", "0:0"]
    command = ["python3.14", "tools/container_admin.py", "run", "--",
               ".venv/bin/python", "tools/container_build.py"]
    selection = ["--suites-json", json.dumps(suites, separators=(",", ":"))]
    try:
        run(["build", "--file", "Dockerfile", "--ignorefile", ".dockerignore", "--platform", platform,
             "--skip-unused-stages", "--force-rm", "--target", f"base-{architecture}", "--tag", base, "."],
            action="build the native container base")
        run([*phase, "--name", online, base, *command, "provision", *selection],
            action="provision the native container")
        run(["commit", online, prepared], action="save the provisioned container")
        run([*phase, "--name", offline, "--network=none",
             "--env", "CARGO_NET_OFFLINE=true", "--env", "PIP_NO_INDEX=1",
             "--env", "npm_config_offline=true", prepared, *command,
             "build-and-export", *selection, "--engine", "podman",
             *(("--serial",) if serial else ()), *(("--snapshot",) if snapshot else ()),
             "--output", "/out/result"],
            action="build and export the full Linux distribution offline")
        run(["cp", f"{offline}:/out/result", str(output)], action="copy the delivery to the checkout")
    finally:
        failure = sys.exc_info()[1]
        cleanup_error = None
        for args, action in (
            (["rm", "--force", "--ignore", offline, online], f"remove containers for {invocation}"),
            (["rmi", "--no-prune", "--ignore", prepared, base], f"remove images for {invocation}"),
        ):
            try:
                run(args, action=action)
            except RuntimeError as error:
                if failure is not None:
                    failure.add_note(str(error))
                elif cleanup_error is None:
                    cleanup_error = error
                else:
                    cleanup_error.add_note(str(error))
        if cleanup_error is not None:
            raise cleanup_error


def build_and_install(root: Path, *, engine: str, suites: tuple[str, ...], serial: bool,
                      snapshot_output: Path | None = None, snapshot_commit: str | None = None) -> int:
    """Build on the engine's native Linux worker and return the authenticated suite verdict."""
    _validate_suites(suites)
    if snapshot_output is not None:
        snapshot_output = _snapshot_destination(root, snapshot_output, suites)
    _zstd_backend()
    executable = shutil.which(engine)
    if executable is None:
        label = "Docker with Buildx" if engine == "docker" else "Podman"
        raise RuntimeError(f"{label} is required for --{engine}; {engine} is not on PATH")
    run = partial(_engine_run, executable, root, engine)
    check_docker_paths(root)
    check_versions(root)
    with build_lock(root, engine):
        if engine == "docker":
            result = run(["info", "--format", "{{.OSType}}/{{.Architecture}}"],
                         action="identify the active Docker daemon", capture=True)
            worker, build_delivery = "Docker daemon", _build_with_docker
        else:
            result = run(["info", "--format", "{{.Host.OS}}/{{.Host.Arch}}"],
                         action="identify the active Podman worker", capture=True)
            worker, build_delivery = "Podman worker", _build_with_podman
        system, _, machine = result.strip().partition("/")
        machine = proof.normalize_architecture(machine)
        if system != "linux" or machine not in _ARCHES:
            raise ValueError(f"--{engine} requires a native Linux amd64 or arm64 {worker}")
        build = root / "build"
        build.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=f".{engine}-delivery-", dir=build) as temporary:
            output = Path(temporary) / "output"
            build_delivery(run, _ARCHES[machine], output, suites=suites, serial=serial,
                           snapshot=snapshot_output is not None)
            return install_docker_delivery(root, output, expected_host=f"linux-{machine}", suites=suites,
                                           engine=engine, serial=serial, snapshot_output=snapshot_output,
                                           snapshot_commit=snapshot_commit)
