#!/usr/bin/env python3
# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Check or select the one source-controlled Barry library release."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import tomllib
from xml.parsers import expat


ROOT = Path(__file__).resolve().parents[1]
CARGO = "Cargo.toml"
CHANGELOG = "CHANGELOG.md"
GUI_PYTHON = "apps/barry-python-gui/pyproject.toml"
PYTHON_DISTRIBUTION = "barry-scanner"
PYTHON_ARCHIVE_STEM = PYTHON_DISTRIBUTION.replace("-", "_")
NPM = "src/wasm/package.json"
NPM_PACKAGE = "@slartie/barry"
PUBSPEC = "src/flutter/pubspec.yaml"
LICENSE_INDEX = "LICENSE-ASSETS.json"
CARGO_MEMBERS = {
    "src/rust/Cargo.toml": "barry",
    "src/wasm/Cargo.toml": "barry-wasm",
    "tools/consumers/rust/Cargo.toml": "barry-consumer",
}
JAVA_POMS = {
    "src/java/pom.xml": "barry-all",
    "tools/consumers/java/pom.xml": "barry-consumers",
    "apps/barry-java-gui/pom.xml": "barry-java-gui",
    "examples/java/pom.xml": "barry-examples",
}
FLUTTER_LOCKS = tuple(f"apps/barry-flutter-{name}/pubspec.lock" for name in ("common", "gui", "mobile"))
_COMPONENT = r"(?:0|[1-9][0-9]{0,9})"
_VERSION = re.compile(rf"{_COMPONENT}\.{_COMPONENT}\.{_COMPONENT}")
_TOML_TABLE = re.compile(r"(?m)^[ \t]*\[")
_JAVA_COORDINATE = "# Exported Java API: de.firehead.barry:barry-all:"
_MAVEN = "http://maven.apache.org/POM/4.0.0 "


def validate_version(value: str, field: str = "library_version") -> str:
    """Accept canonical release numbers representable by all the consumers."""
    if (type(value) is not str or _VERSION.fullmatch(value) is None
            or any(int(part) > 2_147_483_647 for part in value.split("."))):
        raise ValueError(f"{field}: expected major.minor.patch with unpadded ASCII components in 0..2147483647; got {value!r}")
    return value


def _read(path: Path, *, optional: bool = False) -> bytes | None:
    if path != path.resolve():
        raise ValueError(f"{path}: expected a non-symlinked release input")
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        if optional:
            return None
        raise ValueError(f"{path}: missing release input") from None
    if not stat.S_ISREG(mode):
        raise ValueError(f"{path}: expected a regular release input")
    return path.read_bytes()


def _one(items, field):
    values = list(items)
    if len(values) != 1:
        raise ValueError(f"{field}: expected exactly one field or package entry")
    return values[0]


def _mapping(value, field):
    if not isinstance(value, dict):
        raise ValueError(f"{field}: expected a mapping")
    return value


def _equal(value, expected, field):
    if type(value) is not type(expected) or value != expected:
        raise ValueError(f"{field}: expected {expected!r}, got {value!r}")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"expected unique JSON field, found duplicate {key!r}")
        result[key] = value
    return result


_JSON = json.JSONDecoder(object_pairs_hook=_unique_object)


def _json_fields(text, start=0):
    """Locate direct member spans in a JSON object already parsed strictly."""
    space = re.compile(r"\s*")

    def skip(at):
        return space.match(text, at).end()

    at = skip(start)
    if text[at] != "{":
        raise ValueError("expected a JSON object")
    at = skip(at + 1)
    fields = {}
    while text[at] != "}":
        key_at = at
        key, at = _JSON.raw_decode(text, at)
        value_at = skip(skip(at) + 1)
        _, end = _JSON.raw_decode(text, value_at)
        fields[key] = (key_at, value_at, end)
        at = skip(end)
        if text[at] == ",":
            at = skip(at + 1)
    return fields


def _region(text, heading, boundary, field):
    head = _one(heading.finditer(text), field)
    next_head = boundary.search(text, head.end())
    return head.end(), next_head.start() if next_head else len(text)


def _toml_region(text, heading, field):
    return _region(text, re.compile(rf"(?m)^[ \t]*{re.escape(heading)}[ \t]*(?:#[^\n\r]*)?\r?$"),
                   _TOML_TABLE, field)


def _toml_string(text, section, name, value, field):
    start, end = section
    match = _one(re.compile(rf"(?m)^[ \t]*{name}[ \t]*=[ \t]*([\"'])([^\"'\r\n]*)\1[ \t]*(?:#[^\n\r]*)?\r?$").finditer(text, start, end), field)
    _equal(match[2], value, field)
    return match.span(2)


def _yaml_field(text, section, indent, key, field, *, block=False):
    """Read the simple block mappings used by these pubspec files, not general YAML."""
    start, end = section
    member = re.compile(rf"(?m)^ {{{indent}}}([^ \t#\r\n][^\r\n]*)")
    pair = re.compile(r"""(?:([\w-]+)|'([\w-]+)'|"([\w-]+)")[ \t]*:[ \t]*(.*)""", re.ASCII)
    matches = []
    for line in member.finditer(text, start, end):
        if (entry := pair.fullmatch(line[1])) is None:
            raise ValueError(f"{field}: expected plain mapping keys, found {line[1]!r}")
        if (entry[1] or entry[2] or entry[3]) == key:
            matches.append((line, entry))
    line, entry = _one(matches, field)
    raw = re.split(r"[ \t]+#", entry[4], maxsplit=1)[0].rstrip()
    if block:
        if raw and not raw.startswith("#"):
            raise ValueError(f"{field}: expected an indented mapping")
        next_key = re.compile(rf"(?m)^ {{0,{indent}}}[^\s#]").search(text, line.end(), end)
        return line.end(), next_key.start() if next_key else end
    at = line.start(1) + entry.start(4)
    if len(raw) >= 2 and raw[0] in "\"'" and raw[-1] == raw[0]:
        return raw[1:-1], (at + 1, at + len(raw) - 1)
    return raw, (at, at + len(raw))


def _pom_fields(text, field):
    """Locate direct Maven scalar values, excluding parents, profiles and dependencies."""
    parser = expat.ParserCreate(namespace_separator=" ")
    encoded = text.encode()
    fields = {}
    depth = 0
    direct = {f"{_MAVEN}{key}": key for key in ("version", "groupId", "artifactId")}
    start = None

    def opening(name, attributes):
        nonlocal depth, start
        depth += 1
        if depth == 1 and name != _MAVEN + "project":
            raise ValueError(f"{field}: expected a Maven project")
        if depth == 2 and name in direct:
            start = encoded.index(b">", parser.CurrentByteIndex) + 1
            if attributes or encoded[start-2:start] == b"/>":
                raise ValueError(f"{field}: expected plain project.{direct[name]}")

    def closing(name):
        nonlocal depth, start
        if depth == 2 and name in direct:
            key = direct[name]
            raw = encoded[start:parser.CurrentByteIndex].decode()
            if key in fields or not raw.strip() or re.search(r"[<&]", raw):
                raise ValueError(f"{field}: expected one plain project.{key}")
            at = len(encoded[:start].decode())
            fields[key] = (raw.strip(), (at + len(raw) - len(raw.lstrip()), at + len(raw.rstrip())))
            start = None
        depth -= 1

    def doctype(*_):
        raise ValueError(f"{field}: expected a Maven project without a DTD")

    parser.StartElementHandler = opening
    parser.EndElementHandler = closing
    parser.StartDoctypeDeclHandler = doctype
    parser.Parse(encoded, True)
    for key in direct.values():
        if key not in fields:
            raise ValueError(f"{field}: missing project.{key}")
    return fields


def _authority(text, path):
    field = f"{path}: workspace.package.version"
    try:
        value = tomllib.loads(text)["workspace"]["package"]["version"]
    except (KeyError, TypeError, tomllib.TOMLDecodeError) as error:
        raise ValueError(f"{field}: expected one release version: {error}") from error
    version = validate_version(value, field)
    return version, _toml_string(text, _toml_region(text, "[workspace.package]", field), "version", version, field)


def library_version(root: Path) -> str:
    """Read only the Cargo workspace release authority."""
    path = Path(root).absolute() / CARGO
    return _authority(_read(path).decode(), path)[0]


def java_api_baseline_name(version: str) -> str:
    """Select the reviewed JNI12 API seal without altering the frozen 1.0.1 release seal."""
    return "1.0.1-jni12.txt" if version == "1.0.1" else f"{version}.txt"


def _seal_path(version):
    return f"src/java/api/{java_api_baseline_name(version)}"


def _require_changelog_version(contents: bytes, requested: str) -> None:
    try:
        text = contents.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError(f"{CHANGELOG}: expected UTF-8") from None

    fence = ""
    titles = []
    for match in re.finditer(r"[^\r\n]+", text):
        line = match[0]
        if fence:
            if line.startswith(fence) and not line.rstrip(" \t").strip(fence[0]):
                fence = ""
        elif opening := re.match(r"`{3,}|~{3,}", line):
            fence = opening[0]
        elif line.startswith(("## ", "##\t")):
            titles.append(line[2:].strip(" \t"))
            if len(titles) == 2:
                break
    if titles != ["Next", f"v{requested}"]:
        raise ValueError(f"{CHANGELOG}: add '## v{requested}' as the first release heading below '## Next' before running set")


def _plan(root: Path, requested: str | None = None):
    cargo = _read(root / CARGO)
    version, span = _authority(cargo.decode(), CARGO)
    try:
        old, replacements = _projections(root, version, requested or version, cargo, span)
    except ValueError as error:
        raise ValueError(f"{error} (expected Barry release {version})") from error
    if requested is not None:
        changelog = _read(root / CHANGELOG)
        _require_changelog_version(changelog, requested)
        old[CHANGELOG] = changelog
    return version, old, replacements


def _projections(root, version, target, cargo, authority_span):
    old = {CARGO: cargo}
    edits = {}

    def read(name, parser=None, *, optional=False):
        if name not in old:
            old[name] = _read(root / name, optional=optional)
        if old[name] is None:
            return None
        try:
            text = old[name].decode()
            return (text, parser(text)) if parser else text
        except (ValueError, expat.ExpatError) as error:
            raise ValueError(f"{name}: {error}") from error

    def edit(name, span, value):
        edits.setdefault(name, []).append((span, value))

    def direct(name, actual, span, label="version"):
        _equal(actual, version, f"{name}: {label}")
        edit(name, span, target)

    edit(CARGO, authority_span, target)
    for name, package in CARGO_MEMBERS.items():
        _, value = read(name, tomllib.loads)
        field = f"{name}: package"
        entry = _mapping(value.get("package"), field)
        _equal(entry.get("name"), package, field + ".name")
        inherited = _mapping(entry.get("version"), field + ".version.workspace")
        _equal(inherited.get("workspace"), True, field + ".version.workspace")
        if inherited.keys() != {"workspace"}:
            raise ValueError(f"{field}.version: expected workspace inheritance only")
        if package == "barry-consumer":
            dependencies = _mapping(value.get("dependencies"), f"{name}: dependencies")
            dep = dependencies.get("barry")
            if not isinstance(dep, dict) or dep.get("path") != "../../../src/rust" or "version" in dep:
                raise ValueError(f"{name}: dependencies.barry: expected a path-only Barry dependency")

    for name, packages in (("Cargo.lock", CARGO_MEMBERS.values()), ("examples/rust/Cargo.lock", ("barry",))):
        text, value = read(name, tomllib.loads)
        sections = list(re.finditer(r"(?m)^[ \t]*\[\[package\]\][ \t]*(?:#[^\n\r]*)?\r?$", text))
        entries = value.get("package", [])
        if (not isinstance(entries, list) or any(not isinstance(row, dict) for row in entries)
                or len(sections) != len(entries)):
            raise ValueError(f"{name}: expected unambiguous [[package]] entries")
        for package in packages:
            field = f"{name}: package.{package}.version"
            i, entry = _one(((i, row) for i, row in enumerate(entries) if row.get("name") == package), field)
            if "source" in entry:
                raise ValueError(f"{field}: expected a local package entry")
            section = (sections[i].end(), sections[i + 1].start() if i + 1 < len(sections) else len(text))
            actual = entry.get("version")
            direct(name, actual, _toml_string(text, section, "version", actual, field), f"package.{package}.version")

    for name, package in (("pyproject.toml", PYTHON_DISTRIBUTION), (GUI_PYTHON, "barry-python-gui")):
        text, value = read(name, tomllib.loads)
        field = f"{name}: project"
        section = _toml_region(text, "[project]", field)
        project = _mapping(value.get("project"), field)
        _equal(project.get("name"), package, field + ".name")
        actual = project.get("version")
        direct(name, actual, _toml_string(text, section, "version", actual, field + ".version"), "project.version")
        if name == GUI_PYTHON:
            dependency = f"{PYTHON_DISTRIBUTION}=={version}"
            field += f".dependencies.{PYTHON_DISTRIBUTION}"
            dependencies = project.get("dependencies")
            if not isinstance(dependencies, list) or any(not isinstance(item, str) for item in dependencies):
                raise ValueError(f"{field}: expected a list of dependency strings")
            normalized_name = re.escape(PYTHON_DISTRIBUTION).replace(r"\-", r"[-_.]+")
            pin = _one((item for item in dependencies if re.match(rf"(?i)^{normalized_name}\b", item)), field)
            _equal(pin, dependency, field)
            start, end = section
            match = _one(re.compile(r"(?m)^[ \t]*dependencies[ \t]*=[ \t]*\[").finditer(text, start, end), field)
            # A string or comment elsewhere in the table is not a dependency.
            token = re.compile(r"#[^\r\n]*|\"[^\"\r\n]*\"|'[^'\r\n]*'|\]")
            matches = []
            for item in token.finditer(text, match.end(), end):
                if item[0] == "]":
                    break
                if item[0][0] in "\"'" and item[0][1:-1] == dependency:
                    matches.append((item.start() + 1, item.end() - 1))
            edit(name, _one(matches, field), f"{PYTHON_DISTRIBUTION}=={target}")

    for name, package in JAVA_POMS.items():
        _, fields = read(name, lambda text: _pom_fields(text, name))
        _equal(fields["groupId"][0], "de.firehead.barry", f"{name}: project.groupId")
        _equal(fields["artifactId"][0], package, f"{name}: project.artifactId")
        actual, span = fields["version"]
        direct(name, actual, span, "project.version")

    text, model = read(NPM, _JSON.decode)
    model = _mapping(model, NPM)
    _equal(model.get("name"), NPM_PACKAGE, f"{NPM}: name")
    _equal(model.get("version"), version, f"{NPM}: version")
    _, start, end = _json_fields(text)["version"]
    if model["version"] != target:
        edit(NPM, (start, end), json.dumps(target))

    text = read(PUBSPEC)
    section = (0, len(text))
    name, _ = _yaml_field(text, section, 0, "name", f"{PUBSPEC}: name")
    _equal(name, "barry", f"{PUBSPEC}: name")
    direct(PUBSPEC, *_yaml_field(text, section, 0, "version", f"{PUBSPEC}: version"))
    for name in FLUTTER_LOCKS:
        text = read(name)
        packages = _yaml_field(text, (0, len(text)), 0, "packages", f"{name}: packages", block=True)
        package = _yaml_field(text, packages, 2, "barry", f"{name}: packages.barry", block=True)
        field = f"{name}: packages.barry"
        source, _ = _yaml_field(text, package, 4, "source", field + ".source")
        _equal(source, "path", field + ".source")
        description = _yaml_field(text, package, 4, "description", field + ".description", block=True)
        dependency_path, _ = _yaml_field(text, description, 6, "path", field + ".description.path")
        _equal(dependency_path, "../../dist/flutter", field + ".description.path")
        direct(name, *_yaml_field(text, package, 4, "version", field + ".version"), "packages.barry.version")

    current_seal, next_seal = _seal_path(version), _seal_path(target)
    signature = read(current_seal)
    header = _one(re.finditer(rf"(?m)^{re.escape(_JAVA_COORDINATE)}([^\r\n]*)", signature), current_seal)
    _equal(header[1], version, f"{current_seal}: coordinate version")
    license_text, index = read(LICENSE_INDEX, _JSON.decode)
    index = _mapping(index, LICENSE_INDEX)
    _equal(index.get("schema_version"), 1, f"{LICENSE_INDEX}: schema_version")
    entries = _mapping(index.get("entries"), f"{LICENSE_INDEX}: entries")
    metadata = entries.get(current_seal)
    if (not isinstance(metadata, dict) or metadata.get("kind") != "metadata"
            or metadata.get("license") != "MIT" or metadata.get("notice") != ["LICENSE"]
            or not isinstance(metadata.get("provenance"), str) or "sha256" in metadata):
        raise ValueError(f"{LICENSE_INDEX}: {current_seal}: expected the ordinary Java API seal license entry")

    replacements = {}
    if next_seal != current_seal:
        seal = signature[:header.start(1)] + target + signature[header.end(1):]
        previous = read(next_seal, optional=True)
        if previous is not None and previous != seal:
            raise ValueError(f"{next_seal}: expected the reviewed {version} signature body with coordinate {target}; refusing to overwrite the existing seal")
        if previous is None:
            replacements[next_seal] = seal.encode()
        if next_seal in entries:
            _equal(entries[next_seal], metadata, f"{LICENSE_INDEX}: {next_seal}")
        else:
            _, entries_at, _ = _json_fields(license_text)["entries"]
            key_at, value_at, end = _json_fields(license_text, entries_at)[current_seal]
            line_start = license_text.rfind("\n", 0, key_at) + 1
            indent = license_text[line_start:key_at]
            newline = "\r\n" if license_text[line_start-2:line_start] == "\r\n" else "\n"
            if indent.strip():
                indent = " "
            _, key_end = _JSON.raw_decode(license_text, key_at)
            separator = license_text[key_end:value_at]
            edit(LICENSE_INDEX, (end, end), "," + newline + indent + json.dumps(next_seal)
                 + separator + license_text[value_at:end])

    for name, changes in edits.items():
        text = old[name].decode()
        for (start, end), replacement in sorted(changes, reverse=True):
            text = text[:start] + replacement + text[end:]
        if (updated := text.encode()) != old[name]:
            replacements[name] = updated
    return old, replacements


def check_versions(root: Path) -> str:
    """Check every source projection and return the checked release authority."""
    return _plan(Path(root).absolute())[0]


def _temporary(path, data, mode):
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as out:
            os.fchmod(out.fileno(), mode)
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
    except BaseException:
        temporary.unlink()
        raise
    return temporary


def _replace(root, old, replacements):
    staged, backups, committed = {}, {}, []

    def unchanged(name, expected):
        if _read(root / name, optional=True) != expected:
            raise ValueError(f"{name}: release input changed during update")

    try:
        for name, data in old.items():
            unchanged(name, data)
        for name, data in replacements.items():
            path = root / name
            prior = old[name]
            mode = stat.S_IMODE(path.lstat().st_mode) if prior is not None else 0o644
            staged[name] = _temporary(path, data, mode)
            if prior is not None:
                backups[name] = _temporary(path, prior, mode)
        for name, data in old.items():
            unchanged(name, data)
        for name, temporary in staged.items():
            unchanged(name, old[name])
            temporary.replace(root / name)
            committed.append(name)
    except BaseException as failure:
        for name in reversed(committed):
            try:
                unchanged(name, replacements[name])
                if name in backups:
                    backups[name].replace(root / name)
                else:
                    (root / name).unlink()
            except (OSError, ValueError) as error:
                failure.add_note(f"could not restore {name}: {error}")
        raise
    finally:
        for temporary in (*staged.values(), *backups.values()):
            temporary.unlink(missing_ok=True)


def main() -> None:
    """Check a checkout or perform one maintainer-selected version update."""
    sys.dont_write_bytecode = True
    cli = argparse.ArgumentParser(description=__doc__, epilog="Choose major for incompatible public changes, "
                                 "minor for backward-compatible additions, or patch for compatible fixes.")
    commands = cli.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="validate all release projections")
    commands.add_parser("set", help="select a new release without changing dependency resolutions").add_argument("version")
    args = cli.parse_args()
    try:
        if args.command == "check":
            print(check_versions(ROOT))
            return
        target = validate_version(args.version, "set version")
        # Reject invalid input before creating the lock parent. No-op sets don't write at all.
        _, old, replacements = _plan(ROOT, target)
        if replacements:
            from build_clean import build_lock
            with build_lock(ROOT, "release_version set"):
                _replace(ROOT, old, replacements)
        print(target)
    except (ValueError, OSError, RuntimeError) as error:
        cli.exit(1, f"{error}\n" + "".join(f"{note}\n" for note in getattr(error, "__notes__", ())))


if __name__ == "__main__":
    main()
