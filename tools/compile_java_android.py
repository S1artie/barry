# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Compile the optional Android owners and converter against provisioned real APIs.

No dependency acquisition occurs here. AAR classes are extracted into the work
area, never into Barry's output tree. The three maintained sources compile together.
"""
from __future__ import annotations

import argparse
from io import BytesIO
import os
from pathlib import Path
import stat
import subprocess
import sys
import zipfile

from java_product import ANDROID_CLASSES


ARTIFACTS = {
    "camera-core": "androidx/camera/camera-core/1.3.4/camera-core-1.3.4.aar",
    "annotation-experimental": (
        "androidx/annotation/annotation-experimental/1.1.0/annotation-experimental-1.1.0.aar"),
    "android-all": "org/robolectric/android-all/4.4_r1-robolectric-r2/android-all-4.4_r1-robolectric-r2.jar",
    "annotation": "androidx/annotation/annotation/1.2.0/annotation-1.2.0.jar",
}
PROVISION = "explicitly run .venv/bin/python tools/provision_native.py --maven"


def require_unlinked(path: Path) -> None:
    """Reject links in a selected input/output path, including its ancestors."""
    for member in (path, *path.parents):
        if member.is_symlink():
            raise ValueError(f"symlink input or output: {member}")


def require_file(path: Path) -> None:
    """Require a regular provisioned file without resolving away links."""
    require_unlinked(path)
    if not path.is_file():
        raise ValueError(f"missing compile dependency or input: {path}")


def validate_jar(data: bytes, label: str) -> None:
    """Check ZIP structure and member checksums before using an API JAR."""
    try:
        with zipfile.ZipFile(BytesIO(data)) as archive:
            bad = archive.testzip()
            if bad is not None:
                raise ValueError(f"bad archive entry in {label}: {bad}")
            for entry in archive.infolist():
                if stat.S_ISLNK(entry.external_attr >> 16):
                    raise ValueError(f"symlink archive entry in {label}: {entry.filename}")
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as error:
        raise ValueError(f"bad compile API archive: {label}") from error


def aar_classes(path: Path) -> bytes:
    """Read one root classes.jar, rejecting duplicates and linked entries."""
    try:
        with zipfile.ZipFile(path) as archive:
            entries = [entry for entry in archive.infolist() if entry.filename == "classes.jar"]
            if len(entries) != 1 or entries[0].is_dir():
                raise ValueError(f"AAR must contain exactly one classes.jar: {path}")
            if any(stat.S_ISLNK(entry.external_attr >> 16) for entry in archive.infolist()):
                raise ValueError(f"symlink archive entry in {path}")
            bad = archive.testzip()
            if bad is not None:
                raise ValueError(f"bad archive entry in {path}: {bad}")
            data = archive.read(entries[0])
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as error:
        raise ValueError(f"bad compile API archive: {path}") from error
    validate_jar(data, str(path) + "!classes.jar")
    return data


def compile_adapters(*, java_home: Path, repository: Path, classes: Path,
                     work: Path, source_dir: Path) -> None:
    """Validate the pinned inputs, extract AAR APIs and invoke the selected javac."""
    for path in (java_home, repository, classes, work, source_dir):
        require_unlinked(path)
    sources = [source_dir / (name + ".java") for name in ANDROID_CLASSES]
    for source in sources:
        require_file(source)
    dependencies = {name: repository / relative for name, relative in ARTIFACTS.items()}
    for path in dependencies.values():
        require_file(path)
    # Validate every dependency before extraction or compiler invocation.
    extracted = {name: aar_classes(path) for name, path in dependencies.items()
                 if path.suffix == ".aar"}
    for path in dependencies.values():
        if path.suffix == ".jar":
            validate_jar(path.read_bytes(), str(path))
    javac = java_home / "bin" / ("javac.exe" if os.name == "nt" else "javac")
    require_file(javac)
    if not classes.is_dir():
        raise ValueError(f"ordinary main compilation output missing: {classes}")
    classpath = [classes]
    for name, data in extracted.items():
        destination = work / name / "classes.jar"
        require_unlinked(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
        classpath.append(destination)
    classpath.extend(dependencies[name] for name in ("android-all", "annotation"))
    subprocess.run([str(javac), "--release", "8", "-proc:none", "-implicit:none",
                    "-sourcepath", "", "-classpath", os.pathsep.join(map(str, classpath)),
                    "-d", str(classes), *map(str, sources)], check=True)


def main(argv=None) -> int:
    """Run from Maven with explicit tool, cache, source and output locations."""
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("java-home", "repository", "classes", "work", "source-dir"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        compile_adapters(java_home=args.java_home, repository=args.repository,
                         classes=args.classes, work=args.work, source_dir=args.source_dir)
    except subprocess.CalledProcessError as error:
        return error.returncode
    except (OSError, ValueError) as error:
        print(f"Android compile provisioning failure: {error}; {PROVISION}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
