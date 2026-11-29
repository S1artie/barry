# MIT License - see LICENSE file in the project root for details.
# Copyright (c) 2026 Barry contributors
# SPDX-License-Identifier: MIT
"""Java build-model identity and variant boundaries (no build-tool dependencies)."""
from pathlib import Path
import re
import stat
import xml.etree.ElementTree as ET
import zipfile

NAMESPACE = "http://maven.apache.org/POM/4.0.0"
NS = {"": NAMESPACE}
PACKAGE = "de.firehead.barry"
EXPORTED_PACKAGES = tuple(PACKAGE + suffix for suffix in ("", ".input", ".input.symbologies", ".output", ".symbologies"))
AWT_CLASSES = ("ScannerAWT", "RegionDecoderAWT", "AwtGrayInput")
ANDROID_CLASSES = ("ScannerAndroid", "RegionDecoderAndroid", "AndroidGrayInput")


def read_java_product(pom: Path) -> tuple[ET.Element, str, str]:
    """Read the producer's concrete Maven identity, also valid as an OSGi version."""
    model = ET.parse(pom).getroot()
    group = model.findtext("groupId", namespaces=NS)
    version = model.findtext("version", namespaces=NS)
    if (model.tag != f"{{{NAMESPACE}}}project"
            or model.findtext("artifactId", namespaces=NS) != "barry-all"
            or not group or not re.fullmatch(r"[a-zA-Z0-9_.-]+", group)
            or not version or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:\.[a-zA-Z0-9_-]+)?", version)):
        raise ValueError("expected a Maven barry-all build POM with a concrete group and OSGi-compatible version")
    return model, group, version


def java_product_version(pom: Path) -> str:
    """Return the release identity for Java products only (not a native ABI version)."""
    return read_java_product(pom)[2]


def _pom_field(pom: ET.Element, field: str, source: str) -> ET.Element:
    current = pom
    for name in field.split("/"):
        matches = current.findall(f"{{{NAMESPACE}}}{name}")
        if len(matches) != 1:
            raise ValueError(f"Expected one {field} in {source}.")
        current = matches[0]
    if len(current) or not (current.text or "").strip():
        raise ValueError(f"Invalid {field} in {source}.")
    return current


def pom_coordinates(pom: ET.Element, source: str) -> tuple[str, str, str]:
    """Read direct Maven 4 coordinates without resolving the effective model."""
    if pom.tag != f"{{{NAMESPACE}}}project" or _pom_field(pom, "modelVersion", source).text != "4.0.0":
        raise ValueError(f"Not a Maven 4.0.0 POM: {source}.")
    return tuple(_pom_field(pom, field, source).text for field in ("groupId", "artifactId", "version"))


def jar_manifest(jar: zipfile.ZipFile) -> dict[str, str]:
    """Read unambiguous main JAR manifest headers, case-insensitively."""
    entries = [info for info in jar.infolist() if info.filename == "META-INF/MANIFEST.MF"]
    if not entries:
        raise ValueError("Missing JAR manifest.")
    if len(entries) != 1 or stat.S_IFMT(entries[0].external_attr >> 16) not in (0, stat.S_IFREG):
        raise ValueError("Ambiguous or non-regular JAR manifest.")
    text = jar.read(entries[0]).replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    main = text.split(b"\n\n", 1)[0].replace(b"\n ", b"").decode("utf-8")
    headers = {}
    for line in main.splitlines():
        key, separator, value = line.partition(": ")
        key = key.lower()
        if not separator or not re.fullmatch(r"[a-z0-9_-]+", key, re.ASCII) or key in headers:
            raise ValueError("Invalid or duplicate JAR manifest header.")
        headers[key] = value
    return headers


def verify_bundle(jar: zipfile.ZipFile, variant: str, version: str) -> None:
    """Authenticate the three version-bearing parts of an assembled runtime."""
    headers = jar_manifest(jar)
    if (headers.get("bundle-symbolicname") != f"{PACKAGE}.{variant}"
            or headers.get("bundle-version") != version or headers.get("implementation-version") != version):
        raise ValueError(f"Java bundle and POM identity differ for {variant}; expected version {version}.")
    clauses = re.split(r',(?=(?:[^"]*"[^"]*")*[^"]*$)', headers.get("export-package", ""))
    packages = set()
    for clause in clauses:
        package, *attributes = clause.split(";")
        versions = [item for item in attributes if re.match(r"\s*(?:version|specification-version)\s*[:=]", item)]
        if package in packages or versions != [f'version="{version}"']:
            raise ValueError(f"Java exported packages differ from the POM version {version} for {variant}.")
        packages.add(package)
    if packages != set(EXPORTED_PACKAGES):
        raise ValueError(f"Unexpected Java package exports for {variant}.")
