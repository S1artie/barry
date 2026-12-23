# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Offline review of Flutter's actual distribution inputs, not Flutter app dependencies.

Run `python tools/sdk_flutter_notices.py dist > build/flutter-obligations.json`
to materialize the build-only join. The selected publication, Flutter proof,
indexed originals, source supplements and this recipe retain the evidence;
never put this report or a fallback copy of the inventories in a download.

Review changes against compile features, target runtimes and publisher terms
before replacing any digest. Group digests cover the canonical JSON mapping
of original relative name to SHA-256, including alternatives and exclusions.
Only host acquisitions outside the sealed compile/link closure vary freely.
Do not read any producer pathname: join its hash to the portable receipt.
"""
from __future__ import annotations

from collections import defaultdict
from html import unescape
import json
from pathlib import Path
import re
import sys
import tomllib

import flutter_native_notices as native
import indexed_notices as indexed
import package_flutter as package
import rust_build_proof as proof


# Rust 1.99.1, library/Cargo.lock at 58cf8f9c35b355199727627d07ae34a4e2846d67.
# Bind the target sysroots, not host rustc: different hosts ship the same rlibs.
_RLIBS = {
    'android-arm64': '1774c66e7feba82fb5998cde64a4c24db7af32956d9fa8f7576cccad2ff02941',
    'ios-device-arm64': 'dcfa5024c3fa0f8f4d58cf3123f3262b0c3a32da19464e63eb8d5fc181421137',
    'ios-simulator-arm64': '13a97923fdec16cca54f120b5f900d6ef8267d8f03b7182357ece56318a5146d',
    'linux-arm64': '1ce699b2353db4225e3ac06929df8456ff432caa2b35f474e696a9f34d71418f',
    'linux-x86_64': '46bd5600b6848f0984fbf9eb4ed906a820cc2c5f147f82e74ee0927493da1a01',
    'macos-arm64': '6bba9fee34f631a88d90e54171c2c92f2fe809cad2dd3064f2b59a4f71b580d6',
    'macos-x86_64': '2c1fb5799b9b6edcb88c3d66e631df7c97b3e2bf4ee7bcce7d23610f769f9930',
    'windows-arm64': 'b6a6075125d5540394c85ef641f09732c4cee0f9c5d61b23bab26a79666bccb8',
    'windows-x86_64': '14722f3cda4ad425bc969d6baf242a2c0e410296baeef6440751f2ed36ed783c',
    'wasm/serial': '7634de938a595e56219f2867c40cdf28ff9f75113c1b1f4021d8c57dcc0b5fc4',
}
_NATIVE_DATA = 'b3729a103093cddaa8297ccbce33dee2509746b627dd343acf968aaf176b91df'
_JNI = '0739d805dd9d5bd681cccc8ae91c3ae4ac16bab88a99f0390ce2ef382f5317c2'
_RUST = 'c34d802b9a9de20c2220bb60a292751d35ed96bc3f6133d25d27fb4a007daa06'
_WEB_CRATES = '8240e42f4d17299ba70cec124e445c31b009714deefa31ada3b5273cd0556530'
_WEB_RUST = '235ec9efb28fbf852f6a5e5a7a34f7623d73b37e37e27dd7a750ae43b4c87f8e'
_RAYON = '76df6d505b2e1a7503a1fd76c2a1feababbbde9bd6b12d83e9742a7d8f8a7c3e'
_NDK = 'android-ndk-27.2.12479018'
_TOOL_NOTICES = {
    'zig': '1a35048ee0401fc63ed07c83005c07e7e157fa372fa3992b2939de9500a961d3',
    'sources': '07a487be138a8baf7e0821df1eaa95befc97624b6477307ce50145dbbbbf9635',
    'llvm-mingw': '6b93cfdad3ae212b0c169679509f4bde164ab1199098cbcafac87d055dbf7f63',
}
# Pinned SDK variants have different Python host notices and CRT objects.
_ANDROID = {
    'linux-x86_64': ('35b989ec62c38b6d309849de3a683e0b38a30e350bf6b3e67d121a8b62039dd6',
                     'e2f10e835f03d5837bdd52dd0142ddb7625577d192e75bf8fd8404562842a664'),
    'darwin-x86_64': ('da16c735f3fc63db0ae42bd73a87daefa94f6679903efa42177b5d708eed62b2',
                      '770824999667b1ea8209926eb902fd9dc5c05203e9a98cb6ee58f686cd7e32a3'),
}
_ANDROID_OBJECTS = ('lib/clang/18/lib/linux/aarch64/libunwind.a',
                    'lib/clang/18/lib/linux/libclang_rt.builtins-aarch64-android.a',
                    'sysroot/usr/lib/aarch64-linux-android/24/crtbegin_so.o',
                    'sysroot/usr/lib/aarch64-linux-android/24/crtend_so.o')
_ALL = 'all native targets and both web modes'
_WEB = 'web serial and threaded'
_THREADS = 'web threaded'
_SHARED = 'Android and desktop shared libraries'
_MIT = 'MIT terms and attributions'
_APACHE = 'Apache License 2.0 (LICENSE-Code128)'
_LLVM = 'LLVM exceptions and runtime attributions'
_DATA = 'Barcode data'
_UNICODE = 'Rust Unicode tables'
_CRT = 'Android shared-library startup'
_MINGW = 'Windows static CRT'
_RUST_LIB = 'Rust compiler-builtins and libm'
_RUNNERS = 'Flutter 3.50.0 runner templates and artwork (native example)'
_GRANT = 'apps/barry-flutter-common/LICENSE-Flutter'
_LOCK = 'apps/barry-flutter-gui/pubspec.lock'
_CODEC = 'apps/barry-flutter-gui/lib/still_codec.dart'
_TEMPLATES = ('apps/barry-flutter-gui/linux/', 'apps/barry-flutter-gui/macos/',
              'apps/barry-flutter-gui/windows/', 'apps/barry-flutter-mobile/ios/',
              'apps/barry-flutter-mobile/android/')
_WRAPPER = {'apps/barry-flutter-mobile/android/' + path
            for path in ('gradlew', 'gradlew.bat', 'gradle/wrapper/gradle-wrapper.jar')}
_RUNNER_METADATA = '75e75ee605f2585f47a133105263ec9d0179b1e6863f16fbe05fac1a2f0ddab6'
_RUNNER_INPUTS = '118e66b6127e60594fdfef3ecc076b4996791802c794eba92b5f15476b0e0a18'


def _check(label, data, expected):
    if proof.digest(data) != expected:
        raise ValueError(f'Flutter {label}: unreviewed content or membership; review the target and notice mapping')


def runner_inputs(root: Path):
    """Only indexed template paths; never walk build state, local plugins or caches."""
    inventory = native._load(native._regular(root / 'LICENSE-ASSETS.json').read_bytes())['entries']
    selected = {name: entry for name, entry in inventory.items()
                if name in (_GRANT, _LOCK) or name.startswith(_TEMPLATES) and name not in _WRAPPER}
    # Bind grants, named sources, placement, provenance and exact membership
    # before opening an index path. Gradle itself is a consumer tool.
    _check('runner obligations', selected, _RUNNER_METADATA)
    bodies = {name: native._regular(root / name).read_bytes() for name in sorted(selected.keys() | {_CODEC})}
    lock = bodies.pop(_LOCK)
    _check('runner templates', {n: indexed._facts(data)['sha256'] for n, data in bodies.items()}, _RUNNER_INPUTS)
    del bodies[_GRANT]
    return bodies, lock


def _runner_grant():
    data = native._regular(package.ROOT / _GRANT).read_bytes()
    if indexed._facts(data)['sha256'] != 'a598db94b6290ffbe10b5ecf911057b6a943351c727fdda9e5f2891d68700a20':
        raise ValueError('Flutter unreviewed runner license')
    return data.decode('utf-8')


def _retained_inputs(directory, build):
    """Join original products to the selected proof, independent of today's docs.

    The release path additionally runs package_flutter.verify against the
    active checkout. A historical review never replaces that source gate.
    """
    inputs = build['embedded_inputs']
    native_inputs = inputs['native']
    if set(native_inputs) != set(package.NATIVE_KEYS):
        raise ValueError('Flutter incomplete native runtime set')
    expected = indexed.receipt_origins({key: {'inventory': row['notices']} for key, row in native_inputs.items()})
    native._notice_index(directory, expected)
    inventory = build['artifact_inventory']
    for key, row in native_inputs.items():
        if inventory['flutter/' + package.binary_member(key)] != row['binary']:
            raise ValueError(f'Flutter runtime changed: {key}')
        if key in package.FLUTTER_IOS and inventory['flutter/' + package.settings_member(key)] != row['link_settings']:
            raise ValueError(f'Flutter link settings changed: {key}')
    browser = inputs['browser']
    prefix = 'flutter/' + package.web_prefix(browser) + '/'
    if {n.removeprefix(prefix): fact for n, fact in inventory.items() if n.startswith('flutter/assets/')} != browser:
        raise ValueError('Flutter web members differ from the selected producer')
    notice = native._load((directory.parent / prefix / 'NOTICE-MANIFEST.json').read_bytes())
    records = {row['destination']: row['sha256'] for row in notice['files']}
    legal = {name: fact['sha256'] for name, fact in browser.items()
             if name in package.BROWSER_LEGAL or name.startswith('notices/')}
    if (notice['schemaVersion'] != 1 or len(records) != len(notice['files']) or records != legal
            or not package.BROWSER_LEGAL <= legal.keys() or browser['LICENSE'] != inventory['flutter/LICENSE']
            or browser.keys() != legal.keys() | package.BROWSER_GENERATED | package.BROWSER_SOURCE
            | {'NOTICE-MANIFEST.json', 'package.json', 'README.md'}):
        raise ValueError('Flutter inconsistent web notice inventory')


def _review_acquisitions(recipe_sha256):
    # ADR0204 removed only the Python GUI host pins (PyInstaller, PySide6,
    # Pillow). Neither recipe changes a Flutter compile or link input.
    if recipe_sha256 not in (
        '3d0d3dd292f8980a29e06ec3b3ba2f3c64e5ab08b1efce96a0a6c8861b93b169',
        'dab9ec8aa7d40518a56d7e39e11d6f20b4c5839575e9e57c7400af99643987ef',
    ):
        raise ValueError('Flutter producer acquisitions differ from the reviewed tool versions')


def _inputs(dist):
    publication = dist / 'publication.json'
    selected = native._load(native._regular(publication).read_bytes())
    paths = [dist.parent / name for name in selected['proofs']]
    generation = proof.selected_generation(paths, dist.parent)
    directory = dist / 'flutter'
    build, commands, tools, identity = native._publication_inputs(
        publication, directory, generation / 'flutter/build.json')
    _retained_inputs(directory, build)
    config = build['execution_config']
    _review_acquisitions(build['sources']['tools/native-provision.json']['sha256'])
    _check('native target recipes', config['native'],
           'fcc9316141c1743b86cf5718f585ba11f30946a6ffca5765f01b6ff64c3aabd5')
    lock = proof.ROOT / 'Cargo.lock'
    if build['sources']['Cargo.lock'] != proof.facts(lock):
        raise ValueError('Flutter Cargo.lock differs from the selected producer')
    crates = tomllib.loads(lock.read_text(encoding='utf-8'))['package']
    _check('locked Cargo dependencies', [row for row in crates if 'checksum' in row],
           '2c768f63fa661639286355260e4d65dbdc2631b113493afc9c56a444e8a2c416')
    _check('web Cargo dependencies', {k: proof.digest([r for r in config[k]['packages'] if 'checksum' in r])
                                     for k in ('browser_serial', 'browser_threads')},
           'e00fb7b63a4092c6cd083d994e4bdf4631df78b549746feab4da8f0797a89490')
    compiles = {row['lane']: row for row in commands if row['purpose'] == 'compile'}
    _check('native and web compile flags', {lane: row['environment']['RUSTFLAGS'] for lane, row in compiles.items()},
           '371d1d267392688b0b8a3bb5ea966ccc145374acdaf23f0af465690f11701f83')
    host = re.search(r'(?m)^host: (\S+)$', build['toolchains']['rustc_verbose'])[1]
    if host not in proof.PRODUCER_TARGETS:
        raise ValueError(f'Flutter unreviewed tool host: {host}')
    ndk_host = 'darwin-x86_64' if host.endswith('darwin') else 'linux-x86_64'
    root = compiles['android-arm64']['environment']['CARGO_HOME'].removesuffix('/.tools/cargo')
    if not root.startswith('/'):
        raise ValueError('Flutter tool provenance missing producer root')
    indexed._parts(root[1:])
    zig = f'{root}/.tools/native/zig/zig'
    for key, command in compiles.items():
        env = command['environment']
        channel = 'nightly-2026-10-23' if key == 'wasm/threads' else '1.99.1'
        compiler = f'.tools/rustup/toolchains/{channel}-{host}/bin/rustc'
        if (env['CARGO_HOME'] != f'{root}/.tools/cargo' or env['RUSTUP_TOOLCHAIN'] != channel
                or env['RUSTC'] != f'{root}/{compiler}' or compiler not in tools):
            raise ValueError(f'Flutter {key}: unreviewed compiler')
        linkers = [v for k, v in env.items() if k.startswith('CARGO_TARGET_') and k.endswith('_LINKER')]
        expected = []
        if key.startswith('linux-'):
            expected = [f'{root}/build/work/{generation.name}/{key}/zig-clang']
            if env.get('BARRY_REAL_ZIG') != zig:
                raise ValueError(f'Flutter {key}: unreviewed Zig driver')
        elif key.startswith('macos-') and env.get('CARGO_ZIGBUILD_ZIG_PATH') != zig:
            raise ValueError(f'Flutter {key}: unreviewed Darwin linker')
        elif key.startswith('windows-'):
            arch = config['native'][key]['triple'].split('-')[0]
            expected = [f'{root}/.tools/native/llvm-mingw/bin/{arch}-w64-mingw32-clang']
        elif key == 'android-arm64':
            expected = [f'{root}/.tools/native/{_NDK}/toolchains/llvm/prebuilt/{ndk_host}/bin/aarch64-linux-android24-clang']
        elif key in package.FLUTTER_IOS:
            settings = native._load((directory / package.settings_member(key)).read_bytes())
            if settings['native_static_libs'] != '-lSystem -lc -lm':
                raise ValueError(f'Flutter {key}: unreviewed static link settings')
        if linkers != expected:
            raise ValueError(f'Flutter {key}: unreviewed linker')
    _runtime_inputs(tools, config, host, ndk_host)
    return build, identity, root, ndk_host


def _runtime_inputs(tools, config, host, ndk_host):
    sysroots = defaultdict(dict)
    sources = {}
    zig = defaultdict(dict)
    std = f'.tools/rustup/toolchains/1.99.1-{host}/lib/rustlib/'
    nightly = f'.tools/rustup/toolchains/nightly-2026-10-23-{host}/lib/rustlib/src/rust/library/'
    for name, fact in tools.items():
        if name.startswith(std) and name.endswith('.rlib'):
            triple, _, member = name.removeprefix(std).partition('/lib/')
            sysroots[triple][member] = fact['sha256']
        elif name.startswith(nightly):
            sources[name.removeprefix(nightly)] = fact['sha256']
        elif name.startswith('.tools/native/zig/lib/'):
            zig[name.split('/')[4]][name] = fact['sha256']
    for target, digest in _RLIBS.items():
        triple = 'wasm32-unknown-unknown' if target == 'wasm/serial' else config['native'][target]['triple']
        _check(f'{target} Rust 1.99.1 libraries', sysroots[triple], digest)
    # Nightly build-std uses the compiler-builtins 0.1.160 and libm 0.2.16
    # sources; their LICENSE.txt files equal the checked-in stable supplements.
    _check('nightly-2026-10-23 build-std sources', sources,
           'c19d09ab923819db380f8520ce1d5d7adfc92c5fc87cb861b4e5239fe5a2dae5')
    _check('Zig 0.14.1 compiler runtime', zig['compiler_rt'],
           '3b61f6cba9e3ba86f217fcebfca32ffdd1adaab06cefd6ca3edafea4fa3948d6')
    _check('Zig 0.14.1 libunwind', zig['libunwind'],
           '6b1fa4b40fa100f3ff7eb3040219f9abc107659a0967ab9d18e96e34dad00c2d')
    prefix = f'.tools/native/{_NDK}/toolchains/llvm/prebuilt/{ndk_host}/'
    _check('Android r27c CRT, builtins and unwinder',
           {n: tools[prefix + n]['sha256'] for n in _ANDROID_OBJECTS}, _ANDROID[ndk_host][1])


def _classify_crate(path):
    _, _, crate, filename = path.split('/')
    name = crate.rsplit('-', 1)[0]
    if name in {'proc-macro2', 'quote', 'syn', 'unicode-ident', 'rustversion', 'wasm-bindgen-macro',
                'wasm-bindgen-macro-support', 'bumpalo', 'rustc-literal-escaper'}:
        return (), 'Compiler, proc-macro expansion or parser input only, not target code.'
    if filename == 'LICENSE-THIRD-PARTY':
        # crossbeam-channel 0.5.17: matching.go, Go and Rust notices apply to
        # examples/matching.rs, tests/golang.rs and tests/mpsc.rs respectively.
        return (), 'Crossbeam examples and regression tests are not linked.'
    if name == 'wasm-bindgen-rayon':
        return (_APACHE,), 'Threaded runtime and adapted helper use Apache-2.0.'
    if filename in ('LICENSE-MIT', 'LICENSE-MIT.md', 'LICENSE'):
        return (_MIT,), 'MIT selected for target code; retain distinct upstream credits.'
    return (), 'Alternative grant or license pointer; the MIT grant is reproduced.'


def _classify(path):
    if path in ('LICENSE', 'notices/barry/LICENSE'):
        return ('flutter/LICENSE',), 'Identical canonical Barry grant.'
    if path in ('LICENSE-ASSETS.json', 'THIRD-PARTY-NOTICES.md'):
        return (), 'Source-tree catalog or summary, not an additional grant.'
    if path.startswith('notices/barry/'):
        if path.endswith('/NOTICE-HanXin'):
            return (_DATA, _MIT), 'Han Xin Zint terms and BWIPP credits with shared MIT terms.'
        return ((_APACHE,) if path.endswith('/LICENSE-Code128') else (_DATA,)), 'Shared barcode tables and changes.'
    if path.startswith('notices/crates/'):
        return _classify_crate(path)
    if path.startswith('notices/wasm-bindgen-rayon/'):
        return (_APACHE, 'rayon-helper.mjs'), 'Retain Google credit and modification header, not the superseded JS shim.'
    if path.endswith('/COPYRIGHT-library.html'):
        return (_MIT, _UNICODE, _LLVM), 'Runtime credits only; no Fuchsia mutex, tests, host tools or unrelated targets.'
    if path.endswith('/Unicode-3.0.txt'):
        return (_UNICODE,), 'Rust core Unicode data.'
    if path.endswith('/LLVM-exception.txt'):
        return (_LLVM,), 'Compiler-rt and unwinder exception.'
    if path.endswith('/MIT.txt'):
        return (_MIT,), 'Rust library MIT option.'
    if path.endswith('/Apache-2.0.txt'):
        return (_APACHE,), 'Common Apache text for LLVM runtime contributions.'
    if path.startswith('notices/rust/'):
        return (), 'Unused Rust publisher license templates outside the linked component set.'
    raise ValueError(f'Flutter unclassified notice: {path}')


def _tool_decision(target, source, host):
    if source.startswith('rustup/'):
        if source.endswith('/COPYRIGHT-library.html') and source.startswith(f'rustup/1.99.1-{host}/'):
            return _classify('notices/rust/COPYRIGHT-library.html')
        if re.fullmatch(rf'rustup/(?:1\.99\.1|nightly-2026-10-23)-{re.escape(host)}/share/doc/rust/COPYRIGHT(?:-library)?\.html', source):
            return (), 'Compiler-only acquisition or nightly inventory covered at threaded web scope.'
    if source.startswith('/usr/share/') and target in package.FLUTTER_IOS:
        if re.fullmatch(r'/usr/share/(?:common-licenses/[^/]+|doc/[^/]+/copyright)', source):
            return (), 'Linux host llvm-lipo and dependencies; packaging only, not in the static iOS slices.'
    rule = native._tool_rule(source, native.JNI_CRATES)
    if rule == 'unknown':
        raise ValueError(f'Flutter {target}: unclassified tool notice {source}')
    keep, include, exclude = _RULES[rule]
    if target not in keep:
        return (), exclude
    if rule == 'jni':
        return _classify_crate('notices/crates/' + source.removeprefix('cargo/'))
    if rule == 'zig-glibc':
        return (), 'Dynamic system glibc; no glibc distribution. Zig uses ABI stubs, not the separately credited libc implementations.'
    if rule == 'zig-runtime':
        if source == 'zig/LICENSE':
            return (_MIT,), 'Zig compiler runtime.'
        if target.startswith('linux-') and source == 'zig/lib/libunwind/LICENSE.TXT':
            return (_LLVM, _APACHE), 'Static Zig libunwind; select Apache with LLVM exceptions.'
        return (), 'No C++ standard library or C++ ABI library; Darwin uses system unwinding.'
    if rule in ('mingw-arm64', 'mingw-x86_64'):
        if source.endswith('/COPYING.MinGW-w64-runtime.txt'):
            return (_MINGW,), 'Upstream binary redistribution notice for the static MinGW CRT.'
        return (), 'No profiling, Store compatibility or winpthreads link; binary CRT has its own notice.'
    if rule == 'llvm-mingw' or rule == 'android-runtime' and not source.endswith('/sysroot/NOTICE'):
        return (_LLVM, _APACHE), 'Linked LLVM runtime; Apache-2.0 with LLVM exceptions, not the host compiler aggregate.'
    if rule == 'android-runtime':
        return (_CRT, _APACHE), 'Bionic shared-object CRT only, not system libc implementations or unrelated headers.'
    raise ValueError(f'Flutter {target}: no compact decision for {source}: {include}')


_RULES = native._rules()


def _review_origins(build, directory, root, ndk_host, audit):
    # The receipt join resolved the index against these exact origins.
    # Only the small set of required documents needs opening again.
    inputs = build['embedded_inputs']
    host = re.search(r'(?m)^host: (\S+)$', build['toolchains']['rustc_verbose'])[1]
    tools = build['toolchains']['files']
    names = {path.rsplit('/', 1)[1] for row in inputs['native'].values()
             for path in row['notices'] if path.startswith(native.TOOL_PREFIX)}
    _, destinations = native._tool_destinations({n: f for n, f in tools.items() if n.rsplit('/', 1)[-1] in names}, root)
    index = native._load((directory / 'notices/index.json').read_bytes())
    documents = {(r['platform'], r['original_path']): indexed.aar_path(r['document']) for r in index['origins']}
    retained = {}
    for target, record in inputs['native'].items():
        groups = defaultdict(dict)
        for path, fact in record['notices'].items():
            source = path
            if path.startswith(native.TOOL_PREFIX):
                absolute, original = destinations[path]
                if original != fact:
                    raise ValueError(f'Flutter {target}: unjoined tool digest {path}')
                source = native._portable_origin(absolute, root)
                if absolute.startswith('/usr/share/'):
                    source = absolute
                labels, reason = _tool_decision(target, source, host)
                if source.startswith('rustup/') and source.endswith('/COPYRIGHT-library.html'):
                    channel = source.split('/')[1].removesuffix('-' + host)
                    if inputs['browser'][f'notices/rust/{channel}/COPYRIGHT-library.html'] != fact:
                        raise ValueError(f'Flutter {target}: conflicting Rust library credit {source}')
                family, _, name = source.partition('/')
                if family in ('cargo-zigbuild', 'wasm-bindgen-cli'):
                    family, name = 'sources', source
                if family in _TOOL_NOTICES or family == _NDK:
                    name = name.replace(f'/prebuilt/{ndk_host}/', '/prebuilt/HOST/')
                    if groups[family].setdefault(name, fact['sha256']) != fact['sha256']:
                        raise ValueError(f'Flutter {target}: conflicting {source}')
                if source.startswith('cargo/'):
                    compiled = 'notices/crates/' + source.removeprefix('cargo/')
                    if compiled in record['notices'] and record['notices'][compiled] != fact:
                        raise ValueError(f'Flutter {target}: conflicting compiled crate copy {source}')
            else:
                group = path.split('/')[1]
                groups[group][path] = fact['sha256']
                labels, reason = _classify(path)
            if labels:
                retained[source] = directory / documents[target, path]
            if audit is not None:
                audit.append([target, path, source, fact['sha256'], list(labels), reason])
        expected = {**_TOOL_NOTICES, _NDK: _ANDROID[ndk_host][0], 'barry': _NATIVE_DATA, 'rust': _RUST}
        if target not in package.FLUTTER_IOS:
            expected['crates'] = _JNI
        if groups.keys() != expected.keys():
            raise ValueError(f'Flutter {target}: unreviewed native groups {groups.keys() ^ expected.keys()}')
        for group, digest in expected.items():
            _check(f'{target}/{group} notices', groups[group], digest)
    browser = inputs['browser']
    web = directory / package.web_prefix(browser)
    groups = defaultdict(dict)
    for path, fact in browser.items():
        if path.startswith('notices/'):
            groups[path.split('/')[1]][path] = fact['sha256']
        elif path not in package.BROWSER_LEGAL:
            continue
        # Native unicode-ident is a host-side syn dependency. The Wasm
        # closure also compiles it on target through wasm-bindgen-shared.
        if path == 'notices/crates/unicode-ident-1.0.27/LICENSE-UNICODE':
            labels, reason = (_UNICODE,), 'Separate 1991–2023 Unicode data credit.'
        elif path == 'notices/crates/unicode-ident-1.0.27/LICENSE-MIT':
            labels, reason = (_MIT,), 'MIT option for the Wasm identifier code.'
        elif path == 'notices/crates/unicode-ident-1.0.27/LICENSE-APACHE':
            labels, reason = (), 'MIT selected for the identifier code; Unicode data has separate terms.'
        else:
            labels, reason = _classify(path)
        if labels:
            retained[path] = web / path
        if audit is not None:
            scope = 'serial + threads'
            if path.startswith(('notices/wasm-bindgen-rayon/', 'notices/rust/nightly-')):
                scope = 'threads'
            elif path.startswith('notices/rust/1.99.1/'):
                scope = 'serial'
            elif path.startswith('notices/crates/'):
                crate = path.split('/')[2]
                if crate.startswith('wasm-bindgen-rayon-') or _crate_scope(crate).startswith(_THREADS):
                    scope = 'threads'
            audit.append([scope, path, path, fact['sha256'], list(labels), reason])
    for group, digest in [('barry', _NATIVE_DATA), ('rust', _WEB_RUST), ('crates', _WEB_CRATES),
                          ('wasm-bindgen-rayon', _RAYON)]:
        _check(f'web/{group} notices', groups[group], digest)
    if groups.keys() != {'barry', 'rust', 'crates', 'wasm-bindgen-rayon'}:
        raise ValueError('Flutter web: unreviewed notice group')
    return retained


def _section(name, text):
    return f'{name}\n{"=" * len(name)}\n\n{text.strip()}\n'


def _data(text, mit):
    # Keep upstream attribution and change descriptions. Share the Zint
    # conditions only where the wording agrees, never a divergent disclaimer.
    parts = [text('notices/barry/' + name).strip() for name in ('NOTICE-Code128', 'NOTICE-LinearFormats')]
    bsd = {}
    for name in ('PDF417', 'MaxiCode', 'DotCode', 'HanXin'):
        source = text('notices/barry/NOTICE-' + name)
        if name == 'HanXin':
            source, bwipp = source.split('SPDX-License-Identifier: MIT')
            mit('BWIPP Han Xin data (' + _ALL + ')', bwipp)
        prefix, terms = source.split('Redistribution and use in source and binary forms,')
        terms = 'Redistribution and use in source and binary forms,' + terms.rstrip('\n')
        label = 'Zint 2.15.0 · ' + name
        bsd.setdefault(' '.join(terms.split()), (terms, []))[1].append((label, prefix))
    for terms, credits in bsd.values():
        parts.extend(header.strip() for _, header in credits)
        parts.append('The following terms apply to ' + ', '.join(label for label, _ in credits) + ':\n\n' + terms)
    return '\n\n'.join(parts)


def _android_crt(notice):
    # Android 15 bionic/libc/arch-common/bionic: crtbegin_so.c, atexit.h
    # and __dso_handle_so.h (2012), crtend_so.S (2013), pthread_atfork.h
    # (2015 Apache). The arm64 note macro uses private/bionic_asm_arm64.h.
    # These are 1-based inclusive lines of the pinned r27c sysroot NOTICE.
    lines = notice.splitlines()
    if lines[406:430] != lines[475:499]:
        raise ValueError('Flutter Android CRT: dissimilar startup conditions')
    return '\n'.join([lines[405], *lines[474:499], '', *lines[575:588], '', *lines[1961:1990]])


def _crate_scope(crate):
    name = crate.rsplit('-', 1)[0]
    if name == 'jni-sys':
        return _SHARED
    if name in {'cfg-if', 'hashbrown', 'memchr', 'libc', 'adler2', 'addr2line', 'gimli',
                'object', 'rustc-demangle', 'miniz_oxide'}:
        if crate == 'libc-0.2.191':
            return _THREADS + ' Rust standard library'
        if crate != 'cfg-if-1.0.5':
            return 'Rust standard library, ' + _ALL
    if name.startswith('crossbeam-') or name in ('rayon', 'rayon-core', 'either', 'web-sys'):
        return _THREADS
    return _WEB


def _render(retained, ndk_host, supplements):
    def text(source):
        return retained[source].read_text(encoding='utf-8')

    rust = 'notices/rust/1.99.1/'
    body = text(rust + 'licenses/MIT.txt')
    body = body[body.index('Permission is hereby granted'):].strip()
    credits = defaultdict(set)

    def mit(component, source):
        before, sep, after = source.partition('Permission is hereby granted')
        if not sep or (sep + after).split() != body.split():
            raise ValueError(f'Flutter nonidentical MIT grant: {component}')
        before = before.strip().removeprefix('The MIT License (MIT)').removeprefix('MIT License').strip()
        credits[before].add(component)

    data = _data(text, mit)
    credits['Copyright: The Rust Project Developers (see https://thanks.rust-lang.org)'].add(
        'Rust 1.99.1 (native and serial web) and nightly-2026-10-23 (threaded web)')
    credits['Copyright: 2014 Alex Crichton'].add('Rust backtrace')
    credits['Copyright: 2019 The Crossbeam Project Developers'].add('Rust std sync mpmc')
    for source in sorted(retained):
        if source.startswith('notices/crates/') and source.rsplit('/', 1)[1] in ('LICENSE-MIT', 'LICENSE-MIT.md', 'LICENSE'):
            crate = source.split('/')[2]
            if crate != 'wasm-bindgen-rayon-1.3.0':
                mit(f'{crate} ({_crate_scope(crate)})', text(source))
    mit('Zig 0.14.1 compiler runtime (Linux and macOS)', text('zig/LICENSE'))
    # The static and nightly std locks differ for libc; the publisher's
    # windows-link MIT wording also differs, so do not substitute a template.
    html = text(rust + native.RUST_HTML)

    def embedded(crate):
        section = html.split(f'{crate}</h3>', 1)[1].split('<h3>', 1)[0]
        grant = re.search(r'<summary><code>license-mit</code></summary>\s*<pre>(.*?)</pre>',
                          section, flags=re.IGNORECASE | re.DOTALL)
        if not grant:
            raise ValueError(f'Flutter Rust publisher missing grant for {crate}')
        return unescape(grant[1]).strip()

    mit('libc-0.2.189 (Rust 1.99.1)', embedded('libc-0.2.189'))
    intro = '\n\n'.join(', '.join(sorted(names)) + (f'\n{credit}' if credit else '')
                        for credit, names in sorted(credits.items()))
    mit_text = f'{intro}\n\n{body}\n\nwindows-link 0.2.1 (Windows)\n{embedded("windows-link-0.2.1")}'
    unicode = text(rust + 'licenses/Unicode-3.0.txt')
    ident = text('notices/crates/unicode-ident-1.0.27/LICENSE-UNICODE')
    credit = 'Copyright © 1991-2023 Unicode, Inc.'
    if ident.replace(credit, 'Copyright © 1991-2024 Unicode, Inc.') != unicode:
        raise ValueError('Flutter differing Unicode terms require separate review')
    unicode = f'unicode-ident 1.0.27 ({_WEB}): {credit}\nRust core ({_ALL}):\n\n{unicode}'

    compiler = supplements['compiler-builtins-LICENSE.txt']
    libm = supplements['rust-libm-LICENSE.txt']
    # Preserve the publisher's scope and all derivative attribution. Refer
    # to the complete shared MIT, Apache and exception sections in this text.
    supplement = '\n\n'.join([
        f'compiler-builtins 0.1.160 and libm 0.2.16 ({_ALL}). See shared MIT, Apache and LLVM terms here.',
        compiler.split('Text of the relevant licenses')[0].strip(),
        compiler[compiler.index('Portions of this software'):].strip(),
        libm[libm.index('This Rust library contains'):].strip(),
    ])
    llvm = ('LLVM compiler-rt and libunwind (Android r27c, Linux Zig 0.14.1, Windows LLVM-MinGW 20261104),\n'
            'Rust compiler-builtins and Rust nightly library portions. Apache-2.0 with LLVM exceptions.\n'
            'Copyright (c) 2003-2019 University of Illinois at Urbana-Champaign.\n'
            'Copyright (c) 2009-2019 by the contributors listed in CREDITS.TXT\n'
            'Copyright (c) 2009-2014 by the contributors listed in CREDITS.TXT\n'
            'Copyright (c) 2009-2015 by the contributors listed in CREDITS.TXT\n\n'
            + text(rust + 'licenses/LLVM-exception.txt'))
    helper = text('notices/wasm-bindgen-rayon/workerHelpers.no-bundler.js').split('*/', 1)[0] + '*/'
    apache = ('ZXing 3.5.3 barcode constants (all targets); Android pthread_atfork; LLVM components below;\n'
              'wasm_sync 0.1.2 and wasm-bindgen-rayon 1.3.0 (threaded web). Barry adapted the Google\n'
              'worker helper for worker lifetime, initialization and error reporting; see rayon-helper.mjs.\n\n'
              + helper + '\n\n' + text('notices/barry/LICENSE-Code128'))
    android = _android_crt(text(f'{_NDK}/toolchains/llvm/prebuilt/{ndk_host}/sysroot/NOTICE'))
    mingw = text('llvm-mingw/aarch64-w64-mingw32/share/mingw32/COPYING.MinGW-w64-runtime.txt')
    if mingw != text('llvm-mingw/x86_64-w64-mingw32/share/mingw32/COPYING.MinGW-w64-runtime.txt'):
        raise ValueError('Flutter Windows runtime grants differ')
    return {_DATA: f'{_ALL}\n\n{data}', _MIT: mit_text, _UNICODE: unicode, _APACHE: apache,
            _LLVM: llvm, _RUST_LIB: supplement, _CRT: android, _MINGW: 'LLVM-MinGW 20261104 (x86_64 and arm64)\n\n' + mingw}


def review(dist: Path, *, evidence=False):
    """Return producer facts, combined document and optionally the build-only audit."""
    audit = [] if evidence else None
    try:
        build, identity, root, ndk_host = _inputs(dist.absolute())
        retained = _review_origins(build, dist / 'flutter', root, ndk_host, audit)
        metadata, facts, grants = native._rust_supplements()
        _check('Rust supplement provenance', facts,
               '9b6528f03657184890a0cdbbb5d5f459ca3aaea66c6c49469baacf073bd14370')
        sections = _render(retained, ndk_host, {name: data.decode('utf-8') for _, data, name in grants})
        sections[_RUNNERS] = _runner_grant()
        combined = '\n'.join(_section(name, text) for name, text in sections.items()).encode('utf-8')
    except (IndexError, KeyError, TypeError, OSError) as exc:
        raise ValueError(f'Flutter incomplete or malformed obligation evidence: {exc}') from exc
    report = None
    if evidence:
        inputs = build['embedded_inputs']
        report = {
            'proof': identity, 'version': build['library_version'],
            'targets': {**{k: row['binary'] for k, row in inputs['native'].items()},
                        **{mode: inputs['browser'][mode + '/barry_wasm_bg.wasm'] for mode in ('serial', 'threads')}},
            'origin_columns': ['target', 'input', 'source', 'sha256', 'retained_sections', 'reason'],
            'origins': audit,
            'supplements': {'source': metadata, 'inputs': facts, 'sections': [_MIT, _RUST_LIB, _APACHE, _LLVM]},
            'runners': {'source': _GRANT, 'section': _RUNNERS, 'inputs': _RUNNER_INPUTS,
                        'obligations': _RUNNER_METADATA,
                        'scope': 'Adapted Flutter native templates and icons. No Gradle wrapper or app dependencies shipped.'},
            'additional_terms': {'wasm_sync-0.1.2': 'Threaded Cargo lock; Apache-2.0 option, no separate notice.'},
            'placement': {'rayon-helper.mjs': 'Retain the upstream and modification header in the adapted source.'},
            'sections': {key: indexed._facts(_section(key, text).encode()) for key, text in sections.items()},
            'combined': indexed._facts(combined),
        }
    return build, combined, report


if __name__ == '__main__':
    _, _, report = review(Path(sys.argv[1]), evidence=True)
    json.dump(report, sys.stdout, ensure_ascii=False, sort_keys=True, indent=2)
    print()
