// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:async';
import 'dart:js_interop';
import 'dart:js_interop_unsafe';
import 'dart:typed_data';

import 'package:barry/barry.dart';
import 'package:barry_flutter_common/barry_flutter_common.dart';
import 'package:flutter/widgets.dart';
import 'package:web/web.dart' as web;

import 'capture_types.dart';
import 'web_track_autofocus.dart';

web.MediaDevices _mediaDevices() {
  if (!web.window.isSecureContext) {
    throw UnsupportedError('Camera access requires HTTPS or a loopback URL.');
  }
  final media = web.window.navigator['mediaDevices'];
  if (media == null) {
    throw UnsupportedError('This browser does not expose camera access.');
  }
  return media as web.MediaDevices;
}

Future<List<CameraDevice>> cameraDevices() async {
  final media = _mediaDevices();
  final devices = (await media.enumerateDevices().toDart).toDart;
  return [
    for (final device in devices)
      if (device.kind == 'videoinput' && device.deviceId.isNotEmpty)
        CameraDevice(
          device.deviceId,
          device.label.isEmpty ? 'Camera' : device.label,
        ),
  ];
}

Future<CameraFeed> openCamera(
  String? deviceId, {
  required CameraFrameCallback onFrame,
  required void Function(Object) onError,
}) async {
  final media = _mediaDevices();
  final feed = _WebCameraFeed(onFrame, onError);
  try {
    await feed.start(media, deviceId);
    return feed;
  } catch (error) {
    await feed.close();
    if (error.isA<web.DOMException>()) {
      final reason = error as web.DOMException;
      throw StateError(switch (reason.name) {
        'NotAllowedError' || 'SecurityError' =>
          'Camera access denied. Check this site’s camera permission and retry.',
        'NotFoundError' || 'OverconstrainedError' =>
          'Camera unavailable. Refresh devices and try another camera.',
        'NotReadableError' => 'Camera is busy or unreadable. Check the device.',
        _ => 'Could not start camera: ${reason.name}: ${reason.message}',
      });
    }
    rethrow;
  }
}

final class _WebCameraFeed implements CameraFeed {
  _WebCameraFeed(this._onFrame, this._onError);

  final CameraFrameCallback _onFrame;
  final void Function(Object) _onError;
  final _video = web.HTMLVideoElement()
    ..muted = true
    ..defaultMuted = true
    ..playsInline = true
    ..setAttribute('aria-label', 'Live camera preview')
    ..style.width = '100%'
    ..style.height = '100%'
    ..style.objectFit = 'contain'
    ..style.pointerEvents = 'none';
  final _canvas = web.HTMLCanvasElement();
  late final _context = _canvas.getContext(
    '2d',
    web.CanvasRenderingContext2DSettings(
      alpha: false,
      willReadFrequently: true,
    ),
  ) as web.CanvasRenderingContext2D?;

  var _tracks = <web.MediaStreamTrack>[];
  WebTrackAutofocus? _autofocus;
  bool _closed = false;
  int? _frameHandle;
  late final _frameCallback = _offer.toJS;
  late final _readCurrentFrame = _read;
  late final _ended = ((web.Event event) {
    _fail(StateError('Camera stream ended. Check the device and restart.'));
  }).toJS;
  late final _hidden = ((web.Event event) {
    if (event.type == 'pagehide' || web.document.hidden) {
      _fail(StateError('Camera stopped while the page was hidden.'));
    }
  }).toJS;

  @override
  late final Widget preview = HtmlElementView.fromTagName(
    key: ObjectKey(this),
    tagName: 'div',
    onElementCreated: (element) {
      if (!_closed) {
        final container = element as web.HTMLDivElement;
        container.style.pointerEvents = 'none';
        container.appendChild(_video);
      }
    },
  );

  Future<void> start(web.MediaDevices media, String? deviceId) async {
    if (!_video.has('requestVideoFrameCallback') ||
        !_video.has('cancelVideoFrameCallback')) {
      throw UnsupportedError('This browser does not support live video frame callbacks.');
    }
    if (web.document.hidden) {
      throw StateError('Switch to this page before starting the camera.');
    }
    web.window.addEventListener('pagehide', _hidden);
    web.document.addEventListener('visibilitychange', _hidden);

    final JSAny video = deviceId == null
        ? true.toJS
        : web.MediaTrackConstraints(
            deviceId: web.ConstrainDOMStringParameters(exact: deviceId.toJS),
          );
    final stream = await media.getUserMedia(
      web.MediaStreamConstraints(video: video, audio: false.toJS),
    ).toDart;
    final tracks = stream.getTracks().toDart;
    if (_closed) {
      // The page can become hidden while the permission prompt is pending.
      for (final track in tracks) {
        track.stop();
      }
      throw StateError('Camera stopped while it was opening.');
    }
    _tracks = tracks;
    web.MediaStreamTrack? videoTrack;
    for (final track in tracks) {
      track.addEventListener('ended', _ended);
      if (videoTrack == null && track.kind == 'video' && track.readyState == 'live') {
        videoTrack = track;
      }
    }
    if (videoTrack == null) {
      throw StateError('No live video track is available.');
    }
    _video.addEventListener('error', _ended);
    _video.srcObject = stream;
    await _video.play().toDart;
    if (_closed) throw StateError('Camera stopped while it was opening.');
    _frameHandle = _video.requestVideoFrameCallback(_frameCallback);
    final autofocus = WebTrackAutofocus(videoTrack);
    _autofocus = autofocus;
    unawaited(autofocus.start());
  }

  void _offer(double time, JSAny? metadata) {
    _frameHandle = null;
    if (_closed) return;
    try {
      // A discarded frame never reaches drawImage or a canvas readback.
      _onFrame(_readCurrentFrame);
      if (!_closed) {
        _frameHandle = _video.requestVideoFrameCallback(_frameCallback);
      }
    } catch (error) {
      _fail(error);
    }
  }

  GrayFrame _read() {
    final width = _video.videoWidth;
    final height = _video.videoHeight;
    final context = _context;
    if (context == null || width < 1 || height < 1) {
      throw StateError('Camera frame is unavailable.');
    }
    if (_canvas.width != width) _canvas.width = width;
    if (_canvas.height != height) _canvas.height = height;
    context.drawImage(_video, 0, 0);
    final pixels = context.getImageData(0, 0, width, height).data.toDart;
    return grayFromRgba(
      Uint8List.sublistView(pixels),
      width: width,
      height: height,
      rowStride: width * 4,
    );
  }

  void _fail(Object error) {
    if (_closed) return;
    _release();
    _onError(error);
  }

  @override
  Future<void> close() async => _release();

  void _release() {
    if (_closed) return;
    _closed = true;
    _autofocus?.dispose();
    _autofocus = null;
    final handle = _frameHandle;
    if (handle != null) _video.cancelVideoFrameCallback(handle);
    _frameHandle = null;
    web.window.removeEventListener('pagehide', _hidden);
    web.document.removeEventListener('visibilitychange', _hidden);
    _video.removeEventListener('error', _ended);
    _video.pause();
    _video.srcObject = null;
    _video.remove();
    for (final track in _tracks) {
      track.removeEventListener('ended', _ended);
      track.stop();
    }
    _tracks = [];
    _canvas.width = 1;
    _canvas.height = 1;
  }
}
