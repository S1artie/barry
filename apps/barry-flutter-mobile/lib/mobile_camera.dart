// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:async';
import 'dart:io';

import 'package:barry/barry.dart';
import 'package:barry_flutter_common/barry_flutter_common.dart';
import 'package:camera/camera.dart';
import 'package:flutter/services.dart';
import 'package:flutter/widgets.dart';

/// The scanner decides which frames to keep. `onFrame` is called synchronously
/// so the buffer is copied from the plugin only after `canAdmit` succeeds.
typedef CameraCallbacks = ({
  bool Function() isCurrent,
  bool Function() canAdmit,
  void Function(GrayFrame Function(), int, DateTime) onFrame,
  void Function() onOrientation,
  void Function(Object) onCaptureError,
  void Function(String?) onControlStatus,
});

typedef OpenMobileCamera = Future<MobileCamera?> Function(CameraCallbacks);

abstract interface class MobileCamera {
  Widget get preview;
  Size get orientedPreviewSize;
  bool get focusPointSupported;
  void focusAt(Offset point);
  void resetFocus();
  Future<void> setTorch(bool enabled);
  Future<void> close();
}

final class NoRearCamera implements Exception {
  const NoRearCamera();
}

final class TorchFailure implements Exception {
  const TorchFailure(this.message, {required this.unsupported});

  final String message;
  final bool unsupported;
}

Future<MobileCamera?> openRearCamera(CameraCallbacks callbacks) async {
  final cameras = await availableCameras();
  if (!callbacks.isCurrent()) return null;
  final rear = cameras.where((camera) => camera.lensDirection == CameraLensDirection.back);
  if (rear.isEmpty) throw const NoRearCamera();

  final isIos = Platform.isIOS;
  final controller = CameraController(
    rear.first,
    ResolutionPreset.medium,
    enableAudio: false,
    imageFormatGroup: isIos ? ImageFormatGroup.bgra8888 : ImageFormatGroup.yuv420,
  );
  final adapter = _PluginCamera(controller, callbacks, isIos: isIos);
  try {
    await controller.initialize();
    if (callbacks.isCurrent()) {
      await controller.startImageStream(adapter.receiveFrame);
      if (controller.value.errorDescription case final error?) {
        throw CameraException('CameraStreamFailure', error);
      }
      if (callbacks.isCurrent()) return adapter;
    }
  } catch (_) {
    try {
      await adapter.close();
    } catch (cleanupError) {
      callbacks.onCaptureError(cleanupError);
    }
    rethrow;
  }
  await adapter.close();
  return null;
}

/// Accept only the pinned camera plugins' full-frame formats, not a cropped
/// preview or a still photo. Keep the plane view offset and minimal last row.
GrayFrame grayFromCameraPlane(
  Uint8List bytes, {
  required bool isIos,
  required ImageFormatGroup format,
  required int planeCount,
  required int width,
  required int height,
  required int rowStride,
  required int? pixelStride,
}) {
  if (isIos && format == ImageFormatGroup.bgra8888 && planeCount == 1 &&
      (pixelStride == null || pixelStride == 4)) {
    return grayFromBgra(bytes, width: width, height: height, rowStride: rowStride);
  }
  if (!isIos && format == ImageFormatGroup.yuv420 && planeCount == 3 && pixelStride != null) {
    return grayFromY(
      bytes,
      width: width,
      height: height,
      rowStride: rowStride,
      pixelStride: pixelStride,
    );
  }
  throw FormatException('Unexpected camera buffer: ${format.name}, $planeCount plane(s).');
}

/// A rear CameraX analysis buffer is in sensor coordinates. AVFoundation's
/// plugin rotates its video output connection itself, including stream pixels.
/// This transform is only for displaying that buffer and its own result.
int rearFrameQuarterTurns({
  required bool isIos,
  required int sensorOrientation,
  required DeviceOrientation deviceOrientation,
}) {
  if (isIos) return 0;
  final displayDegrees = switch (deviceOrientation) {
    DeviceOrientation.portraitUp => 0,
    DeviceOrientation.landscapeLeft => 90,
    DeviceOrientation.portraitDown => 180,
    DeviceOrientation.landscapeRight => 270,
  };
  return ((sensorOrientation - displayDegrees) % 360) ~/ 90;
}

/// Both pinned plugins accept display-oriented normalized focus coordinates.
/// Map the tap into the same centered cover crop used by the live preview;
/// this mapping is unrelated to Barry's analysis corner coordinates.
Offset previewFocusPoint(Offset tap, Size viewport, Size orientedPreview) {
  final sizes = applyBoxFit(BoxFit.cover, orientedPreview, viewport);
  final source = Alignment.center.inscribe(sizes.source, Offset.zero & orientedPreview);
  final destination = Alignment.center.inscribe(sizes.destination, Offset.zero & viewport);
  final x = source.left + (tap.dx - destination.left) * source.width / destination.width;
  final y = source.top + (tap.dy - destination.top) * source.height / destination.height;
  return Offset(
    (x / orientedPreview.width).clamp(0.0, 1.0).toDouble(),
    (y / orientedPreview.height).clamp(0.0, 1.0).toDouble(),
  );
}

String cameraErrorMessage(Object error) => switch (error) {
  CameraException(:final code, :final description) => description ?? code,
  _ => '$error',
};

final class _PluginCamera implements MobileCamera {
  _PluginCamera(this._controller, this._callbacks, {required this._isIos})
    : _orientation = _controller.value.deviceOrientation {
    _controller.addListener(_cameraChanged);
  }

  final CameraController _controller;
  final CameraCallbacks _callbacks;
  final bool _isIos;
  DeviceOrientation _orientation;
  bool _closed = false;
  String? _reportedCameraError;

  Future<void> _focusQueue = Future<void>.value();
  int _focusRevision = 0;
  bool _focusInFlight = false;
  Timer? _focusTimer;

  Future<void>? _torchWork;
  String? _torchError;
  bool _torchOn = false;

  @override
  Widget get preview => CameraPreview(_controller);

  @override
  Size get orientedPreviewSize {
    final size = _controller.value.previewSize!;
    return switch (_orientation) {
      DeviceOrientation.landscapeLeft || DeviceOrientation.landscapeRight => size,
      _ => Size(size.height, size.width),
    };
  }

  @override
  bool get focusPointSupported => _controller.value.focusPointSupported;

  void receiveFrame(CameraImage image) {
    if (_closed || !_callbacks.canAdmit()) return;
    final turns = rearFrameQuarterTurns(
      isIos: _isIos,
      sensorOrientation: _controller.description.sensorOrientation,
      deviceOrientation: _orientation,
    );
    _callbacks.onFrame(() {
      if (image.planes.isEmpty) throw const FormatException('Camera frame has no planes.');
      final plane = image.planes.first;
      return grayFromCameraPlane(
        plane.bytes,
        isIos: _isIos,
        format: image.format.group,
        planeCount: image.planes.length,
        width: image.width,
        height: image.height,
        rowStride: plane.bytesPerRow,
        pixelStride: plane.bytesPerPixel,
      );
    }, turns, DateTime.now());
  }

  void _cameraChanged() {
    if (_closed) return;
    final value = _controller.value;
    if (_orientation != value.deviceOrientation) {
      _orientation = value.deviceOrientation;
      _callbacks.onOrientation();
    }
    final error = value.errorDescription;
    if (error == null || error == _reportedCameraError) return;
    _reportedCameraError = error;
    final lower = error.toLowerCase();
    // CameraX reports enableTorch failures as events rather than throwing from
    // setFlashMode. A controller forwards its first event via CameraValue.
    if (_torchWork != null && (!_focusInFlight || lower.contains('torch') || lower.contains('flash'))) {
      _torchError = error;
    } else if (_focusInFlight || lower.contains('focus') || lower.contains('metering')) {
      _callbacks.onControlStatus('Tap focus is unavailable: $error');
    } else {
      _callbacks.onCaptureError(error);
    }
  }

  @override
  void focusAt(Offset point) {
    if (_closed || !focusPointSupported) return;
    _focusTimer?.cancel();
    _queueFocus(point);
    _focusTimer = Timer(const Duration(seconds: 5), resetFocus);
  }

  @override
  void resetFocus() {
    // No reset commands on startup/rotation if there has been no tap.
    if (_closed || _focusTimer == null) return;
    _focusTimer!.cancel();
    _focusTimer = null;
    _queueFocus(null);
  }

  void _queueFocus(Offset? point) {
    final revision = ++_focusRevision;
    _focusQueue = _focusQueue.then((_) async {
      if (_closed || revision != _focusRevision) return;
      _focusInFlight = true;
      try {
        await _controller.setFocusPoint(point);
        if (point == null && !_closed && revision == _focusRevision &&
            _controller.value.focusMode != FocusMode.auto) {
          await _controller.setFocusMode(FocusMode.auto);
        }
        if (!_closed && revision == _focusRevision) _callbacks.onControlStatus(null);
      } catch (error) {
        if (!_closed && revision == _focusRevision) {
          _callbacks.onControlStatus('Tap focus is unavailable: ${cameraErrorMessage(error)}');
        }
      } finally {
        _focusInFlight = false;
      }
    });
  }

  @override
  Future<void> setTorch(bool enabled) {
    final work = _setTorch(enabled);
    _torchWork = work;
    return work.whenComplete(() => _torchWork = null);
  }

  Future<void> _setTorch(bool enabled) async {
    _torchError = null;
    String? failure;
    try {
      await _controller.setFlashMode(enabled ? FlashMode.torch : FlashMode.off);
      failure = _torchError;
    } catch (error) {
      failure = cameraErrorMessage(error);
    }
    if (failure == null) {
      _torchOn = enabled;
      return;
    }
    final lower = failure.toLowerCase();
    throw TorchFailure(
      failure,
      unsupported: enabled && (lower.contains('not support') ||
          lower.contains('no flash') || lower.contains('no torch') ||
          lower.contains('flash unit') || lower.contains('flash_unit')),
    );
  }

  @override
  Future<void> close() async {
    if (_closed) return;
    _closed = true;
    _focusTimer?.cancel();
    _controller.removeListener(_cameraChanged);
    try {
      await _torchWork;
    } on TorchFailure {
      // Disposal also releases the torch if the explicit change failed.
    }
    try {
      if (_torchOn) await _controller.setFlashMode(FlashMode.off);
    } finally {
      try {
        if (_controller.value.isStreamingImages) await _controller.stopImageStream();
      } finally {
        await _controller.dispose();
      }
    }
  }
}
