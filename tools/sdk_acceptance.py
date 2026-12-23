#!/usr/bin/env python3
# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Accept one final download, independent of the checkout, publisher and suite runner."""
from __future__ import annotations

import argparse
import errno
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import stat
import subprocess
import sys
import sysconfig
import tarfile
import tempfile
import threading
import unicodedata
import zipfile

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))  # also works with python -I and the standalone tools copy
import sdk_acceptance_routes as routes


class Unavailable(RuntimeError):
    """The selected runner could not exercise the requested target."""


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def selected_digest(checksums, pin, name):
    raw = checksums.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == pin, 'untrusted SHA256SUMS digest')
    rows = {}
    for row in raw.decode('ascii').splitlines():
        match = re.fullmatch(r'([a-f0-9]{64})  ([A-Za-z0-9._-]+)', row)
        require(match and match[2] not in rows, f'invalid or duplicate checksum row: {row!r}')
        rows[match[2]] = match[1]
    require(name in rows, f'no exact trusted checksum for {name}')
    return rows[name]


def process_host():
    system = {'Linux': 'linux', 'Darwin': 'macos', 'Windows': 'windows'}.get(platform.system())
    machine = platform.machine().lower()
    if system == 'windows':  # platform.machine() can describe the native host, not this process
        machine = sysconfig.get_platform().removeprefix('win-')
    arch = {'amd64': 'x86_64', 'x86_64': 'x86_64', 'aarch64': 'arm64', 'arm64': 'arm64'}.get(machine)
    if not system or not arch or sys.maxsize < 2**32:
        raise Unavailable(f'unsupported process: {sysconfig.get_platform()} {machine}')
    return f'{system}-{arch}'


def environment(home, package):
    # Start empty. In particular no loader search overrides, Python, npm, JVM or Cargo flags,
    # source directories, personal per-tool configuration, proxy credentials or cached Barry.
    keep = ['PATH', 'SystemRoot', 'COMSPEC', 'PATHEXT', 'WINDIR', 'ProgramFiles',
            'ProgramFiles(x86)', 'ProgramData', 'SystemDrive', 'DISPLAY', 'WAYLAND_DISPLAY',
            'XAUTHORITY', 'XDG_RUNTIME_DIR', 'DEVELOPER_DIR', 'JAVA_HOME', 'ANDROID_HOME', 'GRADLE_HOME']
    if package in ('native', 'rust', 'flutter') and os.name == 'nt':
        keep += ['INCLUDE', 'LIB', 'LIBPATH', 'VCToolsInstallDir', 'WindowsSdkDir', 'WindowsSDKVersion']
    env = {key: os.environ[key] for key in keep if key in os.environ}
    for name in ('PATH', 'INCLUDE', 'LIB', 'LIBPATH'):
        for part in env.get(name, '').split(os.pathsep):
            if not part:
                continue
            path = Path(part).resolve()
            require(Path(part).is_absolute() and not any((parent / 'tools/sdk_delivery.py').is_file()
                                                        for parent in (path, *path.parents)),
                    f'non-tool or checkout directory in {name}: {part}')
    env['PATH'] = os.pathsep.join(filter(None, env['PATH'].split(os.pathsep)))
    for key, leaf in {'HOME': '.', 'USERPROFILE': '.', 'TMPDIR': 'tmp', 'TMP': 'tmp', 'TEMP': 'tmp',
                      'APPDATA': 'roaming', 'LOCALAPPDATA': 'local', 'XDG_CACHE_HOME': '.cache',
                      'CARGO_HOME': '.cargo', 'GRADLE_USER_HOME': '.gradle', 'PUB_CACHE': '.pub-cache',
                      'PIP_CACHE_DIR': '.pip', 'ANDROID_USER_HOME': '.android'}.items():
        (home / leaf).mkdir(exist_ok=True)
        env[key] = str(home / leaf)
    env.update(PYTHONNOUSERSITE='1', PYTHONUTF8='1', PIP_CONFIG_FILE=os.devnull,
               PIP_DISABLE_PIP_VERSION_CHECK='1', FLUTTER_SUPPRESS_ANALYTICS='true',
               GRADLE_OPTS='-Dorg.gradle.daemon=false', LANG='en_US.UTF-8')
    if package == 'rust':
        env['RUSTUP_HOME'] = os.environ.get('RUSTUP_HOME', str(Path.home() / '.rustup'))
    return env


def member(name, aliases):
    parts = name.split('/')
    reserved = r'(?i)(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³])'
    for i, part in enumerate(parts):
        require(part and not part.endswith((' ', '.')) and
                not re.search(r'[\\<>:"|?*\x00-\x1f]', part) and
                not re.fullmatch(reserved, part.split('.')[0].rstrip(' ')), f'unsafe download member: {name}')
        # Compare parents too: ZIP extractors can create implicit directories.
        prefix = '/'.join(parts[:i+1])
        key = unicodedata.normalize('NFD', prefix).casefold()
        old, seen = aliases.get(key, (prefix, False))
        leaf = i == len(parts)-1
        require(old == prefix and not (leaf and seen), f'aliased or duplicate download member: {name}')
        aliases[key] = (prefix, leaf or seen)


def extract_tar(source, dest):
    def checked_members():
        # tarfile can reapply its filter when restoring directory metadata.
        # Count each archive header once, not each filter invocation.
        aliases = {}
        for info in source:
            member(info.name, aliases)
            require(info.isfile() or info.isdir(), f'unexpected tar member type: {info.name}')
            yield info

    def regular(info, path):
        return tarfile.data_filter(info, path).replace(mode=info.mode & 0o777)

    source.extractall(dest, members=checked_members(), filter=regular)


def unpack(archive, source_stream, dest, env):
    if archive.suffix == '.zip':
        aliases = {}
        # SwiftPM needs the ZIP itself. Never point it at a directory of other downloads.
        private = dest.parent / archive.name
        with private.open('xb') as copy:
            shutil.copyfileobj(source_stream, copy)
        with zipfile.ZipFile(private) as source:
            for info in source.infolist():
                member(info.orig_filename.removesuffix('/'), aliases)
                mode = info.external_attr >> 16
                require((stat.S_ISDIR(mode) if info.is_dir() else stat.S_ISREG(mode)),
                        f'unexpected ZIP member type: {info.filename}')
                source.extract(info, dest)
    else:
        with subprocess.Popen(['zstd', '-dc'], env=env, cwd=dest, stdin=source_stream,
                              stdout=subprocess.PIPE) as decompress:
            with tarfile.open(fileobj=decompress.stdout, mode='r|') as source:
                extract_tar(source, dest)
            # tarfile can stop at the first zero block before zstd has flushed its final record.
            while decompress.stdout.read(1024 * 1024):
                pass
            require(decompress.wait() == 0, 'zstd decompression failed')
    root, = dest.iterdir()
    return root


def offline_probe():
    denied = {errno.ENETUNREACH, errno.EHOSTUNREACH, errno.EACCES, errno.EPERM, errno.EADDRNOTAVAIL,
              errno.EAFNOSUPPORT, 10013, 10049, 10051, 10065, 10047}
    result = {}
    for family, address in [(socket.AF_INET, '192.0.2.1'), (socket.AF_INET6, '2001:db8::1')]:
        try:
            with socket.socket(family) as sock:
                sock.setblocking(False)
                code = sock.connect_ex((address, 443))
        except OSError as error:
            code = error.errno
        if code not in denied:
            raise Unavailable(f'offline fence did not deny {address} immediately (connect_ex={code})')
        result[address] = code
    return result


def fence(launcher):
    if launcher:
        return [str(Path(launcher).resolve(strict=True))]
    if sys.platform == 'linux':
        return ['unshare', '--user', '--map-current-user', '--keep-caps', '--net', 'sh', '-ec',
                'ip link set lo up; exec "$@"', 'offline']
    if sys.platform == 'darwin':
        return ['sandbox-exec', '-p', '''(version 1) (allow default) (deny network*)
            (allow network-bind (local ip "localhost:*"))
            (allow network-inbound (local ip "localhost:*"))
            (allow network-outbound (remote ip "localhost:*"))
            (allow network* (local unix-socket) (remote unix-socket))''']
    # Already-disconnected Windows VM, or supply a runner-owned isolation launcher.
    return []


class Run:
    def __init__(self, evidence, data):
        self.evidence = evidence
        self.data = data
        self.env = dict(os.environ)

    def save(self):
        with self.evidence.open('w', encoding='utf-8') as stream:
            json.dump(self.data, stream, indent=2)

    def fail(self, error):
        self.data.update(status='unexecuted' if isinstance(error, (Unavailable, FileNotFoundError)) else 'failed',
                         diagnostic=f'{type(error).__name__}: {error}')
        self.save()
        print(self.data['diagnostic'], file=sys.stderr)
        return 2 if self.data['status'] == 'unexecuted' else 1

    @property
    def root(self):
        return Path(self.data['root'])

    @property
    def work(self):
        return self.root.parent.parent

    def run(self, *args, cwd=None, category='tool', expect=None, code=0, finish=None, timeout=1200):
        """Save the attempted command before starting it; never infer execution from an artifact."""
        command = list(map(str, args))
        cwd = cwd or self.root
        step = dict(phase=self.data['phase'], category=category, cwd=str(cwd), argv=command,
                    expected_exit=code, expected_output=expect, status='unexecuted')
        self.data['steps'].append(step)
        self.save()
        executable = shutil.which(command[0], path=self.env['PATH']) if not Path(command[0]).is_absolute() else command[0]
        if not executable or not Path(executable).is_file():
            raise Unavailable(f'missing tool: {command[0]}')
        command[0] = executable
        step['executable'] = executable
        with subprocess.Popen(command, env=self.env, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace') as process:
            step['status'] = 'failed'
            timer = threading.Timer(timeout, process.kill)
            timer.start()
            try:
                lines = []
                for line in process.stdout:
                    lines.append(line)
                    if finish and re.search(finish[0], line):
                        if callable(finish[1]):
                            finish[1]()
                        else:
                            process.stdin.write(finish[1])
                            process.stdin.flush()
                        finish = None
                step.update(exit=process.wait(), output=''.join(lines))
            finally:
                timer.cancel()
                if process.poll() is None:
                    process.kill()
        self.save()
        require(step['exit'] == code and not finish and (not expect or re.search(expect, step['output'])),
                f'unexpected {category} result: {args[0]}; see command evidence')
        step['status'] = 'passed'
        self.save()
        return step['output']

    def execute(self, args):
        archive = args.archive.resolve(strict=True)
        trusted = selected_digest(args.checksums, args.pin, archive.name)
        require(not args.archive.is_symlink() and archive.is_file(), 'select a regular download')
        with archive.open('rb') as stream:
            actual = hashlib.file_digest(stream, 'sha256').hexdigest()
            self.data.update(archive_sha256=actual, expected_sha256=trusted)
            require(actual == trusted, 'archive digest does not match trusted checksum')
            stream.seek(0)
            return self.accept(args, archive, stream)

    def accept(self, args, archive, stream):
        self.data['process'] = process_host()
        if args.host != self.data['process']:
            raise Unavailable(f'need {args.host}, running {self.data["process"]}')
        package = routes.package(args.route)
        self.data['package'] = package
        with tempfile.TemporaryDirectory(prefix='Barry clean consumer ') as temporary:
            work = Path(temporary).resolve()
            require(not work.is_relative_to(archive.parent) and
                    not any((parent / 'tools/sdk_delivery.py').is_file() for parent in work.parents),
                    'temporary consumer directory overlaps a release or checkout')
            home = work / 'clean home'
            home.mkdir()
            self.env = environment(home, package)
            dest = work / 'only download'
            dest.mkdir()
            root = unpack(archive, stream, dest, self.env)
            framework = package == 'xcframework'
            identity = root / ('SDK-BUILD.json' if framework else 'MANIFEST.json')
            metadata = json.loads(identity.read_bytes())
            version = metadata['version']
            self.data.update(root=str(root), identity_sha256=digest(identity),
                             publication={k: v for k, v in metadata.items() if k != 'files'}, cache='fresh')
            extension = '.zip' if framework else '.tar.zst'
            release = archive.name.removeprefix(f'barry-{package}-').removesuffix(extension)
            require(archive.name == f'barry-{package}-{release}{extension}'
                    and re.fullmatch(re.escape(version) + r'(?:-\d{12}(?:-[a-f0-9]{7})?(?:-testsFailed)?)?', release)
                    and args.checksums.name == f'barry-distribution-{release}-SHA256SUMS'
                    and metadata['package'] == ('ios' if framework else package)
                    and root.name == ('Barry.xcframework' if framework else f'barry-{package}-{version}')
                    and re.fullmatch('[a-f0-9]{64}', metadata['publication_sha256']), 'wrong download identity')
            self.data['phase'] = 'inventory'
            self.save()
            if not framework:
                self.run(sys.executable, '-I', '-B', '-S', 'verify.py', category='packaging', expect='Inventory matches:')
            if args.route in (*routes.ANDROID, 'ios', 'flutter-ios', 'flutter-android'):
                routes.needed(self, 'device')
            if args.route.endswith('-studio'):
                routes.needed(self, 'studio')
            if args.route in ('wasm', 'flutter-web-js', 'flutter-web-wasm'):
                routes.needed(self, 'browser_tools')
                routes.needed(self, 'chromium')
            if args.route in routes.PREPARE:
                if not args.prepare:
                    raise Unavailable('explicit --prepare required for this route')
                self.data.update(phase='preparation', network='authorized prerequisites only')
                routes.prepare(self)
                self.data['cache'] = 'prepared from empty'
            self.env.update(PIP_NO_INDEX='1', CARGO_NET_OFFLINE='true', npm_config_offline='true')
            command = [*fence(args.launcher), sys.executable, '-I', '-B', str(Path(__file__).resolve()), '_offline']
            self.data.update(phase='offline', network='pending isolation', launcher=command)
            self.save()
            result = subprocess.run(command, cwd=work, input=str(self.evidence), text=True, env=self.env)
            self.data = json.loads(self.evidence.read_bytes())
            if self.data['network'] == 'pending isolation' and 'diagnostic' not in self.data:
                raise Unavailable(f'offline runner did not start (exit {result.returncode})')
            if result.returncode:
                if 'diagnostic' in self.data:
                    return result.returncode
                raise RuntimeError(f'offline runner interrupted: {result.returncode}')
            require(self.data['status'] == 'passed', 'offline runner did not complete')
            return 0


def main(argv):
    if argv == ['_offline']:
        evidence = Path(sys.stdin.read())
        job = Run(evidence, json.loads(evidence.read_bytes()))
        try:
            job.data.update(network='offline', denial_errno=offline_probe())
            job.save()
            routes.consume(job)
            job.data['status'] = 'passed'
            job.save()
            return 0
        except Exception as error:  # evidence boundary: never translate a consumer failure into a pass
            return job.fail(error)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--checksums', type=Path, required=True)
    parser.add_argument('--pin', required=True, help='independently trusted SHA-256 of exact SHA256SUMS bytes')
    parser.add_argument('--route', choices=routes.ROUTES, required=True)
    parser.add_argument('--host', required=True, help='expected OS-process ABI, e.g. linux-x86_64')
    parser.add_argument('--art-target', choices=[f'{abi}-{size}' for abi in ('arm64-v8a', 'x86_64')
                                                 for size in (4096, 16384)], help='expected ART ABI and page size')
    parser.add_argument('--evidence', required=True, type=Path)
    parser.add_argument('--prepare', action='store_true', help='authorize clean-cache prerequisite preparation')
    parser.add_argument('--launcher', help='runner network-isolation executable taking a command and arguments')
    for option in ('device', 'browser-tools', 'chromium', 'studio'):
        parser.add_argument('--' + option)
    args = parser.parse_args(argv)
    if args.art_target and args.route not in routes.ANDROID:
        parser.error('--art-target requires an Android ART route')
    report = args.evidence.parent.resolve(strict=True) / args.evidence.name
    require(not any(report.is_relative_to(path.resolve().parent) for path in (args.archive, args.checksums)),
            'put evidence outside the release directory')
    report.touch(exist_ok=False)
    job = Run(report, dict(schema_version=1, status='unexecuted', steps=[], route=args.route,
                           host=args.host, platform=platform.platform(), python=sys.version,
                           archive=args.archive.name, checksums_sha256=args.pin, phase='authentication',
                           device=args.device, art_target=args.art_target, browser_tools=args.browser_tools,
                           chromium=args.chromium,
                           studio=args.studio, physical_camera='unexecuted', ide='unexecuted'))
    try:
        return job.execute(args)
    except Exception as error:
        return job.fail(error)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
