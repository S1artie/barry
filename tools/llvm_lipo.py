# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Admit an externally installed native llvm-lipo and bind its exact custody."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import subprocess
import tempfile
from urllib.parse import urlsplit

import desktop_linux_licenses as debian
import desktop_macos_licenses as homebrew
import native_host_dependencies as loader
import rust_build_proof as proof

DOCUMENT = '.tools/native/llvm-lipo-provenance.json'
OVERRIDE = 'BARRY_LLVM_LIPO'
PROVENANCE = 'BARRY_LLVM_LIPO_PROVENANCE'
_HOST_ARCH = {'darwin-arm64': 'arm64', 'linux-x86_64': 'x86_64', 'linux-arm64': 'arm64'}
_VERSION = re.compile(r'[^\S\r\n]*(?:[\w.+-]+[ \t]+)*LLVM[ \t]+version[ \t]+(\d+)\.(\d+)\.(\d+)(?!\d|\.\d)[^\r\n]*', re.ASCII)
_PACKAGE_KEYS = {'manager', 'name', 'version', 'architecture', 'source_name', 'source_version',
                 'source_url', 'metadata_paths', 'notice_paths'}


def _minimum():
    return json.loads(Path(__file__).with_name('native-provision.json').read_text(),
                      object_pairs_hook=proof._unique_object)['llvm_lipo_minimum']


def _requirement():
    return f'iOS packaging requires native llvm-lipo >={_minimum()} with AArch64 and X86 support'


def parse_version(value: str) -> tuple[int, int, int]:
    """Require one LLVM version line and reject fourth numeric components."""
    lines = [line for line in value.splitlines() if re.search(r'\bLLVM[ \t]+version\b', line)]
    match = _VERSION.fullmatch(lines[0]) if len(lines) == 1 and len(re.findall(r'\bLLVM[ \t]+version\b', lines[0])) == 1 else None
    if match is None:
        raise ValueError('missing, malformed or ambiguous llvm-lipo LLVM version output')
    return tuple(int(component) for component in match.groups())


def require_compatible(value: str) -> str:
    """Apply the established compatible floor, with no release or vendor cap."""
    version = parse_version(value)
    if version < tuple(map(int, _minimum().split('.'))):
        raise ValueError(_requirement())
    return '.'.join(map(str, version))


def _host():
    proof.host_triple()
    return platform.system().lower() + '-' + proof.normalize_architecture()


def environment(base=None):
    """Use the native loader's defaults, never injected libraries or guest state."""
    return {**{key: value for key, value in (os.environ if base is None else base).items()
               if not key.startswith(('LD_', 'DYLD_', 'QEMU_')) and key != 'GLIBC_TUNABLES'},
            'LC_ALL': 'C'}


def _absolute(value):
    return (isinstance(value, str) and value.startswith('/') and not value.startswith('//')
            and '\0' not in value and PurePosixPath(value).as_posix() == value
            and '..' not in PurePosixPath(value).parts and value != '/')


def _url(value, *, https=True):
    if not isinstance(value, str) or any(char.isspace() or ord(char) < 32 for char in value):
        return False
    try:
        url = urlsplit(value)
        return bool(url.netloc and url.hostname and not url.username and not url.password
                    and url.scheme in (('https',) if https else ('http', 'https')))
    except ValueError:
        return False


def file_inventory(paths):
    """Keep installed closure paths absolute even for users' checkout-local tools."""
    return {str(path): proof.facts(path) for path in sorted(set(paths))}


def _package(manager, *, name, version, architecture, source_name, source_version, source_url,
             metadata, notices):
    retained_notices = {path.resolve(strict=True) for path in notices}
    retained_metadata = set().union(*(loader.paths(path) for path in (*metadata, *notices))) - retained_notices
    return {'manager': manager, 'name': name, 'version': version, 'architecture': architecture,
            'source_name': source_name, 'source_version': source_version, 'source_url': source_url,
            'metadata_paths': sorted(map(str, retained_metadata)), 'notice_paths': sorted(map(str, retained_notices))}


def _debian_package(owner, package):
    binary_name = package['binary_package']
    notices = debian.debian_notices(binary_name)
    fields = debian._run('-s', package['binary_identity'])
    homepage = re.findall(r'^Homepage: (\S+)\s*$', fields, re.M)
    if len(homepage) > 1:
        raise ValueError(f'ambiguous installed Debian Homepage: {owner}')
    source = re.findall(r'^Source:\s*(https?://\S+)', notices[0].read_text(errors='replace'), re.M)
    # Only use a URL actually observed in the package's records; do not invent an
    # upstream tag from the binary version or identify a random apt mirror.
    locations = [url for url in (*source, *homepage) if _url(url, https=False)]
    if not locations:
        raise ValueError(f'installed Debian package is missing a source or Homepage URL: {owner}')
    url = next((url for url in locations if _url(url)), locations[0])
    metadata = list(debian.debian_control_files(owner, package['binary_identity']))
    if not metadata or metadata[0].suffix != '.list':
        raise ValueError(f'missing installed Debian file inventory: {owner}')
    metadata.append(Path('/var/lib/dpkg/status'))
    if package['source_package'].startswith('llvm-toolchain-'):
        # The externally managed, scoped apt.llvm.org setup remains provenance.
        metadata.extend(path for path in (
            Path('/usr/share/keyrings/llvm-archive-keyring.gpg'), Path('/etc/apt/sources.list.d/llvm-23.list'))
                        if path.is_file())
    return _package('dpkg', name=binary_name, version=package['binary_version'], architecture=package['architecture'],
                    source_name=package['source_package'], source_version=package['source_version'], source_url=url,
                    metadata=metadata, notices=notices)


def _brew_package(owner, architecture):
    formula, version, root = owner
    recipe = homebrew._inside(root / '.brew' / f'{formula}.rb', root)
    receipt = homebrew._inside(root / 'INSTALL_RECEIPT.json', root)
    sbom = root / 'sbom.spdx.json'
    record = homebrew._json(receipt)
    source = record.get('source', {})
    stable = source.get('versions', {}).get('stable')
    lines = recipe.read_text(encoding='utf-8')
    indent = '    ' if re.search(r'^  stable do\s*$', lines, re.M) else '  '
    urls = re.findall(rf'^{indent}url "([^"\n]+)"', lines, re.M)
    checksums = re.findall(rf'^{indent}sha256 "([0-9a-f]{{64}})"', lines, re.M)
    if (not isinstance(stable, str) or version != stable and not re.fullmatch(re.escape(stable) + r'_\d+', version)
            or len(urls) != 1 or not _url(urls[0]) or len(checksums) != 1
            or not isinstance(record.get('arch', architecture), str)
            or proof.normalize_architecture(record.get('arch', architecture)) != architecture):
        raise ValueError(f'inconsistent Homebrew recipe, receipt, version or architecture: {root}')
    notices = homebrew._notices(root, ())
    if not any(re.match(r'^(?:licen[cs]e|copying|copyright)', path.name, re.I) for path in notices):
        raise ValueError(f'missing installed Homebrew license: {root}')
    metadata = [recipe, receipt]
    if sbom.exists():
        metadata.append(homebrew._inside(sbom, root))
        source_packages = [entry for entry in homebrew._json(sbom).get('packages', [])
                           if entry.get('name') == formula and entry.get('SPDXID', '').startswith('SPDXRef-Archive-')
                           and entry['SPDXID'].endswith('-src')]
        if (len(source_packages) != 1 or source_packages[0].get('versionInfo') != stable
                or source_packages[0].get('downloadLocation') != urls[0]
                or [item.get('checksumValue') for item in source_packages[0].get('checksums', [])
                    if item.get('algorithm') == 'SHA256'] != checksums):
            raise ValueError(f'inconsistent Homebrew recipe and SBOM source: {root}')
    return _package('homebrew', name=formula, version=version, architecture=architecture, source_name=formula,
                    source_version=stable, source_url=urls[0], metadata=metadata, notices=notices)


def _managed(binary, dependencies, architecture, system):
    payloads = {path.resolve(strict=True) for path in dependencies if path.is_file()} | {binary}
    cellars = (*homebrew._CELLARS, Path('/home/linuxbrew/.linuxbrew/Cellar'))
    brew = {path: homebrew._owner(path, cellars=cellars) for path in payloads}
    wanted = {str(path) for path in payloads if brew[path] is None}
    matches, packages = debian._debian_inventory(wanted) if wanted and system == 'Linux' else ({}, {})
    owners = {}
    for path in sorted(payloads):
        if brew[path] is not None:
            owners[path] = 'homebrew', brew[path]
        else:
            found = matches.get(str(path), ())
            if len(found) != 1:
                raise ValueError(f'missing or ambiguous installed package ownership for {path}; '
                                 f'supply exact {PROVENANCE} evidence for an independent installation')
            owners[path] = 'dpkg', next(iter(found))
    records = {identity: (_brew_package(identity[1], architecture) if identity[0] == 'homebrew'
                          else _debian_package(identity[1], packages[identity[1]]))
               for identity in set(owners.values())}
    owner = records[owners[binary]]
    return owner['manager'], owner['source_url'], sorted(records.values(), key=_package_identity)


def _explicit(binary_fact, provenance):
    document = Path(os.path.abspath(provenance.expanduser()))
    if not document.is_file():
        raise ValueError(f'{PROVENANCE} must name existing exact LLVM source and notice evidence')
    record = json.loads(document.read_text(), object_pairs_hook=proof._unique_object)
    if (not isinstance(record, dict) or record.get('sha256') != binary_fact['sha256']
            or not _url(record.get('source_url')) or not isinstance(record.get('notices'), list)
            or not record['notices'] or not all(_absolute(name) and Path(name).is_file() for name in record['notices'])):
        raise ValueError(f'invalid {PROVENANCE}: require exact binary SHA256, HTTPS source_url and existing absolute notices')
    notices = {Path(name).resolve(strict=True) for name in record['notices']}
    metadata = loader.paths(document)
    for name in record['notices']:
        metadata.update(loader.paths(Path(name)) - notices)
    return record['source_url'], metadata, notices


def _provenance_override():
    if PROVENANCE not in os.environ:
        return None
    if not os.environ[PROVENANCE]:
        raise ValueError(f'{PROVENANCE} cannot be empty')
    return Path(os.environ[PROVENANCE]).expanduser().absolute()


def inspect(binary: Path, *, provenance: Path | None = None) -> dict:
    """Inspect native machine, loader closure and read-only installed package evidence."""
    host = _host()
    if provenance is None:
        provenance = _provenance_override()
    system, architecture = platform.system(), _HOST_ARCH[host]
    binary = Path(os.path.abspath(binary.expanduser()))
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise ValueError(f'not an installed executable: {binary}')
    executable = binary.resolve(strict=True)
    aliases = file_inventory(loader.paths(binary))
    image = loader.metadata(executable, system, architecture, executable=True)
    env = environment()
    result = loader.run([binary, '--version'], env)
    output = result.stdout + result.stderr
    version = require_compatible(output)
    if system == 'Darwin':
        libraries, shared = loader.macho_dependencies(executable, architecture, image=image)
    else:
        libraries, shared = loader.elf_dependencies(executable, architecture, env, image=image), set()
    dependencies = file_inventory(libraries)
    metadata = set()
    if shared:
        metadata.update(loader.paths(loader.MACOS_BUILD))
        os_build = proof.facts(loader.MACOS_BUILD)
        # There are no loose bytes for these names; each image is bound to the
        # actual system build document, which IS part of the tool inventory.
        dependencies.update({str(path): os_build for path in sorted(shared)})
    if system == 'Linux' and libraries:
        metadata.update(path for path in (Path('/etc/ld.so.cache'), Path('/etc/ld.so.preload')) if path.is_file())
    if provenance is not None:
        origin, packages = 'explicit', []
        source_url, evidence, notices = _explicit(aliases[str(executable)], provenance)
        metadata.update(evidence)
    else:
        origin, source_url, packages = _managed(executable, libraries, architecture, system)
        metadata.update(Path(name) for record in packages for name in record['metadata_paths'])
        notices = {Path(name) for record in packages for name in record['notice_paths']}
    if aliases != file_inventory(loader.paths(binary)):
        raise ValueError('installed llvm-lipo executable or alias changed during inspection')
    value = {'schema_version': 1, 'version': version, 'version_output': output,
             'selection_path': str(binary), 'resolved_path': str(executable), 'aliases': aliases,
             'producer_host': host, 'architecture': architecture, 'origin': origin, 'source_url': source_url,
             'packages': packages, 'dependencies': dependencies, 'metadata': file_inventory(metadata),
             'notices': file_inventory(notices)}
    validate(value, file_inventory(projected_files(value)))
    return value


def _override():
    name = os.environ[OVERRIDE]
    if not name.strip():
        raise ValueError(f'{OVERRIDE} cannot be empty')
    path = Path(name).expanduser()
    path = Path(shutil.which(str(path)) or path) if path.parent == Path('.') and not name.startswith('./') else path
    return Path(os.path.abspath(path))


def _candidates():
    path = shutil.which('llvm-lipo')
    if path:
        yield Path(os.path.abspath(path))
    versioned = []
    for directory in os.get_exec_path():
        try:
            members = list(Path(directory or '.').iterdir())
        except OSError:
            continue
        for candidate in sorted(members):
            match = re.fullmatch(r'llvm-lipo-(\d+)', candidate.name, re.ASCII)
            if match and candidate.is_file() and os.access(candidate, os.X_OK):
                versioned.append((int(match[1]), candidate.absolute()))
    for _, candidate in sorted(versioned, key=lambda entry: -entry[0]):
        yield candidate
    brew = shutil.which('brew')
    if brew:
        prefix = loader.run([brew, '--prefix', 'llvm'], environment()).stdout.strip()
        if _absolute(prefix):
            yield Path(prefix) / 'bin/llvm-lipo'


def select(*, verify_behavior=False):
    """Discover and inspect fresh candidates once; provisioning may also probe."""
    host = _host()
    reasons, seen = [], set()
    try:
        provenance = _provenance_override()
        candidates = (_override(),) if OVERRIDE in os.environ else _candidates()
        for candidate in candidates:
            try:
                resolved = candidate.resolve(strict=True)
                if resolved in seen:
                    continue
                seen.add(resolved)
                custody = inspect(candidate, provenance=provenance)
                if verify_behavior:
                    probe(candidate)
                return candidate, custody
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                reasons.append(f'{candidate}: {error}')
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        reasons.append(str(error))
    instruction = ('Run brew install llvm and select $(brew --prefix llvm)/bin/llvm-lipo.' if host == 'darwin-arm64' else
                   'Install llvm-23 from the signed apt.llvm.org repository for your distro codename, '
                   'then select /usr/bin/llvm-lipo-23, or install a compatible native LLVM distribution package or brew llvm.')
    raise ValueError('\n'.join((_requirement(), *reasons, instruction,
                               f'Select with {OVERRIDE}; independently installed tools require {PROVENANCE}.')))


def discover(*, locked: dict | None = None) -> Path:
    """Use exact locked custody for builds, or freshly inspect an installed candidate."""
    return authenticate_locked(locked)[0] if locked is not None else select()[0]


def probe(binary: Path):
    """Exercise native lipo's two readers with a byte-exact archive round trip."""
    from native_test_fixtures import ar, macho

    env = environment()
    with tempfile.TemporaryDirectory(prefix='barry-llvm-lipo-') as temporary:
        directory = Path(temporary)
        originals = {}
        for architecture in ('arm64', 'x86_64'):
            thin = directory / f'{architecture}.a'
            thin.write_bytes(ar(macho(architecture, platform=7, minimum=(14, 0, 0), kind=1)))
            originals[architecture] = thin
        universal = directory / 'universal.a'
        loader.run([binary, '-create', *originals.values(), '-output', universal], env)
        archs = loader.run([binary, '-archs', universal], env).stdout.split()
        if sorted(archs) != sorted(originals):
            raise ValueError('llvm-lipo probe did not produce exactly arm64 and x86_64')
        for architecture, original in originals.items():
            result = directory / f'thin-{architecture}.a'
            loader.run([binary, universal, '-thin', architecture, '-output', result], env)
            if result.read_bytes() != original.read_bytes():
                raise ValueError(f'llvm-lipo probe changed {architecture} archive bytes')


def _package_identity(record):
    return tuple(record[key] for key in ('manager', 'name', 'architecture'))


def _file_fact(value, *, links=True):
    if (not isinstance(value, dict) or not isinstance(value.get('sha256'), str)
            or not re.fullmatch(r'[0-9a-f]{64}', value['sha256'])
            or type(value.get('size')) is not int or value['size'] < 0):
        return False
    if set(value) == {'sha256', 'size'}:
        return True
    if (not links or set(value) != {'sha256', 'size', 'type', 'target'} or value['type'] != 'symlink'
            or not isinstance(value['target'], str) or not value['target'] or '\0' in value['target']):
        return False
    target = os.fsencode(value['target'])
    return len(target) == value['size'] and hashlib.sha256(target).hexdigest() == value['sha256']


def _cached_image(custody, name, fact):
    return (custody['producer_host'] == 'darwin-arm64' and loader.system_image(name)
            and custody['metadata'].get(loader.MACOS_BUILD.as_posix()) == fact)


def projected_files(custody):
    """Project absolute filesystem inputs; dyld cache entries bind the OS file instead."""
    return {Path(name) for group in ('aliases', 'dependencies', 'metadata', 'notices')
            for name, fact in custody[group].items() if group != 'dependencies' or not _cached_image(custody, name, fact)}


def validate(custody: dict, inventory: dict) -> None:
    """Validate exact portable structure and projection without opening producer paths."""
    if (not isinstance(custody, dict) or set(custody) != {
            'schema_version', 'version', 'version_output', 'selection_path', 'resolved_path', 'aliases',
            'producer_host', 'architecture', 'origin', 'source_url', 'packages', 'dependencies', 'metadata', 'notices'}
            or type(custody['schema_version']) is not int or custody['schema_version'] != 1
            or not isinstance(custody['version_output'], str)
            or require_compatible(custody['version_output']) != custody['version']
            or not isinstance(custody['producer_host'], str) or custody['producer_host'] not in _HOST_ARCH
            or _HOST_ARCH[custody['producer_host']] != custody['architecture']
            or custody['origin'] not in ('homebrew', 'dpkg', 'explicit')
            or not _url(custody['source_url'], https=custody['origin'] == 'explicit')
            or not all(_absolute(custody[key]) for key in ('selection_path', 'resolved_path'))
            or not isinstance(inventory, dict)):
        raise ValueError('invalid iOS llvm-lipo custody')
    if not isinstance(custody['metadata'], dict):
        raise ValueError('invalid llvm-lipo metadata inventory')
    for group in ('aliases', 'dependencies', 'metadata', 'notices'):
        records = custody[group]
        if not isinstance(records, dict) or (group != 'dependencies' and not records):
            raise ValueError(f'invalid llvm-lipo {group} inventory')
        for name, fact in records.items():
            if (not _absolute(name) or not _file_fact(fact, links=group != 'notices')
                    or name.endswith('/' + DOCUMENT)):
                raise ValueError(f'invalid llvm-lipo {group} identity: {name}')
            recorded = inventory.get(name)
            if group == 'dependencies' and _cached_image(custody, name, fact):
                recorded = inventory.get(loader.MACOS_BUILD.as_posix())
            if not _file_fact(recorded, links=group != 'notices') or recorded != fact:
                raise ValueError(f'llvm-lipo {group} changed or omitted: {name}')
    if (custody['selection_path'] not in custody['aliases']
            or not _file_fact(custody['aliases'].get(custody['resolved_path']), links=False)):
        raise ValueError('missing exact selected llvm-lipo executable/alias')
    aliases = custody['aliases']
    resolved, names = loader.alias_chain(PurePosixPath(custody['selection_path']),
                                         lambda name: aliases.get(str(name), {}).get('target'))
    if str(resolved) != custody['resolved_path'] or set(map(str, names)) != aliases.keys():
        raise ValueError('invalid exact llvm-lipo alias chain')
    packages = custody['packages']
    if not isinstance(packages, list) or bool(packages) != (custody['origin'] != 'explicit'):
        raise ValueError('invalid llvm-lipo package inventory')
    identities = []
    covered_notices = set()
    for package in packages:
        if (not isinstance(package, dict) or set(package) != _PACKAGE_KEYS
                or package['manager'] not in ('homebrew', 'dpkg')
                or not _url(package['source_url'], https=False)
                or any(not isinstance(package[key], str) or not package[key].strip()
                       for key in ('name', 'version', 'source_name', 'source_version', 'architecture'))):
            raise ValueError('invalid llvm-lipo installed package record')
        identities.append(_package_identity(package))
        for field, group in (('metadata_paths', 'metadata'), ('notice_paths', 'notices')):
            names = package[field]
            if (not isinstance(names, list) or not names or not all(_absolute(name) and name in custody[group] for name in names)
                    or names != sorted(set(names))):
                raise ValueError(f'invalid llvm-lipo package {field} projection')
        covered_notices.update(package['notice_paths'])
    if (identities != sorted(set(identities)) or packages and (
            covered_notices != custody['notices'].keys() or not any(
                row['manager'] == custody['origin'] and row['source_url'] == custody['source_url'] for row in packages))):
        raise ValueError('inconsistent llvm-lipo package identity or notice coverage')


def document_bytes(custody):
    return proof.canonical(custody) + b'\n'


def packaging(custody):
    """Derive portable packaging evidence from the exact local document bytes."""
    data = document_bytes(custody)
    return {'provenance': {'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data)},
            'binary': custody['aliases'][custody['resolved_path']], 'source_url': custody['source_url'],
            'notices': custody['notices'], 'custody': custody}


def validate_packaging(source, inventory):
    if not isinstance(source, dict) or set(source) != {'provenance', 'binary', 'source_url', 'notices', 'custody'}:
        raise ValueError('missing iOS llvm-lipo source custody; explicitly provision --scope ios')
    custody = source['custody']
    validate(custody, inventory)
    if not proof._same_evidence(source, packaging(custody)) or source['provenance'] != inventory.get(DOCUMENT):
        raise ValueError('iOS llvm-lipo custody document or source projection changed')
    return custody['version']


def authenticate_locked(lock):
    """Authenticate bytes on a producer, without selecting or querying packages."""
    try:
        if not isinstance(lock, dict) or not isinstance(lock.get('versions'), dict):
            raise ValueError('invalid iOS llvm-lipo provisioning lock')
        source, known = lock.get('packaging_source'), lock.get('files')
        version = validate_packaging(source, known)
        custody = source['custody']
        if custody['producer_host'] != _host() or lock['versions'].get('llvm-lipo') != version:
            raise ValueError('llvm-lipo producer host or version differs from the lock')
        binary = Path(custody['selection_path'])
        if OVERRIDE in os.environ and _override() != binary:
            raise ValueError(f'{OVERRIDE} conflicts with the exact locked llvm-lipo selection')
        evidence = _provenance_override()
        if not binary.is_file() or not os.access(binary, os.X_OK) or str(binary.resolve(strict=True)) != custody['resolved_path']:
            raise ValueError('locked llvm-lipo selection is inaccessible or changed')
        for path in projected_files(custody):
            if proof.facts(path) != known[str(path)]:
                raise ValueError(f'locked llvm-lipo file changed: {path}')
        if set(map(str, loader.paths(binary))) != custody['aliases'].keys():
            raise ValueError('locked llvm-lipo alias chain changed')
        if evidence is not None:
            if (custody['origin'] != 'explicit' or str(evidence) not in custody['metadata']):
                raise ValueError(f'{PROVENANCE} conflicts with locked llvm-lipo custody')
            source_url, evidence_paths, notices = _explicit(source['binary'], evidence)
            if source_url != custody['source_url'] or not set(map(str, evidence_paths)) <= custody['metadata'].keys() or set(map(str, notices)) != custody['notices'].keys():
                raise ValueError(f'{PROVENANCE} does not match locked llvm-lipo custody')
        document = proof.ROOT / DOCUMENT
        if proof.facts(document) != source['provenance']:
            raise ValueError('locked llvm-lipo custody document changed')
        return binary, source
    except (OSError, ValueError) as error:
        raise ValueError(f'{error}; {_requirement()}; explicitly run tools/provision_native.py --scope ios') from error
