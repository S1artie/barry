# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Compatibility checks for an explicitly selected Flutter SDK."""
from __future__ import annotations

import re

MIN_FLUTTER = '3.50.0'
MIN_DART = '3.14.0'
SDK_FIELDS = ('frameworkVersion', 'frameworkRevision', 'engineRevision', 'dartSdkVersion', 'channel')
_VERSION = re.compile(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)'
                      r'(-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?')
_DART_BUILD = re.compile(r'[0-9]+\.[0-9]+\.[0-9]+ \(build ([^()]+)\)')


def _version(value):
    match = _VERSION.fullmatch(value) if isinstance(value, str) else None
    if match is None:
        raise ValueError(f'Unrecognized SDK version: {value!r}.')
    return tuple(map(int, match.groups()[:3])), match[4] is None


def require_supported_sdk(metadata):
    """Require the Flutter floor and the Dart range shared by the package manifests."""
    flutter = metadata.get('frameworkVersion', metadata.get('flutterVersion'))
    dart = metadata.get('dartSdkVersion')
    # The SDK may render a prerelease as e.g. "3.15.0 (build 3.15.0-118.1.beta)".
    build = _DART_BUILD.fullmatch(dart) if isinstance(dart, str) else None
    dart_version = _version(build[1] if build else dart)
    if _version(flutter) < _version(MIN_FLUTTER) or not _version(MIN_DART) <= dart_version < ((4, 0, 0), False):
        raise ValueError(f'Use Flutter {MIN_FLUTTER} or later with Dart >= {MIN_DART} and < 4.0.0; '
                         f'found Flutter {flutter}, Dart {dart}.')
