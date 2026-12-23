# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Pinned NDK discovery; acquisition is restricted to selected Android entrypoints."""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
import ctypes
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import stat
import tempfile
import urllib.request
import xml.etree.ElementTree as ET

VERSION = "27.2.12479018"
PACKAGE = "ndk;" + VERSION
REPOSITORY = "https://dl.google.com/android/repository/repository2-3.xml"
LICENSE_ID = "android-sdk-license"
RAW_SHA256 = "1f8729233617b193fd619213792ae16a41b95d2bbbf525dfe66998252ba68b16"
NORMALIZED_SHA256 = "aaf80cd0aee7e569ffa8a4be1b61189c0fefccf23068e38dfafe336289b8c723"
ACCEPTANCE = "24333f8a63b6825ea9c5514f83c2829b004d1fee"
TRIM_CHARACTERS = "".join(chr(value) for value in range(33))


def normalize_license(text):
    """Match SDK TrimStringAdapter, preserving deliberate blank-line breaks."""
    value = re.sub(r"(?<=\s)[ \t]*", "", text, flags=re.ASCII)
    value = re.sub(r"(?<!\n)\n(?!\n)", " ", value)
    return re.sub(r" +", " ", value).strip(TRIM_CHARACTERS)

def agreement(metadata):
    """Resolve only the pinned package's reference and authenticate official text."""
    try:
        root = ET.fromstring(metadata)
    except ET.ParseError as error:
        raise ValueError("malformed official NDK repository metadata") from error
    packages = [item for item in root if item.tag.rsplit("}", 1)[-1] == "remotePackage"
                and item.get("path") == PACKAGE]
    if len(packages) != 1:
        raise ValueError("official repository lacks an unambiguous pinned NDK package")
    references = [item.get("ref") for item in packages[0]
                  if item.tag.rsplit("}", 1)[-1] == "uses-license"]
    licenses = [item for item in root if item.tag.rsplit("}", 1)[-1] == "license"
                and item.get("id") == LICENSE_ID]
    if references != [LICENSE_ID] or len(licenses) != 1:
        raise ValueError("pinned NDK agreement reference is missing or unexpected")
    raw = licenses[0].text
    if not isinstance(raw, str) or hashlib.sha256(raw.encode()).hexdigest() != RAW_SHA256:
        raise ValueError("official NDK agreement text identity changed")
    normalized = normalize_license(raw).encode()
    if (hashlib.sha256(normalized).hexdigest() != NORMALIZED_SHA256
            or hashlib.sha1(normalized).hexdigest() != ACCEPTANCE):
        raise ValueError("SDK-normalized NDK agreement identity changed")
    return agreement_identity()


def agreement_identity():
    """Pinned official package/license facts, also usable with existing acceptance."""
    return {"repository": REPOSITORY, "package": PACKAGE, "license_id": LICENSE_ID,
            "raw_text_sha256": RAW_SHA256, "normalized_text_sha256": NORMALIZED_SHA256,
            "acceptance_sha1": ACCEPTANCE}


def host_tag():
    import platform
    return "darwin-x86_64" if platform.system() == "Darwin" else "linux-x86_64"


def validate(directory):
    """Check exact revision and both Android host drivers without executing them."""
    directory = Path(directory)
    properties = directory / "source.properties"
    if not properties.is_file() or not re.search(
            r"^Pkg\.Revision\s*=\s*" + re.escape(VERSION) + r"\s*$",
            properties.read_text(), re.MULTILINE):
        raise ValueError(f"NDK {VERSION} revision missing: {directory}")
    tools = directory / "toolchains/llvm/prebuilt" / host_tag()
    for triple in ("aarch64-linux-android", "x86_64-linux-android"):
        driver = tools / "bin" / (triple + "24-clang")
        if (not driver.is_file() or not os.access(driver, os.X_OK)
                or not driver.resolve().is_relative_to(directory.resolve())):
            raise ValueError(f"NDK host driver missing or escaping installation: {driver}")
    for name in ("lib", "sysroot"):
        if not (tools / name).is_dir():
            raise ValueError(f"NDK host {name} missing: {directory}")
    return directory.resolve()


def sdk_roots():
    roots = [Path(os.environ[name]).expanduser().absolute()
             for name in ("ANDROID_HOME", "ANDROID_SDK_ROOT") if os.environ.get(name)]
    home = Path.home()
    if sys.platform == "darwin":
        roots.append(home / "Library/Android/sdk")
    elif sys.platform.startswith("linux"):
        roots.append(home / "Android/Sdk")
    return tuple(dict.fromkeys(root for root in roots if root.is_dir()))


def discover(prefix, *, report=False):
    """Read-only selection; incompatible explicit installs never hide alternatives."""
    candidates = [Path(os.environ[name]).expanduser().absolute()
                  for name in ("ANDROID_NDK_HOME", "ANDROID_NDK_ROOT") if os.environ.get(name)]
    candidates.extend(root / "ndk" / VERSION for root in sdk_roots())
    candidates.extend((prefix / "android-ndk", prefix / ("android-ndk-" + VERSION)))
    for candidate in dict.fromkeys(candidates):
        if not candidate.exists() and not candidate.is_symlink():
            continue
        try:
            if candidate.parent == prefix and candidate.is_symlink():
                raise ValueError(f"symlink NDK cache destination: {candidate}")
            return validate(candidate)
        except (ValueError, OSError) as error:
            if report:
                print(f"Preserving incompatible NDK candidate: {error}", file=sys.stderr)
    return None


@contextmanager
def setup_lock(prefix):
    """Serialize/recheck local setup; never follow a user-provided lock symlink."""
    if prefix.is_symlink():
        raise ValueError(f"refusing symlink NDK cache: {prefix}")
    prefix.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(prefix / ".android-ndk-setup.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def atomic_bytes(path, content):
    if path.is_symlink():
        raise ValueError(f"refusing symlink setup destination: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".ndk-", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(content)
            stream.close()
            publish_exclusive(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def append_acceptance(path):
    """Append one exact SDK token without replacing concurrent acceptance entries."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR | os.O_APPEND | os.O_NOFOLLOW, 0o644)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("SDK agreement destination must be an unaliased regular file")
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            current = stream.read()
        token = ACCEPTANCE.encode()
        if token not in current.splitlines():
            # An SDK writer may append an unterminated token after our read.
            # Keep the leading delimiter in the same atomic append as our token.
            record = b"\n" + token + b"\n"
            if os.write(descriptor, record) != len(record):
                raise OSError("incomplete SDK agreement acceptance write")
            os.fsync(descriptor)
    finally:
        os.close(descriptor)


_LINUX_PUBLICATION = (
    "Fresh Linux tool provisioning requires libc renameat2 (normally glibc 2.28+ or a backport) "
    "and kernel/filesystem support for RENAME_NOREPLACE. Use a compatible producer and cache "
    "filesystem or authenticate an existing installation with --scope <scope> --record."
)


def _publish_if_absent(source, destination):
    import platform
    library = ctypes.CDLL(None, use_errno=True)
    system = platform.system()
    if system == "Darwin":
        rename = library.renamex_np
        rename.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
        result = rename(os.fsencode(source), os.fsencode(destination), 4)  # RENAME_EXCL
    elif system == "Linux":
        try:
            rename = library.renameat2
        except AttributeError as error:
            raise ValueError(_LINUX_PUBLICATION) from error
        rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
        result = rename(-100, os.fsencode(source), -100, os.fsencode(destination), 1)  # RENAME_NOREPLACE
    else:
        raise ValueError("unsupported tool publication host")
    if result:
        code = ctypes.get_errno()
        if code in (errno.EEXIST, errno.ENOTEMPTY):
            return False
        if system == "Linux" and code in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP, errno.EPERM):
            raise ValueError(f"{_LINUX_PUBLICATION} {destination}: {os.strerror(code)}") from None
        raise OSError(code, os.strerror(code), str(destination))
    return True


def publish_exclusive(source, destination):
    """Atomically publish only into an absent name on the supported build hosts."""
    if not _publish_if_absent(source, destination):
        raise ValueError(f"conflicting setup destination: {destination}")


def check_exclusive_install(parent):
    """Exercise both outcomes on the actual install filesystem, not in /tmp."""
    while not parent.exists():
        parent = parent.parent
    with tempfile.TemporaryDirectory(prefix=".rename-probe-", dir=parent) as temporary:
        source = Path(temporary) / "new"
        installed = Path(temporary) / "installed"
        source.mkdir()
        publish_exclusive(source, installed)
        source.mkdir()
        if _publish_if_absent(source, installed):
            raise ValueError(f"{_LINUX_PUBLICATION} {parent}: existing directory was replaced")


def accept_required_agreement(prefix, selected):
    roots = sdk_roots()
    sdk = next((root for root in roots if selected.is_relative_to(root.resolve())),
               roots[0] if roots else prefix)
    licenses = sdk / "licenses"
    if licenses.is_symlink():
        raise ValueError("refusing symlink SDK license directory")
    path = licenses / LICENSE_ID
    if path.is_symlink():
        raise ValueError("refusing symlink SDK agreement file")
    if path.exists() and not path.is_file():
        raise ValueError("SDK agreement destination must be a regular file")
    previous = path.read_bytes() if path.exists() else b""
    accepted = ACCEPTANCE.encode() in previous.splitlines()
    cache = prefix / "downloads/ndk-repository.xml"
    if cache.is_symlink():
        raise ValueError("refusing symlink NDK agreement cache")
    if cache.exists():
        facts = agreement(cache.read_bytes())
    elif accepted:
        # The exact SDK token already binds our pinned normalized text identity.
        # Reuse the bundled official package facts without a network dependency.
        facts = agreement_identity()
    else:
        with urllib.request.urlopen(REPOSITORY) as response:
            metadata = response.read()
        facts = agreement(metadata)
        atomic_bytes(cache, metadata)
    if not accepted:
        append_acceptance(path)
    return {**facts, "acceptance_file": str(path),
            "metadata_file": str(cache) if cache.exists() else None}


def ensure(pins, requested, *, archive=None, continue_receipt=False):
    """Acquire/accept only for Android; caller explicitly authorizes this entrypoint."""
    if not any(key.startswith("android-") for key in requested):
        if archive is not None:
            raise ValueError("selected targets do not use the NDK")
        return None
    import provision_native as provision
    import rust_build_proof as proof
    import android_host
    proof.host_triple()
    execution = android_host.inspect()
    if continue_receipt:
        receipt = Path(os.environ.get("BARRY_NATIVE_TOOL_LOCK", provision.PREFIX / "provisioned.json"))
        previous = json.loads(receipt.read_text(), object_pairs_hook=proof._unique_object) if receipt.is_file() else {}
        recorded = previous.get("android_host_execution")
        if recorded != execution and (recorded is not None or execution["mode"] == "qemu"):
            raise ValueError("Android host compatibility drift is not authorized by NDK setup; explicitly provision")

    probes = None

    def checked(directory):
        nonlocal probes
        directory = validate(directory)
        probes = android_host.probe_ndk(directory, execution)
        return directory

    prefix = provision.PREFIX
    if sys.platform == "linux" and not prefix.is_symlink() and discover(prefix) is None:
        # Android-selected builds can acquire the NDK outside explicit provisioning.
        check_exclusive_install(prefix)
    with setup_lock(prefix):
        selected = discover(prefix, report=True)
        existing = selected is not None
        pin = provision.host_pins(pins)["ndk"]
        source = None
        if selected is None:
            # Never overwrite an older explicit or default installation.
            destination = prefix / pin["destination"]
            if destination.exists() or destination.is_symlink():
                raise ValueError(f"conflicting pinned NDK destination: {destination}")
            source = archive if archive is not None else provision.download(pin, allow_ndk=True)
            provision.verify(source, pin)
            provision.extract(source, destination, validate=checked)
            selected = validate(destination)
        elif archive is not None:
            provision.verify(archive, pin)
            source = archive
        if existing:
            probes = android_host.probe_ndk(selected, execution)
        facts = accept_required_agreement(prefix, selected)
        os.environ["ANDROID_NDK_HOME"] = str(selected)
        setup = {"installation": str(selected), "archive": {"url": pin["url"], "sha256": pin["sha256"]},
                 "agreement": facts, "host_execution": execution, "execution_probes": probes}
        if source is not None:
            setup["archive"]["path"] = str(Path(source).absolute())
        if continue_receipt:
            continue_lock(provision, proof, requested, selected, setup)
        return setup


def legacy_jdk_file(path):
    """Retire historical Java8 installation dependencies, never the installation."""
    path = Path(path)
    if any(part.lower() in ("java8", "jdk8", "jdk-8") for part in path.parts):
        return True
    for parent in path.parents:
        release = parent / "release"
        if release.is_file():
            return bool(re.search(r'^JAVA_VERSION="1\.8\.', release.read_text(), re.MULTILINE))
    return False


def retired_jdk_roots(previous, root, selected_home):
    """Find unselected historical JDK trees even after their release file is gone."""
    paths = {Path(name) if Path(name).is_absolute() else root / name
             for name in previous.get("files", {})}
    return {path.parent.parent for path in paths
            if path.name == "javac" and path.parent.name == "bin"
            and path.with_name("java") in paths
            and (selected_home is None or path.parent.parent.resolve() != selected_home.resolve())}


def continue_lock(provision, proof, requested, selected, setup):
    """Extend only NDK bytes; refuse automatic approval of unrelated tool drift."""
    import llvm_lipo
    import native_tools
    destination = Path(os.environ.get("BARRY_NATIVE_TOOL_LOCK", provision.PREFIX / "provisioned.json"))
    if not destination.is_file() or destination.is_symlink():
        raise ValueError("existing native provisioning receipt required; explicitly provision other dependencies")
    old = json.loads(destination.read_text(), object_pairs_hook=proof._unique_object)
    if old.get("schema_version") != 1 or old.get("host") != provision.host_key():
        raise ValueError("invalid existing host provisioning receipt")
    tools = native_tools.HostTools(requested, require_lock=False)
    execution = setup["host_execution"]
    previous_execution = old.get("android_host_execution")
    if previous_execution != execution and (previous_execution is not None or execution["mode"] == "qemu"):
        raise ValueError("Android compatibility drift is not authorized by NDK receipt continuation")
    if getattr(tools, "android_execution", execution) != execution:
        raise ValueError("Android compatibility changed during NDK receipt continuation")
    obsolete_roots = retired_jdk_roots(old, proof.ROOT, proof.find_java_home())
    for key, records in old.get("targets", {}).items():
        if key.startswith("android-"):
            for name in records:
                path = Path(name) if Path(name).is_absolute() else proof.ROOT / name
                if path.name == "source.properties" and path.parent != selected:
                    obsolete_roots.add(path.parent)
    # Old provisioning receipts included Barry's own Maven install outputs.
    # Drop those records rather than treating regenerated products as tool drift.
    maven_products = proof.maven_repository() / proof.MAVEN_PRODUCT_GROUP
    files = {name: fact for name, fact in old["files"].items()
             if not legacy_jdk_file(path := Path(name) if Path(name).is_absolute() else proof.ROOT / name)
             and not path.is_relative_to(maven_products)
             and not any(path.is_relative_to(root) for root in obsolete_roots)}
    # An Android-only producer does not authenticate iOS prerequisite bytes.
    # Retain the previous iOS evidence unchanged; iOS preflight checks it.
    packaging = old.get("packaging_source")
    llvm_files = set()
    if isinstance(packaging, dict):
        try:
            llvm_lipo.validate_packaging(packaging, files)
        except ValueError:
            # Legacy source-built receipts have no exact document projection.
            llvm_files.update(name for name, fact in files.items()
                              if fact == packaging.get("binary") or fact == packaging.get("provenance"))
            llvm_files.update(packaging.get("notices", {}))
        else:
            llvm_files.update(map(str, llvm_lipo.projected_files(packaging["custody"])))
            llvm_files.add(llvm_lipo.DOCUMENT)
        llvm_files.update(str(path.relative_to(proof.ROOT)) for name in tuple(llvm_files)
                          if (path := Path(name)).is_absolute() and path.is_relative_to(proof.ROOT))
        llvm_files.difference_update(name for key, records in old.get("targets", {}).items()
                                     if key not in native_tools.IOS_SLICES for name in records)
    for name, fact in files.items():
        if name in llvm_files:
            continue
        path = Path(name) if Path(name).is_absolute() else proof.ROOT / name
        if proof.facts(path) != fact:
            raise ValueError(f"unrelated tool drift is not authorized by NDK setup: {name}")
    known_ndk = any((Path(name) if Path(name).is_absolute() else proof.ROOT / name)
                    .is_relative_to(selected) for name in old["files"])
    for name, fact in tools.inventory.items():
        path = Path(name) if Path(name).is_absolute() else proof.ROOT / name
        if files.get(name) != fact and (known_ndk or not path.resolve().is_relative_to(selected.resolve())):
            raise ValueError(f"tool drift is not authorized by NDK setup: {name}")
        files[name] = fact
    for key, records in old.get("targets", {}).items():
        if key.startswith("android-"):
            for name, fact in records.items():
                path = Path(name) if Path(name).is_absolute() else proof.ROOT / name
                if path.is_relative_to(selected) and tools.inventory.get(name) != fact:
                    raise ValueError(f"selected NDK inventory drift: {name}")
    notices = []
    for name in native_tools.general_notices(old, root=proof.ROOT):
        path = Path(name) if Path(name).is_absolute() else proof.ROOT / name
        if legacy_jdk_file(path) or any(path.is_relative_to(root) for root in obsolete_roots):
            continue
        key = str(path.relative_to(proof.ROOT)) if path.is_relative_to(proof.ROOT) else str(path)
        if not path.is_file() or proof.facts(path) != files.get(key):
            raise ValueError(f"unrelated notice drift is not authorized by NDK setup: {name}")
        notices.append(name)
    ndk_notices = provision.notice_paths((selected,))
    notice_inventory = proof.inventory(ndk_notices)
    if known_ndk and any(files.get(name) != fact for name, fact in notice_inventory.items()):
        raise ValueError("selected NDK notice drift requires explicit provisioning")
    files.update(notice_inventory)
    notices = sorted(set(notices) | {str(path) for path in ndk_notices})
    if not ndk_notices:
        raise ValueError("selected NDK redistribution notices missing")
    targets = {key: records for key, records in old.get("targets", {}).items()
               if all(files.get(name) == fact for name, fact in records.items())}
    targets.update(tools.inventories)
    previous_setup = old.get("ndk_setup")
    if (isinstance(previous_setup, dict) and previous_setup.get("installation") == setup["installation"]
            and previous_setup.get("archive", {}).get("url") == setup["archive"]["url"]
            and previous_setup.get("archive", {}).get("sha256") == setup["archive"]["sha256"]
            and "path" not in setup["archive"] and "path" in previous_setup["archive"]):
        setup["archive"]["path"] = previous_setup["archive"]["path"]
    updated = {**old, "files": files, "targets": targets, "notices": notices,
               "versions": {**old.get("versions", {}), "ndk": VERSION}, "ndk_setup": setup,
               "android_host_execution": execution}
    # Offline reuse must not rewrite receipts or create duplicate historical copies.
    if updated != old:
        provision.save_lock(destination, updated)
