# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Pinned real-browser discovery and exact ProcessConsumer command construction.

Discovery launches a browser with no Barry import or image/JIT warmup. It never
installs tools. Only the maintained bridge, pinned Node/Playwright and engine
recipes are accepted; rehashing an arbitrary argv cannot make it eligible.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import platform
import re
import signal
import subprocess
import shutil
import sys
import tempfile

from rust_build_proof import canonical, normalize_architecture
import build_feedback as feedback

ROOT = Path(__file__).resolve().parents[1]
RECIPE_PATH = ROOT / 'tools/browser_runtime_pins.json'
RECEIPT_PATH = ROOT / '.tools/browser-runtime/receipt.json'
PACKAGES = ROOT / 'tools/browser'
BROWSERS = ROOT / '.tools/playwright-browsers'
NODE_MINIMUM = json.loads((ROOT / 'tools/native-provision.json').read_text())['node_minimum']


def _load_recipe():
    """Read portable choices and their identity from exactly the same bytes."""
    data = RECIPE_PATH.read_bytes()
    value = json.loads(data)
    if (not isinstance(value, dict) or set(value) != {'schema_version', 'playwright', 'engines'} or
            value['schema_version'] != 3 or not isinstance(value['playwright'], str) or
            not value['playwright'].strip() or not isinstance(value['engines'], dict) or
            set(value['engines']) != {'chromium', 'firefox', 'webkit'}):
        raise ValueError('invalid portable browser recipe')
    for item in value['engines'].values():
        if (not isinstance(item, dict) or set(item) != {'revision', 'version'} or
                not isinstance(item['revision'], str) or
                re.fullmatch(r'[0-9]+', item['revision']) is None or
                not isinstance(item['version'], str) or not item['version'].strip()):
            raise ValueError('invalid portable browser engine recipe')
    return value, {'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data)}


_RECIPE, _RECIPE_IDENTITY = _load_recipe()
PLAYWRIGHT_VERSION = _RECIPE['playwright']
ENGINES = {name: (item['revision'], item['version']) for name, item in _RECIPE['engines'].items()}
HOSTS = {'darwin-arm64', 'darwin-x86_64', 'linux-x86_64', 'linux-arm64'}


def host_key():
    """Return a supported build-host key, never a target architecture."""
    machine = normalize_architecture()
    key = platform.system().lower() + '-' + machine
    if key not in HOSTS:
        raise ValueError('browser provisioning supports macOS and Linux arm64/x86_64 only')
    return key


def _validate_node_version(version):
    """Admit stable releases at the configured floor, not a receipt's exact bytes."""
    match = re.fullmatch(r'v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)', version) if isinstance(version, str) else None
    if match is None or tuple(map(int, match.groups())) < tuple(map(int, NODE_MINIMUM.split('.'))):
        raise ValueError(f'Node {NODE_MINIMUM} or newer required; install node on PATH or set BARRY_NODE')
    return version


def _node_path(node_launcher=None):
    """Select a path without executing it so local custody can be checked first."""
    selected = os.environ.get('BARRY_NODE')
    if selected is None:
        selected = shutil.which('node')
    guidance = f'Node {NODE_MINIMUM} or newer required; install node on PATH or set BARRY_NODE'
    if not selected:
        raise ValueError(guidance)
    try:
        node = Path(selected).expanduser().resolve(strict=True)
        launcher = Path(node_launcher).expanduser().resolve(strict=True) if node_launcher is not None else node
    except (OSError, RuntimeError) as error:
        raise ValueError(guidance) from error
    if not node.is_file() or not os.access(node, os.X_OK):
        raise ValueError(guidance)
    if launcher != node:
        raise ValueError('Node launcher differs from BARRY_NODE/PATH selection')
    return node


def resolve_node(node_launcher=None):
    """Resolve BARRY_NODE/PATH and require stable Node20+; never install Node.

    Byte authentication is receipt-specific and happens in browser_recipe.
    This helper is also usable by build/proof preflight before browser provisioning.
    An explicit launcher must resolve to the same selected executable.
    """
    node = _node_path(node_launcher)
    try:
        command = [str(node), '--version']
        with feedback.command(command):
            version = subprocess.check_output(command, env=node_environment(), text=True, timeout=10).strip()
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError(f'Node {NODE_MINIMUM} or newer required; install node on PATH or set BARRY_NODE') from error
    _validate_node_version(version)
    return node


def node_environment():
    """Remove runtime injection knobs, retaining ordinary host system settings."""
    env = os.environ.copy()
    for name in tuple(env):
        if (name in ('NODE_OPTIONS', 'NODE_PATH', 'LD_PRELOAD', 'LD_LIBRARY_PATH',
                     'DYLD_INSERT_LIBRARIES', 'DYLD_LIBRARY_PATH', 'DYLD_FALLBACK_LIBRARY_PATH',
                     'BROWSER') or name.startswith(('PW_', 'PWTEST_', 'PLAYWRIGHT_')) or name == 'PWDEBUG'):
            env.pop(name, None)
    env['PLAYWRIGHT_BROWSERS_PATH'] = str(BROWSERS)
    return env


def file_facts(path):
    """Return SHA256 and byte count for a required regular runtime file."""
    path = Path(path)
    if not path.is_file():
        raise ValueError('required browser runtime file missing: ' + str(path))
    with path.open('rb') as stream:
        checksum = hashlib.file_digest(stream, 'sha256').hexdigest()
    return {'sha256': checksum, 'size': path.stat().st_size}


def tree_facts(directory):
    """Bind membership, contents and framework symlink targets, not just binaries."""
    directory = Path(directory)
    if not directory.is_dir():
        raise ValueError('required browser runtime directory missing: ' + str(directory))
    result = {}
    for path in sorted(directory.rglob('*')):
        if path.is_symlink():
            resolved = path.resolve(strict=True)
            if not resolved.is_relative_to(directory.resolve()):
                raise ValueError('external symlink in browser runtime closure: ' + str(path))
            result[str(path)] = {'symlink': os.readlink(path)}
        elif path.is_file():
            result[str(path)] = file_facts(path)
    if not result:
        raise ValueError('empty browser runtime closure')
    return result


def _relative_tree(directory):
    """Use location-independent member names but authenticate every installed byte."""
    directory = Path(directory).resolve(strict=True)
    return {str(Path(name).relative_to(directory)): facts
            for name, facts in tree_facts(directory).items()}


def _package_facts():
    """Bind the lock, manifest and entire npm closure, including platform packages."""
    return {
        'manifest': file_facts(PACKAGES / 'package.json'),
        'lock': file_facts(PACKAGES / 'package-lock.json'),
        'files': _relative_tree(PACKAGES / 'node_modules'),
    }


def _check_recipe():
    """Cached choices never authorize a recipe edited during this command."""
    try:
        data = RECIPE_PATH.read_bytes()
    except OSError as error:
        raise ValueError('browser recipe unavailable; restart the command after restoring the recipe; '
                         'run tools/provision_native.py --browser explicitly') from error
    if {'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data)} != _RECIPE_IDENTITY:
        raise ValueError('browser recipe changed; restart the command before tools/provision_native.py --browser')


def _valid_file_facts(value):
    return (isinstance(value, dict) and set(value) == {'sha256', 'size'} and
            isinstance(value['sha256'], str) and re.fullmatch(r'[0-9a-f]{64}', value['sha256']) is not None and
            type(value['size']) is int and value['size'] >= 0)


def _valid_members(value):
    return (isinstance(value, dict) and bool(value) and
            all(isinstance(name, str) and name and not Path(name).is_absolute() and
                '\\' not in name and all(part not in ('', '.', '..') for part in name.split('/')) and
                (_valid_file_facts(facts) or
                 (isinstance(facts, dict) and set(facts) == {'symlink'} and
                  isinstance(facts['symlink'], str) and bool(facts['symlink'])))
                for name, facts in value.items()))


def _receipt(*, allow_missing=False) -> dict | None:
    """Read local custody without treating stale but valid custody as malformed."""
    guidance = 'run tools/provision_native.py --browser explicitly'
    try:
        value = json.loads(RECEIPT_PATH.read_bytes())
    except FileNotFoundError as error:
        if allow_missing:
            return None
        raise ValueError('browser receipt missing; ' + guidance) from error
    except (OSError, ValueError) as error:
        raise ValueError('invalid browser receipt; ' + guidance) from error
    identity = value.get('recipe') if isinstance(value, dict) else None
    closure = value.get('closure') if isinstance(value, dict) else None
    if (not isinstance(value, dict) or set(value) != {'schema_version', 'host', 'recipe', 'closure'} or
            type(value['schema_version']) is not int or value['schema_version'] != 1 or
            not isinstance(value['host'], str) or value['host'] not in HOSTS or
            not isinstance(identity, dict) or set(identity) != {'sha256', 'size'} or
            not isinstance(identity['sha256'], str) or
            re.fullmatch(r'[0-9a-f]{64}', identity['sha256']) is None or
            type(identity['size']) is not int or identity['size'] < 0 or
            not isinstance(closure, dict) or set(closure) != {'closure_version', 'node', 'packages', 'engines'} or
            type(closure['closure_version']) is not int or closure['closure_version'] != 2 or
            any(not isinstance(closure[name], dict) for name in ('node', 'packages', 'engines'))):
        raise ValueError('invalid browser receipt schema/closure; ' + guidance)
    node, packages, engines = closure['node'], closure['packages'], closure['engines']
    if (set(node) != {'version', 'binary', 'shared_objects', 'host'} or
            not isinstance(node['version'], str) or
            any(not isinstance(node[name], dict) for name in ('binary', 'shared_objects', 'host')) or
            set(packages) != {'manifest', 'lock', 'files'} or
            any(not isinstance(item, dict) for item in packages.values()) or
            set(engines) != set(ENGINES) or
            any(not isinstance(item, dict) or
                set(item) != {'directory', 'executable', 'revision', 'version', 'files'} or
                any(not isinstance(item[name], str) or not item[name]
                    for name in ('directory', 'executable', 'revision', 'version')) or
                not isinstance(item['files'], dict) for item in engines.values())):
        raise ValueError('invalid browser receipt fields; ' + guidance)
    if (not _valid_file_facts(node['binary']) or
            set(node['host']) != {'system', 'machine', 'release', 'version'} or
            any(not isinstance(item, str) or not item for item in node['host'].values()) or
            any(not isinstance(name, str) or not Path(name).is_absolute() or
                not (_valid_file_facts(facts) or facts == {'system_shared_cache_image': True})
                for name, facts in node['shared_objects'].items()) or
            not _valid_file_facts(packages['manifest']) or not _valid_file_facts(packages['lock']) or
            not _valid_members(packages['files']) or
            any('/' in item['directory'] or '\\' in item['directory'] or item['directory'].startswith('.') or
                Path(item['executable']).is_absolute() or '\\' in item['executable'] or
                any(part in ('', '.', '..') for part in item['executable'].split('/')) or
                re.fullmatch(r'[0-9]+', item['revision']) is None or
                not _valid_members(item['files']) for item in engines.values())):
        raise ValueError('invalid browser receipt closure facts; ' + guidance)
    return value


def _host_record():
    """Require this machine's exact recipe-bound closure before executing Node."""
    _check_recipe()
    value = _receipt()
    if value['host'] != host_key() or value['recipe'] != _RECIPE_IDENTITY:
        raise ValueError('stale browser host/recipe receipt; run tools/provision_native.py --browser explicitly')
    return value['closure']


def _runtime_metadata(node, *, recording=False):
    """Query Playwright's installed registry, not guessed host executable layouts."""
    bridge = ROOT / 'tools/browser_process_consumer.mjs'
    env = node_environment()
    env['BARRY_NODE'] = str(node)
    command = [str(node), str(bridge), '--record-runtime-metadata' if recording else '--runtime-metadata']
    with feedback.command(command):
        result = subprocess.check_output(command, env=env, text=True, timeout=30)
    return json.loads(result)


def _node_facts(node, metadata):
    """Bind Node and loaded libraries; dyld cache names bind the exact OS build."""
    version = _validate_node_version(metadata.get('node', {}).get('version'))
    shared = metadata['node'].get('shared_objects')
    if (not isinstance(shared, list) or shared != sorted(set(shared)) or
            any(not isinstance(name, str) or not Path(name).is_absolute() for name in shared)):
        raise ValueError('invalid Node shared-library closure')
    files = {}
    for name in shared:
        if Path(name).is_file():
            files[name] = file_facts(name)
        elif platform.system() == 'Darwin' and name.startswith(('/usr/lib/', '/System/Library/')):
            files[name] = {'system_shared_cache_image': True}
        else:
            raise ValueError('Node shared library missing: ' + name)
    return {'version': version, 'binary': file_facts(node), 'shared_objects': files,
            'host': {'system': platform.system(), 'machine': platform.machine(),
                     'release': platform.release(), 'version': platform.version()}}


def _installed_engines(metadata):
    """Validate registry revisions and retain only paths inside the configured cache."""
    if metadata.get('playwright') != PLAYWRIGHT_VERSION or set(metadata.get('engines', {})) != set(ENGINES):
        raise ValueError('pinned Playwright metadata changed')
    result = {}
    cache = BROWSERS.resolve(strict=True)
    for engine, (revision, version) in ENGINES.items():
        item = metadata['engines'][engine]
        if item.get('revision') != revision or item.get('version') != version:
            raise ValueError('pinned browser descriptor changed: ' + engine)
        executable = Path(item['executable']).resolve(strict=True)
        if not executable.is_relative_to(cache):
            raise ValueError('Playwright executable escapes the configured browser cache')
        relative = executable.relative_to(cache)
        directory = cache / relative.parts[0]
        result[engine] = {'directory': directory.name, 'executable': str(executable.relative_to(directory)),
                          'revision': revision, 'version': version}
    return result


def provision_browser(*, node_launcher=None):
    """Explicitly acquire locked npm packages and all three pinned browser engines.

    No normal recipe calls this function. Requires preinstalled Node20+ and
    npm on PATH; Linux browser system libraries are an administrator prerequisite.
    Capture complete local custody before atomic publication under .tools.
    """
    _check_recipe()
    _receipt(allow_missing=True)
    host = host_key()
    node = resolve_node(node_launcher)
    npm = shutil.which('npm')
    if not npm:
        raise ValueError('install compatible npm explicitly and add npm to PATH')
    env = node_environment()
    env['BARRY_NODE'] = str(node)
    env['PATH'] = str(node.parent) + os.pathsep + env.get('PATH', '')
    command = [str(node), str(Path(npm).resolve(strict=True)), 'ci', '--no-audit', '--no-fund']
    with feedback.command(command, live=True):
        subprocess.run(command, cwd=PACKAGES, env=env, check=True)
    for package in ('playwright', 'playwright-core'):
        if json.loads((PACKAGES / 'node_modules' / package / 'package.json').read_text()).get('version') != PLAYWRIGHT_VERSION:
            raise ValueError(f'locked Playwright {PLAYWRIGHT_VERSION} required')
    command = [str(node), str(PACKAGES / 'node_modules/playwright/cli.js'),
               'install', 'chromium', 'firefox', 'webkit']
    with feedback.command(command, live=True):
        subprocess.run(command, env=env, check=True)
    metadata = _runtime_metadata(node, recording=True)
    engines = _installed_engines(metadata)
    for item in engines.values():
        item['files'] = _relative_tree(BROWSERS / item['directory'])
    record = {'closure_version': 2, 'node': _node_facts(node, metadata),
              'packages': _package_facts(), 'engines': engines}
    _check_recipe()
    receipt = {'schema_version': 1, 'host': host, 'recipe': _RECIPE_IDENTITY, 'closure': record}
    RECEIPT_PATH.parent.mkdir(parents=True, exist_ok=True)
    # Failed acquisition never publishes partial custody or replaces prior bytes.
    with tempfile.NamedTemporaryFile(mode='w', dir=RECEIPT_PATH.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(receipt, stream, indent=2, sort_keys=True)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary, RECEIPT_PATH)
    finally:
        temporary.unlink(missing_ok=True)
    return record


def browser_recipe(engine='chromium', *, node_launcher=None):
    """Authenticate the current host's exact closure before browser launch.

    The installed Playwright registry supplies executable paths; pins bind its
    bytes and every engine member. There is no version-only or cross-host route.
    """
    if not isinstance(engine, str) or engine not in ENGINES:
        raise ValueError('unknown browser engine')
    record = _host_record()
    node = _node_path(node_launcher)
    if file_facts(node) != record['node']['binary'] or _package_facts() != record['packages']:
        raise ValueError('pinned Node/npm closure changed; provision the browser host explicitly')
    # Check recorded loose library bytes before even starting Node. Metadata then
    # confirms that the actual loaded closure has neither missing nor extra images.
    for name, facts in record['node']['shared_objects'].items():
        if 'sha256' in facts and file_facts(name) != facts:
            raise ValueError('pinned Node shared library changed: ' + name)
    metadata = _runtime_metadata(node)
    if _node_facts(node, metadata) != record['node']:
        raise ValueError('pinned Node system-library/host closure changed')
    installed = _installed_engines(metadata)
    if set(record.get('engines', {})) != set(ENGINES):
        raise ValueError('incomplete pinned browser engine inventory')
    item = record['engines'][engine]
    if installed[engine] != {key: value for key, value in item.items() if key != 'files'}:
        raise ValueError('installed browser registry differs from local receipt')
    browser_root = BROWSERS / item['directory']
    if _relative_tree(browser_root) != item['files']:
        raise ValueError('pinned browser engine closure changed')
    return {'engine': engine, 'revision': item['revision'], 'version': item['version'],
            'node': node, 'browser_root': browser_root,
            'executable': (browser_root / item['executable']).resolve(strict=True),
            'bridge': (ROOT / 'tools/browser_process_consumer.mjs').resolve(strict=True),
            'pins': record}


def browser_command(authenticated, *, engine='chromium', node_launcher=None):
    """Construct only an authenticated public bridge command, never install tools."""
    target = authenticated['target']
    if target not in ('wasm', 'wasm-threads'):
        raise ValueError('browser command requires an exact Wasm target')
    recipe = browser_recipe(engine, node_launcher=node_launcher)
    product = Path(authenticated['artifacts']['browser_package']).resolve(strict=True)
    mode = 'threads' if target == 'wasm-threads' else 'serial'
    command = [str(recipe['node']), str(recipe['bridge']), '--product', str(product),
               '--execution', mode, '--engine', engine, '--browser-executable', str(recipe['executable'])]
    if sys.platform == 'darwin':
        # Preserve a venv launcher: resolving its symlink would select base Python.
        command.extend(('--observer-python', str(Path(sys.executable).absolute())))
    return command


def _stop_owned_discovery(process):
    """Dispose only this launch's ancestry; discovery never escapes its owner."""
    def snapshot():
        """Map PID to parent/birth identity; birth tokens are platform-specific."""
        if sys.platform == 'darwin':
            rows = json.loads(subprocess.check_output(
                [sys.executable, str(ROOT / 'tools/macos_process_table.py')], text=True, timeout=1))
            return {row['pid']: (row['parent'], row['started']) for row in rows}
        rows = subprocess.check_output(['/bin/ps', '-axo', 'pid=,ppid=,lstart='],
                                       text=True, timeout=1)
        result = {}
        for line in rows.splitlines():
            fields = line.split(None, 2)
            if len(fields) == 3:
                result[int(fields[0])] = (int(fields[1]), fields[2])
        return result
    table = snapshot()
    owned = {process.pid}
    while True:
        expanded = owned | {pid for pid, (parent, _) in table.items() if parent in owned}
        if expanded == owned:
            break
        owned = expanded
    identities = {pid: table[pid][1] for pid in owned if pid in table}
    if process.poll() is None:
        process.terminate()
    try:
        process.communicate(timeout=3)
    except subprocess.TimeoutExpired:
        pass
    for pid, (_, started) in snapshot().items():
        if identities.get(pid) == started:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    process.wait(timeout=5)


def _observe(command):
    """Bound discovery and all its inherited-group descendants, including startup."""
    env = os.environ.copy()
    for name in ('NODE_OPTIONS', 'NODE_PATH', 'LD_PRELOAD', 'LD_LIBRARY_PATH',
                 'DYLD_INSERT_LIBRARIES', 'DYLD_LIBRARY_PATH', 'DYLD_FALLBACK_LIBRARY_PATH',
                 'PWDEBUG', 'PW_TEST_CONNECT_WS_ENDPOINT', 'BROWSER'):
        env.pop(name, None)
    env['PATH'] = '/usr/bin:/bin:/usr/sbin:/sbin'
    env['BARRY_NODE'] = command[0]
    process = subprocess.Popen([*command, '--describe-runtime'], stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                               env=env, start_new_session=False)
    try:
        stdout, stderr = process.communicate(timeout=60)
        if process.returncode != 0:
            raise ValueError('real browser runtime discovery failed: ' + stderr[-8192:])
        value = json.loads(stdout)
        if not isinstance(value, dict):
            raise ValueError('invalid real browser runtime discovery')
        return value
    finally:
        if process.poll() is None:
            _stop_owned_discovery(process)
        else:
            process.wait(timeout=5)


def browser_runtime_identity(authenticated, *, engine='chromium', node_launcher=None):
    """Observe actual launch/version and independently enumerate runtime closure."""
    recipe = browser_recipe(engine, node_launcher=node_launcher)
    command = browser_command(authenticated, engine=engine, node_launcher=node_launcher)
    # browser_recipe already reauthenticates complete membership, not just a few
    # executables. Observe the stock launch only after that pre-launch check.
    observed = _observe(command)
    expected = {'profile': 'rust-browser-playwright-stock-v1', 'engine': engine,
                'executable': str(recipe['executable']), 'version': recipe['version'],
                'revision': recipe['revision'], 'headless': True,
                'launch_options': {'headless': True, 'args': [], 'ignoreDefaultArgs': False,
                                   'process_group': 'inherited-owner', 'server_host': '127.0.0.1'},
                'warmup': False, 'external_network': False}
    if (set(observed) != set(expected) | {'launch_arguments', 'node', 'playwright', 'hardware_concurrency'} or
            any(canonical(observed.get(key)) != canonical(value) for key, value in expected.items())):
        raise ValueError('pinned browser runtime/stock launch profile changed')
    hardware_concurrency = observed.get('hardware_concurrency')
    if type(hardware_concurrency) is not int or hardware_concurrency < 1:
        raise ValueError('browser did not report exact positive hardware concurrency')
    arguments = observed.get('launch_arguments')
    node = observed.get('node')
    if (not isinstance(arguments, list) or not arguments or
            not all(isinstance(arg, str) for arg in arguments) or
            not isinstance(node, dict) or set(node) != {'executable', 'version', 'shared_objects'} or
            node.get('version') != recipe['pins']['node']['version'] or
            node.get('executable') != str(recipe['node']) or
            observed.get('playwright') != {'version': PLAYWRIGHT_VERSION}):
        raise ValueError('pinned Node/Playwright/browser launch identity changed')
    _validate_node_version(node['version'])
    shared_objects = node.get('shared_objects')
    if (not isinstance(shared_objects, list) or shared_objects != sorted(set(shared_objects)) or
            not all(isinstance(name, str) and Path(name).is_absolute() and
                    (Path(name).is_file() or name.startswith(('/usr/lib/', '/System/Library/')))
                    for name in shared_objects)):
        raise ValueError('incomplete observed Node dynamic-library closure')
    node_files = {str(recipe['node']): file_facts(recipe['node'])}
    # macOS can map protected OS images directly from the dyld shared cache:
    # no loose file exists to hash. Retain their exact names and the complete
    # host build identity below; every non-system image must have real bytes.
    node_files.update({name: file_facts(name) if Path(name).is_file()
                       else {'system_shared_cache_image': True} for name in shared_objects})
    playwright = ROOT / 'tools/browser/node_modules'
    playwright_files = tree_facts(playwright)
    for package in ('playwright', 'playwright-core'):
        metadata = json.loads((playwright / package / 'package.json').read_text())
        if metadata.get('version') != PLAYWRIGHT_VERSION:
            raise ValueError('pinned Playwright package changed')
    for name in ('tools/browser/package.json', 'tools/browser/package-lock.json'):
        playwright_files[str(ROOT / name)] = file_facts(ROOT / name)
    descriptor = json.loads((playwright / 'playwright-core/browsers.json').read_text())
    matches = [item for item in descriptor['browsers'] if item['name'] == engine]
    if (len(matches) != 1 or matches[0]['revision'] != recipe['revision'] or
            matches[0]['browserVersion'] != recipe['version']):
        raise ValueError('pinned Playwright browser descriptor changed')
    observer_paths = ([ROOT / 'tools/macos_process_table.py', Path(sys.executable).resolve(strict=True)]
                      if sys.platform == 'darwin' else [Path('/bin/ps')])
    if sys.platform == 'darwin':
        from macos_process_table import runtime_files
        observer_paths.extend(runtime_files())
    observer = {'method': 'macos-psutil-python' if sys.platform == 'darwin' else 'system-ps',
                'files': {str(path): file_facts(path) for path in observer_paths}}
    # The generic build proof's runtime is intentionally not rewritten.
    return {**expected, 'launch_arguments': arguments, 'hardware_concurrency': hardware_concurrency,
            'node': {'executable': str(recipe['node']), 'version': node['version'], 'files': node_files},
            'playwright': {'version': PLAYWRIGHT_VERSION, 'files': playwright_files},
            'browser_files': tree_facts(recipe['browser_root']),
            'bridge': {'path': str(recipe['bridge']), **file_facts(recipe['bridge'])},
            'provisioning_files': {str(path): file_facts(path) for path in (RECIPE_PATH, RECEIPT_PATH)},
            'process_observer': observer,
            'host': {'system': platform.system(), 'machine': platform.machine(),
                     'release': platform.release(), 'version': platform.version()},
            'product': {'root': command[3], 'execution': command[5], 'target': authenticated['target'],
                        'artifact_inventory': authenticated['artifact_inventory'],
                        'execution_identity': authenticated['execution_identity']}}


def runtime_paths(runtime):
    """Regular runtime members for the existing prepared artifact inventory."""
    groups = (runtime['node']['files'], runtime['playwright']['files'], runtime['browser_files'],
              runtime['process_observer']['files'], runtime['provisioning_files'])
    return {Path(name) for group in groups for name, facts in group.items() if 'sha256' in facts}
