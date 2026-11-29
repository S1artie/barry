#!/usr/bin/env python3
# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Inspect administrator-provided Android host execution; never install or register.

Only the official Android x86_64 tools use this environment on Linux ARM64.
Local custody includes paths; portable validation treats them as opaque inventory
keys and does not read any producer path. Source/license claims are local evidence,
not upstream authentication or permission to redistribute the host dependencies.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import struct
import subprocess
import tempfile
import zipfile

import native_audit
import native_host_dependencies
import rust_build_proof as proof
import build_feedback as feedback

BINFMT = Path('/proc/sys/fs/binfmt_misc')
TRIPLES = ('aarch64-linux-android', 'x86_64-linux-android')


def producer_host():
    return platform.system().lower() + '-' + proof.normalize_architecture(platform.machine())


def _overrides(env):
    return sorted(name for name in env
                  if name.startswith('QEMU_') and name != 'QEMU_LD_PREFIX'
                  or name.startswith('LD_') or name == 'GLIBC_TUNABLES')


def _run(args, env):
    with feedback.command(args):
        return subprocess.run([str(arg) for arg in args], env=env, check=True,
                              capture_output=True, text=True)


def _name(path):
    return str(path.relative_to(proof.ROOT)) if path.is_relative_to(proof.ROOT) else str(path)


def _elf(path, architecture):
    path = Path(path)
    try:
        with path.open('rb') as stream:
            header = stream.read(20)
    except OSError as error:
        raise ValueError(f'Android host execution ELF prerequisite inaccessible: {path}') from error
    machine = {'arm64': 183, 'x86_64': 62}[architecture]
    if (len(header) != 20 or header[:7] != b'\x7fELF\x02\x01\x01'
            or struct.unpack_from('<H', header, 18)[0] != machine):
        raise ValueError(f'Android host execution requires {architecture} ELF64: {path}')
    return path


def _registration(text):
    """Validate registration semantics without reading a producer path."""
    lines = text.splitlines()
    fields = {}
    for line in lines[1:]:
        key, _, value = line.partition(' ')
        if key.rstrip(':') in fields:
            raise ValueError('duplicate Android binfmt configuration field')
        fields[key.rstrip(':')] = value.strip()
    if not lines or lines[0] != 'enabled':
        raise ValueError('Android x86_64 binfmt handler is disabled')
    if set(fields) != {'interpreter', 'flags', 'offset', 'magic', 'mask'}:
        raise ValueError('unknown/missing Android binfmt configuration field')
    try:
        magic = bytes.fromhex(fields['magic'])
        mask = bytes.fromhex(fields['mask'])
        offset = int(fields['offset'])
    except (KeyError, ValueError) as error:
        raise ValueError('Android binfmt handler has invalid ELF magic/mask') from error
    # OSABI/padding may be ignored; class, endian, ELF version, executable type
    # and machine may not. The type mask deliberately admits EXEC and DYN.
    required = {**{i: 255 for i in range(7)}, 16: 254, 17: 255, 18: 255, 19: 255}
    header = b'\x7fELF\x02\x01\x01' + b'\0' * 9 + b'\x02\x00\x3e\x00'
    if (offset != 0 or len(magic) != 20 or len(mask) != 20 or mask[16] != 254
            or any(mask[i] & bits != bits for i, bits in required.items())
            or any((magic[i] ^ header[i]) & mask[i] for i in range(20))):
        raise ValueError('Android binfmt handler does not match x86_64 ELF64')
    flags = fields.get('flags', '')
    if flags:
        raise ValueError('Android binfmt flags must be empty: F pins an uninspectable inode and P/O/C require unsupported wrappers')
    interpreter = fields.get('interpreter', '')
    if not PurePosixPath(interpreter).is_absolute():
        raise ValueError('Android binfmt interpreter must be absolute')
    return interpreter, flags


def _handler(path):
    text = path.read_text()
    interpreter, flags = _registration(text)
    interpreter = Path(interpreter)
    if not interpreter.is_file() or not os.access(interpreter, os.X_OK):
        raise ValueError('Android binfmt QEMU interpreter is inaccessible')
    _elf(interpreter, 'arm64')
    return {'path': str(path), 'file': _name(path), 'text': text, 'interpreter': str(interpreter), 'flags': flags}


def _matches_x86(text):
    """Identify competing enabled registrations, including dangerously broad ones."""
    lines = text.splitlines()
    if not lines or lines[0] != 'enabled':
        return False
    fields = dict(line.split(' ', 1) for line in lines[1:] if ' ' in line)
    try:
        magic, mask = bytes.fromhex(fields['magic']), bytes.fromhex(fields['mask'])
    except (KeyError, ValueError):
        return False
    if len(magic) != len(mask) or not magic:
        return False
    for kind in (2, 3):
        header = b'\x7fELF\x02\x01\x01' + b'\0' * 9 + bytes((kind, 0, 62, 0))
        if all(not ((magic[i] ^ header[i]) & mask[i]) for i in range(min(len(mask), 20))):
            return True
    return False


def _runtime(root):
    """Inventory complete membership and links without allowing host-root fallbacks."""
    if root.is_symlink() or not root.is_dir() or root == Path('/'):
        raise ValueError('QEMU_LD_PREFIX must select a dedicated staged x86_64 runtime directory')
    paths, directories = set(), []
    for path in sorted(root.rglob('*')):
        if path.is_symlink():
            link = os.readlink(path)
            try:
                resolved = path.resolve(strict=True)
            except OSError as error:
                raise ValueError(f'inaccessible Android runtime symlink: {path}') from error
            if Path(link).is_absolute() or not resolved.is_relative_to(root):
                raise ValueError(f'escaping Android runtime symlink: {path}')
            paths.add(path)
        elif path.is_file():
            paths.add(path)
        elif path.is_dir():
            directories.append(str(path.relative_to(root)))
        else:
            raise ValueError(f'non-file Android runtime member: {path}')
    loader = root / 'lib64/ld-linux-x86-64.so.2'
    if not loader.resolve().is_relative_to(root) or loader.resolve() not in paths:
        raise ValueError('Android x86_64 runtime loader must belong to the declared closure')
    _elf(loader, 'x86_64')
    libc = next((path for path in sorted(paths) if path.name == 'libc.so.6'), None)
    if libc is None:
        raise ValueError('Android x86_64 runtime libc.so.6 missing')
    _elf(libc, 'x86_64')
    for path in paths:
        if path.is_file():
            with path.open('rb') as stream:
                is_elf = stream.read(4) == b'\x7fELF'
            if is_elf:
                _elf(path, 'x86_64')
    inventory = proof.inventory(paths)
    names = {path: _name(path) for path in paths}
    return paths, {'root': str(root), 'inventory_root': _name(root), 'directories': directories, 'files': inventory,
                   'members': {str(path.relative_to(root)): names[path] for path in sorted(paths)},
                   'loader': names[loader.resolve()], 'libc': names[libc]}


def _native_dependencies(interpreter, env):
    """Inspect the native interpreter's resolved loader/library closure, not guest ldd."""
    return native_host_dependencies.elf_dependencies(interpreter, 'arm64', env)


def _source_license(interpreter):
    document = Path(os.environ.get('BARRY_ANDROID_HOST_PROVENANCE', '/missing-android-host-provenance'))
    if not document.is_absolute() or not document.is_file():
        raise ValueError('set BARRY_ANDROID_HOST_PROVENANCE to explicit QEMU/runtime source and license evidence JSON')
    value = json.loads(document.read_text(), object_pairs_hook=proof._unique_object)
    if not isinstance(value, dict) or set(value) != {'emulator', 'runtime'}:
        raise ValueError('Android host provenance requires emulator and runtime records')
    paths = {document, document.resolve()}
    for name in ('emulator', 'runtime'):
        entry = value[name]
        expected = {'source_url', 'notices', 'sha256'} if name == 'emulator' else {'source_url', 'notices'}
        if (not isinstance(entry, dict) or set(entry) != expected
                or not isinstance(entry['source_url'], str) or not entry['source_url'].startswith('https://')
                or not isinstance(entry['notices'], list) or not entry['notices']):
            raise ValueError('invalid Android host source/license custody')
        if name == 'emulator' and entry['sha256'] != proof.facts(interpreter.resolve())['sha256']:
            raise ValueError('QEMU differs from explicit source/license evidence')
        for notice in entry['notices']:
            if not isinstance(notice, str) or not Path(notice).is_absolute() or not Path(notice).is_file():
                raise ValueError('Android host source/license notice missing')
            paths.update((Path(notice), Path(notice).resolve()))
    claims = {kind: {**entry, 'notices': [_name(Path(notice)) for notice in entry['notices']]}
              for kind, entry in value.items()}
    return paths, {'document': proof.inventory((document,)), 'claims': claims,
                   'notices': proof.inventory(Path(notice) for entry in value.values() for notice in entry['notices'])}


def inspect():
    """Discover and seal compatibility identity before NDK/license/cache mutation."""
    proof.host_triple()
    host = producer_host()
    if host != 'linux-arm64':
        return {'mode': 'direct', 'producer_host': host}
    conflicts = _overrides(os.environ)
    if conflicts:
        raise ValueError('conflicting Android QEMU loader/debug/guest overrides: ' + ', '.join(conflicts))
    prefix = os.environ.get('QEMU_LD_PREFIX')
    if not prefix or not Path(prefix).is_absolute():
        raise ValueError('Linux ARM64 Android requires explicit QEMU_LD_PREFIX, native QEMU x86_64 and enabled kernel binfmt_misc; administrator setup is separate')
    root = Path(prefix)
    if root != root.resolve():
        raise ValueError('QEMU_LD_PREFIX must be the canonical staged directory')
    if not (BINFMT / 'status').is_file() or (BINFMT / 'status').read_text().strip() != 'enabled':
        raise ValueError('Linux ARM64 Android requires enabled kernel binfmt_misc')
    matches = []
    for path in sorted(BINFMT.iterdir()):
        if path.name in ('status', 'register') or not path.is_file():
            continue
        if _matches_x86(path.read_text()):
            matches.append(_handler(path))
    if len(matches) != 1:
        raise ValueError('require exactly one enabled inspectable x86_64 ELF binfmt QEMU handler')
    handler = matches[0]
    handler['status_file'] = _name(BINFMT / 'status')
    interpreter = Path(handler['interpreter'])
    paths, runtime = _runtime(root)
    env = os.environ.copy()
    source_paths, source_license = _source_license(interpreter)
    version = _run([interpreter, '--version'], env).stdout.strip()
    if not re.match(r'qemu-x86_64 version \S+', version):
        raise ValueError('binfmt interpreter is not native QEMU x86_64 linux-user')
    dependencies = _native_dependencies(interpreter.resolve(), env)
    paths.update((interpreter, interpreter.resolve(), BINFMT / 'status', Path(handler['path'])))
    paths.update(dependencies)
    paths.update(source_paths)
    value = {'mode': 'qemu', 'producer_host': host, 'environment': {'QEMU_LD_PREFIX': str(root)},
             'configuration': handler, 'emulator': {'path': str(interpreter), 'version': version,
                                                   'binary': _name(interpreter.resolve()),
                                                   'files': proof.inventory({interpreter, interpreter.resolve()} | dependencies)},
             'runtime': runtime, 'source_license': source_license, 'files': proof.inventory(paths)}
    value['identity'] = proof.digest(value)
    return value


def environment(custody, base=None):
    """Propagate only the inspected guest loader root, never a different override."""
    env = dict(os.environ if base is None else base)
    if custody['mode'] == 'qemu':
        conflicts = _overrides(env)
        if conflicts or env.get('QEMU_LD_PREFIX') not in (None, custody['environment']['QEMU_LD_PREFIX']):
            raise ValueError('Android execution environment changed after compatibility inspection')
        env.update(custody['environment'])
    else:
        for name in tuple(env):
            if name.startswith('QEMU_'):
                env.pop(name)
    return env


def validate(custody, inventory):
    """Strict portable projection validation; never discover or open host paths."""
    def fact(value):
        if not isinstance(value, dict) or not {'sha256', 'size'} <= value.keys():
            return False
        if (not isinstance(value['sha256'], str) or re.fullmatch('[0-9a-f]{64}', value['sha256']) is None
                or type(value['size']) is not int or value['size'] < 0):
            return False
        if set(value) == {'sha256', 'size'}:
            return True
        return (set(value) == {'sha256', 'size', 'type', 'target'} and value['type'] == 'symlink'
                and isinstance(value['target'], str) and bool(value['target'])
                and value['sha256'] == hashlib.sha256(os.fsencode(value['target'])).hexdigest()
                and value['size'] == len(os.fsencode(value['target'])))

    def projection(value):
        return (isinstance(value, dict) and bool(value)
                and all(isinstance(name, str) and name and fact(value[name])
                        and inventory.get(name) == value[name] for name in value))

    if not isinstance(custody, dict):
        raise ValueError('missing Android host_execution provenance')
    if custody.get('mode') == 'direct':
        if (set(custody) != {'mode', 'producer_host'}
                or custody['producer_host'] not in ('darwin-arm64', 'darwin-x86_64', 'linux-x86_64')):
            raise ValueError('invalid direct Android host_execution provenance')
        return
    if (set(custody) != {'mode', 'producer_host', 'environment', 'configuration', 'emulator',
                        'runtime', 'source_license', 'files', 'identity'}
            or custody['mode'] != 'qemu' or custody['producer_host'] != 'linux-arm64'
            or custody['identity'] != proof.digest({k: v for k, v in custody.items() if k != 'identity'})
            or not projection(custody['files'])):
        raise ValueError('invalid QEMU Android host_execution custody')
    runtime, emulator, configuration, source = (custody[key] for key in
                                               ('runtime', 'emulator', 'configuration', 'source_license'))
    if (not isinstance(runtime, dict) or set(runtime) != {'root', 'inventory_root', 'directories', 'files', 'members', 'loader', 'libc'}
            or not isinstance(runtime['root'], str) or not PurePosixPath(runtime['root']).is_absolute()
            or not isinstance(runtime['inventory_root'], str) or not runtime['inventory_root']
            or '..' in PurePosixPath(runtime['inventory_root']).parts
            or runtime['root'] == '/' or custody['environment'] != {'QEMU_LD_PREFIX': runtime['root']}
            or not isinstance(runtime['directories'], list)
            or any(not isinstance(name, str) for name in runtime['directories'])
            or runtime['directories'] != sorted(set(runtime['directories']))
            or any(not isinstance(name, str) or PurePosixPath(name).is_absolute() or '..' in PurePosixPath(name).parts
                   for name in runtime['directories'])
            or not projection(runtime['files'])):
        raise ValueError('invalid Android runtime projection')
    members = runtime['members']
    if not isinstance(members, dict) or any(not isinstance(name, str) for name in members.values()):
        raise ValueError('invalid Android runtime member projection')
    if (not isinstance(members, dict) or not members or set(members.values()) != set(runtime['files'])
            or not isinstance(runtime['loader'], str) or not isinstance(runtime['libc'], str)
            or runtime['loader'] not in runtime['files'] or runtime['libc'] not in runtime['files']):
        raise ValueError('invalid Android runtime membership')
    import posixpath
    for relative, name in members.items():
        if (not isinstance(relative, str) or not relative or relative.startswith('/')
                or relative == '.' or posixpath.normpath(relative) != relative or '..' in relative.split('/')):
            raise ValueError('invalid Android runtime member path')
        if name != posixpath.join(runtime['inventory_root'], relative):
            raise ValueError('Android runtime file is outside the recorded root projection')
        entry = runtime['files'][name]
        if entry.get('type') == 'symlink':
            target = entry['target']
            destination = posixpath.normpath(posixpath.join(posixpath.dirname(relative), target))
            if (target.startswith('/') or destination == '..' or destination.startswith('../')
                    or destination not in members and destination not in runtime['directories']):
                raise ValueError('escaping recorded Android runtime symlink')
    if (not isinstance(emulator, dict) or set(emulator) != {'path', 'binary', 'version', 'files'}
            or not isinstance(emulator['path'], str) or not PurePosixPath(emulator['path']).is_absolute()
            or not isinstance(emulator['version'], str)
            or re.match(r'qemu-x86_64 version \S+', emulator['version']) is None
            or not projection(emulator['files'])
            or not isinstance(emulator['binary'], str) or emulator['binary'] not in emulator['files']
            or set(emulator['files'][emulator['binary']]) != {'sha256', 'size'}
            or not isinstance(configuration, dict) or set(configuration) != {'path', 'file', 'status_file', 'text', 'interpreter', 'flags'}
            or any(not isinstance(configuration[name], str) for name in configuration)
            or configuration['interpreter'] != emulator['path']
            or configuration['flags'] != ''
            or not isinstance(configuration['text'], str) or not configuration['text'].startswith('enabled\n')):
        raise ValueError('invalid Android emulator/configuration projection')
    interpreter, flags = _registration(configuration['text'])
    if interpreter != configuration['interpreter'] or flags != configuration['flags']:
        raise ValueError('Android handler configuration fields disagree')
    status = custody['files'].get(configuration['status_file'])
    if not isinstance(status, dict) or status.get('sha256') != hashlib.sha256(b'enabled\n').hexdigest():
        raise ValueError('enabled binfmt status is not inventoried')
    config_fingerprint = hashlib.sha256(configuration['text'].encode()).hexdigest()
    if not any(name == configuration['file'] and value['sha256'] == config_fingerprint
               for name, value in custody['files'].items()):
        raise ValueError('Android handler configuration is not inventoried')
    if (not isinstance(source, dict) or set(source) != {'document', 'claims', 'notices'}
            or not projection(source['document']) or not projection(source['notices'])
            or not isinstance(source['claims'], dict) or set(source['claims']) != {'emulator', 'runtime'}):
        raise ValueError('invalid Android source/license projection')
    for kind, claim in source['claims'].items():
        required = {'source_url', 'notices', 'sha256'} if kind == 'emulator' else {'source_url', 'notices'}
        if (not isinstance(claim, dict) or set(claim) != required
                or not isinstance(claim['source_url'], str) or not claim['source_url'].startswith('https://')
                or not isinstance(claim['notices'], list) or not claim['notices']
                or any(not isinstance(name, str) or name not in source['notices'] for name in claim['notices'])):
            raise ValueError('invalid Android source/license claim')
        if kind == 'emulator' and emulator['files'][emulator['binary']]['sha256'] != claim['sha256']:
            raise ValueError('Android emulator source identity mismatch')
    if any(custody['files'].get(name) != value for component in
           (runtime['files'], emulator['files'], source['document'], source['notices'])
           for name, value in component.items()):
        raise ValueError('Android host_execution projection differs from custody')




def recheck(custody):
    if inspect() != custody:
        raise ValueError('Android host execution compatibility drift; explicitly re-provision')


def probe_ndk(ndk, custody):
    """Execute both unchanged API24 drivers and their child linker, then audit ELF."""
    import android_ndk
    import native_tools
    ndk = android_ndk.validate(ndk)
    env = environment(custody)
    # Temporary probes are ignored local state, never a maintained recipe edit.
    temporary_root = proof.ROOT / '.tools/android-host-probes'
    temporary_root.mkdir(parents=True, exist_ok=True)
    results = {}
    with tempfile.TemporaryDirectory(prefix='ndk-', dir=temporary_root) as temporary:
        work = Path(temporary)
        source = work / 'probe.c'
        source.write_text('#include <stdlib.h>\nint barry_host_probe(void) { void *p = malloc(1); free(p); return 24; }\n')
        for triple, key in zip(TRIPLES, ('android-arm64', 'android-x86_64')):
            driver = ndk / 'toolchains/llvm/prebuilt' / android_ndk.host_tag() / 'bin' / (triple + '24-clang')
            version = _run([driver, '--version'], env).stdout.strip()
            output = work / (key + '.so')
            _run([driver, '-shared', '-fPIC', source, '-o', output, '-Wl,-soname,libbarry.so',
                  '-Wl,-z,max-page-size=16384', '-Wl,-z,common-page-size=16384', '-Wl,-z,relro,-z,now'], env)
            symbols = set()
            stubs = ndk / 'toolchains/llvm/prebuilt' / android_ndk.host_tag() / 'sysroot/usr/lib' / triple / '24'
            for stub in stubs.glob('*.so'):
                if stub.read_bytes()[:4] == b'\x7fELF':
                    symbols.update(native_audit.elf(stub.read_bytes())['exports'])
            audit = native_audit.inspect(output, native_tools.targets()[key], ['barry_host_probe'], android_symbols=symbols)
            results[key] = {'driver': str(driver.relative_to(ndk)), 'version': version.splitlines()[0] if version else '',
                            'audit': audit, 'compile_and_link_exit_code': 0}
    recheck(custody)
    return {'api': 24, 'page_size': 16384, 'targets': results}


def preflight_app(sdk, gradle_home, custody):
    """Prove foreign SDK and cached AGP execution before staging application inputs."""
    sdk, gradle_home = Path(sdk), Path(gradle_home)
    env = environment(custody)
    tools = ((sdk / 'cmake/3.22.1/bin/cmake', '--version'),
             (sdk / 'cmake/3.22.1/bin/ninja', '--version'))
    results = {}
    for path, flag in tools:
        results[path.name] = {'version': _run([path, flag], env).stdout.strip(), 'exit_code': 0}
    # zipalign's help exit status varies; a real aligned ZIP proves execution.
    temporary_root = proof.ROOT / '.tools/android-host-probes'
    temporary_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='sdk-', dir=temporary_root) as temporary:
        work = Path(temporary)
        with zipfile.ZipFile(work / 'input.zip', 'w') as archive:
            archive.writestr('probe', b'android host execution')
        zipalign = sdk / 'build-tools/35.0.0/zipalign'
        _run([zipalign, '-f', '4', work / 'input.zip', work / 'aligned.zip'], env)
        _run([zipalign, '-c', '4', work / 'aligned.zip'], env)
        results['zipalign'] = {'exit_code': 0, 'alignment': 4}
        # Use the exact AGP classifier archive selected by build.gradle, not an
        # unrelated SDK aapt2. Extraction only stages temporary original bytes.
        classifier = 'osx' if custody['producer_host'].startswith('darwin-') else 'linux'
        jars = list((gradle_home / 'caches/modules-2/files-2.1/com.android.tools.build/aapt2/8.7.3-12006047').glob('*/aapt2-8.7.3-12006047-' + classifier + '.jar'))
        if len(jars) != 1:
            raise ValueError('explicitly provision the single pinned cached AGP8.7.3 aapt2 host archive before offline Android verification')
        with zipfile.ZipFile(jars[0]) as archive:
            names = [name for name in archive.namelist() if Path(name).name == 'aapt2']
            if len(names) != 1:
                raise ValueError('invalid cached AGP aapt2 archive')
            aapt2 = work / 'aapt2'
            aapt2.write_bytes(archive.read(names[0]))
            aapt2.chmod(0o755)
        results['aapt2'] = {'version': _run([aapt2, 'version'], env).stdout.strip(),
                            'archive': proof.inventory(jars), 'binary': proof.facts(aapt2), 'exit_code': 0}
        # CMake must also spawn the real Ninja and both unchanged NDK compilers.
        source = work / 'source'
        source.mkdir()
        (source / 'probe.c').write_text('int probe(void) { return 24; }\n')
        (source / 'CMakeLists.txt').write_text('cmake_minimum_required(VERSION 3.20)\nproject(AndroidHostProbe C)\nadd_library(probe SHARED probe.c)\n')
        cmake, ninja = tools[0][0], tools[1][0]
        for abi in ('arm64-v8a', 'x86_64'):
            build = work / abi
            _run([cmake, '-S', source, '-B', build, '-G', 'Ninja', '-DCMAKE_MAKE_PROGRAM=' + str(ninja),
                  '-DCMAKE_TOOLCHAIN_FILE=' + str(sdk / 'ndk/27.2.12479018/build/cmake/android.toolchain.cmake'),
                  '-DANDROID_ABI=' + abi, '-DANDROID_PLATFORM=android-24'], env)
            _run([cmake, '--build', build], env)
    recheck(custody)
    results['cmake_children'] = {'abis': ['arm64-v8a', 'x86_64'], 'compile_and_link_exit_code': 0}
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ndk', type=Path)
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--gradle-home', type=Path)
    args = parser.parse_args()
    custody = inspect()
    report = {'host_execution': custody}
    if args.ndk:
        report['ndk_probes'] = probe_ndk(args.ndk, custody)
    if args.sdk:
        if not args.gradle_home:
            parser.error('--sdk requires --gradle-home')
        report['application_probes'] = preflight_app(args.sdk, args.gradle_home, custody)
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
