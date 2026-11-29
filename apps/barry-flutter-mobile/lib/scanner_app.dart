// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'package:barry/barry.dart';
import 'package:barry_flutter_common/barry_flutter_common.dart';
import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import 'history_screen.dart';
import 'mobile_session.dart';
import 'settings_screen.dart';

class BarryMobileApp extends StatefulWidget {
  const BarryMobileApp({super.key, this.createSession = MobileSession.new});

  final MobileSession Function() createSession;

  @override
  State<BarryMobileApp> createState() => _BarryMobileAppState();
}

class _BarryMobileAppState extends State<BarryMobileApp> {
  final _routes = RouteObserver<ModalRoute<void>>();
  late final MobileSession _session;
  late final AppLifecycleListener _lifecycle;

  @override
  void initState() {
    super.initState();
    _session = widget.createSession();
    _lifecycle = AppLifecycleListener(onStateChange: _session.setLifecycle);
    _session.setLifecycle(WidgetsBinding.instance.lifecycleState ?? AppLifecycleState.resumed);
  }

  @override
  void dispose() {
    _lifecycle.dispose();
    _session.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => MaterialApp(
    title: 'Barry Barcode Scanner',
    debugShowCheckedModeBanner: false,
    theme: barryAppTheme(Brightness.light),
    darkTheme: barryAppTheme(Brightness.dark),
    navigatorObservers: [_routes],
    home: _ScannerScreen(session: _session, routes: _routes),
  );
}

class _ScannerScreen extends StatefulWidget {
  const _ScannerScreen({required this.session, required this.routes});

  final MobileSession session;
  final RouteObserver<ModalRoute<void>> routes;

  @override
  State<_ScannerScreen> createState() => _ScannerScreenState();
}

class _ScannerScreenState extends State<_ScannerScreen> with RouteAware {
  ModalRoute<void>? _route;
  Size? _size;

  MobileSession get session => widget.session;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final route = ModalRoute.of<void>(context);
    if (route != _route) {
      widget.routes.unsubscribe(this);
      _route = route;
      if (route != null) widget.routes.subscribe(this, route);
    }
    final size = MediaQuery.sizeOf(context);
    if (_size != null && _size != size) session.presentationChanged();
    _size = size;
  }

  @override
  void didPush() => session.setScannerVisible(true);
  @override
  void didPopNext() => session.setScannerVisible(true);
  @override
  void didPushNext() => session.setScannerVisible(false);
  @override
  void didPop() => session.setScannerVisible(false);

  @override
  void dispose() {
    widget.routes.unsubscribe(this);
    session.setScannerVisible(false);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: session,
    builder: (context, _) {
      final camera = session.camera;
      final hold = session.hold;
      final colors = Theme.of(context).colorScheme;
      return AnnotatedRegion<SystemUiOverlayStyle>(
        value: camera != null || colors.brightness == Brightness.dark
            ? SystemUiOverlayStyle.light
            : SystemUiOverlayStyle.dark,
        child: Scaffold(
          backgroundColor: camera == null ? colors.surface : Colors.black,
          body: LayoutBuilder(builder: (context, constraints) {
            final viewport = constraints.biggest;
            return Stack(fit: StackFit.expand, children: [
              if (camera != null)
                GestureDetector(
                  behavior: HitTestBehavior.opaque,
                  excludeFromSemantics: true,
                  onTapUp: hold == null && camera.focusPointSupported
                      ? (event) => session.tapFocus(event.localPosition, viewport)
                      : null,
                  child: ClipRect(child: FittedBox(
                    fit: BoxFit.cover,
                    child: SizedBox.fromSize(size: camera.orientedPreviewSize, child: camera.preview),
                  )),
                )
              else
                _CameraWaiting(session: session),
              if (hold != null)
                IgnorePointer(child: Semantics(
                  label: 'Analyzed camera frame with detected barcode outlines',
                  child: GrayFrameView(
                    frame: hold.frame,
                    regions: hold.barcodes,
                    quarterTurns: hold.quarterTurns,
                    fit: BoxFit.cover,
                  ),
                )),
              SafeArea(
                minimum: const EdgeInsets.all(16),
                child: Column(children: [
                  _ScannerControls(session: session),
                  const Spacer(),
                  if (camera != null)
                    ConstrainedBox(
                      constraints: BoxConstraints(maxHeight: viewport.height * 0.42),
                      child: SingleChildScrollView(child: _ScannerStatus(session: session)),
                    ),
                ]),
              ),
            ]);
          }),
        ),
      );
    },
  );
}

class _ScannerControls extends StatelessWidget {
  const _ScannerControls({required this.session});

  final MobileSession session;

  @override
  Widget build(BuildContext context) {
    final iconStyle = IconButton.styleFrom(
      minimumSize: const Size.square(48),
      backgroundColor: _cameraSurface,
      foregroundColor: Colors.white,
      disabledBackgroundColor: _cameraSurface,
      disabledForegroundColor: Colors.white70,
    );
    return Row(children: [
      Expanded(child: Align(
        alignment: AlignmentDirectional.centerStart,
        child: FilledButton.icon(
          style: FilledButton.styleFrom(
            minimumSize: const Size.square(48),
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
            backgroundColor: _cameraSurface,
            foregroundColor: Colors.white,
          ),
          icon: const Icon(Icons.history),
          label: Text('History · ${session.historyCount}', maxLines: 2, overflow: TextOverflow.ellipsis),
          onPressed: () => Navigator.of(context).push<void>(MaterialPageRoute(
            builder: (_) => HistoryScreen(session: session),
          )),
        ),
      )),
      const SizedBox(width: 8),
      if (session.showTorch) ...[
        IconButton.filled(
          style: iconStyle,
          tooltip: session.torchOn ? 'Torch on — turn off' : 'Torch off — turn on',
          isSelected: session.torchOn,
          onPressed: session.torchBusy ? null : session.toggleTorch,
          icon: const Icon(Icons.flashlight_off_outlined),
          selectedIcon: const Icon(Icons.flashlight_on),
        ),
        const SizedBox(width: 8),
      ],
      IconButton.filled(
        style: iconStyle,
        tooltip: 'Settings',
        icon: const Icon(Icons.settings_outlined),
        onPressed: () => Navigator.of(context).push<void>(MaterialPageRoute(
          builder: (_) => SettingsScreen(session: session),
        )),
      ),
    ]);
  }
}

const _cameraSurface = Color(0xff202124);

class _CameraWaiting extends StatelessWidget {
  const _CameraWaiting({required this.session});

  final MobileSession session;

  @override
  Widget build(BuildContext context) {
    final problem = session.cameraProblem;
    final theme = Theme.of(context);
    return SafeArea(
      minimum: const EdgeInsets.all(16),
      child: Padding(
        padding: const EdgeInsets.only(top: 56),
        child: Center(child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 440),
          child: SingleChildScrollView(child: Semantics(
            liveRegion: true,
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              Semantics(label: 'Barry Barcode Scanner', image: true, child: const BarryLogo(height: 88)),
              const SizedBox(height: 16),
              Text(problem?.title ?? 'Opening rear camera…', style: theme.textTheme.titleMedium,
                textAlign: TextAlign.center),
              const SizedBox(height: 8),
              Text(problem?.guidance ?? 'Camera frames are analyzed on this device and are not saved.',
                textAlign: TextAlign.center),
              if (session.captureError case final error?) ...[
                const SizedBox(height: 8),
                Text(error, textAlign: TextAlign.center),
              ],
              if (problem != null) ...[
                const SizedBox(height: 16),
                FilledButton(onPressed: session.retryCamera, child: const Text('Retry camera')),
              ],
            ]),
          )),
        )),
      ),
    );
  }
}

class _ScannerStatus extends StatelessWidget {
  const _ScannerStatus({required this.session});

  final MobileSession session;

  String get _status {
    if (!session.settingsReady) return 'Loading scanner settings…';
    if (session.settings.formats.enabled.isEmpty) return 'Scanning paused — no formats selected';
    if (!session.readerReady) return 'Opening Barry…';
    return switch (session.lastStop) {
      LocalizationStop.deadline => 'Scanning · Last frame partial: deadline',
      LocalizationStop.regionLimit => 'Scanning · Last frame partial: region limit',
      LocalizationStop.workLimit => 'Scanning · Last frame partial: work limit',
      _ => 'Scanning · Point at a barcode',
    };
  }

  @override
  Widget build(BuildContext context) {
    final banner = session.banner;
    final recognitionError = session.recognitionError;
    final messages = [recognitionError, session.captureError, session.controlStatus, session.settingsError].nonNulls;
    final colors = Theme.of(context).colorScheme;
    return Column(mainAxisSize: MainAxisSize.min, children: [
      if (banner != null) ...[
        _CameraMessage(
          background: colors.primaryContainer,
          foreground: colors.onPrimaryContainer,
          child: Semantics(
            liveRegion: true,
            label: 'Barcode detections',
            child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
              for (final barcode in banner.barcodes)
                Text('${symbologyLabel(barcode.symbology)}: ${barcodeText(barcode)}',
                  maxLines: 2, overflow: TextOverflow.ellipsis),
              if (banner.remaining > 0) Text('and ${banner.remaining} more'),
            ]),
          ),
        ),
        const SizedBox(height: 8),
      ],
      if (messages.isNotEmpty) ...[
        _CameraMessage(
          background: colors.errorContainer,
          foreground: colors.onErrorContainer,
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            for (final message in messages)
              Semantics(liveRegion: true, child: Text(message, textAlign: TextAlign.center)),
            if (recognitionError != null)
              TextButton(
                style: TextButton.styleFrom(foregroundColor: colors.onErrorContainer),
                onPressed: session.retryRecognition,
                child: const Text('Retry recognition'),
              ),
          ]),
        ),
        const SizedBox(height: 8),
      ],
      _CameraMessage(
        background: _cameraSurface,
        foreground: Colors.white,
        radius: 24,
        child: Semantics(
          liveRegion: true,
          child: Text(recognitionError == null ? _status : 'Recognition paused', textAlign: TextAlign.center),
        ),
      ),
    ]);
  }
}

class _CameraMessage extends StatelessWidget {
  const _CameraMessage({
    required this.child, required this.background, required this.foreground, this.radius = 12,
  });

  final Widget child;
  final Color background, foreground;
  final double radius;

  @override
  Widget build(BuildContext context) => Center(child: ConstrainedBox(
    constraints: const BoxConstraints(maxWidth: 480),
    child: Material(
      color: background,
      borderRadius: BorderRadius.circular(radius),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
        child: DefaultTextStyle.merge(style: TextStyle(color: foreground), child: child),
      ),
    ),
  ));
}
