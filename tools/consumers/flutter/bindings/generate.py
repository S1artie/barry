# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Regenerate both checked Flutter bindings on macOS with Xcode and LLVM 23.

Usage: python3 project/tools/consumers/flutter/bindings/generate.py --llvm /opt/homebrew/opt/llvm@23
Select Dart 3.14 or later from the installed Flutter SDK with --dart or PATH.
"""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[3]
PUBSPEC = '''name: barry_bindings
environment:
  sdk: ">=3.14.0 <4.0.0"
dependencies:
  ffigen: 23.0.0
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--llvm', required=True, type=Path, help='LLVM 23 installation prefix')
    parser.add_argument('--dart', type=Path, help='Dart executable; defaults to dart on PATH')
    parser.add_argument('--offline', action='store_true', help='use the existing pub cache only')
    args = parser.parse_args()
    executable = args.dart or shutil.which('dart')
    if executable is None:
        parser.error('Dart not found; pass --dart or put the selected Flutter SDK on PATH')
    dart = str(Path(executable).resolve(strict=True))
    llvm = args.llvm.resolve(strict=True)
    libclang = llvm / 'lib/libclang.dylib'
    clang = llvm / 'bin/clang'
    resource_dir = subprocess.check_output([clang, '-print-resource-dir'], text=True).strip()
    sdk = subprocess.check_output(['xcrun', '--sdk', 'macosx', '--show-sdk-path'], text=True).strip()
    env = {**os.environ, 'DART_SUPPRESS_ANALYTICS': 'true', 'PUB_HOSTED_URL': 'https://pub.dev'}
    with tempfile.TemporaryDirectory(prefix='barry-ffigen-') as directory:
        scratch = Path(directory)
        (scratch / 'pubspec.yaml').write_text(PUBSPEC, encoding='utf-8')
        shutil.copyfile(HERE / 'generator.lock', scratch / 'pubspec.lock')
        shutil.copyfile(HERE / 'generate.dart', scratch / 'generate.dart')
        get = [dart, 'pub', 'get', '--enforce-lockfile']
        if args.offline:
            get.append('--offline')
        subprocess.run(get, cwd=scratch, env=env, check=True)
        subprocess.run([dart, 'run', 'generate.dart', str(PROJECT), str(libclang), resource_dir, sdk],
                       cwd=scratch, env=env, check=True)


if __name__ == '__main__':
    main()
