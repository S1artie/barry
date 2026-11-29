#!/usr/bin/env python3
# MIT License - see LICENSE file in the project root for details.
# Copyright (c) 2026 Barry contributors
# SPDX-License-Identifier: MIT
"""Seal or compare the Java-facing release API; never load a Barry class or JNI library."""
from __future__ import annotations

import argparse
import difflib
from pathlib import Path
import re
import subprocess
import xml.etree.ElementTree as ET
import zipfile

from java_product import ANDROID_CLASSES, AWT_CLASSES, EXPORTED_PACKAGES, PACKAGE, read_java_product


def exported_classes(jar: Path, version: str) -> tuple[list[str], str | None]:
    """Identify the full class inventory or a packaged platform API projection."""
    profile = None
    with zipfile.ZipFile(jar) as archive:
        members = archive.namelist()
        if len(set(members)) != len(members):
            raise ValueError("duplicate entries in API input JAR")
        if "META-INF/MANIFEST.MF" in members:
            main = archive.read("META-INF/MANIFEST.MF").replace(b"\r\n", b"\n").split(b"\n\n", 1)[0]
            headers = dict(line.split(": ", 1) for line in main.replace(b"\n ", b"").decode("utf-8").splitlines())
            if "Barry-API-Profile" in headers:
                if (headers["Barry-API-Profile"] != "android" or headers.get("Implementation-Version") != version
                        or "META-INF/barry/native.properties" not in members or "Bundle-Version" in headers
                        or "Export-Package" in headers):
                    raise ValueError("expected version-matched Android AAR classes, not a runtime bundle")
                profile = "android"
            if "Bundle-Version" in headers or "Export-Package" in headers:
                if (headers.get("Bundle-Version") != version
                        or headers.get("Bundle-SymbolicName") != PACKAGE + ".all"):
                    raise ValueError("POM and all bundle identity differ")
                clauses = re.split(r',(?=(?:[^"]*"[^"]*")*[^"]*$)', headers.get("Export-Package", ""))
                packages = set()
                for clause in clauses:
                    name, *attributes = clause.split(";")
                    if f'version="{version}"' not in attributes or name in packages:
                        raise ValueError("unexpected export version or duplicate exported package")
                    packages.add(name)
                if packages != set(EXPORTED_PACKAGES):
                    raise ValueError("expected the five public Barry package exports")
                profile = "desktop"
    names = sorted(member[:-6].replace("/", ".") for member in members
                   if member.endswith(".class") and not member.endswith("/package-info.class")
                   and member.rpartition("/")[0].replace("/", ".") in EXPORTED_PACKAGES)
    if {name.rpartition(".")[0] for name in names} != set(EXPORTED_PACKAGES):
        raise ValueError("missing classes in an exported package")
    return names, profile


def declaration(name: str, block: str) -> list[str] | None:
    """Extract declarations, not bytecode, local names, pool indices or bridge methods."""
    header, body = block.split("\n{\n", 1)
    body, attributes = body.split("\n}", 1) if not body.startswith("}") else ("", body[1:])
    # javap prints the class declaration just before its major/minor version and flags.
    head = header.split("\n  minor version:", 1)[0].splitlines()[-1]
    if not re.search(r"\b(?:class|interface) " + re.escape(name) + r"(?=[<\s]|$)", head):
        raise ValueError(f"could not identify javap declaration for {name}")
    flags = re.search(r"^  flags: (.*)$", header, re.MULTILINE)
    if flags is None:
        raise ValueError(f"no class flags for {name}")
    if "ACC_SYNTHETIC" in flags[1] or "ACC_PUBLIC" not in flags[1]:
        return None
    if "$" in name:
        # A protected member class is ACC_PUBLIC in its own class file. Its source
        # access and static modifier belong to the InnerClasses attribute instead.
        entry = re.search(r"^  ((?:\w+ )*)#\d+=\s*#\d+ of #\d+;\s*// [^=\n]+=class "
                          + re.escape(name.replace(".", "/")) + r" of class \S+$", attributes, re.MULTILINE)
        if entry is None or not {"public", "protected"}.intersection(entry[1].split()):
            return None
        access = [word for word in entry[1].split() if word in ("public", "protected", "static")]
        head = " ".join(access) + " " + head.removeprefix("public ")
    # javap displays enum declarations as classes; the enum flag is independently public API.
    if "ACC_ENUM" in flags[1]:
        head = head.replace(" class ", " enum ", 1)
    if "ACC_ANNOTATION" in flags[1]:
        head = head.replace(" interface ", " @interface ", 1)
    members = []
    lines = body.splitlines()
    for index, line in enumerate(lines):
        if not line.startswith(("  public ", "  protected ")):
            continue
        if (len(lines) <= index + 2 or not lines[index + 1].startswith("    descriptor: ")
                or not lines[index + 2].startswith("    flags: ")):
            raise ValueError(f"unrecognized javap member in {name}: {line}")
        if not any(flag in lines[index + 2] for flag in ("ACC_SYNTHETIC", "ACC_BRIDGE")):
            members.append(line + "\n" + lines[index + 1])
    return [head + " {", *sorted(members), "}"]


def snapshot(jar: Path, pom: Path, javap: Path) -> tuple[str, str | None]:
    _, group, version = read_java_product(pom)
    names, profile = exported_classes(jar, version)
    # Verbose adds access flags (including nested visibility and compiler bridges).
    # Only the human declarations and JVM descriptors are retained, in canonical order.
    result = subprocess.run([str(javap), "-J-Duser.language=en", "-J-Duser.country=US",
                             "-protected", "-s", "-constants", "-v", "-classpath", str(jar), *names],
                            check=True, stdout=subprocess.PIPE, encoding="utf-8")
    blocks = re.split(r"^Classfile ", result.stdout, flags=re.MULTILINE)[1:]
    if len(blocks) != len(names):
        raise ValueError("javap did not describe every requested class")
    lines = ["# MIT License - see LICENSE file in the project root for details.",
             "# Copyright (c) 2026 Barry contributors", "# SPDX-License-Identifier: MIT",
             f"# Exported Java API: {group}:barry-all:{version}"]
    visible = set()
    for name, block in zip(names, blocks):
        parent, nested, _ = name.rpartition("$")
        if nested and parent not in visible:
            continue
        item = declaration(name, block)
        if item is not None:
            visible.add(name)
            lines.extend(("", *item))
    if {name.rpartition(".")[0] for name in visible} != set(EXPORTED_PACKAGES):
        raise ValueError("missing public declarations in an exported package")
    return "\n".join(lines) + "\n", profile


def _project(baseline: str, omitted: tuple[str, ...]) -> str:
    """Remove exactly the other platform's classes from the complete source API seal."""
    classes = re.compile(r"\b(?:class|interface|enum) " + re.escape(PACKAGE + ".")
                         + "(?:" + "|".join(omitted) + r")(?=[\s<$])")
    return "\n\n".join(block for block in baseline.split("\n\n")
                       if not classes.search(block.partition("\n")[0]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("emit", "check"))
    for option in ("jar", "pom", "baseline", "javap"):
        parser.add_argument("--" + option, type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.action == "emit" and args.baseline.exists():
            raise ValueError(f"baseline already exists: {args.baseline}")
        api, profile = snapshot(args.jar, args.pom, args.javap)
        if args.action == "emit":
            if profile is not None:
                raise ValueError("only the complete Java API can establish a release baseline")
            args.baseline.parent.mkdir(parents=True, exist_ok=True)
            with args.baseline.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(api)
        else:
            expected = args.baseline.read_text(encoding="utf-8")
            if profile == "android":
                expected = _project(expected, AWT_CLASSES)
            elif profile == "desktop":
                expected = _project(expected, ANDROID_CLASSES)
            if expected != api:
                diff = "".join(difflib.unified_diff(expected.splitlines(True), api.splitlines(True),
                                                    fromfile=str(args.baseline), tofile=str(args.jar)))
                raise ValueError("exported Java API differs under the same release identity:\n" + diff)
    except (ValueError, OSError, subprocess.CalledProcessError, ET.ParseError, zipfile.BadZipFile) as error:
        parser.exit(1, f"Java API baseline: {error}\n")


if __name__ == "__main__":
    main()
