#!/usr/bin/env python3
# MIT License - see LICENSE file in the project root for details.
# Copyright (c) 2026 Barry contributors
# SPDX-License-Identifier: MIT
"""Assemble all five Java runtimes from one Maven compile and a sealed JNI release."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
import shutil
import tempfile
import xml.etree.ElementTree as ET
import zipfile

from java_product import (
    ANDROID_CLASSES, AWT_CLASSES, EXPORTED_PACKAGES, NAMESPACE, NS, PACKAGE, read_java_product,
)
from stage_java_natives import authenticate, stage

CLASSES = "de/firehead/barry/"
LICENSE = "META-INF/LICENSE"
NATIVE = "META-INF/barry/native/"
METADATA = "META-INF/barry/native.properties"
NOTICES = "META-INF/barry/notices"
RULES = "META-INF/proguard/barry.pro"
VARIANTS = {
    "all": "Windows, macOS and glibc Linux (x86_64 and arm64), with the AWT adapter",
    "android": "Android (arm64-v8a and x86_64), with the CameraX adapter",
    "linux": "glibc Linux (x86_64 and arm64), with the AWT adapter",
    "macos": "macOS (x86_64 and arm64), with the AWT adapter",
    "windows": "Windows (x86_64 and arm64), with the AWT adapter",
}


def _path(path: Path, *, directory: bool) -> Path:
    if path.is_symlink() or not (path.is_dir() if directory else path.is_file()):
        raise ValueError(f"expected an existing regular {'directory' if directory else 'file'}: {path}")
    return path.resolve(strict=True)


def _files(root: Path) -> dict[str, Path]:
    files = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise ValueError(f"expected only regular directories and files: {path}")
        if path.is_file():
            files[path.relative_to(root).as_posix()] = path
    return files


def _classes(root: Path) -> dict[str, Path]:
    result = {}
    for name, path in _files(root).items():
        if name in (LICENSE, METADATA, RULES) or name.startswith((NATIVE, NOTICES + "/")):
            # Maven's staged test resources are not the source of the runtime projections.
            continue
        if not name.startswith(CLASSES) or not name.endswith(".class"):
            raise ValueError(f"unexpected compiled Java input: {name}")
        with path.open("rb") as source:
            header = source.read(8)
        if len(header) != 8 or header[:4] != b"\xca\xfe\xba\xbe" or header[6:8] != b"\0\x34":
            raise ValueError(f"expected Java8 Barry class file: {name}")
        result[name] = path
    for class_name in ("NativeLibrary", "Scanner", "RegionDecoder", *AWT_CLASSES, *ANDROID_CLASSES,
                       "output/AztecDetails", "output/MaxiCodeDetails", "output/ExactPayloadDetails"):
        if CLASSES + class_name + ".class" not in result:
            raise ValueError(f"the complete compiled Barry classes are missing {class_name}")
    return result


def _build_model(path: Path) -> tuple[ET.Element, str, str, tuple[int, int, int, int, int, int]]:
    model, group, version = read_java_product(path)
    text = model.findtext("properties/project.build.outputTimestamp", default="", namespaces=NS)
    stamp = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("the Maven output timestamp must specify a timezone")
    stamp = stamp.astimezone(timezone.utc)
    if not 1980 <= stamp.year <= 2107:
        raise ValueError("the Maven output timestamp is outside the ZIP date range")
    return model, group, version, (stamp.year, stamp.month, stamp.day, stamp.hour, stamp.minute, stamp.second)


def _append_model(target: ET.Element, source: ET.Element) -> None:
    """Copy a build model subtree into the default namespace of a standalone consumer POM."""
    node = ET.SubElement(target, source.tag.removeprefix(f"{{{NAMESPACE}}}"))
    node.text = (source.text or "").strip() or None
    for child in source:
        _append_model(node, child)


def _consumer_pom(model: ET.Element, group: str, version: str, variant: str) -> bytes:
    """Use the authoritative compile API versions, never build or test configuration."""
    root = ET.Element("project", {"xmlns": NAMESPACE})
    identity = {"modelVersion": "4.0.0", "groupId": group, "artifactId": f"barry-{variant}",
                "version": version, "packaging": "jar", "name": f"Barry ({variant})",
                "description": f"Native barcode recognition for {VARIANTS[variant]}."}
    for tag, value in identity.items():
        ET.SubElement(root, tag).text = value
    licenses = model.find("licenses", NS)
    if licenses is None or not len(licenses):
        raise ValueError("the Maven build POM is missing its license metadata")
    _append_model(root, licenses)
    if variant == "android":
        dependencies = ET.SubElement(root, "dependencies")
        for dependency in model.findall("dependencies/dependency", NS):
            if (dependency.findtext("scope", namespaces=NS) == "provided"
                    and dependency.findtext("optional", namespaces=NS) == "true"):
                _append_model(dependencies, dependency)
        repositories = model.find("repositories", NS)
        if repositories is None or not len(dependencies):
            raise ValueError("the Maven build POM is missing its optional Android compile APIs")
        _append_model(root, repositories)
    ET.indent(root, "  ")
    return (b'<?xml version="1.0" encoding="UTF-8"?>\n'
            b'<!-- MIT License - see LICENSE file in the project root for details. -->\n'
            b'<!-- Copyright (c) 2026 Barry contributors; SPDX-License-Identifier: MIT -->\n'
            + ET.tostring(root, encoding="utf-8") + b"\n")


def _manifest(version: str, variant: str) -> bytes:
    root_uses = [f"{PACKAGE}.input", f"{PACKAGE}.output", f"{PACKAGE}.symbologies"]
    imports = []
    if variant != "android":
        imports.append("java.awt.image")
        root_uses.append("java.awt.image")
    if variant == "android":
        imports.extend(("androidx.camera.core", "android.graphics", "android.system"))
        root_uses.append("androidx.camera.core")
    exported_uses = {
        PACKAGE: root_uses,
        f"{PACKAGE}.input": [f"{PACKAGE}.input.symbologies"],
        f"{PACKAGE}.input.symbologies": [f"{PACKAGE}.symbologies"],
        f"{PACKAGE}.output": [PACKAGE, f"{PACKAGE}.symbologies"],
        f"{PACKAGE}.symbologies": [],
    }
    exports = []
    for package in EXPORTED_PACKAGES:
        dependencies = exported_uses[package]
        clause = f'{package};version="{version}"'
        if dependencies:
            clause += f';uses:="{",".join(dependencies)}"'
        exports.append(clause)
    headers = {
        "Manifest-Version": "1.0",
        "Bundle-ManifestVersion": "2",
        "Bundle-SymbolicName": f"{PACKAGE}.{variant}",
        "Bundle-Version": version,
        "Implementation-Version": version,
        "Require-Capability": 'osgi.ee;filter:="(&(osgi.ee=JavaSE)(version>=1.8))"',
        "Export-Package": ",".join(exports),
        "Import-Package": ",".join(name + ";resolution:=optional" for name in imports),
    }
    lines = []
    for header, value in headers.items():
        content = (header + ": " + value).encode("ascii")
        lines.append(content[:72])
        lines.extend(b" " + content[n:n + 71] for n in range(72, len(content), 71))
    return b"\r\n".join(lines) + b"\r\n\r\n"


def _runtime(path: Path, classes: dict[str, Path], resources: Path, stamp: tuple[int, ...],
             version: str, variant: str) -> None:
    entries = _files(resources)
    omit = AWT_CLASSES if variant == "android" else ANDROID_CLASSES
    excluded = {CLASSES + name for name in omit}
    entries.update((name, source) for name, source in classes.items()
                   if name.removesuffix(".class").split("$", 1)[0] not in excluded)

    def info(name):
        entry = zipfile.ZipInfo(name, stamp)
        entry.compress_type = zipfile.ZIP_DEFLATED
        entry.create_system = 3
        entry.external_attr = 0o100644 << 16
        return entry

    with zipfile.ZipFile(path, "x") as archive:
        archive.writestr(info("META-INF/MANIFEST.MF"), _manifest(version, variant))
        for name, source in sorted(entries.items()):
            entry = info(name)
            entry.file_size = source.stat().st_size
            with source.open("rb") as reader, archive.open(entry, "w") as writer:
                shutil.copyfileobj(reader, writer)


def package(classes: Path, release: Path, sources: Path, javadoc: Path, pom: Path, output: Path) -> dict[str, Path]:
    """Emit five runtime/POM pairs and one copy of the shared attachments and notices."""
    classes = _path(classes, directory=True)
    release = _path(release, directory=True)
    sources, javadoc, pom = (_path(path, directory=False) for path in (sources, javadoc, pom))
    if output.is_symlink():
        raise ValueError("Java packaging output must not be a symlink")
    output = output.resolve()
    if output.exists() or any(output == tree or tree in output.parents or output in tree.parents
                              for tree in (classes, release, sources, javadoc, pom)):
        raise ValueError("Java packaging output must be fresh and separate from all inputs")
    if (classes == release or classes in release.parents or release in classes.parents
            or len({sources, javadoc, pom}) != 3
            or any(classes in path.parents or release in path.parents for path in (sources, javadoc, pom))):
        raise ValueError("Java packaging inputs must be distinct and disjoint")
    for attachment, suffix, summary in ((sources, ".java", "package-info.java"),
                                         (javadoc, ".html", "package-summary.html")):
        with zipfile.ZipFile(attachment) as archive:
            required = {package.replace(".", "/") + "/" + summary for package in EXPORTED_PACKAGES}
            adapters = (*AWT_CLASSES, *ANDROID_CLASSES) if suffix == ".java" else (*AWT_CLASSES[:2], *ANDROID_CLASSES[:2])
            required.update(CLASSES + name + suffix for name in
                            ("Scanner", "RegionDecoder", "output/ExactPayloadDetails", *adapters))
            missing = required.difference(archive.namelist())
            if missing:
                raise ValueError(f"{attachment.name} is missing: {', '.join(sorted(missing))}")
    compiled = _classes(classes)
    model, group, version, stamp = _build_model(pom)
    poms = {variant: _consumer_pom(model, group, version, variant) for variant in VARIANTS}
    release_manifest = authenticate(release, "full")

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".barry-java-", dir=output.parent) as directory:
        work = Path(directory)
        products = work / "products"
        common = products / "common"
        common.mkdir(parents=True)
        shutil.copyfile(sources, common / "barry-sources.jar")
        shutil.copyfile(javadoc, common / "barry-javadoc.jar")
        resources = work / "resources"
        names = {}
        for variant in VARIANTS:
            scope = "desktop" if variant == "all" else variant
            if stage(release, resources, scope, runtime_notices=True) != release_manifest:
                raise ValueError("native release changed during Java variant assembly")
            if variant == "all":
                shutil.copytree(resources / NOTICES, common / "notices")
            variant_dir = products / variant
            variant_dir.mkdir()
            name = f"barry-{variant}.jar"
            _runtime(variant_dir / name, compiled, resources, stamp, version, variant)
            (variant_dir / "pom.xml").write_bytes(poms[variant])
            names[variant] = output / variant / name
            shutil.rmtree(resources)
        # Reserve the final pathname exclusively so concurrent callers never clobber a result.
        output.mkdir()
        try:
            products.replace(output)
        except BaseException:
            output.rmdir()
            raise
    return names


def main() -> None:
    """Use the same explicit offline packaging seam from the build runner."""
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("classes", "release", "sources", "javadoc", "pom", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    try:
        for path in package(**vars(parser.parse_args())).values():
            print(path)
    except (ValueError, OSError, ET.ParseError, zipfile.BadZipFile) as error:
        parser.exit(1, f"Barry Java packaging failed: {error}\n")


if __name__ == "__main__":
    main()
