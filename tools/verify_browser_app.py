# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Install the local browser product in a detached app and exercise its production build."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import browser_runtime
from release_version import NPM_PACKAGE

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / 'tools/browser/node_modules'


def digest(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def inventory(directory: Path) -> dict[str, str]:
    files = {}
    for member in directory.rglob('*'):
        if member.is_symlink():
            raise ValueError(f'unexpected symlink in deployed package: {member}')
        if not member.is_dir():
            files[member.relative_to(directory).as_posix()] = digest(member)
    if not files:
        raise ValueError(f'empty package: {directory}')
    return files


def compare(expected: dict[str, str], directory: Path) -> None:
    actual = inventory(directory)
    if expected != actual:
        raise ValueError(f'{directory} differs from product: missing={sorted(expected.keys() - actual.keys())}, '
                         f'extra={sorted(actual.keys() - expected.keys())}, '
                         f'changed={sorted(k for k in actual.keys() & expected.keys() if actual[k] != expected[k])}')


def make_frames(work: Path) -> tuple[list[float], Path]:
    # Independent symbol writers, not scanner observations.
    sys.path.insert(0, str(ROOT / 'tests'))
    from fixtures import hanxin_app_witnesses, render
    image, corners = render('4006381333931', ppm=3, size=(640, 480), center=(236, 176))
    with image:
        image.save(work / 'ean.png')
        pixels = image.tobytes()
    (work / 'ean.gray').write_bytes(pixels)
    # I420, studio-range luma, neutral chroma. Chromium loops the Y4M file.
    y = pixels.translate(bytes(round(16 + x * 219 / 255) for x in range(256)))
    frame = b'FRAME\n' + y + bytes([128]) * (640 * 480 // 2)
    with (work / 'ean.y4m').open('wb') as out:
        out.write(b'YUV4MPEG2 W640 H480 F30:1 Ip A1:1 C420jpeg\n')
        for _ in range(6):
            out.write(frame)
    hanxin = work / 'hanxin.png'
    for _, image, _ in hanxin_app_witnesses('hanxin-opaque-binary'):
        with image:
            image.save(hanxin)
    if not hanxin.is_file():
        raise ValueError('missing independent Han Xin byte-only witness')
    return corners, hanxin


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--product', required=True, type=Path)
    parser.add_argument('--engines', default='chromium,firefox,webkit')
    args = parser.parse_args()
    engines = args.engines.split(',')
    if len(set(engines)) != len(engines) or set(engines) - browser_runtime.ENGINES.keys():
        parser.error('expected unique comma-separated engines: chromium,firefox,webkit')
    recipes = [browser_runtime.browser_recipe(engine) for engine in engines]
    product = args.product.resolve(strict=True)
    meta = json.loads((product / 'package.json').read_bytes())
    if (meta['name'], meta['barry']['workerProtocolVersion'], meta['barry']['optionsContractVersion'],
            meta['barry']['supportedSymbologies']) != (NPM_PACKAGE, 13, 6, 0xfee70):
        raise ValueError(f'expected delivered {NPM_PACKAGE} worker13/options6 thirteen-family package')
    expected = inventory(product)
    node = recipes[0]['node']
    env = os.environ.copy()
    for name in list(env):
        if (name.startswith(('PW_', 'PWTEST_', 'PLAYWRIGHT_', 'DYLD_', 'NPM_CONFIG_', 'npm_config_')) or
                name in {'NODE_OPTIONS', 'NODE_PATH', 'LD_PRELOAD', 'LD_LIBRARY_PATH', 'PWDEBUG', 'BROWSER'}):
            del env[name]
    env['PATH'] = os.pathsep.join([str(TOOLS / '.bin'), str(Path(node).parent), env['PATH']])
    env['PLAYWRIGHT_BROWSERS_PATH'] = str(browser_runtime.BROWSERS)
    with tempfile.TemporaryDirectory(prefix='barry-browser-app-') as tmp:
        work = Path(tmp).resolve()
        if work.is_relative_to(ROOT.parent):
            raise ValueError('set TMPDIR outside the checkout for detached installation')
        env.update(npm_config_cache=str(work / 'npm-cache'), npm_config_userconfig=os.devnull,
                   npm_config_offline='true', npm_config_update_notifier='false')
        pkg = work / 'pkg'
        pkg.mkdir()
        app = work / 'app'
        shutil.copytree(ROOT / 'examples/browser/production', app,
                        ignore=shutil.ignore_patterns('node_modules', 'dist', '*.tsbuildinfo'))
        npm = shutil.which('npm', path=env['PATH'])
        if not npm:
            raise ValueError('npm required for offline pack/install')
        subprocess.run([npm, 'pack', '--offline', '--ignore-scripts', '--pack-destination', pkg],
                       cwd=product, env=env, check=True)
        tgz, = pkg.glob('*.tgz')
        subprocess.run([npm, 'install', '--offline', '--ignore-scripts', '--no-audit', '--no-fund', '--no-save', tgz],
                       cwd=app, env=env, check=True)
        compare(expected, app / 'node_modules' / NPM_PACKAGE)
        subprocess.run([node, 'build.mjs', '--tarball', tgz], cwd=app, env=env, check=True)
        detached = ROOT / 'tests/fixtures/detached/browser'
        for filename in ('consumer.mts', 'options.mjs'):
            shutil.copyfile(detached / filename, app / filename)
        subprocess.run([TOOLS / '.bin/tsc', '--ignoreConfig', '--strict', '--exactOptionalPropertyTypes',
                        '--noEmit', '--module', 'NodeNext', '--moduleResolution',
                        'NodeNext', '--target', 'ES2022', '--lib', 'ES2022,DOM', 'consumer.mts'],
                       cwd=app, env=env, check=True)
        subprocess.run([node, 'options.mjs'], cwd=app, env=env, check=True)
        key = f"{meta['version']}-{digest(tgz)}"
        vendor = f'vendor/barry/{key}'
        dist = app / 'dist'
        compare(expected, dist / vendor)
        corners, hanxin = make_frames(work)
        facts = {'package': meta['name'], 'version': meta['version'], 'tarballSha256': digest(tgz),
                 'membersCompared': len(expected), 'vendor': vendor}
        print(json.dumps(facts), flush=True)
        for recipe in recipes:
            cfg = {'engine': recipe['engine'], 'version': recipe['version'], 'revision': recipe['revision'],
                   'executable': str(recipe['executable']), 'dist': str(dist), 'vendor': vendor,
                   'png': str(work / 'ean.png'), 'gray': str(work / 'ean.gray'), 'y4m': str(work / 'ean.y4m'),
                   'corners': corners, 'hanxin': str(hanxin)}
            subprocess.run([node, ROOT / 'tests/browser_app_smoke.mjs', json.dumps(cfg)],
                           cwd=work, env=env, check=True, timeout=600)


if __name__ == '__main__':
    main()
