#!/usr/bin/env python3
# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Image-only administration for native builds and private ARM Android execution.

This module deliberately uses only the standard library. Debian acquisition runs
before the public source tree exists; the existing read-only Android inspector is
imported only in the complete Ubuntu image. Nothing here changes a parent binfmt
instance, installs a replacement NDK, or authorizes redistributing host tools.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import struct
import subprocess
import tarfile
import tempfile
from urllib.parse import quote

UID = GID = 10001
PACKAGES = ('gcc-14-base', 'libc6', 'libgcc-s1', 'libstdc++6', 'libicu76',
            'libxml2', 'libzstd1', 'libtinfo6', 'libssl3t64', 'liblzma5', 'zlib1g')
RUNTIME = Path('/opt/barry/android-host/runtime')
QEMU = Path('/usr/bin/qemu-x86_64')
BINFMT = Path('/proc/sys/fs/binfmt_misc')


def _run(command, **kwargs):
    return subprocess.run([str(item) for item in command], check=True, **kwargs)


def _text(command):
    return _run(command, capture_output=True, text=True).stdout.strip()


def _sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _json(path, value):
    with path.open('x') as stream:
        json.dump(value, stream, indent=2, sort_keys=True)
        stream.write('\n')


def _exclusive_root(path):
    """Reject aliases before creating an exclusive destination, including parents."""
    path = Path(path)
    if not path.is_absolute() or path == Path('/') or '..' in path.parts:
        raise ValueError('output must be an absolute, new, canonical directory')
    parent = path.parent
    if parent.resolve(strict=True) != parent or path.exists() or path.is_symlink():
        raise ValueError('output must not exist or have symlinked parents')
    path.mkdir()
    return path


def _control(package):
    result = {}
    for name in ('Package', 'Version', 'Architecture', 'Source'):
        result[name.lower()] = _text(['dpkg-deb', '--field', package, name])
    source = result['source'] or result['package']
    match = re.fullmatch(r'([^\s()]+)(?: \(([^()]+)\))?', source)
    if not match:
        raise ValueError('invalid Debian source coordinates')
    result['source_package'] = match[1]
    result['source_version'] = match[2] or result['version']
    return result


def download_runtime(destination: Path) -> None:
    """Use the image's signed Debian sources; do not install foreign packages."""
    if os.geteuid() != 0:
        raise ValueError('runtime acquisition is root-only image administration')
    destination = _exclusive_root(destination)
    options = ['-o', 'APT::Architecture=amd64', '-o', 'APT::Architectures::=amd64',
               '-o', 'Acquire::AllowInsecureRepositories=false',
               '-o', 'Acquire::AllowDowngradeToInsecureRepositories=false',
               '-o', 'APT::Get::AllowUnauthenticated=false']
    _run(['apt-get', *options, 'update'])
    evidence = destination / 'acquisition'
    evidence.mkdir()
    shutil.copytree('/var/lib/apt/lists', evidence / 'lists',
                    ignore=shutil.ignore_patterns('lock', 'partial', 'auxfiles'))
    shutil.copytree('/etc/apt', evidence / 'apt')
    shutil.copytree('/usr/share/keyrings', evidence / 'keyrings')
    shutil.copytree('/usr/share/common-licenses', evidence / 'common-licenses')
    (evidence / 'index-targets.txt').write_text(_text(['apt-get', *options, 'indextargets']) + '\n')
    records = []
    for package in PACKAGES:
        policy = _text(['apt-cache', *options, 'policy', package + ':amd64'])
        candidate = re.search(r'^\s*Candidate: (\S+)$', policy, re.MULTILINE)
        if not candidate or candidate[1] == '(none)':
            raise ValueError('no authenticated amd64 candidate for ' + package)
        version = candidate[1]
        metadata = _text(['apt-cache', *options, 'show', package + ':amd64=' + version])
        hashes = set(re.findall(r'^SHA256: ([0-9a-f]{64})$', metadata, re.MULTILINE))
        if len(hashes) != 1:
            raise ValueError('ambiguous authenticated package digest: ' + package)
        (evidence / (package + '.metadata.txt')).write_text(metadata + '\n')
        (evidence / (package + '.policy.txt')).write_text(policy + '\n')
        before = set(destination.glob('*.deb'))
        _run(['apt-get', *options, 'download', package + ':amd64=' + version], cwd=destination)
        downloaded = set(destination.glob('*.deb')) - before
        if len(downloaded) != 1:
            raise ValueError('runtime acquisition did not produce exactly one package')
        archive = downloaded.pop()
        control = _control(archive)
        digest = _sha(archive)
        if (control['architecture'] != 'amd64' or control['package'] != package
                or control['version'] != version or digest not in hashes):
            raise ValueError('downloaded runtime differs from authenticated package metadata')
        records.append({**control, 'file': archive.name, 'sha256': digest,
                        'source_url': 'https://sources.debian.org/src/' +
                        quote(control['source_package'], safe='') + '/' +
                        quote(control['source_version'], safe='') + '/',
                        'source_retrieval': 'apt-get source ' + control['source_package'] +
                        '=' + control['source_version'], 'source_obtained': False})
    _json(destination / 'acquisition.json', {
        'schema_version': 1, 'distribution': 'Debian trixie',
        'authentication': 'apt signed Release/index verification and indexed SHA256',
        'packages': records})


def _relative_member(name):
    value = PurePosixPath(name)
    if value.is_absolute() or '..' in value.parts:
        raise ValueError('escaping runtime archive member: ' + name)
    return value


def _check_archive(package):
    """Validate paths before allowing native dpkg to extract unexecuted data."""
    with tempfile.TemporaryFile() as stream:
        _run(['dpkg-deb', '--fsys-tarfile', package], stdout=stream)
        stream.seek(0)
        with tarfile.open(fileobj=stream, mode='r:') as archive:
            members = archive.getmembers()
            links, seen = set(), set()
            for member in members:
                name = _relative_member(member.name)
                if name in seen:
                    raise ValueError('duplicate runtime archive member: ' + member.name)
                seen.add(name)
                if member.issym():
                    links.add(name)
                elif member.islnk():
                    _relative_member(member.linkname)
                elif not (member.isdir() or member.isfile()):
                    raise ValueError('unsupported runtime archive member: ' + member.name)
            for member in members:
                name = _relative_member(member.name)
                if any(parent in links for parent in name.parents):
                    raise ValueError('runtime archive writes through a symlink')
                if member.islnk():
                    target = _relative_member(member.linkname)
                    if target in links or any(parent in links for parent in target.parents):
                        raise ValueError('runtime hardlink traverses a symlink')


def _merge_tree(source, destination):
    """Merge only ordinary directories; never follow a staged package link."""
    for item in sorted(source.iterdir()):
        target = destination / item.name
        if item.is_symlink():
            if target.exists() or target.is_symlink():
                if not target.is_symlink() or os.readlink(target) != os.readlink(item):
                    raise ValueError('conflicting runtime package member: ' + str(target))
            else:
                target.symlink_to(os.readlink(item))
        elif item.is_dir():
            if target.is_symlink() or (target.exists() and not target.is_dir()):
                raise ValueError('runtime package directory conflicts with link/file')
            target.mkdir(exist_ok=True)
            _merge_tree(item, target)
        elif item.is_file():
            if target.is_symlink() or target.exists():
                if target.is_symlink() or not target.is_file() or _sha(target) != _sha(item):
                    raise ValueError('conflicting runtime package file: ' + str(target))
            else:
                shutil.copy2(item, target)
        else:
            raise ValueError('non-file runtime package member')


def _resolve_in_root(root, relative, trail=()):
    """Resolve lexically within root; never stat/read an absolute link target."""
    pending = list(PurePosixPath(relative).parts)
    resolved = []
    while pending:
        component = pending.pop(0)
        if component in ('', '.'):
            continue
        if component == '..':
            if not resolved:
                raise ValueError('escaping Android runtime link')
            resolved.pop()
            continue
        candidate = root.joinpath(*resolved, component)
        if candidate.is_symlink():
            if candidate in trail:
                raise ValueError('cyclic Android runtime link')
            link = os.readlink(candidate)
            target = PurePosixPath(link)
            prefix = [] if target.is_absolute() else resolved
            suffix = list(target.parts[1:] if target.is_absolute() else target.parts)
            return _resolve_in_root(root, PurePosixPath(*prefix, *suffix, *pending),
                                    (*trail, candidate))
        if not candidate.exists():
            raise ValueError('missing or dangling Android runtime member: ' + str(candidate))
        if pending and not candidate.is_dir():
            raise ValueError('non-directory Android runtime link ancestor')
        resolved.append(component)
    return root.joinpath(*resolved)


def _normalize_runtime(root: Path) -> None:
    """Normalize newly staged absolute links, then validate the complete closure."""
    if root.is_symlink() or not root.is_dir() or root.resolve() != root or root == Path('/'):
        raise ValueError('runtime must be a dedicated canonical staging root')
    for name in ('lib', 'lib64'):
        alias = root / name
        if not alias.exists() and not alias.is_symlink():
            if (root / 'usr' / name).is_dir():
                alias.symlink_to('usr/' + name)
    # Resolve every link before changing any: this never follows a host-root link.
    links = [path for path in root.rglob('*') if path.is_symlink()]
    for path in links:
        _resolve_in_root(root, path.relative_to(root))
    for path in links:
        text = os.readlink(path)
        if PurePosixPath(text).is_absolute():
            target = root / text.lstrip('/')
            replacement = os.path.relpath(target, path.parent)
            path.unlink()
            path.symlink_to(replacement)
    _validate_runtime(root)


def _elf(path, machine):
    with path.open('rb') as stream:
        header = stream.read(20)
    if (len(header) != 20 or header[:7] != b'\x7fELF\x02\x01\x01'
            or struct.unpack_from('<H', header, 18)[0] != machine):
        raise ValueError('runtime requires ' + ('amd64' if machine == 62 else 'native ARM64') +
                         ' ELF64: ' + str(path))


def _validate_runtime(root):
    for path in root.rglob('*'):
        if path.is_symlink():
            if PurePosixPath(os.readlink(path)).is_absolute():
                raise ValueError('absolute Android runtime link remains')
            _resolve_in_root(root, path.relative_to(root))
        elif path.is_file():
            with path.open('rb') as stream:
                is_elf = stream.read(4) == b'\x7fELF'
            if is_elf:
                _elf(path, 62)
        elif not path.is_dir():
            raise ValueError('unsupported runtime filesystem member')
    _elf(_resolve_in_root(root, 'lib64/ld-linux-x86-64.so.2'), 62)
    libcs = [path for path in root.rglob('libc.so.6') if path.is_file()]
    if not libcs:
        raise ValueError('Android runtime libc.so.6 missing')
    for path in libcs:
        _elf(path, 62)


def prepare_runtime(package_dir: Path, destination: Path) -> None:
    """Extract authenticated amd64 deb data without executing maintainer scripts."""
    destination = _exclusive_root(destination)
    acquisition = json.loads((package_dir / 'acquisition.json').read_text())
    records = acquisition['packages']
    if (acquisition['schema_version'] != 1 or len(records) != len(PACKAGES)
            or {entry['package'] for entry in records} != set(PACKAGES)
            or {entry['file'] for entry in records} != {path.name for path in package_dir.glob('*.deb')}):
        raise ValueError('runtime acquisition package selection differs from explicit closure')
    for record in records:
        if Path(record['file']).name != record['file']:
            raise ValueError('escaping runtime package filename')
        archive = package_dir / record['file']
        if archive.is_symlink() or _sha(archive) != record['sha256']:
            raise ValueError('runtime package bytes differ from acquisition evidence')
        control = _control(archive)
        if control['architecture'] != 'amd64' or any(control[key] != record[key] for key in control):
            raise ValueError('runtime package is not the acquired amd64 package')
        _check_archive(archive)
        with tempfile.TemporaryDirectory(prefix='barry-runtime-package-') as temporary:
            extracted = Path(temporary)
            _run(['dpkg-deb', '--extract', archive, extracted])
            _merge_tree(extracted, destination)
    evidence = destination / '.barry-evidence'
    evidence.mkdir()
    shutil.copy2(package_dir / 'acquisition.json', evidence / 'acquisition.json')
    shutil.copytree(package_dir / 'acquisition', evidence / 'acquisition')
    common = destination / 'usr/share/common-licenses'
    common.parent.mkdir(parents=True, exist_ok=True)
    if common.exists() or common.is_symlink():
        raise ValueError('unexpected common-license directory in runtime packages')
    shutil.copytree(package_dir / 'acquisition/common-licenses', common, symlinks=True)
    _normalize_runtime(destination)
    copyrights = sorted(str(path.relative_to(destination))
                        for path in (destination / 'usr/share/doc').rglob('copyright'))
    for package in PACKAGES:
        notice = destination / 'usr/share/doc' / package / 'copyright'
        if not notice.is_file():
            raise ValueError('runtime package copyright missing: ' + package)
    _json(evidence / 'build-provenance.json', {
        'schema_version': 1, 'packages': records, 'copyrights': copyrights,
        'maintainer_scripts_executed': False, 'source_archives_obtained': False})


def setup_provenance(runtime: Path, output: Path) -> None:
    """Bind installed Ubuntu QEMU and the staged Debian closure to real dpkg facts."""
    if os.geteuid() != 0:
        raise ValueError('provenance setup is root-only image administration')
    _elf(QEMU, 183)
    owner = _text(['dpkg-query', '--search', str(QEMU)]).split(': ', 1)[0]
    if owner.split(':', 1)[0] != 'qemu-user':
        raise ValueError('native QEMU must be owned by Ubuntu qemu-user')
    fields = _text(['dpkg-query', '--show', '--showformat=${binary:Package}\t${Version}\t${Architecture}\t${source:Package}\t${source:Version}', owner]).split('\t')
    if len(fields) != 5 or fields[2] != 'arm64' or fields[3] != 'qemu':
        raise ValueError('unexpected installed native QEMU source identity')
    _validate_runtime(runtime)
    evidence = runtime / '.barry-evidence'
    records = json.loads((evidence / 'build-provenance.json').read_text())['packages']
    glibc = next(record for record in records if record['package'] == 'libc6')
    copyright_file = Path('/usr/share/doc/qemu-user/copyright')
    text = copyright_file.read_text()
    licenses = sorted({Path('/usr/share/common-licenses') / name.rstrip('.') for name in
                       re.findall(r'/usr/share/common-licenses/([A-Za-z0-9.+_-]+)', text)})
    for path in licenses:
        if not path.is_file():
            raise ValueError('QEMU referenced common license missing: ' + str(path))
    qemu_record = output.parent / 'qemu-build-provenance.json'
    version = fields[4]
    source_url = ('https://launchpad.net/ubuntu/+archive/primary/+sourcefiles/qemu/' +
                  quote(version, safe='') + '/qemu_' +
                  quote(version.split(':', 1)[-1], safe='') + '.dsc')
    _json(qemu_record, {
        'schema_version': 1, 'package': fields[0], 'version': fields[1],
        'architecture': fields[2], 'source_package': fields[3], 'source_version': version,
        'source_url': source_url, 'source_retrieval': 'apt-get source qemu=' + version,
        'source_obtained': False, 'sha256': _sha(QEMU),
        'copyright': str(copyright_file), 'common_licenses': [str(path) for path in licenses]})
    notices = [evidence / 'build-provenance.json', evidence / 'acquisition.json']
    notices += sorted((runtime / 'usr/share/doc').rglob('copyright'))
    notices += sorted(path for path in (runtime / 'usr/share/common-licenses').iterdir() if path.is_file())
    _json(output, {
        'emulator': {'source_url': source_url, 'sha256': _sha(QEMU),
                     'notices': [str(copyright_file), str(qemu_record), *map(str, licenses)]},
        'runtime': {'source_url': glibc['source_url'], 'notices': [str(path) for path in notices]}})
    for path in (qemu_record, output):
        os.chown(path, 0, 0)
        path.chmod(0o644)


def _native_architecture():
    import rust_build_proof as proof
    import build
    architecture = proof.normalize_architecture(platform.machine())
    if platform.system() != 'Linux' or architecture not in ('x86_64', 'arm64'):
        raise ValueError('container requires native Linux x86_64 or ARM64')
    if build.host_key() != 'linux-' + architecture:
        raise ValueError('container process and build producer architecture disagree')
    return architecture


def _drop(command):
    environment = os.environ.copy()
    environment['HOME'] = '/home/barry'
    environment['USER'] = environment['LOGNAME'] = 'barry'
    os.execvpe('/usr/bin/setpriv', ['setpriv', '--reuid=10001', '--regid=10001',
                '--clear-groups', '--bounding-set=-all', '--inh-caps=-all',
                '--ambient-caps=-all', '--no-new-privs', '--', *command], environment)


def _command(command):
    if not command or not command[0] or any('\0' in argument for argument in command):
        raise ValueError('a nonempty executable command is required')


def run_in_namespace(command: list[str]) -> None:
    """Execute one bounded process tree; ARM setup uses only a new private instance."""
    _command(command)
    architecture = _native_architecture()
    if architecture == 'x86_64':
        if any(name.startswith('QEMU_') for name in os.environ):
            raise ValueError('native amd64 container must not configure QEMU')
        invocation = ['/usr/bin/tini', '-s', '-g', '--', *command]
        if os.geteuid() == 0:
            _drop(invocation)
        if os.getuid() != UID or os.getgid() != GID or os.environ.get('HOME') != '/home/barry':
            raise ValueError('public container commands require barry UID/GID10001 and HOME')
        os.execv(invocation[0], invocation)
    import android_host
    if os.geteuid() != 0:
        raise ValueError('ARM private namespace requires explicitly privileged image execution as root')
    status = Path('/proc/self/status').read_text()
    capabilities = re.search(r'^CapEff:\s*([0-9a-fA-F]+)$', status, re.MULTILINE)
    if not capabilities or not int(capabilities[1], 16) & (1 << 21):
        raise ValueError('ARM namespace requires privileged container execution with CAP_SYS_ADMIN')
    kernel = re.match(r'(\d+)\.(\d+)', platform.release())
    if not kernel or tuple(map(int, kernel.groups())) < (6, 7):
        raise ValueError('ARM private binfmt requires Linux 6.7 or newer')
    help_text = _text(['/usr/bin/unshare', '--help'])
    for option in ('--map-users', '--map-groups', '--mount-binfmt', '--kill-child', '--mount-proc'):
        if option not in help_text:
            raise ValueError('installed unshare lacks required option ' + option)
    if android_host._overrides(os.environ):
        raise ValueError('conflicting Android execution environment')
    if os.environ.get('QEMU_LD_PREFIX') != str(RUNTIME):
        raise ValueError('ARM container requires its dedicated QEMU_LD_PREFIX')
    android_host._elf(QEMU, 'arm64')
    android_host._runtime(RUNTIME)
    android_host._source_license(QEMU)
    environment = os.environ.copy()
    environment['BARRY_CONTAINER_OUTER_USERNS'] = os.readlink('/proc/self/ns/user')
    invocation = ['/usr/bin/tini', '-s', '-g', '--', '/usr/bin/unshare',
                  '--user', '--map-users=all', '--map-groups=all', '--mount', '--pid',
                  '--fork', '--kill-child', '--mount-proc', '--mount-binfmt',
                  '/usr/bin/tini', '-s', '-g', '--', '/usr/bin/python3.14',
                  str(Path(__file__).resolve()), 'inside', '--', *command]
    os.execve(invocation[0], invocation, environment)


def _inside(command):
    _command(command)
    if _native_architecture() != 'arm64' or os.geteuid() != 0:
        raise ValueError('inside is only valid for private ARM namespace setup')
    outer = os.environ.pop('BARRY_CONTAINER_OUTER_USERNS', None)
    if not outer or outer == os.readlink('/proc/self/ns/user'):
        raise ValueError('refusing binfmt mutation outside a new private user namespace')
    mounts = Path('/proc/self/mountinfo').read_text().splitlines()
    if not any(line.split()[4] == str(BINFMT) and ' - binfmt_misc ' in line for line in mounts):
        raise ValueError('private binfmt_misc mount missing')
    import android_host
    if (BINFMT / 'status').read_text().strip() != 'enabled':
        raise ValueError('new private binfmt instance is not enabled')
    for path in BINFMT.iterdir():
        if path.name not in ('status', 'register') and path.is_file():
            if android_host._matches_x86(path.read_text()):
                raise ValueError('new private binfmt instance already has an x86 handler')
    name = 'barry-qemu-x86_64'
    if (BINFMT / name).exists():
        raise ValueError('private Android handler name already exists')
    magic = b'\x7fELF\x02\x01\x01' + b'\0' * 9 + b'\x02\x00\x3e\x00'
    mask = b'\xff' * 7 + b'\0' * 9 + b'\xfe\xff\xff\xff'
    escaped = lambda value: ''.join('\\x%02x' % byte for byte in value)
    registration = ':' + name + ':M::' + escaped(magic) + ':' + escaped(mask) + ':' + str(QEMU) + ':'
    # The inspector remains the authority for magic, mask, flags and actual custody.
    android_host._registration('enabled\ninterpreter ' + str(QEMU) + '\nflags: \noffset 0\nmagic ' +
                               magic.hex() + '\nmask ' + mask.hex() + '\n')
    with (BINFMT / 'register').open('w') as stream:
        stream.write(registration)
    android_host.inspect()
    _drop(command)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='phase', required=True)
    acquisition = commands.add_parser('download-runtime')
    acquisition.add_argument('--output', type=Path, required=True)
    preparation = commands.add_parser('prepare-runtime')
    preparation.add_argument('--packages', type=Path, required=True)
    preparation.add_argument('--output', type=Path, required=True)
    provenance = commands.add_parser('setup-provenance')
    provenance.add_argument('--runtime', type=Path, required=True)
    provenance.add_argument('--output', type=Path, required=True)
    for phase in ('run', 'inside'):
        commands.add_parser(phase).add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.phase == 'download-runtime':
        download_runtime(args.output)
    elif args.phase == 'prepare-runtime':
        prepare_runtime(args.packages, args.output)
    elif args.phase == 'setup-provenance':
        setup_provenance(args.runtime, args.output)
    else:
        command = args.command[1:] if args.command[:1] == ['--'] else args.command
        (run_in_namespace if args.phase == 'run' else _inside)(command)


if __name__ == '__main__':
    main()
