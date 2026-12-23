# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Reconstruct consumer files from an authenticated publication and the original attempt."""
from dataclasses import dataclass
import hashlib
import io
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import unicodedata
from urllib.parse import unquote, urlsplit
from zipfile import BadZipFile, ZipFile, ZipInfo, ZIP_DEFLATED

import release_packages
import sdk_contract
import rust_build_proof as proof
import sdk_fixture
import sdk_integrity


FRAMEWORK = 'native/ios/Barry.xcframework'


def identity(version, host, publication_sha256, attempt):
    if attempt is not None and (attempt['status'] not in ('passed', 'failed')
                                or attempt['publication_sha256'] != publication_sha256
                                or attempt['library_version'] != version or attempt['host'] != host):
        raise ValueError('SDK build identity differs from original attempt')
    return {'schema_version': 1, 'version': version, 'producer': host, 'publication_sha256': publication_sha256,
            'status': attempt['status'] if attempt else 'untested', 'suites': attempt['suites'] if attempt else [],
            'run_id': attempt['run_id'] if attempt else None}


def _generated(dist, package, version, members, flutter_evidence):
    # Import the example writers only on the release path (not in a clean or partial build).
    import sdk_android, sdk_flutter, sdk_ios, sdk_java, sdk_native, sdk_python, sdk_rust, sdk_wasm

    if package == 'native':
        return sdk_native.files(version, dist)
    writers = {'rust': sdk_rust.files, 'python': sdk_python.files, 'python-source': sdk_python.source_files,
               'android': sdk_android.files, 'ios': sdk_ios.files, 'java': sdk_java.files,
               'flutter': sdk_flutter.files, 'wasm': sdk_wasm.files}
    files = writers[package](version)
    if package == 'ios':
        settings = dist / members[f'{FRAMEWORK}/link-settings.json']
        config = 'examples/ios/BarryNative.xcconfig'
        if config in files:
            raise ValueError(f'generated iOS settings collide with {config}')
        files[config] = sdk_ios.xcconfig(settings.read_bytes())
    if package in ('flutter', 'wasm'):
        transformed = (sdk_flutter.compact(dist, members, evidence=flutter_evidence)
                       if package == 'flutter' else sdk_wasm.compact(dist, members))
        if files.keys() & transformed.keys():
            raise ValueError('transformation collides with example')
        files.update(transformed)
    return files


def _record(body, *, executable=False):
    if body is None:
        return ('dir', 0o755)
    if isinstance(body, bytes):
        return ('file', 0o755 if executable else 0o644, len(body), hashlib.sha256(body).hexdigest())
    mode = body.lstat().st_mode
    if stat.S_ISDIR(mode):
        return ('dir', stat.S_IMODE(mode))
    if not stat.S_ISREG(mode):
        raise ValueError(f'not a regular SDK input: {body}')
    facts = proof.facts(body)
    return ('file', stat.S_IMODE(mode), facts['size'], facts['sha256'])


def _entry(record):
    if record[0] == 'dir':
        return {'kind': 'dir', 'mode': record[1]}
    if record[0] != 'file':
        raise ValueError('links are not allowed in an SDK')
    return dict(zip(('kind', 'mode', 'size', 'sha256'), record, strict=True))


def _check_paths(entries, records):
    aliases = set()
    for name, body in entries.items():
        alias = unicodedata.normalize('NFD', name).casefold()
        if not proof.confined_posix(name) or '.git' in alias.split('/') or alias in aliases:
            raise ValueError(f'unsafe or aliased SDK entry: {name}')
        aliases.add(alias)
        parent = name.rpartition('/')[0]
        if parent and records[parent][0] != 'dir':
            raise ValueError(f'non-directory SDK parent: {parent}')
        if name not in ('README.md', 'REFERENCE.md', 'FORMATS.md', 'VERIFY.md') and not (
                name.endswith('/README.md') and '/notices/' not in name):
            continue
        text = (body.read_bytes() if isinstance(body, Path) else body).decode('utf-8')
        text = re.sub(r'^```.*?^```', '', text, flags=re.MULTILINE | re.DOTALL)
        for link in re.findall(r'\[[^\]\n]+\]\(([^)\n]+)\)', text):
            parsed = urlsplit(link)
            if parsed.scheme in ('https', 'http', 'mailto') or not parsed.path:
                continue
            path = list(PurePosixPath(name).parent.parts)
            for part in PurePosixPath(unquote(parsed.path)).parts:
                if part == '..' and path:
                    path.pop()
                else:
                    path.append(part)
            if parsed.scheme or parsed.netloc or path and '/'.join(path) not in entries:
                raise ValueError(f'broken SDK link in {name}: {link}')


@dataclass
class Package:
    root: str
    entries: dict[str, Path | bytes | None]
    records: dict[str, tuple]

    def archive_records(self):
        return {self.root: ('dir', 0o755), **{f'{self.root}/{k}': v for k, v in self.records.items()}}

    def expanded_bytes(self, *, framework=False):
        paths = self.framework().values() if framework else self.records
        return sum(self.records[path][2] for path in paths if self.records[path][0] == 'file')

    def framework(self):
        return {name.removeprefix('native/ios/'): name for name in sorted(self.entries)
                if name == FRAMEWORK or name.startswith(FRAMEWORK + '/')}


def _formats():
    source = Path(__file__).resolve().parents[1] / 'docs/barcode-formats.md'
    text, heading, _ = source.read_text(encoding='utf-8').partition('\n## Selection in your binding')
    if not heading:
        raise ValueError('cannot locate detached format reference boundary')
    text = text.replace('native-build.md#products-and-capabilities', 'REFERENCE.md#compatibility-and-upgrades')
    sdk_contract.verify_formats(text)
    return text.encode()


def assemble(dist, package, members, build, *, raw=None, flutter_evidence=None):
    version = build['version']
    identity = {**build, 'package': package}
    members = members.copy()
    generated = _generated(dist, package, version, members, flutter_evidence)
    sdk_contract.verify_examples(generated, version)
    if package == 'ios':
        generated[f'{FRAMEWORK}/SDK-BUILD.json'] = proof.canonical(identity) + b'\n'
    common = {**sdk_fixture.files(), **sdk_integrity.files(),
              'FORMATS.md': _formats(),
              'REFERENCE.md': release_packages.reference(package),
              'verify.py': Path(__file__).with_name('verify_sdk.py').read_bytes(),
              'README.md': release_packages.render_package_readme(package, build=build).encode()}
    if (generated.keys() & common.keys() or members.keys() & (generated.keys() | common.keys())
            or 'MANIFEST.json' in generated or 'MANIFEST.json' in members):
        raise ValueError(f'ambiguous generated SDK paths: {package}')
    entries = {name: dist / source for name, source in members.items()}
    entries.update(generated)
    entries.update(common)
    for name in tuple(entries):
        for parent in PurePosixPath(name).parents:
            if not parent.parts or parent.as_posix() in entries:
                break
            entries[parent.as_posix()] = None
    # Flutter invokes the local Gradle launcher directly, even for an offline build.
    records = {name: raw[members[name]] if raw is not None and name in members
               else _record(body, executable=name == 'examples/android/gradlew')
               for name, body in entries.items()}
    manifest = proof.canonical({**identity, 'files': {k: _entry(v) for k, v in records.items()}}) + b'\n'
    entries['MANIFEST.json'] = manifest
    records['MANIFEST.json'] = _record(manifest)
    _check_paths(entries, records)
    return Package(f'barry-{package}-{version}', entries, records)


def write_framework(destination, package):
    with ZipFile(destination, 'x') as archive:
        for name, path in package.framework().items():
            record = package.records[path]
            directory = record[0] == 'dir'
            info = ZipInfo(name + '/' if directory else name)
            info.create_system = 3
            info.external_attr = ((stat.S_IFDIR if directory else stat.S_IFREG) | record[1]) << 16
            if directory:
                info.external_attr |= 0x10
                archive.writestr(info, b'')
            else:
                info.compress_type = ZIP_DEFLATED
                body = package.entries[path]
                with (body.open('rb') if isinstance(body, Path) else io.BytesIO(body)) as source, \
                        archive.open(info, 'w') as stream:
                    shutil.copyfileobj(source, stream, 1024 * 1024)


def verify_framework(source, package):
    expected = package.framework()
    try:
        with ZipFile(source) as archive:
            for info in archive.infolist():
                path = expected.pop(info.orig_filename.removesuffix('/'), None)
                if path is None:
                    raise ValueError(f'unexpected or duplicate XCFramework member: {info.orig_filename}')
                record = package.records[path]
                directory = record[0] == 'dir'
                if (info.is_dir() != directory or info.create_system != 3 or info.flag_bits & 1
                        or info.external_attr >> 16 != (stat.S_IFDIR if directory else stat.S_IFREG) | record[1]
                        or info.file_size != (0 if directory else record[2])):
                    raise ValueError(f'invalid XCFramework entry: {path}')
                with archive.open(info) as stream:
                    if not directory and hashlib.file_digest(stream, 'sha256').hexdigest() != record[3]:
                        raise ValueError(f'changed XCFramework entry: {path}')
            if expected:
                raise ValueError(f'missing XCFramework entries: {sorted(expected)}')
    except BadZipFile as error:
        raise ValueError('invalid SwiftPM ZIP') from error
