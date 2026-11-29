// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:async';
import 'dart:js_interop';
import 'dart:js_interop_unsafe';

import 'package:web/web.dart' as web;

/// Negotiates autofocus without owning or stopping the capture track.
/// The feed disposes this helper on release, including track end and page hide.
final class WebTrackAutofocus {
  WebTrackAutofocus(this._track);

  static const _continuous = 'continuous';
  static const _singleShot = 'single-shot';

  final web.MediaStreamTrack _track;
  bool _started = false;
  bool _disposed = false;
  Timer? _timer;

  bool get _active =>
      !_disposed && !web.document.hidden && _track.readyState == 'live';

  Future<void> start() async {
    if (_started || !_active) return;
    _started = true;
    if (_currentMode() == _continuous) return;

    var supportsContinuous = false;
    var supportsSingleShot = false;
    try {
      if (!_track['getCapabilities'].isA<JSFunction>() ||
          !_track['applyConstraints'].isA<JSFunction>()) {
        return;
      }
      final modes = _track.getCapabilities()['focusMode'];
      if (!modes.isA<JSArray>()) return;
      for (final mode in (modes as JSArray<JSString>).toDart) {
        final value = mode.toDart;
        supportsContinuous |= value == _continuous;
        supportsSingleShot |= value == _singleShot;
      }
    } catch (_) {
      // An unreadable capability is not evidence of focus support.
      return;
    }

    if (supportsContinuous && _active) {
      try {
        await _applyFocus(_continuous);
        if (!_active) return;
        final mode = _currentMode();
        if (mode == null || mode == _continuous) return;
      } catch (_) {
        // Only an advertised single-shot mode can substitute for continuous.
      }
    }
    if (supportsSingleShot) await _refocus();
  }

  String? _currentMode() {
    try {
      if (!_track['getSettings'].isA<JSFunction>()) return null;
      final mode = _track.getSettings()['focusMode'];
      return mode.isA<JSString>() ? (mode as JSString).toDart : null;
    } catch (_) {
      // Missing readback does not invalidate a successful constraint request.
      return null;
    }
  }

  Future<JSAny?> _applyFocus(String mode) => _track.applyConstraints(
    web.MediaTrackConstraints(
      focusMode: web.ConstrainDOMStringParameters(exact: mode.toJS),
    ),
  ).toDart;

  Future<void> _refocus() async {
    _timer = null;
    if (!_active) return;
    try {
      await _applyFocus(_singleShot);
    } catch (_) {
      return;
    }
    if (!_active) return;
    _timer = Timer(const Duration(seconds: 3), () => unawaited(_refocus()));
  }

  void dispose() {
    _disposed = true;
    _timer?.cancel();
    _timer = null;
  }
}
