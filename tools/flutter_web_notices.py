# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Read published Barry web notices and bind Flutter's separate font/renderer inputs."""
from __future__ import annotations

import gzip
import re

from flutter_notice_pack import confined_file, confined_name, facts, file_fact, read_json

BARRY_GROUP = {
    'LICENSE': 'barry', 'LICENSE-Code128': 'zxing', 'NOTICE-Code128': 'zxing',
    'NOTICE-LinearFormats': 'zxing', 'NOTICE-MaxiCode': 'zint', 'NOTICE-PDF417': 'zint',
    'NOTICE-DotCode': 'zint', 'NOTICE-HanXin': 'hanxin',
}
ICONS = 'fonts/MaterialIcons-Regular.otf'
ROBOTO = 'fonts/fallback/Roboto-Regular.ttf'
MATERIAL_FONTS = 'bin/cache/artifacts/material_fonts/'
RENDERER = 'bin/cache/flutter_web_sdk/canvaskit/'
SKIA_REVISION = '0e5d8d1be81b22f5529a41cf4810dd89b63527ba'
SKIA = {'sha256': '5f787c1dee3c56547f09ccc2906ab5f5293c4d8dd6c8654e573216c38e908dbd', 'size': 1507}
SKIA_OPENING = b'Copyright (c) 2011 Google Inc. All rights reserved.'
ICON_ORIGIN = {
    'sha256': 'd9865b671a09d683d13a863089d8825e0f61a37696ce5d7d448bc8023aa62453',
    'size': 1645184,
}
ICON_GRANT = {
    'sha256': 'be698262aecd042c0de6f886cc0af622f8def446462026992cc530275d8a9e74',
    'size': 18531,
}


def web_notices(package, groups, render_rust_html):
    manifests = list(package.glob('assets/barry/*/NOTICE-MANIFEST.json'))
    if len(manifests) != 1:
        raise ValueError('Expected exactly one Barry web NOTICE-MANIFEST.json')
    relative = manifests[0].relative_to(package).as_posix()
    manifest = confined_file(package, relative)
    if not re.fullmatch(r'[0-9a-f]{64}', manifest.parent.name):
        raise ValueError('Invalid Barry web package identity')
    record = read_json(manifest)
    if record.get('schemaVersion') != 1 or not isinstance(record.get('files'), list):
        raise ValueError('Malformed Barry web notice manifest')
    members = {}
    first_asset = {}
    for entry in record['files']:
        name = entry['destination']
        if (not confined_name(name) or name in members or not isinstance(entry['sha256'], str)
                or not re.fullmatch(r'[0-9a-f]{64}', entry['sha256'])):
            raise ValueError(f'Duplicate or malformed Barry web notice: {name!r}')
        path = confined_file(manifest.parent, name)
        data = path.read_bytes()
        source = facts(data)
        if source['sha256'] != entry['sha256'] or entry.get('size', len(data)) != len(data):
            raise ValueError(f'Changed Barry web notice: {name}')
        component = 'runtime'
        if name.startswith('notices/barry/'):
            component = BARRY_GROUP.get(name.removeprefix('notices/barry/'), 'runtime')
        elif name in {'LICENSE', 'LICENSE-ASSETS.json', 'THIRD-PARTY-NOTICES.md'}:
            component = 'barry'
        bundled = 'packages/barry/' + path.relative_to(package).as_posix()
        html = name.startswith('notices/rust/') and name.endswith('/COPYRIGHT-library.html')
        if html:
            display = render_rust_html(data)
            groups[component].add(name.removeprefix('notices/'), display)
            members[name] = {'source': source, 'rendered': facts(display), 'disposition': 'rendered',
                             'original_asset': bundled}
        else:
            groups[component].add(name.removeprefix('notices/'), data, asset=bundled)
            key = (component, source['sha256'])
            display_asset = first_asset.setdefault(key, bundled)
            members[name] = {'source': source, 'disposition': 'already bundled', 'asset': bundled,
                             'display_asset': display_asset, 'exact_duplicate': display_asset != bundled}
    modes = {mode: file_fact(confined_file(manifest.parent, f'{mode}/barry_wasm_bg.wasm'))
             for mode in ('serial', 'threads')}
    rust_inventories = [name for name in members if name.endswith('/COPYRIGHT-library.html')]
    if not (any('/nightly-' in name for name in rust_inventories)
            and any('/nightly-' not in name for name in rust_inventories)):
        raise ValueError('Barry web notices must include stable and nightly Rust inventories')
    return {'manifest': file_fact(manifest), 'modes': modes, 'members': members}


def sdk_notices(notices, sdk, *, web):
    if sdk is None:
        notices.gaps.add('Flutter SDK not identified. The app retains the Flutter aggregate, but '
                         'additional SDK, font and renderer origins were not verified during IDE staging.')
        return {}
    source = {}
    for key in ('LICENSE', 'PATENT_GRANT'):
        path = confined_file(sdk, key)
        notices.file(f'Flutter SDK · {key}', path)
        source[key] = file_fact(path)

    icons = confined_file(sdk, MATERIAL_FONTS + 'MaterialIcons-Regular.otf')
    grant = confined_file(sdk, MATERIAL_FONTS + 'MaterialIcons_LICENSE.txt')
    icon_input, icon_grant = file_fact(icons), file_fact(grant)
    if icon_input != ICON_ORIGIN or icon_grant != ICON_GRANT:
        notices.gaps.add('Material Icons: the selected SDK font or grant differs from the reviewed pair. '
                         'The selected SDK grant is included; coverage of the changed pair has not been reviewed.')
    notices.file('Material Icons · Flutter SDK material_fonts/MaterialIcons_LICENSE.txt', grant)
    fonts = {ICONS: {'family': 'MaterialIcons', 'origin': MATERIAL_FONTS + icons.name,
                     'input': icon_input, 'grant': icon_grant}}
    renderer = {}
    skia = {}
    if web:
        roboto_path = 'engine/src/flutter/txt/third_party/fonts/Roboto-Regular.ttf'
        roboto = confined_file(sdk, roboto_path)
        roboto_grant = confined_file(sdk, MATERIAL_FONTS + 'Roboto_LICENSE.txt')
        cache_roboto = confined_file(sdk, MATERIAL_FONTS + 'Roboto-Regular.ttf')
        if file_fact(roboto) != file_fact(cache_roboto):
            raise ValueError('Flutter web Roboto fallback differs from its publisher grant origin')
        # Check the exact selected SDK grant in the raw aggregate, without duplicating it.
        roboto_license = roboto_grant.read_bytes()
        fonts[ROBOTO] = {'family': 'Roboto', 'origin': roboto_path, 'input': file_fact(roboto),
                         'grant': facts(roboto_license), 'grant_prefix': roboto_license[:64].hex()}
        deps = confined_file(sdk, 'DEPS').read_text(encoding='utf-8')
        revision = re.search(r"""(?m)^\s*['"]skia_revision['"]:\s*['"]([0-9a-f]{40})['"]""", deps)
        if revision is None:
            raise ValueError('Cannot identify the selected Flutter SDK’s Skia revision')
        skia = {'revision': revision[1]}
        if revision[1] == SKIA_REVISION:
            skia['reviewed_grant'] = SKIA
        else:
            notices.gaps.add(f'Web renderers: Skia {revision[1]} has not been reviewed. '
                             'The selected SDK’s unmodified notice aggregate is retained.')
        renderer = {path.relative_to(sdk / RENDERER).as_posix(): file_fact(
            confined_file(sdk, path.relative_to(sdk).as_posix()))
                    for path in sorted((sdk / RENDERER).rglob('*')) if path.suffix in {'.js', '.wasm', '.symbols'}}
        if not {'canvaskit.js', 'canvaskit.wasm', 'skwasm.js', 'skwasm.wasm'} <= renderer.keys():
            raise ValueError('Incomplete selected Flutter web renderer cache')
        notices.gaps.add('Web renderers: the Flutter notice aggregate does not independently '
                         'prove coverage for every renderer dependency.')
    return {'sdk_grants': source, 'fonts': fonts, 'renderer_inputs': renderer, 'skia': skia}


def _contains_grant(data, first_bytes, expected):
    start = -1
    while (start := data.find(first_bytes, start + 1)) != -1:
        if facts(data[start:start + expected['size']]) == expected:
            return True
    return False


def verify_sdk_product(read, font_manifest, raw, sdk_audit, *, web_site=None):
    """Check the shipped aggregate unmodified and the actual font/renderer membership."""
    uncompressed = raw if web_site is not None else gzip.decompress(raw)
    text = uncompressed.decode('utf-8')
    if not text.strip():
        raise ValueError('Empty Flutter SDK notice aggregate')
    actual_fonts = {}
    font_origins = sdk_audit['fonts']
    for family in font_manifest:
        for entry in family['fonts']:
            key = entry['asset']
            if key in actual_fonts or not confined_name(key):
                raise ValueError(f'Duplicate or unconfined Flutter font: {key}')
            if key not in font_origins or font_origins[key]['family'] != family['family']:
                raise ValueError(f'Unreviewed font in Flutter product: {family["family"]} · {key}')
            data = read(key)
            info = {'asset': facts(data), 'publisher': font_origins[key]}
            if key == ICONS:
                if not data.startswith(b'OTTO'):
                    raise ValueError('Invalid bundled Material Icons font')
                info['tree_shaken'] = info['asset'] != font_origins[key]['input']
            elif key == ROBOTO:
                if info['asset'] != font_origins[key]['input']:
                    raise ValueError('Changed bundled Roboto fallback font')
                if not _contains_grant(uncompressed, bytes.fromhex(font_origins[key]['grant_prefix']),
                                       font_origins[key]['grant']):
                    raise ValueError('Flutter aggregate is missing the full Roboto grant')
                info['grant_location'] = 'NOTICES'
            actual_fonts[key] = info
    if actual_fonts.keys() != font_origins.keys():
        raise ValueError('Flutter product font membership differs from the selected SDK inputs')
    renderer = {}
    if web_site is not None:
        prefix = web_site / 'canvaskit'
        for path in sorted(prefix.rglob('*')):
            if path.is_dir():
                continue
            name = path.relative_to(prefix).as_posix()
            fact = file_fact(confined_file(prefix, name))
            if sdk_audit['renderer_inputs'].get(name) != fact:
                raise ValueError(f'Changed or unreviewed bundled renderer: {name}')
            renderer[name] = fact
        if renderer != sdk_audit['renderer_inputs']:
            raise ValueError('Bundled Flutter renderer inventory differs from the selected SDK')
        selection = sdk_audit['skia']
        skia = {'revision': selection['revision']}
        if 'reviewed_grant' in selection:
            grant = selection['reviewed_grant']
            if not _contains_grant(uncompressed, SKIA_OPENING, grant):
                raise ValueError('Flutter aggregate is missing the full reviewed Skia grant')
            skia.update(grant, grant_location='NOTICES')
        else:
            skia['grant_status'] = 'unreviewed'
    return {'aggregate': facts(raw), 'decoded_aggregate': facts(uncompressed), 'fonts': actual_fonts,
            'renderer': renderer, **({'skia': skia} if renderer else {})}
