# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Authenticate stamped package metadata against an independently selected release."""
from __future__ import annotations

from collections.abc import Mapping
from email.parser import BytesHeaderParser
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import plistlib
import re
import stat
import tarfile
import xml.etree.ElementTree as ET
import zipfile

from release_version import NPM_PACKAGE, PYTHON_ARCHIVE_STEM, PYTHON_DISTRIBUTION, validate_version


def _expect(actual, expected, field):
    if actual != expected:
        raise ValueError(f"{field}: expected {expected!r}, got {actual!r}")


def _json(data):
    from rust_build_proof import _unique_object

    result = json.loads(data, object_pairs_hook=_unique_object)
    if not isinstance(result, dict):
        raise ValueError("expected a JSON object")
    return result


def _guide(text, source, version):
    lines = [line for line in text.splitlines() if line.lstrip().startswith("Library release:")]
    _expect(lines, [f"Library release: `{version}`."], source)


def verify_guide(path: Path, expected_version: str) -> None:
    """Require one exact library-release line in a shipped guide."""
    version = validate_version(expected_version)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise ValueError(f"{path}: could not read release guide: {error}") from error
    _guide(text, path, version)


def _tar_metadata(path, selected):
    contents = {}
    with tarfile.open(path, "r|gz") as archive:
        for member in archive:
            if selected(member.name):
                if member.name in contents or not member.isfile() or member.issparse():
                    raise ValueError(f"{path}: ambiguous or non-regular metadata member {member.name}")
                with archive.extractfile(member) as stream:
                    contents[member.name] = stream.read()
    return contents


def verify_archive_guide(path: Path, member: str, expected_version: str) -> None:
    """Read the release line from a standalone gzip tarball without extracting it."""
    version = validate_version(expected_version)
    try:
        contents = _tar_metadata(path, lambda name: name == member)
        _guide(contents[member].decode("utf-8"), f"{path}!{member}", version)
    except (KeyError, OSError, EOFError, tarfile.TarError) as error:
        raise ValueError(f"{path}: could not read archived guide {member}: {error}") from error


def _zip_metadata(archive, selected):
    entries = [info for info in archive.infolist() if selected(info.filename)]
    if (len(entries) != 1 or entries[0].is_dir()
            or stat.S_IFMT(entries[0].external_attr >> 16) not in (0, stat.S_IFREG)):
        raise ValueError(f"{archive.filename}: expected one regular metadata member; found {[info.filename for info in entries]}")
    return entries[0].filename, archive.read(entries[0])


def _zip_read(archive, member):
    return _zip_metadata(archive, lambda name: name == member)[1]


def _python_metadata(data, source, version):
    headers = BytesHeaderParser().parsebytes(data)
    if headers.defects:
        raise ValueError(f"{source}: malformed Python package metadata")
    _expect(headers.get_all("Name"), [PYTHON_DISTRIBUTION], f"{source} Name")
    _expect(headers.get_all("Version"), [version], f"{source} Version")


def _verify_python(role, version):
    from package_python import WHEEL_TAGS, verify_wheel

    for key in WHEEL_TAGS:
        verify_wheel(role(f"python_wheel_{key}"), key, version)
    sdist = role("python_sdist")
    contents = _tar_metadata(sdist, lambda member: re.fullmatch(r"[^/]+/PKG-INFO", member))
    if len(contents) != 1:
        raise ValueError(f"{sdist}: expected one top-level PKG-INFO")
    (name, data), = contents.items()
    _python_metadata(data, f"{sdist}!{name}", version)
    _expect(name, f"{PYTHON_ARCHIVE_STEM}-{version}/PKG-INFO", f"{sdist} metadata path")


def _maven_coordinates(model, source, artifact, version):
    from java_product import PACKAGE, pom_coordinates

    group, name, actual = pom_coordinates(model, str(source))
    _expect((group, name), (PACKAGE, artifact), f"{source} coordinates")
    _expect(actual, version, f"{source} project.version")


def _verify_bundle(path, variant, version):
    from java_product import verify_bundle

    with zipfile.ZipFile(path) as jar:
        try:
            verify_bundle(jar, variant, version)
        except ValueError as error:
            raise ValueError(f"{path}: {error}") from error


def _jar_manifest(jar):
    from java_product import jar_manifest

    try:
        return jar_manifest(jar)
    except ValueError as error:
        raise ValueError(f"{jar.filename or 'classes.jar'}: {error}") from error


def _maven_properties(data, source):
    properties = {}
    for line in data.decode("ascii").splitlines():
        if not line or line.startswith("#"):
            continue
        name, delimiter, value = line.partition("=")
        if not delimiter or name in properties:
            raise ValueError(f"{source}: invalid or duplicate Maven property {name!r}")
        properties[name] = value
    return properties


def _verify_launcher(launcher, library, artifact, version):
    from java_product import PACKAGE

    sibling = f"lib/barry-all-{version}.jar"
    _expect(library, launcher.parent / sibling, f"{launcher} sibling runtime")
    maven = f"META-INF/maven/{PACKAGE}/{artifact}"
    with zipfile.ZipFile(launcher) as jar:
        manifest = _jar_manifest(jar)
        _expect(manifest.get("class-path", "").split(), [sibling], f"{launcher} Class-Path")
        if "implementation-version" in manifest:
            _expect(manifest["implementation-version"], version, f"{launcher} Implementation-Version")
        _maven_coordinates(ET.fromstring(_zip_read(jar, f"{maven}/pom.xml")), f"{launcher}!pom.xml", artifact, version)
        source = f"{launcher}!pom.properties"
        properties = _maven_properties(_zip_read(jar, f"{maven}/pom.properties"), source)
        _expect(properties, {"groupId": PACKAGE, "artifactId": artifact, "version": version}, source)


def _verify_java(role, version):
    from package_java import VARIANTS

    for variant in VARIANTS:
        path = role("java_jar" if variant == "all" else f"java_{variant}_jar")
        pom = path.with_name("pom.xml")
        _maven_coordinates(ET.parse(pom).getroot(), pom, f"barry-{variant}", version)
        _verify_bundle(path, variant, version)
    launcher, library = role("java_consumer_jar"), role("java_consumer_library")
    _verify_launcher(launcher, library, "barry-consumers", version)
    with library.open("rb") as sibling, role("java_jar").open("rb") as selected:
        if hashlib.file_digest(sibling, "sha256").digest() != hashlib.file_digest(selected, "sha256").digest():
            raise ValueError(f"{library} does not contain the selected barry-all.jar")


def _native_version(document, source, version):
    schema = document.get("schema_version")
    if type(schema) is not int or schema != 3:
        raise ValueError(f"{source}: expected native schema 3")
    _expect(document.get("library_version"), version, f"{source} library_version")


def _verify_android(aar, native, version):
    from stage_java_natives import ANDROID_PLATFORMS

    _expect(aar.name, f"barry-{version}.aar", "Android AAR filename")
    with zipfile.ZipFile(aar) as archive:
        prefab = _json(_zip_read(archive, "prefab/prefab.json"))
        _expect(prefab.get("name"), "barry", f"{aar}!prefab/prefab.json name")
        _expect(prefab.get("version"), version, f"{aar}!prefab/prefab.json version")
        with zipfile.ZipFile(io.BytesIO(_zip_read(archive, "classes.jar"))) as jar:
            manifest = _jar_manifest(jar)
        _expect(manifest.get("implementation-version"), version, f"{aar}!classes.jar Implementation-Version")
        _expect(manifest.get("barry-api-profile"), "android", f"{aar}!classes.jar Barry-API-Profile")
    for platform in ANDROID_PLATFORMS:
        receipt = native / platform / "build.json"
        metadata = _json(receipt.read_bytes())
        _expect(metadata.get("target"), platform, f"{receipt} target")
        _native_version(metadata, receipt, version)
        verify_guide(receipt.with_name("README.md"), version)


def _verify_npm(path, version):
    metadata = _json(path.read_bytes())
    _expect(metadata.get("name"), NPM_PACKAGE, f"{path} name")
    _expect(metadata.get("version"), version, f"{path} version")


def verify_flutter(package: Path, expected_version: str) -> None:
    """Check the installable pubspec and the npm package its web asset names."""
    version = validate_version(expected_version)
    pubspec = package / "pubspec.yaml"
    try:
        text = pubspec.read_text(encoding="utf-8")
        fields = {}
        # The packager emits a block mapping with plain top-level keys. Reject
        # syntax outside that format rather than interpreting a YAML alias or
        # accepting a second spelling of a version-bearing key.
        for line in text.splitlines():
            if not line.strip() or line.lstrip().startswith("#") or line.startswith(" "):
                continue
            field = re.fullmatch(r"([a-zA-Z_][a-zA-Z0-9_-]*):[ \t]*(.*)", line)
            if field is None or field[1] in fields:
                raise ValueError(f"{pubspec}: invalid or duplicate top-level field: {line!r}")
            fields[field[1]] = field[2]
        for key, value in (("name", "barry"), ("version", version)):
            token = re.escape(value)
            if not re.fullmatch(rf"(?:{token}|'{token}'|\"{token}\")(?:[ \t]+#.*)?[ \t]*", fields.get(key, "")):
                raise ValueError(f"{pubspec} {key}: expected {value!r}, got {fields.get(key)!r}")
        entry = package / "lib/src/web_asset.g.dart"
        paths = re.findall(r"(?m)^const barryWebEntry\s*=\s*'(assets/barry/[0-9a-f]{64})/index\.mjs';$",
                           entry.read_text(encoding="utf-8"))
        if len(paths) != 1:
            raise ValueError(f"{entry}: expected one generated browser asset entry")
        prefix, = paths
        declarations = re.findall(r"(?m)^    - path: '(assets/barry/[0-9a-f]{64}/(?:index\.mjs|package\.json))'$", text)
        _expect(sorted(declarations), [f"{prefix}/index.mjs", f"{prefix}/package.json"], f"{pubspec} browser asset declarations")
        nested = package / prefix / "package.json"
        if not nested.resolve().is_relative_to(package.resolve()):
            raise ValueError(f"{nested}: browser package escapes Flutter package")
        _verify_npm(nested, version)
    except OSError as error:
        raise ValueError(f"{package}: could not read Flutter version metadata: {error}") from error


class _UniquePlistDict(dict):
    def __setitem__(self, key, value):
        if key in self:
            raise ValueError(f"duplicate plist field: {key}")
        super().__setitem__(key, value)


def _verify_desktop(role, version):
    bundle = role("desktop_bundle")
    if bundle.suffix == ".app":
        plist = bundle / "Contents/Info.plist"
        info = plistlib.loads(plist.read_bytes(), dict_type=_UniquePlistDict)
        if not isinstance(info, dict):
            raise ValueError(f"{plist}: expected a property-list dictionary")
        _expect(info.get("CFBundleShortVersionString"), version, f"{plist} CFBundleShortVersionString")
        return
    native = bundle / "_internal/native"
    manifest = native / "native-manifest.json"
    receipts = list(native.glob("*/build.json"))
    if len(receipts) != 1 or receipts[0].parent.name not in ("linux-x86_64", "linux-arm64"):
        raise ValueError(f"{native}: expected one host Linux receipt")
    receipt, = receipts
    platform = receipt.parent.name
    documents = {manifest: manifest.read_bytes(), receipt: receipt.read_bytes()}
    metadata = _json(documents[manifest])
    _native_version(metadata, manifest, version)
    artifacts = metadata.get("artifacts")
    if (not isinstance(artifacts, dict) or not isinstance(artifacts.get(platform), dict)
            or artifacts[platform].get("receipt") != f"{platform}/build.json"):
        raise ValueError(f"{manifest}: no matching receipt for {platform}")
    metadata = _json(documents[receipt])
    _native_version(metadata, receipt, version)
    _expect(metadata.get("target"), platform, f"{receipt} target")
    archive = role("desktop_archive")
    archive_prefix = f"{bundle.name}/_internal/native/"
    expected = {f"{bundle.name}/{path.relative_to(bundle).as_posix()}": data for path, data in documents.items()}
    archived = _tar_metadata(archive, lambda name: name.startswith(archive_prefix) and (
        name.endswith("/build.json") or name == f"{archive_prefix}native-manifest.json"))
    if archived != expected:
        raise ValueError(f"{archive}: archived native version metadata differs from the selected Linux bundle")


def verify_product(target: str, products_directory: Path, roles: Mapping[str, str], expected_version: str) -> None:
    """Check the selected product bytes without opening source manifests or tools.

    Paths in ``roles`` are relative to ``products_directory``. The directory may
    be the producer's proof tree or the projected public product directory.
    """
    version = validate_version(expected_version)
    directory = Path(products_directory)
    root = directory.resolve()

    def role(name):
        relative = PurePosixPath(roles[name])
        path = directory / relative
        if (relative.is_absolute() or ".." in relative.parts or "\\" in relative.as_posix()
                or not path.resolve().is_relative_to(root)):
            raise ValueError(f"{target}: unsafe product path for {name}: {relative}")
        return path

    try:
        if target == "rust":
            verify_guide(directory / "README.md", version)
        elif target == "python":
            _verify_python(role, version)
        elif target == "java":
            _verify_java(role, version)
        elif target == "java-gui":
            launcher, library = role("java_gui_jar"), role("java_gui_library")
            _verify_launcher(launcher, library, "barry-java-gui", version)
            _verify_bundle(library, "all", version)
        elif target == "android":
            _verify_android(role("android_aar"), role("android_native_package"), version)
        elif target in ("wasm", "wasm-threads"):
            _verify_npm(role("browser_package") / "package.json", version)
        elif target == "flutter":
            package = role("flutter_package")
            _expect(role("flutter_pubspec"), package / "pubspec.yaml", "Flutter pubspec role")
            verify_flutter(package, version)
        elif target == "desktop":
            _verify_desktop(role, version)
        else:
            raise ValueError(f"unsupported version-bearing product target: {target}")
    except (KeyError, OSError, EOFError, ET.ParseError, plistlib.InvalidFileException, tarfile.TarError,
            zipfile.BadZipFile, RuntimeError) as error:
        raise ValueError(f"{target}: could not read product version metadata in {directory}: {error}") from error
