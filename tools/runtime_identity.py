# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Measure installed runtime files without loading a decoder.

Java identity binds settings from the actual selected executable and every
installed runtime/configuration file, not just a version string. No downloads,
global configuration or cached authentication are performed. Python package
qualification can reuse the same cycle-safe file measurement primitives.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess

_OPTION_ENV = ("JDK_JAVA_OPTIONS", "JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS")


def _resolved(path):
    """Resolve an existing target, translating missing/cyclic links into ValueError."""
    try:
        return Path(path).resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"runtime file is missing or has an invalid symlink: {path}") from exc


def _cache(path):
    """Exclude Python bytecode/cache entries from the source/runtime byte closure."""
    return "__pycache__" in path.parts or path.suffix.lower() in (".pyc", ".pyo")


def _measure(paths):
    """Hash regular files with pre/post stat checks, rejecting concurrent changes."""
    result = {}
    for path in sorted(set(paths), key=str):
        path = _resolved(path)
        if not path.is_file():
            raise ValueError(f"runtime inventory requires a regular file: {path}")
        try:
            before = path.stat()
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            after = path.stat()
        except OSError as exc:
            raise ValueError(f"cannot read runtime file: {path}") from exc
        if ((before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns,
             before.st_ctime_ns) !=
                (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns,
                 after.st_ctime_ns)):
            raise ValueError(f"runtime file changed during measurement: {path}")
        result[str(path)] = {"sha256": digest, "bytes": after.st_size}
    if not result:
        raise ValueError("runtime inventory is empty")
    return dict(sorted(result.items()))


def _tree(root, *, exclude=()):
    """Walk links explicitly, rejecting cycles rather than silently omitting files."""
    root = _resolved(root)
    result = set()

    def visit(directory, ancestors):
        """Walk resolved children with ancestor-cycle checks and explicit exclusions."""
        directory = _resolved(directory)
        if directory in ancestors:
            raise ValueError(f"runtime directory symlink cycle: {directory}")
        try:
            entries = sorted(directory.iterdir(), key=lambda item: item.name)
        except OSError as exc:
            raise ValueError(f"cannot list runtime directory: {directory}") from exc
        for entry in entries:
            if _cache(entry) or entry.name in exclude:
                continue
            target = _resolved(entry)
            if target.is_dir():
                visit(target, ancestors | {directory})
            elif target.is_file():
                result.add(target)
            else:
                raise ValueError(f"unsupported runtime file: {entry}")

    visit(root, set())
    return result


def _java_properties(executable, options, environment):
    """Probe required stable JVM properties with option injection removed by caller."""
    try:
        completed = subprocess.run(
            [str(executable), *options, "-XshowSettings:properties", "-version"],
            env=environment, capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f"cannot probe Java runtime {executable}: {exc}") from exc
    if completed.returncode:
        raise ValueError(f"Java version/settings probe failed for {executable}: "
                         f"{completed.stderr.strip()}")
    properties = {}
    for line in (completed.stdout + "\n" + completed.stderr).splitlines():
        match = re.fullmatch(r"\s*([\w.]+) = (.*)", line)
        if match:
            key, value = match.groups()
            if key in properties and properties[key] != value:
                raise ValueError(f"Java probe reports conflicting property {key}")
            properties[key] = value
    required = ("java.home", "java.version", "java.runtime.version", "java.vendor",
                "java.vm.name", "java.vm.version", "java.vm.vendor",
                "java.specification.version", "os.arch")
    if any(not properties.get(key) for key in required):
        raise ValueError(f"Java probe lacks required runtime properties: {executable}")
    version = properties["java.specification.version"]
    major = version[2:] if version.startswith("1.") else version
    if not major.isdigit() or int(major) < 8:
        raise ValueError(f"consumer requires Java 8 or newer, got {version}")
    # Exclude incidental process properties (cwd, user home, classpath, etc.).
    return {key: properties[key] for key in sorted(required)}


def java_runtime_identity(launcher, options):
    """Resolve a launcher's selected JDK, pin it, and bind its installed bytes.

    The first settings-only probe honors JAVA_HOME selection; the second uses the
    real selected executable and must agree. Injected JVM-option variables are
    removed from both probes. Consumers must apply the same environment policy.
    """
    options = list(options)
    if any(not isinstance(option, str) for option in options):
        raise ValueError("Java runtime options must be strings")
    environment = os.environ.copy()
    for key in _OPTION_ENV:
        environment.pop(key, None)
    selected = shutil.which(os.fspath(launcher), path=environment.get("PATH"))
    if selected is None:
        raise ValueError(f"Java launcher is missing or not executable: {launcher}")
    properties = _java_properties(selected, options, environment)
    home = _resolved(properties["java.home"])
    executable = _resolved(home / "bin" / ("java.exe" if os.name == "nt" else "java"))
    if not executable.is_file() or not os.access(executable, os.X_OK):
        raise ValueError(f"selected JDK java is not executable: {executable}")
    pinned = _java_properties(executable, options, environment)
    if _resolved(pinned["java.home"]) != home:
        raise ValueError(f"selected Java executable reports a different home: {executable}")
    properties["java.home"] = str(home)
    pinned["java.home"] = str(home)
    if properties != pinned:
        raise ValueError("Java launcher and pinned executable report different runtimes")
    legacy = pinned["java.specification.version"] in ("1.8", "8")
    release = home / "release"
    # JDK8 reports its nested JRE as java.home; its release belongs to the
    # enclosing JDK. A standalone JRE's own release still takes precedence,
    # and an existing broken link must fail rather than select another file.
    if legacy and home.name.casefold() == "jre" and not os.path.lexists(release):
        release = home.parent / "release"
    required_files = ((release, home / "lib" / "security") if legacy else
                      (release, home / "lib" / "modules", home / "conf"))
    directories = ("bin", "lib") if legacy else ("bin", "conf", "lib")
    for required in required_files:
        target = _resolved(required)
        if not (target.is_file() or target.is_dir()):
            raise ValueError(f"selected JDK lacks authoritative runtime files: {required}")
    # Bind runtime code/configuration, not optional development archives or
    # source.zip links (which may legitimately be dangling).
    files = {_resolved(release)}
    for directory in directories:
        files.update(_tree(home / directory, exclude=("src.zip",)))
    files.add(executable)
    return {"executable": str(executable), "home": str(home),
            "properties": pinned, "files": _measure(files)}
