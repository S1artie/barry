// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

@TestOn('browser')
library;

import 'dart:js_interop';
import 'dart:js_interop_unsafe';

import 'package:barry_flutter_gui/web_track_autofocus.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:web/web.dart' as web;

@JS('Object.keys')
external JSArray<JSString> _keys(JSObject object);

final class _FocusRequest {
  _FocusRequest(this.receiver, this.constraints) {
    promise = JSPromise<JSAny?>(((JSFunction resolve, JSFunction reject) {
      _resolve = resolve;
      _reject = reject;
    }).toJS);
  }

  final JSObject receiver;
  final JSObject constraints;
  late final JSPromise<JSAny?> promise;
  late final JSFunction _resolve;
  late final JSFunction _reject;

  void succeed() {
    _resolve.callAsFunction();
  }

  void reject() {
    _reject.callAsFunction(null, 'focus rejected'.toJS);
  }
}

final class _JsTrack {
  _JsTrack({
    List<String>? modes,
    bool hasCapabilities = true,
    bool hasApply = true,
    bool hasSettings = true,
    this.mode,
  }) {
    _object['readyState'] = 'live'.toJS;
    _object['stop'] = (() {
      stops++;
      end();
    }).toJS;
    if (hasCapabilities) {
      _object['getCapabilities'] = (() {
        capabilityReads++;
        final capabilities = web.MediaTrackCapabilities();
        if (modes != null) {
          capabilities.focusMode = [for (final value in modes) value.toJS].toJS;
        }
        return capabilities;
      }).toJS;
    }
    if (hasSettings) {
      _object['getSettings'] = (() {
        final settings = web.MediaTrackSettings();
        final current = mode;
        if (current != null) settings.focusMode = current;
        return settings;
      }).toJS;
    }
    if (hasApply) {
      _object['applyConstraints'] = ((JSObject receiver, JSObject constraints) {
        final request = _FocusRequest(receiver, constraints);
        requests.add(request);
        return request.promise;
      }).toJSCaptureThis;
    }
  }

  final _object = JSObject();
  final requests = <_FocusRequest>[];
  String? mode;
  int capabilityReads = 0;
  int stops = 0;

  web.MediaStreamTrack get track => _object as web.MediaStreamTrack;

  void end() {
    _object['readyState'] = 'ended'.toJS;
  }

  void expectRequests(List<String> modes) {
    expect(requests, hasLength(modes.length));
    for (var i = 0; i < modes.length; i++) {
      final request = requests[i];
      expect(request.receiver, same(_object));
      expect(_keys(request.constraints).toDart.map((key) => key.toDart), [
        'focusMode',
      ]);
      final mode = request.constraints['focusMode'] as JSObject;
      expect(_keys(mode).toDart.map((key) => key.toDart), ['exact']);
      expect((mode['exact'] as JSString).toDart, modes[i]);
    }
    expect(stops, 0);
  }
}

Future<void> _flushBrowserPromises(WidgetTester tester) async {
  // JavaScript promise jobs need a real turn; Dart timers stay on the widget clock.
  await tester.runAsync(() => Future<void>.delayed(Duration.zero));
  await tester.pump();
}

void main() {
  testWidgets('continuous wins over single-shot on the selected track', (
    tester,
  ) async {
    final selected = _JsTrack(modes: ['single-shot', 'continuous'], mode: 'manual');
    final focus = WebTrackAutofocus(selected.track);
    final started = focus.start();
    await focus.start(); // A second start cannot overlap the pending request.
    selected.expectRequests(['continuous']);
    selected.mode = 'continuous';
    selected.requests.single.succeed();
    await _flushBrowserPromises(tester);
    await started;
    await tester.pump(const Duration(seconds: 12));
    selected.expectRequests(['continuous']);
  });

  testWidgets('already-continuous leaves the track alone', (tester) async {
    final selected = _JsTrack(modes: ['single-shot'], mode: 'continuous');
    await WebTrackAutofocus(selected.track).start();
    await tester.pump(const Duration(seconds: 12));
    selected.expectRequests([]);
    expect(selected.capabilityReads, 0);
  });

  testWidgets('no request without advertised, configurable autofocus', (
    tester,
  ) async {
    final tracks = [
      _JsTrack(hasCapabilities: false),
      _JsTrack(modes: ['continuous', 'single-shot'], hasApply: false),
      _JsTrack(),
      _JsTrack(modes: []),
      _JsTrack(modes: ['manual', 'none']),
    ];
    for (final selected in tracks) {
      await WebTrackAutofocus(selected.track).start();
    }
    await tester.pump(const Duration(seconds: 12));
    for (final selected in tracks) {
      selected.expectRequests([]);
    }
  });

  testWidgets('missing settings readback does not override continuous', (
    tester,
  ) async {
    for (final hasSettings in [false, true]) {
      final selected = _JsTrack(
        modes: ['continuous', 'single-shot'],
        hasSettings: hasSettings,
      );
      final started = WebTrackAutofocus(selected.track).start();
      selected.expectRequests(['continuous']);
      selected.requests.single.succeed();
      await _flushBrowserPromises(tester);
      await started;
      await tester.pump(const Duration(seconds: 12));
      selected.expectRequests(['continuous']);
    }
  });

  for (final rejectsContinuous in [false, true]) {
    final reason = rejectsContinuous ? 'rejected' : 'not reflected in settings';
    testWidgets('continuous $reason falls back to serial single-shot', (
      tester,
    ) async {
      final selected = _JsTrack(
        modes: ['continuous', 'single-shot'],
        mode: 'manual',
      );
      final started = WebTrackAutofocus(selected.track).start();
      selected.expectRequests(['continuous']);
      await tester.pump(const Duration(seconds: 9));
      selected.expectRequests(['continuous']);
      final continuous = selected.requests.single;
      if (rejectsContinuous) {
        continuous.reject();
      } else {
        continuous.succeed(); // Settings still explicitly report manual.
      }
      await _flushBrowserPromises(tester);
      selected.expectRequests(['continuous', 'single-shot']);
      await tester.pump(const Duration(seconds: 9));
      selected.expectRequests(['continuous', 'single-shot']);

      selected.requests.last.succeed();
      await _flushBrowserPromises(tester);
      await started;
      await tester.pump(const Duration(milliseconds: 2999));
      selected.expectRequests(['continuous', 'single-shot']);
      await tester.pump(const Duration(milliseconds: 1));
      selected.expectRequests(['continuous', 'single-shot', 'single-shot']);
      await tester.pump(const Duration(seconds: 9));
      selected.expectRequests(['continuous', 'single-shot', 'single-shot']);

      selected.requests.last.reject();
      await _flushBrowserPromises(tester);
      await tester.pump(const Duration(seconds: 9));
      selected.expectRequests(['continuous', 'single-shot', 'single-shot']);
    });
  }

  testWidgets('rejected continuous has no unadvertised fallback', (tester) async {
    final selected = _JsTrack(modes: ['continuous', 'manual']);
    final started = WebTrackAutofocus(selected.track).start();
    selected.requests.single.reject();
    await _flushBrowserPromises(tester);
    await started;
    await tester.pump(const Duration(seconds: 12));
    selected.expectRequests(['continuous']);
  });

  testWidgets('late completion after disposal cannot affect a new track', (
    tester,
  ) async {
    final first = _JsTrack(modes: ['single-shot']);
    final oldFocus = WebTrackAutofocus(first.track);
    final oldStart = oldFocus.start();
    first.expectRequests(['single-shot']);
    oldFocus.dispose();

    final second = _JsTrack(modes: ['continuous', 'single-shot']);
    final newFocus = WebTrackAutofocus(second.track);
    final newStart = newFocus.start();
    second.expectRequests(['continuous']);
    first.requests.single.succeed();
    await _flushBrowserPromises(tester);
    await oldStart;
    await tester.pump(const Duration(seconds: 12));
    first.expectRequests(['single-shot']);
    second.expectRequests(['continuous']);

    second.requests.single.succeed();
    await _flushBrowserPromises(tester);
    await newStart;
    newFocus.dispose();
    await tester.pump(const Duration(seconds: 12));
    first.expectRequests(['single-shot']);
    second.expectRequests(['continuous']);
  });

  testWidgets('ending the track makes pending and scheduled work inert', (
    tester,
  ) async {
    for (final endDuringRequest in [false, true]) {
      final selected = _JsTrack(modes: ['single-shot']);
      final started = WebTrackAutofocus(selected.track).start();
      selected.expectRequests(['single-shot']);
      if (endDuringRequest) selected.end();
      selected.requests.single.succeed();
      await _flushBrowserPromises(tester);
      await started;
      if (!endDuringRequest) selected.end();
      await tester.pump(const Duration(seconds: 12));
      selected.expectRequests(['single-shot']);
    }
  });

  testWidgets('dispose cancels a scheduled single-shot timer', (tester) async {
    final selected = _JsTrack(modes: ['single-shot']);
    final focus = WebTrackAutofocus(selected.track);
    final started = focus.start();
    selected.requests.single.succeed();
    await _flushBrowserPromises(tester);
    await started;
    focus.dispose();
    selected.expectRequests(['single-shot']);
    // The widget clock's end-of-test invariant also checks for pending timers.
  });
}
