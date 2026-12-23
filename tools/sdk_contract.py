# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Cross-check portable deployment facts after authenticating the selected build.

Never import a staged binding, load a native library or run a delivered control.
The checkout recipes and protocol registries are independent of the transported
receipts, their inventories, and the guide renderer.
"""
from email.parser import BytesHeaderParser
from functools import cache
from io import BytesIO
import json
from pathlib import Path
import re
from urllib.parse import unquote
from zipfile import BadZipFile, ZipFile

from release_version import NPM, NPM_PACKAGE, PYTHON_ARCHIVE_STEM, PYTHON_DISTRIBUTION, validate_version
import rust_build_proof as proof


_ROOT = Path(__file__).resolve().parents[1]


def _json(path: Path) -> dict:
    return json.loads(path.read_bytes(), object_pairs_hook=proof._unique_object)


_RECIPE = _json(_ROOT / 'tools/native-targets.json')
_TARGETS = _RECIPE['targets']
ABI = _RECIPE['abi']
JNI = _RECIPE['jni']
OPTIONS = _RECIPE['options_contract']
MASK = _RECIPE['supported_symbologies']
ANDROID_API = _TARGETS['android-arm64']['minimum']
_NATIVE = {key: _RECIPE[key] for key in ('abi', 'jni', 'options_contract', 'supported_symbologies')}
FFI = ('Rebuild FFI declarations and result buffers against the matching `barry.h`; '
       'do not reuse old record sizes or strides.')


def native_label(*, jni: bool = False) -> str:
    """Describe the C runtime, including JNI only where it is supplied."""
    bridge = f', JNI {JNI}' if jni else ''
    return f'C ABI {ABI}{bridge}, options contract {OPTIONS}, {MASK.bit_count()} families (mask `{MASK:#x}`)'


def desktop_floors() -> str:
    """Minimum OS and libc versions of the desktop library."""
    mac, linux, windows = (_TARGETS[f'{os}-arm64']['minimum'] for os in ('macos', 'linux', 'windows'))
    return f'macOS {mac}+; Linux glibc {linux}+ (not musl); Windows {windows.removesuffix(".0")}+ with UCRT'


@cache
def _worker() -> int:
    return _json(_ROOT / NPM)['barry']['workerProtocolVersion']


def summary() -> str:
    """The cross-product reference, not a claim that one SDK implements all interfaces."""
    from raw_protocol import PROTOCOL_VERSION, SYMBOLOGY_NAMES

    families = ', '.join(f'`{name}`' for name in SYMBOLOGY_NAMES)
    return (f'Release interfaces where applicable: {native_label(jni=True)}. The raw process protocol '
            f'{PROTOCOL_VERSION} and browser worker protocol {_worker()} are independent of JNI and each other.\n\n'
            f'Families: {families}.\n\n{FFI}')


def _expect(actual, expected, label) -> None:
    if type(actual) is not type(expected) or actual != expected:
        raise ValueError(f'{label}: expected {expected!r}, got {actual!r}')


def _fields(data, expected, label) -> None:
    if not isinstance(data, dict):
        raise ValueError(f'{label}: expected a metadata object')
    for key, value in expected.items():
        _expect(data.get(key), value, f'{label} {key}')


def _claims(text, source, *, required=()) -> None:
    """Check every labeled value, not just one correct line beside stale prose."""
    from raw_protocol import PROTOCOL_VERSION

    patterns = {
        'ABI': (r'\bABI\s*(\d+)', ABI),
        'JNI': (r'\bJNI\s*(\d+)', JNI),
        'options': (r'\boptions(?: contract)?\s*(\d+)', OPTIONS),
        'mask': (r'\bmask\s*`?(0x[\da-fA-F]+|\d+)\b(?!\.\.)', MASK),
        'families': (r'\b(\d+|eleven|twelve|thirteen|fourteen)[ -]famil(?:y|ies)\b', MASK.bit_count()),
        'process': (r'\b(?:raw(?: process)?|process) protocol\s*(\d+)', PROTOCOL_VERSION),
        'worker': (r'\bworker protocol\s*(\d+)', _worker()),
    }
    words = {'eleven': 11, 'twelve': 12, 'thirteen': 13, 'fourteen': 14}
    for key, (pattern, expected) in patterns.items():
        values = re.findall(pattern, text, re.IGNORECASE)
        if key in required and not values:
            raise ValueError(f'{source}: missing {key} contract')
        for value in values:
            value = value.lower()
            _expect(words[value] if value in words else int(value, 0), expected, f'{source} {key}')


def verify_formats(text: str) -> None:
    from raw_protocol import SYMBOLOGY_IDS

    rows = re.findall(r'^\| (\d+) \| `(\w+)`[^|]*\| `(0x[0-9a-f]+)` \|$', text, re.MULTILINE)
    actual = [(name, int(code), int(bit, 16)) for code, name, bit in rows]
    expected = [(name, value, 1 << (value - 1)) for value, name in SYMBOLOGY_IDS.items()]
    _expect(sorted(actual), sorted(expected), 'SDK format table')
    if f'all thirteen families (`{MASK:#x}`)' not in text:
        raise ValueError('SDK format reference: incorrect default selection')


def verify_summary(text: str) -> None:
    """Validate the SDK's interface statements independently of summary formatting."""
    from raw_protocol import SYMBOLOGY_NAMES

    _claims(text, 'SDK guide', required=('ABI', 'JNI', 'options', 'mask', 'families', 'process', 'worker'))
    rows = re.findall(r'^Families: (.+)$', text, re.MULTILINE)
    if len(rows) != 1 or sorted(re.findall(r'`([^`]+)`', rows[0])) != sorted(SYMBOLOGY_NAMES):
        raise ValueError('SDK guide: incorrect supported family list')
    if 'FFI declarations and result buffers' not in text or 'barry.h' not in text:
        raise ValueError('SDK guide: missing FFI rebuild guidance')


def verify_guide(text: str, *, version: str, package_id: str) -> None:
    _expect(re.findall(r'^Release `([^`]+)` · Target `([^`]+)`', text, re.MULTILINE),
            [(validate_version(version), package_id)], 'SDK guide identity')
    _pins(text, version, package_id)
    _claims(text, package_id)
    desktop = package_id in ('rust', 'native', 'python')
    _holds(text, package_id, apple=desktop or package_id in ('ios', 'java', 'flutter'))
    if desktop and desktop_floors() not in text:
        raise ValueError(f'{package_id}: missing or stale desktop floors')
    if re.search(r'\b(?:ABI|JNI|worker protocol|process protocol)\s*\d+', text):
        raise ValueError(f'{package_id}: keep interface versions in the integration reference')


def verify_examples(files: dict[str, bytes], version: str) -> None:
    """Compare consumer-facing pins and probes independently of the SDK templates."""
    for path, body in files.items():
        if path == 'java/README.md':
            text = body.decode('utf-8')
            _pins(text, version, path)
            _claims(text, path, required=_JNI)
            _holds(text, path, apple=True)
            if 'barry-consumers.jar' in text or 'lib/barry-all-' in text:
                raise ValueError('Java SDK guide references standalone controls')
        if not path.startswith('examples/'):
            continue
        if path.endswith(('.md', '.xml', '.properties', '.toml')):
            text = body.decode('utf-8')
            _pins(text, version, path)
            _claims(text, path)
        if path not in ('examples/scan.h', 'examples/ios/Scan.m', 'examples/ios/Images.m',
                        'examples/ios/Scan.swift', 'examples/ios/NativeScan.swift'):
            continue
        text = body.decode('utf-8')
        for field, expected in (('abi_version', ABI), ('options_contract_version', OPTIONS),
                                ('supported_symbologies', MASK)):
            values = re.findall(rf'barry_{field}\(\)\s*[!=]=\s*(0x[\da-fA-F]+|\d+|selection\.enabled)', text)
            if field == 'supported_symbologies' and values == ['selection.enabled'] and 'barry_symbology_selection_default()' in text:
                continue
            _expect([int(value, 0) for value in values], [expected], f'{path} {field}')
        if path.startswith('examples/ios/'):
            # Compare both languages with the independently compiled 64-bit C control.
            control = (_ROOT / 'tools/consumers/c/barry_consumer.c').read_text(encoding='utf-8')
            for record, operand in (('BarryBarcode', r'\(BarryBarcode\)'), ('BarrySymbologySelection', ' selection')):
                sizes = re.findall(rf'sizeof\({record}\)\s*==\s*(\d+)', control)
                probe = rf'(?:sizeof{operand}|MemoryLayout<{record}>\.stride)\s*[!=]=\s*(\d+)'
                if not sizes or re.findall(probe, text) != sizes:
                    raise ValueError(f'{path}: wrong {record} layout')


def _pins(text, version, path):
    for pin in re.findall(r'(?:barry-scanner(?:\[images\])?==|de\.firehead\.barry:barry-[a-z]+:|'
                          r'<artifactId>barry-[a-z]+</artifactId>\s*<version>|@slartie/barry@|'
                          r'\bbarry:\s*\^?|barry(?:_scanner|-all)?-)(\d+\.\d+\.\d+)', text):
        _expect(pin, version, f'{path} release pin')


def _guide(directory, version, root, *, apple=False, authored=False, required=()):
    path = directory / 'README.md'
    text = path.read_text(encoding='utf-8')
    if not authored:
        _expect(re.findall(r'^Library release: (.*)$', text, re.MULTILINE), [f'`{version}`.'], path)
    _pins(text, version, path)
    _claims(text, path, required=required)
    prose = re.sub(r'^```.*?^```', '', text, flags=re.MULTILINE | re.DOTALL)
    for link in re.findall(r'\]\(([^)]+)\)', prose):
        if link.startswith(('https://', 'http://', '#')):
            continue
        relative = unquote(link.partition('#')[0])
        target = (directory / relative).resolve()
        if Path(relative).is_absolute() or not target.is_relative_to(root) or not target.exists():
            raise ValueError(f'{path}: invalid local link {link!r}')
    if not authored:
        _holds(text, path, apple=apple)
    return text


def _holds(text, path, *, apple):
    _expect('Redistribution blocked for Apple-targeted binaries' in text, apple, f'{path} Apple hold')
    if apple and not all(term in text for term in ('Apple declaration', 'independent', 'digests')):
        raise ValueError(f'{path}: Apple review evidence missing')
    if re.search(r'\b(?:Frozen GUI redistribution blocked|PySide|FFmpeg|LGPL)\b', text):
        raise ValueError(f'{path}: unrelated frozen GUI obligations')


def _probe(text, path):
    for function, expected in (('abi_version', ABI), ('options_contract_version', OPTIONS),
                               ('supported_symbologies', MASK), ('symbology_selection_default', MASK)):
        values = re.findall(rf'barry_{function}\(\)(?:\.enabled)?\s*!=\s*(0x[\da-fA-F]+|\d+)', text)
        _expect([int(value, 0) for value in values], [expected], f'{path} {function} probe')
    if 'FFI declarations and result buffers' not in text or re.search(r'sizeof\([^)]*\)\s*[!=]=\s*\d+', text):
        raise ValueError(f'{path}: unsafe FFI record layout guidance')


def _header(header):
    from raw_protocol import ALL_FAMILIES, OPTIONS_CONTRACT_VERSION, SYMBOLOGY_IDS

    _expect(OPTIONS, OPTIONS_CONTRACT_VERSION, 'process options contract')
    _expect(MASK, ALL_FAMILIES, 'process family mask')
    text = header.decode('utf-8')
    _claims(text, 'barry.h', required=('ABI', 'options', 'mask', 'families'))
    _expect(re.findall(r'Check version (\d+), options', text), [str(ABI)], 'barry.h ABI check')
    families = text.split('/** Native format IDs;', 1)[-1].partition('};')[0]
    ids = [(int(code), name) for name, code in re.findall(r'BARRY_(\w+)=(\d+)', families)]
    _expect(sorted(ids), sorted(SYMBOLOGY_IDS.items()), 'barry.h family IDs')
    defaults = re.findall(r'BarrySymbologySelection selection = \{(0x[\da-fA-F]+)u,', text)
    _expect([int(mask, 16) for mask in defaults], [MASK], 'barry.h default mask')


_C = ('ABI', 'options', 'mask', 'families')
_JNI = (*_C, 'JNI')


def _native_products(dist, version):
    from native_build import validate_consumer_files, validate_notices, validate_xcframework
    from native_tools import ANDROID_PLATFORMS, IOS_SLICES, JNI_PLATFORMS

    native = dist / 'native'
    manifest = _json(native / 'native-manifest.json')
    _fields(manifest, {'library_version': version, 'target_scope': [*JNI_PLATFORMS, 'ios']}, native)
    index = _guide(native, version, dist, apple=True)

    def product_receipt(key):
        receipt = _json(native / key / 'build.json')
        _fields(receipt, {'library_version': version, 'target': key}, key)
        _fields(receipt['configuration'], {**_NATIVE, 'targets': _TARGETS}, key)
        return receipt

    for key in JNI_PLATFORMS:
        _fields(manifest['artifacts'][key], _NATIVE, key)
        directory = native / key
        receipt = product_receipt(key)
        definition = _TARGETS[key]
        products = (directory, dist / 'android/native' / key) if key in ANDROID_PLATFORMS else (directory,)
        for product in products:
            validate_consumer_files(product, key, receipt['link_flags'][key], root=_ROOT)
            guide = _guide(product, version, product, apple=key.startswith('macos-'), required=_JNI)
            _probe(guide, product)
            floor = _floor(key)
            if (not re.search(rf'Compatibility floor: {re.escape(floor)}(?!\d|\.\d)', guide)
                    or not re.search(rf"`{re.escape(definition['triple'])}` \| {re.escape(floor)}(?!\d|\.\d)", index)):
                raise ValueError(f'{product}: incorrect native floor or target')
            if product != directory and proof.facts(product / 'build.json') != proof.facts(directory / 'build.json'):
                raise ValueError(f'{product}: Android receipt differs from selected native product')
    ios = native / 'ios'
    _fields(manifest['products']['ios'], {**_NATIVE, 'jni': 0}, ios)
    receipt = product_receipt('ios')
    framework = ios / 'Barry.xcframework'
    validate_xcframework(framework)
    validate_notices(framework, root=_ROOT)
    settings = _json(framework / 'link-settings.json')
    _fields(settings, {**_NATIVE, 'jni': False, 'link_flags': receipt['link_flags'],
                       'deployment_minimums': {key: _TARGETS[key]['minimum'] for key in IOS_SLICES}}, framework)
    ios_text = _guide(ios, version, ios, apple=True, required=_C)
    guide = _guide(framework, version, framework, apple=True, required=_C)
    _probe(guide, framework)
    for key in IOS_SLICES:
        product = ios / 'slices' / key
        validate_consumer_files(product, key, settings['link_flags'][key], root=_ROOT)
        text = _guide(product, version, ios, apple=True, required=_C)
        _probe(text, product)
        floor = _floor(key)
        if (f'deployment floor {floor}.' not in text or f'`{key}`: {floor};' not in guide
                or f"`{_TARGETS[key]['triple']}` | {floor} |" not in ios_text):
            raise ValueError(f'{product}: incorrect iOS slice floor')
    return manifest


def _floor(key):
    os = key.partition('-')[0]
    minimum = _TARGETS[key]['minimum']
    if os == 'windows':
        return f'Windows {minimum.removesuffix(".0")} with UCRT'
    return {'linux': 'glibc', 'macos': 'macOS', 'android': 'Android API', 'ios': 'iOS'}[os] + ' ' + minimum


def _member(archive, name):
    # Only small metadata, public bindings and the AAR's Java-only classes.jar.
    if sum(info.filename == name for info in archive.infolist()) != 1 or archive.getinfo(name).file_size > 4 * 1024 * 1024:
        raise ValueError(f'{archive.filename}: missing, ambiguous or oversized {name}')
    return archive.read(name)


def java_properties(archive: ZipFile) -> dict[str, str]:
    """Read the generated, unescaped ASCII subset and reject ambiguous assignments."""
    text = _member(archive, 'META-INF/barry/native.properties').decode('ascii')
    properties = {}
    for line in text.splitlines():
        if not line or line.startswith('#'):
            continue
        name, sep, value = line.partition('=')
        if not sep or name in properties or not re.fullmatch(r'[\w.-]+', name) or '\\' in line:
            raise ValueError(f'{archive.filename}: ambiguous Java property {name!r}')
        properties[name] = value
    _fields(properties, {'schema': '2', **{key: str(value) for key, value in _NATIVE.items()}},
            archive.filename or 'classes.jar')
    return properties


def _java_runtime(archive, keys, manifest):
    from stage_java_natives import MINIMUM

    properties = java_properties(archive)
    _fields(properties, {'platforms': ','.join(keys), 'source_identity': manifest['source_identity']}, 'JNI')
    for key in keys:
        entry = manifest['artifacts'][key]
        _fields(properties, {f'{key}.minimum': MINIMUM[key], f'{key}.sha256': entry['sha256'],
                             f'{key}.size': str(entry['size']), f'{key}.file': _TARGETS[key]['output']}, key)
        value = _TARGETS[key]['minimum'].removesuffix('.0')
        if f'{value}+' not in properties[f'{key}.minimum']:
            raise ValueError(f'{key}: inconsistent JNI floor')


def _java_products(dist, version, manifest, header):
    from raw_protocol import SYMBOLOGY_IDS, SYMBOLOGY_NAMES
    from stage_java_natives import SCOPES

    java = dist / 'java'
    text = _guide(java, version, java, apple=True, required=(*_JNI, 'process'))
    _guide(java / 'common', version, java)
    with ZipFile(java / 'common/barry-sources.jar') as sources:
        package = 'de/firehead/barry/'
        enums = _member(sources, package + 'symbologies/Symbology.java').decode('utf-8')
        ids = [(int(code), name) for name, code in re.findall(r'^\s*([A-Z_0-9]+)\((\d+)\)[,;]', enums, re.MULTILINE)]
        _expect(sorted(ids), sorted(SYMBOLOGY_IDS.items()), 'Java source family IDs')
        loader = _member(sources, package + 'NativeLibrary.java').decode('utf-8')
        for field, expected in (('abi', ABI), ('jni', JNI), ('options', OPTIONS)):
            _expect(re.findall(rf'\b{field} != (\d+)', loader), [str(expected)], f'Java source {field} probe')
    if desktop_floors() not in text or f'Android API {ANDROID_API}' not in text:
        raise ValueError('Java process floors differ from native products')
    families = [name for row in text.splitlines() if row.startswith('| `') for name in re.findall(r'`([A-Z_0-9]+)`', row)]
    _expect(sorted(families), sorted(SYMBOLOGY_NAMES), 'Java guide family list')
    for variant in ('all', 'linux', 'macos', 'windows', 'android'):
        root = java / variant
        keys = SCOPES['desktop' if variant == 'all' else variant]
        with ZipFile(root / f'barry-{variant}.jar') as archive:
            _java_runtime(archive, keys, manifest)
            for path in ('META-INF/LICENSE', 'META-INF/barry/notices/index.json', 'META-INF/barry/notices/README.md'):
                if archive.getinfo(path).file_size == 0:
                    raise ValueError(f'{archive.filename}: missing notice {path}')
        guide = _guide(root, version, java, apple=variant in ('all', 'macos'),
                       required=_JNI if variant == 'android' else ())
        if f'<version>{version}</version>' not in guide or any(f'`{key}`' not in guide for key in keys):
            raise ValueError(f'{root}: Java variant version or target mismatch')
        if variant == 'android' and f'minSdk {ANDROID_API};' not in guide:
            raise ValueError('Android JAR floor mismatch')
    android = dist / 'android'
    guide = _guide(android, version, android, required=_JNI)
    if f'Android API {ANDROID_API}+' not in guide or f'minSdk {ANDROID_API};' not in guide:
        raise ValueError('Android floor mismatch')
    with ZipFile(android / f'barry-{version}.aar') as aar:
        if _member(aar, 'prefab/modules/barry/include/barry.h') != header:
            raise ValueError('Android Prefab C ABI header differs')
        for abi in ('arm64-v8a', 'x86_64'):
            metadata = _member(aar, f'prefab/modules/barry/libs/android.{abi}/abi.json')
            _fields(json.loads(metadata, object_pairs_hook=proof._unique_object), {'abi': abi, 'api': int(ANDROID_API)}, 'Prefab')
        with ZipFile(BytesIO(_member(aar, 'classes.jar'))) as jar:
            _java_runtime(jar, SCOPES['android'], manifest)


def _browser(directory, version):
    from raw_protocol import SYMBOLOGY_IDS

    package = _json(directory / 'package.json')
    _fields(package, {'name': NPM_PACKAGE, 'version': version}, directory)
    _fields(package['barry'], {'workerProtocolVersion': _worker(), 'optionsContractVersion': OPTIONS,
                                'supportedSymbologies': MASK}, directory)
    for name in ('index.mjs', 'index.d.ts', 'worker-entry.mjs', 'worker-client.mjs', 'thread-pool.mjs', 'rayon-helper.mjs'):
        path = directory / name
        text = path.read_text(encoding='utf-8')
        for field, expected in ((r'(?:workerProtocol|protocol)Version', _worker()), ('optionsContractVersion', OPTIONS)):
            values = re.findall(rf'\bconst {field}\s*[:=]\s*(\d+);', text)
            _expect(values, [str(expected)], f'{path} {field}')
        if name == 'index.d.ts':
            declared = text.partition('export type Symbology =')[2].partition(';')[0]
            _expect(sorted(re.findall(r"'([A-Z0-9_]+)'", declared)), sorted(SYMBOLOGY_IDS.values()), 'TypeScript families')
        if name in ('thread-pool.mjs', 'rayon-helper.mjs'):
            _expect(re.findall(r'const supportedSymbologies = (0x[0-9a-f]+);', text), [hex(MASK)], f'{name} mask')
    selection = (directory / 'symbology-selection.mjs').read_text(encoding='utf-8')
    bits = re.findall(r"\['([A-Z0-9_]+)', (0x[0-9a-f]+)\]", selection)
    _expect(sorted((name, int(bit, 16)) for name, bit in bits),
            sorted((name, 1 << (code - 1)) for code, name in SYMBOLOGY_IDS.items()), 'browser family bits')
    _expect(re.findall(r'const supportedSymbologyMask = (0x[0-9a-f]+);', selection), [hex(MASK)], 'browser mask')


def _python(directory, version):
    from package_python import WHEEL_TAGS, wheel_filenames
    from raw_protocol import SYMBOLOGY_IDS

    guide = _guide(directory, version, directory, apple=True, required=_C)
    if desktop_floors() not in guide or f'barry-scanner=={version}' not in guide:
        raise ValueError('Python version or installation floor mismatch')
    info = f'{PYTHON_ARCHIVE_STEM}-{version}.dist-info'
    for key, filename in wheel_filenames(version).items():
        with ZipFile(directory / filename) as wheel:
            metadata = _member(wheel, f'{info}/METADATA')
            headers = BytesHeaderParser().parsebytes(metadata)
            for field, value in (('Name', PYTHON_DISTRIBUTION), ('Version', version), ('Requires-Python', '>=3.12')):
                _expect(headers.get_all(field), [value], f'{filename} {field}')
            description = metadata.decode('utf-8')
            _pins(description, version, filename)
            _claims(description, filename)
            tag = BytesHeaderParser().parsebytes(_member(wheel, f'{info}/WHEEL')).get_all('Tag')
            _expect(tag, [f'py3-none-{WHEEL_TAGS[key]}'], f'{filename} wheel tag')
            binding = _member(wheel, 'barry/native.py').decode('utf-8')
            for name, value in (('_ABI_VERSION', ABI), ('_OPTIONS_CONTRACT_VERSION', OPTIONS)):
                _expect(re.findall(rf'^{name} = (\d+)$', binding, re.MULTILINE), [str(value)], f'{filename} {name}')
            names = _member(wheel, 'barry/__init__.py').decode('utf-8').partition('_SYMBOLOGY_IDS:')[2].partition('}')[0]
            ids = [(int(code), name) for name, code in re.findall(r'"(\w+)": (\d+)', names)]
            _expect(sorted(ids), sorted(SYMBOLOGY_IDS.items()), f'{filename} family IDs')


def _flutter(directory, version, header):
    from product_versions import verify_flutter

    verify_flutter(directory, version)
    text = _guide(directory, version, directory, authored=True)
    if 'apple' not in text.lower() or 'blocked' not in text.lower():
        raise ValueError('Flutter Apple redistribution hold is missing')
    spec = (directory / 'pubspec.yaml').read_text(encoding='utf-8')
    hook = (directory / 'hook/build.dart').read_text(encoding='utf-8')
    sdk, flutter = re.findall(r"^  (?:sdk|flutter): '([^']+)'$", spec, re.MULTILINE)
    ios, = re.findall(r'target\.iOS\.deploymentVersion\.major < (\d+)', hook)
    if (f'Dart {sdk}' not in text or f'Flutter {flutter.removeprefix(">=")}+' not in text
            or f'iOS {ios}+' not in text or f'API {ANDROID_API}+' not in text
            or f'target.android.targetNdkApi < {ANDROID_API}' not in hook):
        raise ValueError('Flutter guide disagrees with SDK or deployment floors')
    changelog = (directory / 'CHANGELOG.md').read_text(encoding='utf-8')
    first = next((line for line in changelog.splitlines() if line.startswith('## ')), '')
    if first not in (f'## {version}', '## Current release (see pubspec.yaml)'):
        raise ValueError('stale Flutter changelog')
    if (directory / 'native/barry.h').read_bytes() != header:
        raise ValueError('Flutter C ABI header differs')
    binding = (directory / 'lib/src/native_backend.dart').read_text(encoding='utf-8')
    for pattern, expected in ((r'abi != (\d+)', ABI), (r'options != (\d+)', OPTIONS),
                              (r'const _supportedFamilies = (0x[0-9a-f]+);', hex(MASK))):
        _expect(re.findall(pattern, binding), [str(expected)], 'Flutter runtime probe')
    web, = (directory / 'assets/barry').iterdir()
    _browser(web, version)


def verify(dist: Path, version: str) -> None:
    """Reject disagreement before either SDK export or installation; requires full raw custody."""
    from native_tools import DESKTOP_PLATFORMS
    from raw_protocol import PROTOCOL_VERSION, SYMBOLOGY_NAMES

    version = validate_version(version)
    dist = dist.resolve()
    try:
        publication = _json(dist / 'publication.json')
        _expect(publication['library_version'], version, 'publication version')
        generation = proof.selected_generation([dist.parent / name for name in publication['proofs']], dist.parent)
        facts = {**_NATIVE, 'protocol_version': PROTOCOL_VERSION, 'worker_protocol': _worker()}
        for target in ('rust', 'python', 'java', 'android', 'wasm', 'wasm-threads', 'flutter'):
            receipt = _json(generation / target / 'build.json')
            _fields(receipt, {'target': target, 'library_version': version}, target)
            runtime = receipt['runtime']
            expected = proof.runtime_for(target)
            _fields(runtime, {key: value for key, value in facts.items() if key in expected or key in runtime}, target)
            if proof.canonical(runtime) != proof.canonical(expected):
                raise ValueError(f'{target}: selected runtime differs from deployment profile')
        _guide(dist, version, dist, apple=True)
        rust = _guide(dist / 'rust', version, dist, apple=True, required=(*_C, 'process'))
        for key in DESKTOP_PLATFORMS:
            if f"`{_TARGETS[key]['triple']}` | {_floor(key)}" not in rust:
                raise ValueError(f'Rust guide: incorrect {key} triple or floor')
        header = (_ROOT / 'bindings/c/barry.h').read_bytes()
        _header(header)
        manifest = _native_products(dist, version)
        _java_products(dist, version, manifest, header)
        _python(dist / 'python', version)
        _browser(dist / 'wasm', version)
        browser = _guide(dist / 'wasm', version, dist / 'wasm', authored=True)
        if any(f'`{name}`' not in browser for name in SYMBOLOGY_NAMES):
            raise ValueError('browser guide: missing supported family')
        _flutter(dist / 'flutter', version, header)
    except (OSError, KeyError, TypeError, BadZipFile, EOFError) as error:
        raise ValueError(f'cannot verify deployment contract under {dist}: {error}') from error
