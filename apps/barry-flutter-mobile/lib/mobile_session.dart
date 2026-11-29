// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:async';
import 'dart:io';
import 'dart:math';

import 'package:barry/barry.dart';
import 'package:barry_flutter_common/barry_flutter_common.dart';
import 'package:camera/camera.dart' show CameraException;
import 'package:flutter/services.dart';
import 'package:flutter/widgets.dart';

import 'mobile_camera.dart';
import 'mobile_settings.dart';

typedef MobileScan = Future<DecodingResult> Function(GrayFrame frame, {required ScanOptions options});
typedef MobileReader = ({MobileScan scan, Future<void> Function() close});
typedef OpenMobileReader = Future<MobileReader> Function(int participants);

Future<MobileReader> _openBarryReader(int participants) async {
  // One reusable public owner for this session/participant limit, never one
  // owner per frame. The session drains it before opening a replacement.
  final scanner = await BarryScanner.open(maxParticipants: participants);
  return (
    scan: (frame, {required options}) => scanner.scanGray(frame, options: options),
    close: scanner.close,
  );
}

enum CameraProblem {
  denied('Camera access denied', 'Allow camera access in system settings, then return here and tap Retry camera.'),
  restricted('Camera access restricted', 'Device or parental restrictions may block the camera. History and Settings are still available.'),
  missing('Rear camera unavailable', 'This device does not report a rear camera.'),
  failed('Camera could not start or keep streaming', 'Check that the camera is available and not in use, then retry.');

  const CameraProblem(this.title, this.guidance);
  final String title, guidance;
}

typedef ScanEvidence = ({
  LocalizationStop stop,
  double elapsedMs,
  double localizationMs,
  ExecutionInfo execution,
});

final class HistoryEntry {
  const HistoryEntry({
    required this.identity,
    required this.barcode,
    required this.firstSeen,
    required this.lastSeen,
    required this.frames,
    required this.frameWidth,
    required this.frameHeight,
    required this.frameStride,
    required this.settings,
    required this.scan,
  });

  final String identity;
  final Barcode barcode;
  final DateTime firstSeen, lastSeen;
  final int frames, frameWidth, frameHeight, frameStride;
  final MobileSettings settings;
  final ScanEvidence scan;
}

typedef HeldFrame = ({GrayFrame frame, int quarterTurns, List<Barcode> barcodes});
typedef ScanBanner = ({List<Barcode> barcodes, int remaining});

/// Route-independent settings and history. Capture is foreground/route-owned;
/// the async Barry owner is reused across route visits, until explicitly replaced.
final class MobileSession extends ChangeNotifier {
  MobileSession({
    this._openCamera = openRearCamera,
    this._openReader = _openBarryReader,
    this._store = const MobileSettingsStore(),
    this._haptic = HapticFeedback.lightImpact,
    Duration Function()? monotonicNow,
    int? deviceCpus,
    bool? isIos,
  }) : _now = monotonicNow ?? _elapsedClock(),
       _isIos = isIos ?? Platform.isIOS,
       deviceCpus = deviceCpus ?? Platform.numberOfProcessors {
    unawaited(_loadSettings());
  }

  static Duration Function() _elapsedClock() {
    final timer = Stopwatch()..start();
    return () => timer.elapsed;
  }

  final OpenMobileCamera _openCamera;
  final OpenMobileReader _openReader;
  final MobileSettingsStore _store;
  final Future<void> Function() _haptic;
  final Duration Function() _now;
  final bool _isIos;
  final int deviceCpus;

  MobileSettings _settings = MobileSettings();
  MobileSettings get settings => _settings;
  bool _settingsReady = false;
  bool get settingsReady => _settingsReady;
  String? _settingsError;
  String? get settingsError => _settingsError;
  Future<void> _settingsWrite = Future<void>.value();

  bool _disposed = false;
  bool _routeVisible = false;
  bool _foreground = false;
  bool _visitedBackground = false;
  int _analysisRevision = 0;
  bool _busy = false;

  MobileCamera? _camera;
  MobileCamera? get camera => _camera;
  bool _cameraWanted = false;
  int _cameraRevision = 0;
  Future<void> _cameraWork = Future<void>.value();
  CameraProblem? _cameraProblem;
  CameraProblem? get cameraProblem => _cameraProblem;
  String? _captureError;
  String? get captureError => _captureError;
  String? _controlStatus;
  String? get controlStatus => _controlStatus;
  bool _torchOn = false;
  bool get torchOn => _torchOn;
  bool _torchSupported = true;
  bool get showTorch => _camera != null && _torchSupported;
  bool _torchBusy = false;
  bool get torchBusy => _torchBusy;

  MobileReader? _reader;
  int? _readerTarget;
  int _readerRevision = 0;
  Future<void> _readerWork = Future<void>.value();
  String? _recognitionError;
  String? get recognitionError => _recognitionError;
  bool get readerReady => _reader != null;
  LocalizationStop? _lastStop;
  LocalizationStop? get lastStop => _lastStop;

  final _history = <String, HistoryEntry>{};
  int get historyCount => _history.length;
  List<HistoryEntry> get history => _history.values.toList()
    ..sort((a, b) => b.lastSeen.compareTo(a.lastSeen));

  // Only identities in the latest nonempty set are retained here; an empty
  // frame does not affect suppression, but a departure from that set does.
  final _notified = <String, Duration>{};
  HeldFrame? _hold;
  HeldFrame? get hold => _hold;
  ScanBanner? _banner;
  ScanBanner? get banner => _banner;
  Duration? _lastHold;
  Timer? _holdTimer, _bannerTimer;

  Future<void> _loadSettings() async {
    try {
      final saved = await _store.load(deviceCpus);
      if (_disposed) return;
      _settings = saved;
    } catch (_) {
      if (_disposed) return;
      _settingsError = 'Saved scanner settings could not be read. Using defaults.';
    }
    _settingsReady = true;
    _ensureReader();
    notifyListeners();
  }

  void applySettings(MobileSettings settings) {
    if (_disposed || !_settingsReady || identical(_settings, settings)) return;
    final participantsChanged = _settings.participants != settings.participants;
    _settings = settings;
    _invalidateAnalysis();
    if (participantsChanged) {
      _recognitionError = null;
      _requestReader(_camera != null ? settings.participants : null);
    }
    _settingsWrite = _settingsWrite.then((_) async {
      String? failure;
      try {
        await _store.save(settings);
      } catch (_) {
        failure = 'The device did not save these settings.';
      }
      if (!_disposed && identical(_settings, settings) && _settingsError != failure) {
        _settingsError = failure;
        notifyListeners();
      }
    });
    notifyListeners();
  }

  void setScannerVisible(bool visible) {
    if (_disposed || _routeVisible == visible) return;
    _routeVisible = visible;
    _reconcileCamera();
  }

  void setLifecycle(AppLifecycleState state) {
    if (_disposed) return;
    if (state == AppLifecycleState.paused || state == AppLifecycleState.hidden) {
      _visitedBackground = true;
    }
    _foreground = state == AppLifecycleState.resumed;
    if (_foreground && _visitedBackground) {
      _visitedBackground = false;
      // iOS will not re-prompt on denied permission. On Android the camera
      // plugin has no check-only permission API: a denial waits for Retry.
      if (_isIos && (_cameraProblem == CameraProblem.denied ||
          _cameraProblem == CameraProblem.restricted)) {
        _cameraProblem = null;
        _captureError = null;
      }
    }
    _reconcileCamera();
  }

  void retryCamera() {
    if (_disposed || !_routeVisible || !_foreground || _cameraProblem == null) return;
    _cameraProblem = null;
    _captureError = null;
    _reconcileCamera();
  }

  void retryRecognition() {
    if (_disposed || _camera == null || _recognitionError == null) return;
    _invalidateAnalysis();
    _recognitionError = null;
    _requestReader(_settings.participants, force: true);
    notifyListeners();
  }

  bool _currentCamera(int revision) =>
      !_disposed && _cameraWanted && revision == _cameraRevision;

  void _reconcileCamera() {
    final want = !_disposed && _routeVisible && _foreground && _cameraProblem == null;
    if (_cameraWanted == want) return;
    _cameraWanted = want;
    final revision = ++_cameraRevision;
    if (!want) {
      _invalidateAnalysis();
      // Detach immediately while stop/dispose drains. No live preview from a
      // closing texture and no late camera or scanner callback has authority.
      final old = _camera;
      _camera = null;
      _torchOn = false;
      _torchSupported = true;
      _torchBusy = false;
      _controlStatus = null;
      if (_cameraProblem == null) _captureError = null;
      if (old != null) {
        _cameraWork = _cameraWork.then((_) => _closeCamera(old));
      }
    } else {
      _cameraWork = _cameraWork.then((_) => _startCamera(revision));
    }
    if (!_disposed) notifyListeners();
  }

  Future<void> _startCamera(int revision) async {
    if (!_currentCamera(revision)) return;
    try {
      final camera = await _openCamera((
        isCurrent: () => _currentCamera(revision),
        canAdmit: () => _currentCamera(revision) && _canAdmit,
        onFrame: (read, turns, captured) {
          if (_currentCamera(revision) && _canAdmit) {
            unawaited(_scan(read, turns, captured));
          }
        },
        onOrientation: () {
          if (_currentCamera(revision)) presentationChanged();
        },
        onCaptureError: (error) {
          if (_currentCamera(revision) && _camera != null) {
            _failCamera(CameraProblem.failed, error);
          }
        },
        onControlStatus: (message) {
          if (_currentCamera(revision) && _controlStatus != message) {
            _controlStatus = message;
            notifyListeners();
          }
        },
      ));
      if (camera == null) return;
      if (!_currentCamera(revision)) {
        await _closeCamera(camera);
        return;
      }
      _camera = camera;
      _ensureReader();
      notifyListeners();
    } catch (error) {
      if (_disposed) return;
      final CameraProblem problem = switch (error) {
        NoRearCamera() => CameraProblem.missing,
        CameraException(code: 'CameraAccessDenied' || 'CameraAccessDeniedWithoutPrompt') => CameraProblem.denied,
        CameraException(code: 'CameraAccessRestricted') => CameraProblem.restricted,
        _ => CameraProblem.failed,
      };
      if (_currentCamera(revision)) {
        _failCamera(problem, error);
      } else if (problem == CameraProblem.denied || problem == CameraProblem.restricted) {
        // An OS permission sheet can briefly take the app inactive. Remember
        // the response before any queued foreground reopen can prompt again.
        _failCamera(problem, error);
      }
    }
  }

  void _failCamera(CameraProblem problem, Object error) {
    _cameraProblem = problem;
    _captureError = problem == CameraProblem.failed ? cameraErrorMessage(error) : null;
    if (_cameraWanted) {
      _reconcileCamera();
    } else {
      notifyListeners();
    }
  }

  Future<void> _closeCamera(MobileCamera camera) async {
    try {
      await camera.close();
    } catch (error) {
      FlutterError.reportError(FlutterErrorDetails(exception: error, library: 'Barry camera release'));
    }
  }

  void presentationChanged() {
    if (_disposed) return;
    _invalidateAnalysis();
    _camera?.resetFocus();
    notifyListeners();
  }

  void tapFocus(Offset tap, Size viewport) {
    final camera = _camera;
    if (camera == null || _hold != null || !camera.focusPointSupported) return;
    final source = camera.orientedPreviewSize;
    if (viewport.isEmpty || source.isEmpty) return;
    camera.focusAt(previewFocusPoint(tap, viewport, source));
  }

  Future<void> toggleTorch() async {
    final camera = _camera;
    if (camera == null || !_torchSupported || _torchBusy) return;
    final revision = _cameraRevision;
    final enable = !_torchOn;
    _torchBusy = true;
    notifyListeners();
    try {
      await camera.setTorch(enable);
      if (_currentCamera(revision)) {
        _torchOn = enable;
        _controlStatus = null;
      }
    } catch (error) {
      if (_currentCamera(revision)) {
        if (error is TorchFailure) {
          if (error.unsupported) _torchSupported = false;
          _controlStatus = 'Torch unavailable: ${error.message}';
        } else {
          _controlStatus = 'Torch unavailable: ${cameraErrorMessage(error)}';
        }
      }
    } finally {
      if (_currentCamera(revision)) {
        _torchBusy = false;
        notifyListeners();
      }
    }
  }

  void _ensureReader() {
    if (_settingsReady && _camera != null && _recognitionError == null) {
      _requestReader(_settings.participants);
    }
  }

  void _requestReader(int? participants, {bool force = false}) {
    if (!force && _readerTarget == participants) return;
    _readerTarget = participants;
    final revision = ++_readerRevision;
    final old = _reader;
    _reader = null;
    _readerWork = _readerWork.then((_) async {
      try {
        if (old != null) await old.close();
        if (_disposed || revision != _readerRevision || participants == null) return;
        final opened = await _openReader(participants);
        if (_disposed || revision != _readerRevision) {
          await opened.close();
          return;
        }
        _reader = opened;
        notifyListeners();
      } catch (error) {
        if (!_disposed && revision == _readerRevision) {
          _recognitionError = 'Could not open Barry: $error';
          notifyListeners();
        }
      }
    });
  }

  bool get _canAdmit => _camera != null && _reader != null && !_busy &&
      _recognitionError == null && _settings.formats.enabled.isNotEmpty;

  Future<void> _scan(GrayFrame Function() read, int quarterTurns, DateTime captured) async {
    _busy = true;
    final revision = _analysisRevision;
    final settings = _settings;
    final reader = _reader!;
    try {
      final GrayFrame frame;
      try {
        // `read` validates and copies only the admitted pixel window/stride.
        // The scanner and a possible snapshot use these same immutable pixels.
        frame = read();
      } catch (error) {
        final message = 'Camera frame rejected: $error';
        if (_captureError != message) {
          _captureError = message;
          notifyListeners();
        }
        return;
      }
      if (_captureError != null) {
        _captureError = null;
        notifyListeners();
      }
      // This finite budget is for the actual Barry operation, not a UI timer.
      final result = await reader.scan(frame, options: settings.scanOptions);
      if (_disposed || revision != _analysisRevision) return;
      final statusChanged = result.stopReason != _lastStop;
      _lastStop = result.stopReason;
      if (result.barcodes.isNotEmpty) {
        _accept(result, frame, quarterTurns, captured, settings);
        notifyListeners();
      } else if (statusChanged) {
        notifyListeners();
      }
    } catch (error) {
      if (!_disposed && revision == _analysisRevision) {
        _recognitionError = 'Recognition failed: $error';
        notifyListeners();
      }
    } finally {
      _busy = false;
    }
  }

  void _accept(DecodingResult result, GrayFrame frame, int turns, DateTime captured, MobileSettings settings) {
    final perFrame = <String, Barcode>{};
    for (final barcode in result.barcodes) {
      perFrame.putIfAbsent(barcodeIdentity(barcode), () => barcode);
    }
    final scan = (
      stop: result.stopReason,
      elapsedMs: result.elapsedMs,
      localizationMs: result.localizationMs,
      execution: result.execution,
    );
    final now = _now();
    _notified.removeWhere((key, _) => !perFrame.containsKey(key));
    final eligible = <Barcode>[];
    var eligibleCount = 0;
    for (final MapEntry(:key, :value) in perFrame.entries) {
      final previous = _history[key];
      _history[key] = HistoryEntry(
        identity: key,
        barcode: value,
        firstSeen: previous?.firstSeen ?? captured,
        lastSeen: captured,
        frames: (previous?.frames ?? 0) + 1,
        frameWidth: frame.width,
        frameHeight: frame.height,
        frameStride: frame.stride,
        settings: settings,
        scan: scan,
      );
      final last = _notified[key];
      if (last == null || now - last >= const Duration(seconds: 3)) {
        _notified[key] = now;
        eligibleCount++;
        if (eligible.length < 3) eligible.add(value);
      }
    }
    if (_lastHold == null || now - _lastHold! >= const Duration(seconds: 1)) {
      _lastHold = now;
      // Do not deduplicate geometry: identical payloads can have separate poses.
      _hold = (frame: frame, quarterTurns: turns, barcodes: result.barcodes);
      _holdTimer?.cancel();
      _holdTimer = Timer(const Duration(milliseconds: 250), () {
        _hold = null;
        notifyListeners();
      });
    }
    if (eligibleCount != 0) {
      _banner = (barcodes: eligible, remaining: max(0, eligibleCount - eligible.length));
      _bannerTimer?.cancel();
      _bannerTimer = Timer(const Duration(seconds: 2), () {
        _banner = null;
        notifyListeners();
      });
      if (settings.haptics) unawaited(_impact());
    }
  }

  Future<void> _impact() async {
    try {
      await _haptic();
    } on PlatformException {
      // Optional feedback does not change recognition or history.
    } on MissingPluginException {
      // Some hosts, e.g. widget-test runners, have no hardware feedback.
    }
  }

  void _invalidateAnalysis() {
    ++_analysisRevision;
    _lastStop = null;
    _holdTimer?.cancel();
    _hold = null;
    _bannerTimer?.cancel();
    _banner = null;
  }

  /// Called by the history screen only after explicit user confirmation.
  void clearHistory() {
    if (_disposed) return;
    _invalidateAnalysis();
    _history.clear();
    _notified.clear();
    notifyListeners();
  }

  /// Finishes after asynchronous stop/dispose and the Barry owner drain.
  Future<void> get released async {
    await Future.wait([_cameraWork, _readerWork, _settingsWrite]);
  }

  @override
  void dispose() {
    _disposed = true;
    _invalidateAnalysis();
    _reconcileCamera();
    _requestReader(null);
    super.dispose();
  }
}
