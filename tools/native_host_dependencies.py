# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Read the native loader closure of an installed executable without acquiring it."""
from __future__ import annotations

import ctypes
import os
from pathlib import Path
import re
import subprocess

import build_feedback as feedback
import native_audit

MACOS_BUILD = Path('/System/Library/CoreServices/SystemVersion.plist')


def run(args, env):
    with feedback.command(args):
        return subprocess.run([str(arg) for arg in args], env=env, check=True,
                              capture_output=True, text=True, timeout=30)


def alias_chain(path, readlink):
    """Replay symlink traversal with either live links or portable link facts."""
    pending = path.parts[1:]
    path_type = type(path)
    current = path_type('/')
    links = set()
    hops = 0
    while pending:
        component, *pending = pending
        if component == '..':
            current = current.parent
            continue
        current /= component
        link = readlink(current)
        if link is not None:
            hops += 1
            if hops > 40:
                raise ValueError(f'cyclic or excessively deep installed path: {path}')
            links.add(current)
            target = path_type(link)
            current = path_type('/') if target.is_absolute() else current.parent
            pending = (target.parts[1:] if target.is_absolute() else target.parts) + tuple(pending)
    return current, links | {path, current}


def paths(path):
    """Retain every traversed symlink and both the lexical and resolved leaf."""
    if not path.is_absolute():
        raise ValueError(f'not an absolute installed regular file: {path}')
    resolved, names = alias_chain(path, lambda name: os.readlink(name) if name.is_symlink() else None)
    if resolved != path.resolve(strict=True) or not resolved.is_file():
        raise ValueError(f'not a stable installed regular file: {path}')
    return names


def _macho(data, architecture):
    if data[:4] in (b'\xca\xfe\xba\xbe', b'\xca\xfe\xba\xbf'):
        fat64 = data[3] == 0xbf
        count, = native_audit.unpack(data, '>I', 4)
        stride = 32 if fat64 else 20
        if not count or 8 + count * stride > len(data):
            raise ValueError('invalid universal native executable header')
        cpu = {'arm64': 0x0100000c, 'x86_64': 0x01000007}[architecture]
        slices = []
        for index in range(count):
            machine, _, offset, size, *_ = native_audit.unpack(
                data, '>IIQQII' if fat64 else '>IIIII', 8 + index * stride)
            if machine == cpu:
                if offset < 8 + count * stride or size < 32 or offset + size > len(data):
                    raise ValueError('invalid native Mach-O slice')
                slices.append((offset, size))
        if len(slices) != 1:
            raise ValueError('missing or ambiguous native Mach-O slice')
        offset, size = slices[0]
        data = data[offset:offset + size]
    return native_audit.macho(data)


def metadata(path, system, architecture, *, executable=False):
    """Check architecture and file type before invoking any selected executable."""
    data = path.read_bytes()
    try:
        if system == 'Darwin':
            facts = _macho(data, architecture)
            kinds = (2,) if executable else (6,)
            if facts['apple_platform'] != 1:
                raise ValueError('not a macOS Mach-O')
        else:
            facts = native_audit.elf(data)
            kinds = (2, 3) if executable else (3,)
            offset, = native_audit.unpack(data, '<Q', 32)
            stride, count = native_audit.unpack(data, '<HH', 54)
            interpreters = []
            for index in range(count):
                typ, _, start, _, _, size, _, _ = native_audit.unpack(data, '<IIQQQQQQ', offset + stride * index)
                if typ == 3:
                    interpreters.append(native_audit.cstring(data[start:start + size], 0))
            if len(interpreters) > 1 or any(not Path(name).is_absolute() for name in interpreters):
                raise ValueError('invalid ELF interpreter')
            facts['interpreter'] = next(iter(interpreters), None)
        if facts['architecture'] != architecture or facts['kind'] not in kinds:
            raise ValueError(f'not a native {architecture} executable or loader library')
    except (IndexError, KeyError, ValueError) as error:
        raise ValueError(f'invalid native loader metadata for {path}: {error}') from error
    return facts


def elf_dependencies(binary, architecture, env, *, image=None):
    """Use native ldd and require all direct/transitive ELF dependencies and loader."""
    image = image or metadata(binary, 'Linux', architecture, executable=True)
    if not image['dependencies'] and not image['interpreter']:
        return set()
    result = run(['ldd', binary], env).stdout
    if 'not found' in result:
        raise ValueError(f'native ELF dependency missing: {binary}\n{result.strip()}')
    # ldd reports each DT_NEEDED spelling (not just the resolved basename).
    by_name = {}
    selected = {}
    for line in result.splitlines():
        match = re.fullmatch(r'\s*(?:(\S+)\s+=>\s+)?(/.+?)\s+\(0x[0-9a-fA-F]+\)\s*', line)
        if match is None:
            if re.fullmatch(r'\s*linux-(?:vdso|gate)\.so\.\d+\s+\(0x[0-9a-fA-F]+\)\s*', line):
                continue
            raise ValueError(f'unrecognized native ldd result: {line}')
        path = Path(match[2])
        resolved = path.resolve(strict=True)
        name = match[1] or str(path)
        if name in by_name and by_name[name] != resolved:
            raise ValueError(f'ambiguous native ELF dependency: {name}')
        by_name[name] = resolved
        by_name.setdefault(str(path), resolved)
        if resolved not in selected:
            selected[resolved] = (metadata(resolved, 'Linux', architecture), set())
        selected[resolved][1].update(paths(path))
    if image['interpreter']:
        loader = Path(image['interpreter'])
        if loader.resolve(strict=True) not in selected:
            raise ValueError(f'native ELF interpreter was not reported by ldd: {loader}')
        selected[loader.resolve()][1].update(paths(loader))
    sonames = {}
    for resolved, (item, _) in selected.items():
        if item['soname']:
            name = item['soname']
            if sonames.setdefault(name, resolved) != resolved:
                raise ValueError(f'ambiguous native ELF SONAME: {name}')
    available = by_name.keys() | sonames.keys()
    needed = set(image['dependencies']).union(*(set(item['dependencies']) for item, _ in selected.values()))
    if not selected or needed - available:
        raise ValueError(f'incomplete native ELF dependency closure: {sorted(needed - available)}')
    return set().union(*(aliases for _, aliases in selected.values()))


def system_image(path):
    """Require an actual image in this process's native dyld shared cache."""
    return str(path).startswith(('/usr/lib/', '/System/Library/'))


def _cache_contains(path):
    try:
        contains = ctypes.CDLL(None)._dyld_shared_cache_contains_path
    except AttributeError as error:
        raise ValueError('cannot inspect the native macOS dyld shared cache') from error
    contains.argtypes = (ctypes.c_char_p,)
    contains.restype = ctypes.c_bool
    return contains(os.fsencode(path))


def macho_dependencies(binary, architecture, *, image=None):
    """Resolve install names with each loader's own and inherited rpaths."""
    def expand(name, loader):
        for token, relative in (('@loader_path', loader.parent), ('@executable_path', binary.parent)):
            if name == token or name.startswith(token + '/'):
                return relative / name[len(token) + 1:]
        if Path(name).is_absolute():
            return Path(name)
        raise ValueError(f'unsupported Mach-O loader path {name!r} in {loader}')

    files, shared = set(), set()
    images = {binary: image or metadata(binary, 'Darwin', architecture, executable=True)}
    visited = set()
    pending = [(binary, ())]
    while pending:
        loader, inherited = pending.pop()
        if (loader, inherited) in visited:
            continue
        visited.add((loader, inherited))
        item = images[loader]
        rpaths = tuple(dict.fromkeys(Path(os.path.abspath(expand(name, loader)))
                                     for name in item['rpaths']))
        # A canonical set of inherited paths suffices because ambiguity fails.
        rpaths = tuple(sorted(set(rpaths + inherited)))
        for name in item['dependencies']:
            candidates = ([root / name.removeprefix('@rpath/') for root in rpaths]
                          if name.startswith('@rpath/') else [expand(name, loader)])
            matches = {}
            for path in candidates:
                path = Path(os.path.abspath(path))
                if path.is_file():
                    matches.setdefault(('file', path.resolve(strict=True)), set()).add(path)
                elif system_image(path) and _cache_contains(path):
                    matches[('cache', path)] = set()
            if len(matches) != 1:
                raise ValueError(f'missing or ambiguous Mach-O dependency {name!r} in {loader}')
            (kind, resolved), aliases = next(iter(matches.items()))
            if kind == 'cache':
                shared.add(resolved)
                continue
            for alias in aliases:
                files.update(paths(alias))
            if resolved not in images:
                images[resolved] = metadata(resolved, 'Darwin', architecture)
            pending.append((resolved, rpaths))
    return files, shared
