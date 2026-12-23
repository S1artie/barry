# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Exact, target-scoped authentication for maintained Rust deployments.

A proof describes one execution target, binding independently enumerated inputs
and final artifacts without copying the compiler workspace or maintained source.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePath, PurePosixPath
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tomllib

from release_version import PYTHON_ARCHIVE_STEM, java_api_baseline_name, library_version, validate_version

ROOT = Path(__file__).resolve().parents[1]
STABLE = "1.99.1"
NIGHTLY = "nightly-2026-10-23"
RUST_CRATE_PACKAGE_ARGS = ("package", "--offline", "--locked", "--allow-dirty", "--package", "barry")
_RUST_NOTICES = ("LICENSE-Code128", "NOTICE-Code128", "NOTICE-LinearFormats",
                 "NOTICE-MaxiCode", "NOTICE-PDF417", "NOTICE-DotCode", "NOTICE-HanXin")
TARGETS = ("rust", "java", "wasm", "wasm-threads", "python", "android", "flutter")
MAVEN_PRODUCT_GROUP = Path("de/firehead/barry")
PRODUCER_TARGETS = {
    "aarch64-apple-darwin": "macos-arm64",
    "x86_64-unknown-linux-gnu": "linux-x86_64",
    "aarch64-unknown-linux-gnu": "linux-arm64",
}
THREAD_FLAGS = ("-C", "target-feature=+atomics,+bulk-memory", "-C", "link-arg=--shared-memory",
                "-C", "link-arg=--import-memory", "-C", "link-arg=--max-memory=4294967296",
                "-C", "link-arg=--export=__wasm_init_tls", "-C", "link-arg=--export=__tls_size",
                "-C", "link-arg=--export=__tls_align", "-C", "link-arg=--export=__tls_base")
ROLES = {
    # Historical replay only. Schema 5 resolves real Rust outputs independently.
    "rust": {"rust_consumer": "barry-consumer", "c_static": "libbarry.a", "c_shared": "libbarry.dylib" if platform.system() == "Darwin" else "libbarry.so", "c_header": "barry.h", "rust_rlib": "libbarry.rlib", "c_static_consumer": "barry-c-static", "c_shared_consumer": "barry-c-shared", "cpp_smoke": "barry-cpp-smoke"},
    "java": {
        "java_jar": "all/barry-all.jar", "java_android_jar": "android/barry-android.jar",
        "java_linux_jar": "linux/barry-linux.jar", "java_macos_jar": "macos/barry-macos.jar",
        "java_windows_jar": "windows/barry-windows.jar", "java_sources_jar": "common/barry-sources.jar",
        "java_javadoc_jar": "common/barry-javadoc.jar", "java_consumer_jar": "barry-consumers.jar",
    },
    "wasm": {"browser_entry": "wasm/index.mjs", "browser_worker": "wasm/worker-entry.mjs", "browser_wasm": "wasm/serial/barry_wasm_bg.wasm", "browser_package": "wasm"},
    "wasm-threads": {"browser_entry": "wasm/index.mjs", "browser_worker": "wasm/worker-entry.mjs", "browser_wasm": "wasm/threads/barry_wasm_bg.wasm", "browser_package": "wasm"},
    "flutter": {"flutter_package": "flutter", "flutter_pubspec": "flutter/pubspec.yaml"},
    "android": {"android_native_package": "android/native"},
}


def rust_variant_roles(key: str) -> dict[str, str]:
    """Return the maintained local filenames for one supported desktop target."""
    from native_tools import DESKTOP_PLATFORMS

    if key not in DESKTOP_PLATFORMS:
        raise ValueError(f"unsupported Rust desktop variant: {key}")
    suffix = ".exe" if key.startswith("windows-") else ""
    return {"rust_consumer": "barry-consumer" + suffix, "rust_rlib": "libbarry.rlib",
            "c_static_consumer": "barry-c-static" + suffix, "c_shared_consumer": "barry-c-shared" + suffix,
            "cpp_smoke": "barry-cpp-smoke" + suffix}


def _rust_keys(keys) -> tuple:
    from native_tools import DESKTOP_PLATFORMS

    selected = DESKTOP_PLATFORMS if keys is None else tuple(keys)
    if selected == DESKTOP_PLATFORMS or (len(selected) == 1 and selected[0] in DESKTOP_PLATFORMS):
        return selected
    raise ValueError("invalid ordered Rust desktop variant scope")


def rust_variant_mode(role: str) -> int:
    """The required Unix/TAR mode; Windows receives EXEs without POSIX mode bits."""
    return 0o644 if role == "rust_rlib" else 0o755


def rust_variant_modes(directory: Path, key: str) -> None:
    """Check executable modes when the verification filesystem exposes them."""
    if os.name != "nt":
        for role, name in rust_variant_roles(key).items():
            if stat.S_IMODE((directory / name).stat().st_mode) != rust_variant_mode(role):
                raise ValueError(f"incorrect Unix mode for Rust {key}/{name}")


def confined_posix(name: str) -> bool:
    """Identify canonical relative names with no Windows aliases or device paths."""
    if (not isinstance(name, str) or not name or "\\" in name
            or any(ord(ch) < 32 or ord(ch) == 127 or ch in ':*?"<>|' for ch in name)):
        return False
    path = PurePosixPath(name)
    reserved = {"AUX", "CON", "NUL", "PRN", "CONIN$", "CONOUT$"}
    return (not path.is_absolute() and path.as_posix() == name and bool(path.parts)
            and all(part != ".." and not part.endswith((".", " "))
                    and part.split(".")[0].rstrip().upper() not in reserved
                    and not re.fullmatch(r"(?:COM|LPT)[1-9¹²³]", part.split(".")[0].rstrip().upper())
                    for part in path.parts))


def _producer_path(name):
    """Interpret producer provenance only as POSIX text, never as a local path."""
    if not isinstance(name, str) or not name or "\\" in name or any(ord(ch) < 32 for ch in name):
        raise ValueError("invalid POSIX producer path")
    path = PurePosixPath(name)
    if not path.name or path.as_posix() != name or path.anchor == "//" or ".." in path.parts:
        raise ValueError("invalid POSIX producer path")
    return path


def _local_link(path):
    return path.is_symlink() or path.is_junction()


def rust_crate_filename(version: str) -> str:
    return f"barry-{validate_version(version)}.crate"


def _require_target(target: str) -> None:
    if target not in TARGETS:
        raise ValueError(f"invalid build target scope: {target}")


def artifact_roles(target: str, *, version: str | None = None, rust_keys=None) -> dict[str, str]:
    """Resolve delivery names from the selected version and target scope."""
    _require_target(target)
    if target == "rust":
        version = library_version(ROOT) if version is None else version
        return {"rust_source_crate": rust_crate_filename(version),
                **{f"{key}/{role}": f"{key}/{name}" for key in _rust_keys(rust_keys)
                   for role, name in rust_variant_roles(key).items()}}
    if target not in ("java", "android", "python"):
        return ROLES[target]
    version = library_version(ROOT) if version is None else validate_version(version)
    if target == "python":
        from package_python import wheel_filenames
        return {**{f"python_wheel_{key}": f"python/{name}" for key, name in wheel_filenames(version).items()},
                "python_sdist": f"python/{PYTHON_ARCHIVE_STEM}-{version}.tar.gz"}
    if target == "android":
        return {**ROLES[target], "android_aar": f"android/barry-{version}.aar"}
    return {**ROLES[target], "java_consumer_library": f"lib/barry-all-{version}.jar"}


def canonical(value) -> bytes:
    """Encode sorted compact finite JSON as UTF8 bytes without normalizing types."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value) -> str:
    """Hash canonical evidence bytes, not a file or an unvalidated product."""
    return hashlib.sha256(canonical(value)).hexdigest()

def _unique_object(pairs):
    """Reject duplicate evidence fields before JSON can discard an earlier value."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate field in build evidence")
        result[key] = value
    return result


def _same_evidence(left, right):
    """Compare encoded evidence, distinguishing JSON bool, integer and float values."""
    return canonical(left) == canonical(right)



def facts(path: Path) -> dict:
    """Hash regular bytes or an encoded symlink target, without following the link.

    Return SHA256 and byte size; links also retain their type and target text.
    This is not a race-proof snapshot: transaction callers compare inventories
    across their work, while runtime_identity performs explicit stat guards.
    """
    if path.is_symlink():
        link = os.readlink(path)
        return {"sha256": hashlib.sha256(os.fsencode(link)).hexdigest(), "size": len(os.fsencode(link)), "type": "symlink", "target": link}
    if not path.is_file():
        raise ValueError(f"required regular file missing: {path}")
    with path.open("rb") as stream:
        sha = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"sha256": sha, "size": path.stat().st_size}


def _directory_entries(directory: Path):
    """Walk sources and products without traversing or recording link aliases."""
    if _local_link(directory):
        raise ValueError(f"symlink in authenticated directory: {directory}")
    if not directory.is_dir():
        raise ValueError(f"required source directory missing: {directory}")
    for path in sorted(directory.rglob("*")):
        if _local_link(path):
            raise ValueError(f"symlink in authenticated directory: {path}")
        yield path


def files(directory: Path, suffixes=None) -> tuple[Path, ...]:
    """Enumerate sorted regular files, optionally selecting suffixes."""
    return tuple(path for path in _directory_entries(directory)
                 if (suffixes is None or path.suffix in suffixes) and path.is_file())


def installed_files(directory: Path) -> tuple[Path, ...]:
    """Inventory tool symlinks and resolved regular targets, not release sources.

    Distribution JDKs may refer to system certificates and npm uses .bin links.
    Preserve link identities as well as actual file bytes; do not recursively
    traverse external directory links or weaken files()'s source confinement.
    """
    if not directory.is_dir():
        raise ValueError(f"required installed-tool directory missing: {directory}")
    result = set()
    for path in directory.rglob("*"):
        if path.is_symlink():
            result.add(path)
            resolved = path.resolve()
            if resolved.is_file():
                result.add(resolved)
        elif path.is_file():
            result.add(path)
    return tuple(sorted(result))


def inventory(paths, base=None) -> dict:
    """Bind exact members relative to the active source root or an explicit base.

    Resolve the default at call time: isolated staging temporarily selects its
    own ROOT, and must not accidentally authenticate the producer checkout.
    External prerequisite paths remain absolute provenance identities.
    """
    base = ROOT if base is None else base if isinstance(base, PurePath) else Path(base)
    return {(path.relative_to(base) if path.is_relative_to(base) else path).as_posix(): facts(path)
            for path in sorted(set(paths))}


def _targets(required_targets):
    """Require a nonempty, distinct supported proof scope, preserving its order."""
    values = tuple(required_targets)
    if not values or len(set(values)) != len(values):
        raise ValueError("invalid build target scope")
    for target in values:
        _require_target(target)
    return values


def source_paths(required_targets=("rust",), *, version=None) -> tuple[Path, ...]:
    """Independently enumerate maintained inputs, never a proof-supplied subset."""
    targets = _targets(required_targets)
    recipe = {ROOT / name for name in ("Cargo.toml", "tools/release_version.py", "tools/product_versions.py")}
    if "python" in targets:
        import check_release
        paths = recipe | {ROOT / member.relative for member in check_release.audit()}
        remaining = tuple(target for target in targets if target != "python")
        if remaining:
            paths.update(source_paths(remaining, version=version))
        return tuple(sorted(paths))
    if "flutter" in targets:
        import native_build
        import package_flutter
        remaining = set(targets) - {"flutter"}
        paths = set(source_paths(tuple(sorted(remaining | {"wasm", "wasm-threads"})), version=version))
        paths.update(native_build.source_paths())
        paths.update(package_flutter.source_paths())
        paths.update(ROOT / name for name in ("Cargo.toml", "Cargo.lock", "tools/package_flutter.py"))
        return tuple(sorted(paths))
    paths = recipe | {ROOT / "src/rust/Cargo.toml", ROOT / "tools/build.py",
                      ROOT / "tools/build_clean.py", ROOT / "tools/rust_build_proof.py",
                      ROOT / "tools/build_feedback.py", ROOT / "tools/artifact_readme.py",
                      ROOT / "tools/sdk_contract.py",
                      ROOT / "tools/functional_workers.py"}
    jni = "java" in targets or "android" in targets
    for path in files(ROOT / "src/rust/src", {".rs"}):
        relative = path.relative_to(ROOT / "src/rust/src")
        if "assets" in relative.parts:
            continue
        if "rust" in targets:
            paths.add(path)
            continue
        if path.name in ("regression_tests.rs", "regression_vectors.rs", "numerical_tests.rs"):
            continue
        if not jni and len(relative.parts) == 1 and path.name in ("ffi.rs", "jni.rs"):
            continue
        if relative.parent == Path("execution") and path.name in {"native.rs", "arm64.rs", "serial.rs", "threads.rs"}:
            admitted = {"java": {"native.rs", "arm64.rs"}, "android": {"native.rs", "arm64.rs"},
                        "wasm": {"serial.rs"}, "wasm-threads": {"threads.rs"}}
            if not any(path.name in admitted[target] for target in targets):
                continue
        paths.add(path)
    for target in targets:
        if target in ("rust", "java"):
            paths.add(ROOT / "tools/raw_protocol.py")
        if target == "rust":
            paths.add(ROOT / "tools/sdk_native.py")
            paths.update(files(ROOT / "tools/consumers/rust/src", {".rs"}))
            paths.update(ROOT / name for name in ("tools/consumers/rust/Cargo.toml", "bindings/c/barry.h", "tools/consumers/c/barry_consumer.c", "tools/consumers/cpp/barry_smoke.cpp",
                                                   "src/rust/README.md"))
        elif target in ("java", "android"):
            paths.update(files(ROOT / "src/java/src/main", {".java", ".xml", ".properties"}))
            paths.update(files(ROOT / "tools/consumers/java/src/main", {".java"}))
            paths.update(ROOT / name for name in ("src/java/pom.xml", "tools/consumers/java/pom.xml", "tools/stage_java_natives.py",
                         "tools/compile_java_android.py", "tools/indexed_notices.py", "tools/java_product.py"))
            selected_version = library_version(ROOT) if version is None else validate_version(version)
            paths.update((ROOT / "tools/java_api_baseline.py", ROOT / "src/java/api" / java_api_baseline_name(selected_version)))
            if target == "android":
                paths.add(ROOT / "tools/package_android.py")
            else:
                paths.add(ROOT / "tools/package_java.py")
        elif target.startswith("wasm"):
            paths.update(files(ROOT / "src/wasm/src", {".rs"}))
            paths.update(files(ROOT / "src/wasm/js"))
            paths.update(ROOT / name for name in (
                "src/wasm/Cargo.toml", "src/wasm/package.json", "src/wasm/README.md",
                "tools/package_browser.mjs", "tools/browser/package.json", "tools/browser/package-lock.json"))
            paths.update(ROOT / name for name in (
                "tools/browser_runtime.py", "tools/native-provision.json", "tools/browser_runtime_pins.json"))
            paths.update(ROOT / name for name in ("LICENSE-ASSETS.json", "THIRD-PARTY-NOTICES.md"))
        if target in ("rust", "java", "android"):
            paths.update(ROOT / name for name in ("tools/native_build.py", "tools/native_tools.py",
                         "tools/native_audit.py", "tools/native-targets.json", "tools/zig_link.py",
                         "tools/provision_native.py", "tools/native-provision.json", "tools/android_ndk.py",
                         "tools/android_host.py", "tools/llvm_lipo.py", "tools/native_host_dependencies.py",
                         "tools/native_test_fixtures.py", "tools/desktop_linux_licenses.py",
                         "tools/desktop_macos_licenses.py"))
    for directory in {path.parent for path in paths if path.name == "Cargo.toml"}:
        paths.update(directory.glob("*.rs"))
    return tuple(sorted(paths))


def asset_paths(root: Path | None = None) -> tuple[Path, ...]:
    """Enumerate immutable assets and mandatory notices under one explicit root."""
    root = ROOT if root is None else Path(root)
    return (root / "LICENSE",) + files(root / "src/rust/src/assets") + tuple(root / "src/rust" / name for name in _RUST_NOTICES)


def rust_crate_sources() -> dict[str, Path]:
    """Map shipped Cargo source and notice members to the authenticated checkout."""
    crate = ROOT / "src/rust"
    return {"Cargo.toml.orig": crate / "Cargo.toml", "LICENSE": ROOT / "LICENSE",
            **{name: crate / name for name in ("README.md", *_RUST_NOTICES)},
            **{path.relative_to(crate).as_posix(): path for path in files(crate / "src", {".rs"})}}


def verify_rust_source_crate(path: Path, version: str, inputs: dict[str, dict]) -> None:
    """Check Cargo's standalone archive without extracting or running its contents."""
    file_name = rust_crate_filename(version)
    if path.name != file_name or _local_link(path) or not path.is_file() or (
            os.name != "nt" and stat.S_IMODE(path.stat().st_mode) != 0o644):
        raise ValueError(f"missing regular Rust source crate or incorrect mode: {path}")
    root = file_name.removesuffix(".crate") + "/"
    required = inputs.keys() | {"Cargo.toml", "Cargo.lock"}
    allowed = required | {".cargo_vcs_info.json"}
    seen = set()
    try:
        with tarfile.open(path, "r|gz") as archive:
            for entry in archive:
                relative = entry.name.removeprefix(root)
                if (relative == entry.name or relative in seen or not entry.isfile()
                        or relative not in allowed):
                    raise ValueError(f"unexpected Rust source crate member: {entry.name}")
                seen.add(relative)
                if relative in inputs:
                    with archive.extractfile(entry) as stream:
                        actual = {"size": entry.size, "sha256": hashlib.file_digest(stream, "sha256").hexdigest()}
                    if not _same_evidence(actual, inputs[relative]):
                        raise ValueError(f"Rust source crate member differs from the checkout: {relative}")
                elif relative == "Cargo.toml":
                    if entry.size > 1024 * 1024:
                        raise ValueError("oversized Rust source crate manifest")
                    with archive.extractfile(entry) as stream:
                        manifest = tomllib.loads(stream.read().decode("utf-8"))
                    package = manifest["package"]
                    expected = {"name": "barry", "version": version, "rust-version": STABLE,
                                "license": "MIT", "license-file": "LICENSE", "readme": "README.md"}
                    if ("workspace" in manifest or not isinstance(package, dict)
                            or any(package.get(key) != value for key, value in expected.items())):
                        raise ValueError("Rust source crate manifest does not describe this standalone Barry release")
    except (OSError, EOFError, KeyError, TypeError, tarfile.TarError) as error:
        raise ValueError(f"invalid Rust source crate {path}: {error}") from error
    missing = required - seen
    if missing:
        raise ValueError(f"missing Rust source crate members: {', '.join(sorted(missing))}")


def execution_config(target: str) -> dict:
    """Lock the selected target's dependency closure."""
    _require_target(target)
    if target == "python":
        from package_python import WHEEL_TAGS
        return {"python": tomllib.loads((ROOT / "pyproject.toml").read_text()),
                "packaging": json.loads((ROOT / "tools/native-provision.json").read_text())["python_packaging"],
                "build": ["--no-isolation"], "wheel_source": "sdist+authenticated-native", "network": "disabled",
                "wheel_platforms": WHEEL_TAGS}
    if target == "flutter":
        from native_tools import FLUTTER_IOS, FLUTTER_SHARED, targets
        matrix = targets()
        return {"native": {key: matrix[key] for key in FLUTTER_SHARED + FLUTTER_IOS},
                "browser_serial": execution_config("wasm"), "browser_threads": execution_config("wasm-threads"),
                "contracts": {"abi": 16, "options": 6, "owner_abi": 16, "worker": 13},
                "flutter_reference_sdk": "3.50.0", "asset_scope": "web-only"}
    workspace = tomllib.loads((ROOT / "Cargo.toml").read_text())
    lock = tomllib.loads((ROOT / "Cargo.lock").read_text())
    packages = lock["package"]
    start = {"rust": ["barry", "barry-consumer"], "java": ["barry"], "android": ["barry"],
             "wasm": ["barry-wasm"], "wasm-threads": ["barry-wasm"]}[target]
    selected = {}
    pending = list(start)
    while pending:
        dependency = pending.pop()
        bits = dependency.split()
        matches = [p for p in packages if p["name"] == bits[0] and (len(bits) < 2 or p["version"] == bits[1])]
        if not matches:
            raise ValueError(f"locked package missing: {dependency}")
        for package in matches:
            key = package["name"] + " " + package["version"]
            if key not in selected:
                dependencies = package.get("dependencies", ())
                if package["name"] == "barry":
                    admitted = {"wasm-bindgen", "rayon", "wasm-bindgen-rayon", "wasm-bindgen-futures"} if target == "wasm-threads" else {"wasm-bindgen"} if target == "wasm" else {"jni-sys"} if target in ("java", "android") else set()
                    dependencies = [d for d in dependencies if d.split()[0] in admitted]
                selected[key] = {**package, "dependencies": list(dependencies)}
                pending.extend(dependencies)
    return {"resolver": workspace["workspace"].get("resolver"), "profile": workspace.get("profile", {}),
            "patch": workspace.get("patch", {}), "packages": [selected[k] for k in sorted(selected)],
            "cargo_config": inventory(p for p in (ROOT / ".cargo/config", ROOT / ".cargo/config.toml", ROOT / "rust-toolchain.toml", ROOT / ".tools/cargo/config", ROOT / ".tools/cargo/config.toml") if p.is_file())}


def cargo_home() -> Path:
    """Use the caller's explicit Cargo cache or the project's local cache."""
    return Path(os.environ.get("CARGO_HOME", ROOT / ".tools/cargo")).expanduser().absolute()


def rustup_home() -> Path:
    """Select explicit, project-local, then already-installed rustup storage.

    Discovery never installs a toolchain or modifies global rustup settings.
    A project-local installation wins when present; otherwise rustup's existing
    user installation may supply the exact pinned channel.
    """
    if os.environ.get("RUSTUP_HOME"):
        return Path(os.environ["RUSTUP_HOME"]).expanduser().absolute()
    owned = ROOT / ".tools/rustup"
    return owned if owned.is_dir() else Path.home() / ".rustup"


def normalize_architecture(machine: str | None = None) -> str:
    """Canonicalize equivalent host spellings without admitting new platforms."""
    value = (platform.machine() if machine is None else machine).lower()
    return {"aarch64": "arm64", "amd64": "x86_64"}.get(value, value)


def host_triple() -> str:
    """Return a supported build-host triple, not an inferred target ABI."""
    machine = normalize_architecture()
    host = {("Darwin", "arm64"): "aarch64-apple-darwin",
            # Intel macOS is a supported target/consumer, never a producer.
            ("Linux", "x86_64"): "x86_64-unknown-linux-gnu",
            ("Linux", "arm64"): "aarch64-unknown-linux-gnu"}.get((platform.system(), machine))
    if host is None:
        raise ValueError("supported build hosts are macOS arm64, Linux x86_64 and Linux arm64; "
                         "macOS x86_64 is a target/consumer only")
    return host


def toolchain_dir(channel: str) -> Path:
    """Resolve only an installed exact pinned channel; never trigger rustup install."""
    if channel not in (STABLE, NIGHTLY):
        raise ValueError("unsupported compiler channel")
    path = rustup_home() / "toolchains" / f"{channel}-{host_triple()}"
    if not all((path / "bin" / name).is_file() for name in ("rustc", "cargo")):
        raise ValueError(f"pinned Rust {channel} unavailable at {path}; explicitly run tools/provision_native.py --scope rust (or the requested scope)")
    return path


def find_java_home() -> Path | None:
    """Prefer JAVA_HOME, then PATH tools, then macOS's installed JDK lookup."""
    requested = os.environ.get("JAVA_HOME")
    if requested:
        candidates = (Path(requested).expanduser().absolute(),)
    else:
        # Follow alternatives/symlink chains; prefer the compiler's JDK so that
        # a separate runtime earlier on PATH cannot select a different compiler.
        candidates = (Path(path).resolve().parent.parent for tool in ("javac", "java")
                      if (path := shutil.which(tool)))

    def complete(home):
        # A launcher directory such as /usr/bin is not itself a JDK installation.
        return (requested or (home / "release").is_file()) and all(
            (home / "bin" / tool).is_file() for tool in ("java", "javac"))

    home = next((home for home in candidates if complete(home)), None)
    if requested or home is not None or platform.system() != "Darwin":
        return home
    try:
        output = subprocess.check_output(
            ["/usr/libexec/java_home", "-F"], stderr=subprocess.DEVNULL, text=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    home = Path(output.strip())
    return home if home.is_absolute() and complete(home) else None


def java_home() -> Path:
    """Require one installed JDK for a selected Java consumer/build."""
    home = find_java_home()
    if home is None:
        raise ValueError("set JAVA_HOME to an installed JDK17+ home or put its real java and javac on PATH; Rust-only builds do not require Java")
    return home


def maven_executable() -> Path:
    """Resolve the explicitly provisioned Maven, without a global installation."""
    requested = os.environ.get("BARRY_MAVEN", str(ROOT / ".tools/native/maven/bin/mvn"))
    path = Path(shutil.which(requested) or requested).expanduser().absolute()
    if not path.is_file():
        raise ValueError(f"Maven3.10.0 unavailable: {path}; explicitly provision --scope java or set BARRY_MAVEN")
    return path


def maven_repository() -> Path:
    """Keep default Maven dependency acquisition inside this public project."""
    return Path(os.environ.get("BARRY_MAVEN_REPOSITORY", ROOT / ".tools/maven/repository")).expanduser().absolute()


def maven_prerequisites(repository: Path):
    """Enumerate offline Maven inputs, not Barry's locally installed outputs."""
    products = repository / MAVEN_PRODUCT_GROUP
    return (path for path in files(repository, {".jar", ".pom", ".aar"})
            if not path.is_relative_to(products))


def python_interpreter_paths() -> tuple[Path, ...]:
    """Bind the launcher and configured shared runtime, including macOS frameworks."""
    import sysconfig
    paths = {Path(sys.executable).absolute(), Path(sys.executable).resolve()}
    framework = sysconfig.get_config_var("PYTHONFRAMEWORK")
    if framework:
        library = Path(sys.base_prefix) / framework
    elif sysconfig.get_config_var("Py_ENABLE_SHARED"):
        directory = sysconfig.get_config_var("LIBDIR")
        # Distribution packages may omit the unversioned development linker file.
        name = sysconfig.get_config_var("INSTSONAME") or sysconfig.get_config_var("LDLIBRARY")
        if not directory or not name:
            raise ValueError("shared Python runtime has no configured library path")
        library = Path(directory) / name
    else:
        return tuple(sorted(paths))
    if not library.is_file():
        raise ValueError(f"configured Python runtime library missing: {library}")
    paths.add(library.resolve())
    return tuple(sorted(paths))


def python_tool_paths() -> tuple[Path, ...]:
    """Authenticate pinned packaging distributions and the active interpreter."""
    import importlib.metadata
    import sysconfig
    pins = json.loads((ROOT / "tools/native-provision.json").read_text())["python_packaging"]
    paths = set(python_interpreter_paths())
    for name, pin in pins.items():
        try:
            distribution = importlib.metadata.distribution(name)
        except importlib.metadata.PackageNotFoundError as error:
            raise ValueError(f"missing {name}=={pin['version']}; explicitly provision --scope python") from error
        if distribution.version != pin["version"]:
            raise ValueError(f"Python packaging requires {name}=={pin['version']}; explicitly provision --scope python")
        for entry in distribution.files or ():
            path = Path(distribution.locate_file(entry))
            if path.is_file() and path.suffix != ".pyc":
                paths.add(path.resolve())
    lock_path = Path(os.environ.get("BARRY_NATIVE_TOOL_LOCK", ROOT / ".tools/native/provisioned.json"))
    if not lock_path.is_file():
        raise ValueError("Python packaging provisioning lock missing; explicitly provision --scope python")
    lock = json.loads(lock_path.read_text(), object_pairs_hook=_unique_object)
    for name, expected in inventory(path for path in paths if not path.is_symlink()).items():
        if lock.get("schema_version") != 1 or lock.get("files", {}).get(name) != expected:
            raise ValueError(f"Python packaging tool changed or absent from provisioning lock: {name}")
    stdlib = Path(sysconfig.get_path("stdlib"))
    paths.update(path.resolve() for path in stdlib.rglob("*")
                 if path.is_file() and not {"site-packages", "__pycache__"} & set(path.relative_to(stdlib).parts)
                 and path.suffix in {".py", ".so", ".dylib", ".txt"})
    return tuple(sorted(paths))


def tool_paths(target: str, *, rust_keys=None) -> tuple[Path, ...]:
    """Enumerate the target's compiler, packager and runtime byte dependencies.

    Source-selected stable/nightly toolchains and target libraries remain
    separate from products. Resolve installed prerequisites without downloads;
    missing tools or unprovisioned target closures remain explicit failures.
    """
    _require_target(target)
    if target == "rust":
        from native_tools import HostTools
        return tuple(sorted(HostTools(_rust_keys(rust_keys)).paths))
    if rust_keys is not None:
        raise ValueError("Rust tool scope supplied for another product")
    host = host_triple()
    if target == "python":
        return python_tool_paths()
    if target == "flutter":
        from native_tools import FLUTTER_IOS, FLUTTER_SHARED, HostTools
        native = HostTools(FLUTTER_SHARED + FLUTTER_IOS)
        return tuple(sorted(set(native.paths) | set(tool_paths("wasm")) | set(tool_paths("wasm-threads"))))
    channel = NIGHTLY if target == "wasm-threads" else STABLE
    tc = toolchain_dir(channel)
    paths = {tc / "bin/rustc", tc / "bin/cargo"}
    paths.update(tc.glob("lib/librustc_driver*"))
    if target != "wasm-threads":
        rust_target = "wasm32-unknown-unknown" if target.startswith("wasm") else host
        paths.update(files(tc / "lib/rustlib" / rust_target / "lib", {".rlib", ".so", ".dylib"}))
    if target == "wasm-threads":
        paths.update(files(tc / "lib/rustlib/src/rust/library", {".rs", ".toml", ".lock"}))
    if target in ("java", "android"):
        mvn = maven_executable()
        if not shutil.which(str(mvn)):
            raise ValueError(f"required packaging executable unavailable: {mvn}")
        paths.add(mvn.resolve())
        jdk = java_home()
        paths.update((jdk / "bin/java", jdk / "bin/javac", jdk / "bin/javap"))
        paths.update(files(ROOT / "src/java/src/main", {".xml", ".properties"}))
        paths.update(maven_prerequisites(maven_repository()))
        environment = dict(os.environ, JAVA_HOME=str(jdk))
        version = subprocess.check_output(
            [str(mvn), "-B", "-Dstyle.color=never", "--version"], env=environment, text=True)
        homes = [line.partition("Maven home:")[2].strip() for line in version.splitlines()
                 if "Maven home:" in line]
        if len(homes) != 1:
            raise ValueError("Maven did not identify one installation home")
        home = Path(homes[0]).resolve(strict=True)
        paths.add((home / "bin/mvn").resolve(strict=True))
        for directory in (home / "boot", home / "lib", home / "conf"):
            paths.update(files(directory))
        for directory in (jdk / "lib",):
            paths.update(installed_files(directory))
    if target.startswith("wasm"):
        from browser_runtime import resolve_node
        paths.add(resolve_node())
        paths.add(ROOT / ".tools/wasm-bindgen/bin/wasm-bindgen")
        paths.update(files(ROOT / "tools/browser/node_modules/esbuild"))
        paths.update(files(ROOT / "tools/browser/node_modules/@esbuild"))
    return tuple(sorted(paths))


def projected_products(directory: Path, target: str) -> Path:
    """Return the canonical product subtree, never intermediates or metadata siblings."""
    if target in ("android", "python", "wasm", "flutter"):
        return directory / target
    if target in ("rust", "java"):
        return directory
    raise ValueError(f"no independent publication for {target}")


def check_product_name(relative: str) -> None:
    """Reject retired application payloads even inside a retained product tree."""
    if not confined_posix(relative):
        raise ValueError(f"invalid product member: {relative}")
    for part in relative.casefold().split("/"):
        if (part.startswith(("barry-python-gui", "barry-java-gui"))
                or part in ("barry_gui", "java-gui", "barry.app", "barry.tar.gz", "qt-module-audit.json")):
            raise ValueError(f"retired application member: {relative}")


def product_members(directory: Path) -> tuple[Path, ...]:
    """Inventory only regular product files; check directory names as well."""
    result = []
    for path in _directory_entries(directory):
        check_product_name(path.name)
        if path.is_file():
            result.append(path)
        elif not path.is_dir():
            raise ValueError(f"unexpected product member: {path}")
    return tuple(result)


def published_inventory(path: Path, name: str) -> dict:
    """Inventory a regular file or a supported, link-free product projection."""
    check_product_name(name)
    if _local_link(path):
        raise ValueError(f"symlinked canonical product: {path}")
    if path.is_file():
        return facts(path)
    if name not in ("native", "Barry.xcframework") and (name not in TARGETS or name == "wasm-threads"):
        raise ValueError(f"no independent publication for {name}")
    return inventory(product_members(path), path)


def selected_generation(paths, root: Path | None = None) -> Path:
    """Confine one publication to a single named release generation."""
    releases = (ROOT if root is None else root) / "build/releases"
    generations = set()
    for path in paths:
        path = Path(path)
        if path != path.resolve() or not path.is_relative_to(releases):
            raise ValueError(f"publication proof outside release generations: {path}")
        parts = path.relative_to(releases).parts
        valid = (len(parts) == 3 and parts[-1] == "build.json" or
                 len(parts) == 5 and parts[1:] == ("native", "products", "native", "native-manifest.json"))
        if not valid:
            raise ValueError(f"unexpected publication proof location: {path}")
        generations.add(releases / parts[0])
    if len(generations) != 1:
        raise ValueError("publication must select exactly one release generation")
    return generations.pop()


def command_records(proof: dict, generation: str) -> list:
    """Validate log references as provenance without requiring their private files."""
    commands = proof.get("commands")
    if not isinstance(commands, list):
        raise ValueError("missing build command records")
    for row in commands:
        if (not isinstance(row, dict) or set(row) !=
                {"command", "log", "exit_code", "environment", "lane", "purpose"}
                or type(row["exit_code"]) is not int or row["exit_code"] != 0
                or not isinstance(row["environment"], dict)
                or not isinstance(row["command"], list) or not row["command"]
                or not all(isinstance(arg, str) for arg in row["command"])
                or row["purpose"] not in ("compile", "tool-version", "package", "verify")
                or not all(isinstance(row[key], str) for key in ("log", "lane"))):
            raise ValueError("invalid final build command record")
        log, lane = PurePosixPath(row["log"]), PurePosixPath(row["lane"])
        if (not confined_posix(row["lane"]) or not confined_posix(row["log"])
                or log.parent != PurePosixPath("build/logs") / generation / lane
                or any(not isinstance(value, str) or "\0" in value for value in row["environment"].values())
                or not row["command"][0] or any("\0" in arg for arg in row["command"])):
            raise ValueError("invalid private build log reference or command argument")
    if len({row["log"] for row in commands}) != len(commands):
        raise ValueError("duplicate build command log reference")
    return commands


def runtime_for(target: str) -> dict:
    """Declare the selected deployment contract, not discovered runtime or quality."""
    _require_target(target)
    if target == "python":
        from package_python import WHEEL_TAGS
        return {"profile": "platform-python-ctypes", "abi": 16, "options_contract": 6,
                "requires_python": ">=3.12", "wheel_tags": [f"py3-none-{tag}" for tag in WHEEL_TAGS.values()]}
    if target == "flutter":
        return {"profile": "flutter-native-owner-and-browser-worker", "abi": 16,
                "options_contract": 6, "supported_symbologies": 0xfee70,
                "worker_protocol": 13, "default_web_execution": "serial"}
    common = {"flags": [], "options_contract": 6, "protocol_version": 11,
              "execution_profile": "shared-pool-v2", "allocation": "caller-controlled",
              "auto_participants": "min(2,available-cpus)", "supported_symbologies": 0xfee70}
    if target in ("java", "android"):
        return {**common, "profile": "native-android-v12" if target == "android" else "native-jni-v12",
                "warmup": False, "abi": 16, "jni": 12}
    if target.startswith("wasm"):
        threaded = target.endswith("threads")
        return {**common, "profile": "rust-browser-threads-v13" if threaded else "rust-browser-serial-v13",
                "execution": "threads" if threaded else "serial", "worker_protocol": 13,
                "auto_participants": "min(2,hardware-concurrency)" if threaded else "serial-one",
                "rustflags": list(THREAD_FLAGS) if threaded else [],
                "build_std": "panic_abort,std" if threaded else None,
                "required_wasm_features": ["simd128"]}
    return {**common, "profile": "owned-rust-v11", "abi": 16}


def artifact_paths(directory: Path, target: str):
    """Select exact artifact members, sharing Wasm package files but not other modes."""
    _require_target(target)
    selected = product_members(directory)
    if target.startswith("wasm"):
        mode = "threads" if target.endswith("threads") else "serial"
        if any(p.relative_to(directory).parts[0] != "wasm" for p in selected):
            raise ValueError("unexpected member outside the Wasm package")
        return tuple(p for p in selected if p.relative_to(directory / "wasm").parts[0] not in ({"serial", "threads"} - {mode}))
    return selected


def required_product_files(target: str) -> set[str]:
    """Require final guides and delivery files independently of the recorded inventory."""
    _require_target(target)
    if target == "rust":
        return {"README.md", "LICENSE", f"notices/rust/{STABLE}/COPYRIGHT-library.html",
                *(f"notices/barry/{path.name}" for path in asset_paths() if path.parent.name != "assets")}
    if target == "flutter":
        from package_flutter import required_files
        return {f"flutter/{name}" for name in required_files()}
    if target.startswith("wasm"):
        mode = "threads" if target == "wasm-threads" else "serial"
        return {f"wasm/{name}" for name in (
            "README.md", "package.json", "index.d.ts", "index.mjs", "worker-client.mjs",
            "worker-entry.mjs", "rayon-helper.mjs", "thread-pool.mjs", "frame-input.mjs",
            "barry-error.mjs", "symbology-selection.mjs", "databar-result.mjs", "dotcode-result.mjs",
            f"{mode}/barry_wasm.js", f"{mode}/barry_wasm_bg.wasm", "LICENSE", "LICENSE-ASSETS.json",
            "THIRD-PARTY-NOTICES.md", "NOTICE-MANIFEST.json")}
    guide = f"{target}/README.md" if target in ("android", "python") else "README.md"
    if target != "java":
        return {guide}
    return {guide, "common/README.md",
            "common/notices/index.json", "common/notices/README.md",
            *(f"{variant}/{name}" for variant in ("all", "android", "linux", "macos", "windows")
              for name in ("README.md", "pom.xml"))}


def verify_wasm_projection(modes, documents) -> None:
    """Both mode proofs must authorize the exact bytes published as one package."""
    keys = ("wasm", "wasm-threads")
    if set(modes) != set(keys):
        raise ValueError("publication needs both Wasm mode proofs")
    union = {}
    for key in keys:
        for path, fact in documents[key]["artifact_inventory"].items():
            if path in union and union[path] != fact:
                raise ValueError(f"Wasm shared package bytes differ: {path}")
            union[path] = fact
    for key in keys:
        root = modes[key]
        if inventory(product_members(root), root) != union:
            raise ValueError(f"{key} package is not the exact verified mode union")


def verify_python_projection(documents, native_directory) -> None:
    """Bind wheel libraries and notices to the same selected native release."""
    if "python" not in documents:
        return
    from package_python import WHEEL_TAGS, verify_wheel

    if native_directory is None or not set(WHEEL_TAGS).issubset(documents["native"]["target_scope"]):
        raise ValueError("Python wheels require the selected six desktop native products")
    selected = documents["python"]
    for key in WHEEL_TAGS:
        verify_wheel(Path(selected["artifacts"][f"python_wheel_{key}"]), key, selected["library_version"],
                     native_directory=native_directory)


def verify_rust_projection(documents, native_directory, *, standalone=False) -> None:
    """Bind the complete Rust receipt to its already authenticated native sibling."""
    if "rust" not in documents:
        return
    from native_tools import DESKTOP_PLATFORMS, JNI_PLATFORMS, desktop_link_flags

    selected = documents["rust"]
    info = selected["rust_build_info"]
    keys = info["targets"]
    native = documents.get("native")
    expected_scope = keys if standalone else [*JNI_PLATFORMS, "ios"]
    if (native_directory is None or native is None or native.get("target_scope") != expected_scope
            or (standalone and set(documents) != {"rust", "native"})
            or (not standalone and keys != list(DESKTOP_PLATFORMS))):
        raise ValueError("Rust and native publication scopes differ")
    sibling = Path(selected["build_proof"]).parent.parent / "native/products/native"
    if Path(native_directory) != sibling or sibling != sibling.resolve():
        raise ValueError("Rust requires its same-generation native sibling")

    def bound_document(path, expected, label):
        if _local_link(path.parent) or _local_link(path):
            raise ValueError(f"linked Rust native {label}: {path}")
        data = path.read_bytes()
        if not _same_evidence(expected, {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}):
            raise ValueError(f"Rust native {label} fingerprint changed: {path}")
        return json.loads(data, object_pairs_hook=_unique_object)

    if not _same_evidence(native, bound_document(sibling / "native-manifest.json", info["native_manifest"], "manifest")):
        raise ValueError("Rust native manifest differs from the authenticated document")
    commands = {(row["lane"], PurePosixPath(row["log"]).name): row["command"] for row in selected["commands"]}
    for key in keys:
        variant = info["variants"][key]
        receipt = bound_document(sibling / key / "build.json", variant["native_receipt"], f"receipt for {key}")
        flags = desktop_link_flags(key, receipt["link_flags"][key])
        archive = "barry-static.lib" if key.startswith("windows-") else "libbarry.a"
        for log in ("c-static.log", "cpp.log"):
            command = commands[(f"rust/{key}", log)]
            locations = [i for i, arg in enumerate(command) if PurePosixPath(arg).name == archive]
            if len(locations) != 1 or command[locations[0] + 1:-2] != flags:
                raise ValueError(f"Rust static consumer link flags differ from the native receipt for {key}")


def verify_flutter_projection(documents, native_directory) -> None:
    """When shared products are selected, bind Flutter to both verified siblings."""
    if "flutter" not in documents or set(documents) == {"flutter"}:
        return
    if native_directory is None or not {"wasm", "wasm-threads", "native"} <= set(documents):
        raise ValueError("integrated Flutter must select both shared input products")
    from package_flutter import verify_shared_inputs
    verify_shared_inputs(documents, native_directory)


def rust_variant_audits(directory: Path, key: str) -> dict:
    """Audit the four executables and the Rust-only archive without running tools."""
    import native_audit
    from native_tools import targets

    roles = rust_variant_roles(key)
    target = targets()[key]
    if _local_link(directory) or set(p.name for p in directory.iterdir()) != set(roles.values()):
        raise ValueError(f"Rust {key} artifact inventory differs from its exact roles")
    if any(_local_link(directory / name) or not (directory / name).is_file() for name in roles.values()):
        raise ValueError(f"Rust {key} artifacts must be regular files")
    rust_variant_modes(directory, key)
    return {role: (native_audit.inspect_rlib if role == "rust_rlib" else native_audit.inspect_executable)(
        directory / name, target) for role, name in roles.items()}


def _rust_receipt_scope(info, host):
    from native_build import valid_fact
    from native_tools import DESKTOP_PLATFORMS

    if (not isinstance(info, dict) or set(info) != {"producer", "scope", "targets", "variants", "native_manifest"}
            or info["producer"] != host or not valid_fact(info["native_manifest"])):
        raise ValueError("invalid Rust producer or native manifest evidence")
    keys = info["targets"]
    restricted = info["scope"] == "host-only"
    expected = [PRODUCER_TARGETS[host]] if restricted else list(DESKTOP_PLATFORMS)
    if (info["scope"] not in ("desktop", "host-only") or keys != expected or not isinstance(info["variants"], dict)
            or set(info["variants"]) != set(expected)):
        raise ValueError("invalid ordered Rust desktop scope")
    return keys


def _validate_rust_commands(info, tools, commands, generation):
    """Compare the exact build lanes, Rust flags, final links and tool projection."""
    from native_build import linux_link_environment, valid_fact
    from native_tools import targets
    from zig_link import FIX, validate_record

    definitions = targets()
    compile_logs = ("build.log", "c-static.log", "c-shared.log", "cpp.log")
    rows = {(row["lane"], PurePosixPath(row["log"]).name): row for row in commands}
    version_key = ("rust", "rustc-version.log")
    crate_key = ("rust", "source-crate.log")
    if set(rows) != {version_key, crate_key, *((f"rust/{key}", log) for key in info["targets"] for log in compile_logs)}:
        raise ValueError("Rust command scope differs from its exact variant lanes")
    union, producer_root = {}, None
    release = PurePosixPath("build/releases") / generation

    def tool_is_recorded(arg, root, records):
        path = _producer_path(arg)
        return path.is_absolute() and (path.as_posix() in records or (
            path.is_relative_to(root) and path.relative_to(root).as_posix() in records))

    for key in info["targets"]:
        target, variant = definitions[key], info["variants"][key]
        triple, minimum, family = target["triple"], target["minimum"], target["family"]
        fields = {"triple", "tools", "provisioning", "rustflags", "audits", "native_receipt"}
        if family == "zig":
            fields.add("linux_links")
        if (not isinstance(variant, dict) or set(variant) != fields
                or variant["triple"] != triple or not valid_fact(variant["native_receipt"])
                or not isinstance(variant["tools"], dict) or not variant["tools"]):
            raise ValueError(f"invalid Rust target/tool evidence for {key}")
        records = variant["tools"]
        sysroot = set()
        for name, fact in records.items():
            if name not in tools or not _same_evidence(tools[name], fact):
                raise ValueError(f"Rust compiler inventory does not authorize {key} tool {name}")
            union[name] = fact
            parts = PurePosixPath(name).parts
            if parts[-5:-3] == ("lib", "rustlib") and parts[-1].startswith("libstd-") and name.endswith(".rlib"):
                sysroot.add(parts[-3])
        if sysroot != {triple}:
            raise ValueError(f"Rust {key} lacks the exact target standard-library inventory")
        mingw, apple = family == "mingw", family == "apple"
        pins = {"llvm-mingw": "20261104"} if mingw else {"zig": "0.14.1", "cargo-zigbuild": "0.20.1"}
        if not _same_evidence(variant["provisioning"],
                              {"rust": STABLE, "versions": pins, "files_identity": digest(records)}):
            raise ValueError(f"unpinned Rust {key} tool provisioning")
        arch = triple.split("-")[0]
        zig_target = f"{arch}-macos.{minimum}-none" if apple else f"{arch}-linux-gnu.{minimum}"
        subsystem = "-Wl,--subsystem,console:10.0"
        flags = "-C panic=unwind " + (f"-C target-feature=+crt-static -C link-arg={subsystem}" if mingw else
                                     f"-C link-arg=-target -C link-arg={zig_target}" if apple else
                                     "-C link-arg=-static-libgcc")
        build, c_static, c_shared, cpp = (rows[(f"rust/{key}", log)] for log in compile_logs)
        rustc_args, environment = build["command"], build["environment"]
        expected_env = {"RUSTFLAGS": flags, "RUSTUP_TOOLCHAIN": STABLE, "CARGO_NET_OFFLINE": "true",
                        "CARGO_INCREMENTAL": "0", "CARGO_PROFILE_RELEASE_OPT_LEVEL": "3",
                        "CARGO_PROFILE_RELEASE_DEBUG_ASSERTIONS": "false", "CARGO_PROFILE_RELEASE_CODEGEN_UNITS": "1",
                        "CARGO_PROFILE_RELEASE_LTO": "thin", "CARGO_PROFILE_RELEASE_PANIC": "unwind"}
        if apple:
            expected_env.update(MACOSX_DEPLOYMENT_TARGET=minimum, SDKROOT="")
        if (variant["rustflags"] != flags or any(environment.get(name) != value for name, value in expected_env.items())
                or any(row["purpose"] != "compile" or row["environment"] != environment
                       for row in (build, c_static, c_shared, cpp))
                or any(name in environment for name in ("DEVELOPER_DIR", "IPHONEOS_DEPLOYMENT_TARGET", "QEMU_LD_PREFIX"))
                or (not apple and any(name in environment for name in ("SDKROOT", "MACOSX_DEPLOYMENT_TARGET")))):
            raise ValueError(f"Rust {key} compile flags differ from its pinned release recipe")
        cargo_target = f"{triple}.{minimum}" if family == "zig" else triple
        if (PurePosixPath(rustc_args[0]).name != ("cargo" if mingw else "cargo-zigbuild")
                or rustc_args[1:] != ["build" if mingw else "zigbuild", "--release", "--locked", "--offline",
                                     "--message-format=json-render-diagnostics", "--target", cargo_target, "-p", "barry-consumer"]):
            raise ValueError(f"Rust {key} Cargo command is not a standalone target build")
        roles = rust_variant_roles(key)
        static_name = "barry-static.lib" if mingw else "libbarry.a"
        linker_key = "CARGO_TARGET_" + triple.upper().replace("-", "_") + "_LINKER"
        if {name for name in environment if name.startswith("CARGO_TARGET_") and name.endswith("_LINKER")} != (
                {linker_key} if mingw or family == "zig" else set()):
            raise ValueError(f"Rust {key} compiler linker environment differs from its target")
        for row, role, cpp_mode in ((c_static, "c_static_consumer", False), (c_shared, "c_shared_consumer", False),
                                    (cpp, "cpp_smoke", True)):
            args = row["command"]
            if len(args) < 3:
                raise ValueError(f"truncated Rust {key}/{role} command")
            relative = release / "rust/products" / key / roles[role]
            output = _producer_path(args[-1])
            if not output.is_absolute() or output.parts[-len(relative.parts):] != relative.parts:
                raise ValueError(f"Rust {key} control output escapes its variant")
            root = output.parents[len(relative.parts) - 1]
            if producer_root is not None and producer_root != root:
                raise ValueError("Rust compile commands name different producer checkouts")
            producer_root = root
            native = root / release / "native/products/native" / key
            shared = role == "c_shared_consumer"
            if mingw:
                linker = _producer_path(environment[linker_key])
                compiler = _producer_path(args[0])
                expected_linker = f"{arch}-w64-mingw32-clang"
                if (not linker.is_absolute() or linker.name != expected_linker
                        or compiler != linker.with_name(expected_linker + ("++" if cpp_mode else ""))
                        or not (tool_is_recorded(compiler.as_posix(), root, records)
                                or tool_is_recorded(linker.with_name("clang-target-wrapper.sh").as_posix(), root, records))):
                    raise ValueError(f"Rust {key} did not use its LLVM-MinGW driver")
                driver = [args[0], "-static", "-municode", subsystem]
            else:
                zig = environment.get("CARGO_ZIGBUILD_ZIG_PATH")
                if family == "zig":
                    work = root / "build/work" / generation / "rust" / key
                    linux_link_environment(environment, zig_target, root, work, records)
                    acceptable = True
                else:
                    acceptable = tool_is_recorded(zig, root, records)
                if not acceptable:
                    raise ValueError(f"Rust {key} Zig driver is not part of its tool recipe")
                driver = [zig, "c++" if cpp_mode else "cc", "-target", zig_target]
                if key == "linux-arm64":
                    driver.append(FIX)
            source = root / ("tools/consumers/cpp/barry_smoke.cpp" if cpp_mode else "tools/consumers/c/barry_consumer.c")
            prefix = [*driver, "-O2", "-std=c++17" if cpp_mode else "-std=c11", "-I" + native.as_posix(),
                      *(["-DBARRY_CONSUMER_SHARED"] if shared else ()), source.as_posix()]
            link = args[len(prefix):-2]
            expected_shared_link = ["-ldl"] if family == "zig" else []
            if (args[:len(prefix)] != prefix or args[-2] != "-o" or
                    (link != expected_shared_link if shared else
                     not link or link[0] != (native / static_name).as_posix())):
                raise ValueError(f"Rust {key}/{role} command does not link the intended native role")
        if (not tool_is_recorded(rustc_args[0], producer_root, records)
                or environment.get("CARGO_TARGET_DIR") !=
                (producer_root / "build/work" / generation / "rust" / key / "cargo").as_posix()
                or not tool_is_recorded(environment.get("RUSTC"), producer_root, records)):
            raise ValueError(f"Rust {key} compile command names unrecorded tools")
        if family == "zig":
            receipts = variant["linux_links"]
            if not isinstance(receipts, list) or len(receipts) != 5:
                raise ValueError(f"Rust {key} Linux link receipts are missing")
            real = environment["BARRY_REAL_ZIG"]
            links = {validate_record(row, target=zig_target, zig=real): row for row in receipts}
            for row in (c_static, c_shared, cpp):
                command = row["command"]
                entry = links.pop(command[-1], None)
                if entry is None or entry["incoming_command"] != [real, *command[1:]]:
                    raise ValueError(f"Rust {key} Linux consumer link arguments changed")
            deps = work / "cargo" / triple / "release/deps"
            library = (deps / "libbarry.so").as_posix()
            if library not in links or len(links) != 2 or not any(
                    _producer_path(name).parent == deps
                    and re.fullmatch(r"barry_consumer-[0-9a-f]{16}", PurePosixPath(name).name)
                    for name in links):
                raise ValueError(f"Rust {key} Linux Cargo link outputs changed")
    version = rows[version_key]
    if (version["purpose"] != "tool-version" or version["command"][1:] != ["-vV"]
            or version["command"][0] != version["environment"].get("RUSTC")
            or _producer_path(version["command"][0]).name != "rustc"
            or any(rows[(f"rust/{key}", "build.log")]["environment"].get("RUSTC") != version["command"][0]
                   for key in info["targets"])
            or not tool_is_recorded(version["command"][0], producer_root, tools)
            or not _same_evidence(union, tools)):
        raise ValueError("Rust producer tool inventory differs from the exact target union")
    crate = rows[crate_key]
    env = crate["environment"]
    cargo = _producer_path(crate["command"][0])
    if (crate["purpose"] != "package" or crate["command"][1:] != list(RUST_CRATE_PACKAGE_ARGS)
            or cargo != _producer_path(version["command"][0]).with_name("cargo")
            or not tool_is_recorded(cargo.as_posix(), producer_root, tools)
            or env.get("RUSTC") != version["command"][0] or env.get("RUSTUP_TOOLCHAIN") != STABLE
            or env.get("CARGO_NET_OFFLINE") != "true" or env.get("RUSTFLAGS") != ""
            or env.get("CARGO_TARGET_DIR") != (producer_root / "build/work" / generation / "rust/cargo").as_posix()):
        raise ValueError("Rust source crate command differs from its pinned offline packaging lane")


def toolchain_identity(toolchains: dict) -> str:
    """Bind the complete recorded producer inventory, without opening its paths."""
    return digest({key: value for key, value in toolchains.items() if key != "identity"})


def producer_tools(toolchains: dict, target: str) -> dict:
    """Validate unsigned producer provenance as data, never as executable inputs.

    Portable consumption must not require the producer's compiler/cache/JDK paths
    to exist. Local sealing additionally checks these exact files with
    authenticate_producer(). Neither route is a publisher signature.
    """
    _require_target(target)
    channel = "python" if target == "python" else NIGHTLY if target == "wasm-threads" else STABLE
    if (type(toolchains) is not dict or toolchains.get("channel") != channel
            or toolchains.get("identity") != toolchain_identity(toolchains)):
        raise ValueError("compiler provenance fingerprint/channel changed")
    records = toolchains.get("files")
    if type(records) is not dict or not records:
        raise ValueError("missing producer compiler/backend/runtime inventory")
    for name, fact in records.items():
        _producer_path(name)
        if (type(fact) is not dict or type(fact.get("size")) is not int or fact["size"] < 0
                or not isinstance(fact.get("sha256"), str) or re.fullmatch("[0-9a-f]{64}", fact["sha256"]) is None):
            raise ValueError("invalid producer tool identity")
        if "type" in fact:
            if set(fact) != {"sha256", "size", "type", "target"} or fact["type"] != "symlink" or not isinstance(fact["target"], str):
                raise ValueError("invalid producer tool symlink provenance")
            link = os.fsencode(fact["target"])
            if len(link) != fact["size"] or hashlib.sha256(link).hexdigest() != fact["sha256"]:
                raise ValueError("producer symlink identity changed")
        elif set(fact) != {"sha256", "size"}:
            raise ValueError("unexpected producer tool fields")
    if target == "python":
        version = toolchains.get("python_version")
        if not isinstance(version, str) or tuple(int(part) for part in version.split(".")[:2]) < (3, 12):
            raise ValueError("invalid producer Python identity")
        expected = json.loads((ROOT / "tools/native-provision.json").read_text())["python_packaging"]
        if toolchains.get("packages") != {name: pin["version"] for name, pin in expected.items()}:
            raise ValueError("unpinned producer packaging identity")
    else:
        compiler = toolchains.get("rustc_verbose")
        if (type(compiler) is not str or
                (channel == STABLE and not compiler.startswith("rustc 1.99.1 ")) or
                (channel == NIGHTLY and "nightly" not in compiler)):
            raise ValueError("unpinned producer compiler identity")
    return records


def authenticate_build(build_proof, *, required_targets=("rust",), java_launcher=None, expected_version=None) -> dict:
    """Authenticate one current portable product against the checkout's sources.

    Source/config/assets and final artifact members are independently
    enumerated. Producer tools are authenticated recorded provenance, not paths
    to execute on this host. Local publication uses authenticate_producer() as
    the additional live-tool boundary. These receipts are unsigned consistency
    evidence and do not establish trust in an unknown publisher.
    """
    proof_path = Path(build_proof).absolute()
    if proof_path != proof_path.resolve():
        raise ValueError("build proof path must not traverse links")
    proof = json.loads(proof_path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
    if type(proof) is not dict:
        raise ValueError("build evidence must be a JSON object")
    targets = _targets(required_targets)
    target = proof.get("target")
    if type(proof.get("schema_version")) is not int or proof["schema_version"] != (5 if target == "rust" else 4):
        raise ValueError("unsupported build proof schema")
    if targets != (target,) or proof.get("target_scope") != [target]:
        raise ValueError("build proof target scope does not match required execution target")
    required = {"schema_version", "library_version", "target", "target_scope", "created_at", "sources", "assets",
                "execution_config", "runtime", "toolchains", "artifacts", "artifact_inventory",
                "execution_identity", "commands", "build_identity"}
    if target == "rust":
        required.add("rust_build_info")
    if target == "flutter":
        required.add("embedded_inputs")
    if set(proof) != required:
        raise ValueError("unexpected build proof fields")
    commands = command_records(proof, proof_path.parent.parent.name)
    if proof.get("build_identity") != digest({key: value for key, value in proof.items() if key != "build_identity"}):
        raise ValueError("build evidence fingerprint mismatch")
    version = library_version(ROOT) if expected_version is None else validate_version(expected_version)
    if proof["library_version"] != version:
        raise ValueError(f"{proof_path}: library_version must be {version}")
    tools = producer_tools(proof.get("toolchains"), target)
    expected_sources = inventory(source_paths(targets, version=version))
    expected_assets = {} if target == "python" else inventory(asset_paths())
    if not _same_evidence(proof.get("sources"), expected_sources) or not _same_evidence(proof.get("assets"), expected_assets):
        raise ValueError("source/assets membership or contents changed")
    config = execution_config(target)
    if not _same_evidence(proof.get("execution_config"), config):
        raise ValueError("target dependency/configuration identity changed")
    runtime = runtime_for(target)
    if not _same_evidence(proof.get("runtime"), runtime):
        raise ValueError("target runtime/profile/flags changed")
    info, rust_keys = None, None
    if target == "rust":
        compiler = proof["toolchains"]["rustc_verbose"]
        hosts = [line.removeprefix("host: ") for line in compiler.splitlines() if line.startswith("host: ")]
        if len(hosts) != 1 or hosts[0] not in PRODUCER_TARGETS:
            raise ValueError("invalid recorded compiler producer host")
        info = proof["rust_build_info"]
        rust_keys = _rust_receipt_scope(info, hosts[0])
        _validate_rust_commands(info, tools, commands, proof_path.parent.parent.name)
    if target == "java" and java_launcher is not None:
        launcher = Path(java_launcher)
        if not launcher.is_absolute() or not launcher.is_file() or not os.access(launcher, os.X_OK):
            raise ValueError("Java launcher must be an explicit executable; preparation binds its actual runtime")
    directory = proof_path.parent / "products"
    artifacts = inventory(artifact_paths(directory, target), directory)
    if not _same_evidence(proof.get("artifact_inventory"), artifacts):
        raise ValueError("target artifact membership or contents changed")
    if not required_product_files(target) <= artifacts.keys():
        raise ValueError("required final product guides or deployment files are missing")
    roles = artifact_roles(target, version=version, rust_keys=rust_keys)
    if not _same_evidence(proof.get("artifacts"), roles):
        raise ValueError("target artifact role membership changed")
    for role, relative in roles.items():
        path = directory / relative
        if role in ("browser_package", "android_native_package", "flutter_package"):
            if not path.is_dir():
                raise ValueError(f"missing packaged directory: {role}")
        elif relative not in artifacts:
            raise ValueError(f"missing packaged artifact: {role}")
    if target == "java" and artifacts[roles["java_consumer_library"]] != artifacts[roles["java_jar"]]:
        raise ValueError("protocol consumer classpath does not contain the selected all runtime")
    from product_versions import verify_product
    verify_product(target, directory, roles, version)
    if target == "rust":
        crate = roles["rust_source_crate"]
        if ({path.name for path in directory.iterdir()} != {*rust_keys, "README.md", "LICENSE", "notices", crate}
                or artifacts["LICENSE"] != expected_assets["LICENSE"]
                or not any(name.startswith("notices/toolchains/") for name in artifacts)
                or any(PurePosixPath(name).name.casefold() in {
                    "libbarry.a", "libbarry.so", "libbarry.dylib", "libbarry.dll.a",
                    "barry.dll", "libbarry.dll", "barry.lib", "barry-static.lib", "libbarry.rlib",
                } for name in artifacts if name.startswith("notices/"))):
            raise ValueError("Rust product inventory differs from the desktop and notices layout")
        crate_inputs = {}
        for member, path in rust_crate_sources().items():
            relative = path.relative_to(ROOT).as_posix()
            crate_inputs[member] = expected_sources[relative] if relative in expected_sources else expected_assets[relative]
        verify_rust_source_crate(directory / crate, version, crate_inputs)
        for path in asset_paths():
            if path.parent.name != "assets":
                relative = path.relative_to(ROOT).as_posix()
                if not _same_evidence(artifacts[f"notices/barry/{path.name}"], expected_assets[relative]):
                    raise ValueError(f"Rust product notice differs from source: {path.name}")
        for key in rust_keys:
            if not _same_evidence(info["variants"][key]["audits"], rust_variant_audits(directory / key, key)):
                raise ValueError(f"Rust binary audit metadata changed for {key}")
    extra = {}
    if target == "rust":
        extra["rust_build_info"] = info
    if target == "flutter":
        from package_flutter import verify, verify_commands
        verify(directory / roles["flutter_package"], proof["embedded_inputs"])
        verify_commands(commands)
        extra["embedded_inputs"] = proof["embedded_inputs"]
    identity = digest({"target": target, "library_version": version, "sources": expected_sources, "assets": expected_assets,
                       "execution_config": config, "runtime": runtime, "tools": tools, "artifacts": artifacts, **extra})
    if proof.get("execution_identity") != identity:
        raise ValueError("execution identity digest mismatch")
    return {**proof, "build_proof": str(proof_path), "artifacts": {role: str(directory / path) for role, path in roles.items()}}


def authenticate_producer(build_proof, *, required_targets=("rust",), expected_version=None) -> dict:
    """Seal/publish locally only while the exact producer tools remain unchanged."""
    value = authenticate_build(build_proof, required_targets=required_targets, expected_version=expected_version)
    scope = {"rust_keys": value["rust_build_info"]["targets"]} if value["target"] == "rust" else {}
    actual = inventory(tool_paths(value["target"], **scope))
    if not _same_evidence(value["toolchains"]["files"], actual):
        raise ValueError("compiler/backend/runtime tool membership or contents changed during production")
    return value
