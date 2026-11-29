// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:async';
import 'dart:io';

import 'package:barry_flutter_common/barry_flutter_common.dart';
import 'package:camera/camera.dart';
import 'package:camera_desktop/camera_desktop.dart';
import 'package:flutter/widgets.dart';

import 'capture_types.dart';

Future<List<CameraDevice>> cameraDevices() async => [
  for (final camera in await availableCameras())
    CameraDevice(camera.name, camera.name),
];

Future<CameraFeed> openCamera(
  String? deviceId, {
  required CameraFrameCallback onFrame,
  required void Function(Object) onError,
}) async {
  final devices = await availableCameras();
  if (devices.isEmpty) throw StateError('No camera is available.');
  final description = deviceId == null
      ? devices.first
      : devices.firstWhere(
          (camera) => camera.name == deviceId,
          orElse: () => throw StateError('Camera disconnected. Refresh devices.'),
        );
  final controller = CameraController(
    description,
    ResolutionPreset.medium,
    enableAudio: false,
    imageFormatGroup: ImageFormatGroup.bgra8888,
  );
  final feed = _DesktopCameraFeed(controller, onFrame, onError);
  try {
    await feed.start();
    return feed;
  } catch (error) {
    try {
      await feed.close();
    } catch (releaseError) {
      throw StateError('$error — could not release the camera: $releaseError');
    }
    rethrow;
  }
}

// The desktop extension uses the native method channel and the controller's
// registered camera ID. Its legacy mirrorPreview option does not change frames.
final _mirrorControls = CameraDesktopPlugin();

final class _DesktopCameraFeed implements CameraFeed {
  _DesktopCameraFeed(this._controller, this._onFrame, this._onError);

  final CameraController _controller;
  final CameraFrameCallback _onFrame;
  final void Function(Object) _onError;
  bool _closed = false;
  Future<void>? _closing;

  Future<void> start() async {
    await _controller.initialize();
    if (Platform.isMacOS || Platform.isLinux) {
      await _mirrorControls.setMirror(_controller.cameraId, false);
    }
    // On Windows the plugin mirrors only its texture, never these BGRA pixels.
    final error = _controller.value.errorDescription;
    if (error != null) throw CameraException('capture', error);
    _controller.addListener(_checkError);

    // The desktop plugin starts its native stream asynchronously in onListen;
    // startImageStream does not itself await that native request. Keep those
    // asynchronous plugin errors in the capture error path as well.
    final started = Completer<void>();
    final offer = Zone.current.bindUnaryCallback<void, CameraImage>(_offer);
    runZonedGuarded(() {
      unawaited(_controller.startImageStream(offer).then<void>(
        (_) => started.complete(),
        onError: started.completeError,
      ));
    }, (error, stack) {
      if (started.isCompleted) {
        _fail(error);
      } else {
        started.completeError(error, stack);
      }
    });
    await started.future;
  }

  void _checkError() {
    final error = _controller.value.errorDescription;
    if (error != null) _fail(CameraException('capture', error));
  }

  void _offer(CameraImage image) {
    if (_closed) return;
    try {
      _onFrame(() {
        if (image.format.group != ImageFormatGroup.bgra8888 ||
            image.planes.length != 1) {
          throw const FormatException('Expected one BGRA camera plane.');
        }
        final plane = image.planes.single;
        return grayFromBgra(
          plane.bytes,
          width: image.width,
          height: image.height,
          rowStride: plane.bytesPerRow,
        );
      });
    } catch (error) {
      _fail(error);
    }
  }

  void _fail(Object error) {
    if (_closed) return;
    unawaited(close().then(
      (_) => _onError(error),
      onError: (Object releaseError) => _onError(
        StateError('$error — could not release the camera: $releaseError'),
      ),
    ));
  }

  @override
  Widget get preview => _closed
      ? const SizedBox.shrink()
      : Center(
          child: AspectRatio(
            aspectRatio: _controller.value.aspectRatio,
            child: _controller.buildPreview(),
          ),
        );

  @override
  Future<void> close() {
    final closing = _closing;
    if (closing != null) return closing;
    _closed = true;
    _controller.removeListener(_checkError);
    // A controller error can be reported during ChangeNotifier dispatch.
    return _closing = Future<void>.microtask(_release);
  }

  Future<void> _release() async {
    try {
      if (_controller.value.isStreamingImages) {
        await _controller.stopImageStream();
      }
    } finally {
      await _controller.dispose();
    }
  }
}
