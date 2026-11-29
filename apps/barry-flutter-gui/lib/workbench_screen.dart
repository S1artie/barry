// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:async';
import 'dart:ui' as ui;

import 'package:barry/barry.dart';
import 'package:barry_flutter_common/barry_flutter_common.dart';
import 'package:file_selector/file_selector.dart';
import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import 'capture.dart' show CameraFeed;
import 'workbench.dart';

const _barryVersion = String.fromEnvironment('BARRY_LIBRARY_VERSION');

const _imageTypes = XTypeGroup(
  label: 'PNG and JPEG images',
  extensions: ['png', 'jpg', 'jpeg'],
  mimeTypes: ['image/png', 'image/jpeg'],
  uniformTypeIdentifiers: ['public.png', 'public.jpeg'],
);

const _stageColor = Color(0xff19191c);

class WorkbenchScreen extends StatefulWidget {
  const WorkbenchScreen({super.key})
      : _makeWorkbench = Workbench.new, _rasterize = rasterizeGrayFrame;

  @visibleForTesting
  const WorkbenchScreen.withWorkbench(this._makeWorkbench, this._rasterize, {super.key});

  final Workbench Function() _makeWorkbench;
  final Future<ui.Image> Function(GrayFrame) _rasterize;

  @override
  State<WorkbenchScreen> createState() => _WorkbenchScreenState();
}

class _WorkbenchScreenState extends State<WorkbenchScreen> {
  late final _bench = widget._makeWorkbench();
  var _livePreviewKey = GlobalKey();
  final _inspection = TransformationController();
  CameraFeed? _inspectionFeed;
  GrayFrame? _inspectionStill;
  Offset _livePan = Offset.zero;
  bool _stillPositionShown = false;
  ({Size viewport, Size raster})? _inspectionLayout;
  int _panGestures = 0;
  ({AnalyzedFrame analysis, ui.Image image})? _presented;
  AnalyzedFrame? _failedRaster;
  int _presentationGeneration = 0;
  int _scannerSession = 0;
  bool _inHistory = false;
  bool _uploadingRaster = false;
  bool _actualSize = false;
  BarcodeOverlay _overlay = BarcodeOverlay.decodes;

  @override
  void initState() {
    super.initState();
    _bench.addListener(_syncAnalysis);
    _syncAnalysis();
    unawaited(_bench.refreshCameras());
  }

  @override
  void dispose() {
    _bench.removeListener(_syncAnalysis);
    _presented?.image.dispose();
    _inspection.dispose();
    _bench.dispose();
    super.dispose();
  }

  void _syncAnalysis() {
    if (_bench.mode == WorkbenchMode.history) {
      if (!_inHistory) {
        _inHistory = true;
        ++_scannerSession;
        _livePreviewKey = GlobalKey();
        _inspectionLayout = null;
        _retirePresentation();
      }
      return;
    }
    _inHistory = false;
    _syncInspectionSource();
    final analysis = _bench.analyzed;
    if (analysis == null) {
      if (_presented != null || _failedRaster != null || _uploadingRaster) {
        _retirePresentation();
      }
    } else if (!_uploadingRaster && !identical(_presented?.analysis, analysis) &&
        !identical(_failedRaster, analysis)) {
      _uploadingRaster = true;
      unawaited(_uploadAnalysis(analysis, _presentationGeneration));
    }
  }

  void _retirePresentation() {
    ++_presentationGeneration;
    _presented?.image.dispose();
    _presented = null;
    _failedRaster = null;
    _uploadingRaster = false;
  }

  Offset get _pan {
    final matrix = _inspection.value;
    return Offset(-matrix.entry(0, 3), -matrix.entry(1, 3));
  }

  void _setPan(Offset pan) {
    if (pan != _pan) {
      _inspection.value = Matrix4.translationValues(-pan.dx, -pan.dy, 0);
    }
  }

  void _syncInspectionSource() {
    final feed = _bench.feed;
    final still = _bench.sourceFrame;
    final sameFeed = identical(feed, _inspectionFeed);
    if (sameFeed && identical(still, _inspectionStill)) return;
    if (!sameFeed) {
      _livePan = Offset.zero;
    } else if (feed != null && _inspectionStill == null) {
      _livePan = _pan;
    }
    _inspectionFeed = feed;
    if (still != null && identical(still, _inspectionStill)) return;
    _inspectionStill = still;
    _stillPositionShown = false;
    _inspectionLayout = null;
    _setPan(still == null ? _livePan : Offset.zero);
  }

  void _claimInspectionPosition() {
    ++_panGestures;
    if (_inspectionStill != null) _stillPositionShown = true;
  }

  void _layoutInspection(
    BuildContext viewportContext,
    Size viewport,
    AnalyzedFrame analysis,
    ui.Image image,
  ) {
    final frame = analysis.frame;
    final raster = Size(frame.width.toDouble(), frame.height.toDouble());
    final layout = (viewport: viewport, raster: raster);
    if (_inspectionLayout == layout || viewport.isEmpty) return;
    final still = _inspectionStill;
    final feed = _inspectionFeed;
    final gestures = _panGestures;
    final generation = _presentationGeneration;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || !viewportContext.mounted || !_actualSize ||
          _bench.mode != WorkbenchMode.scanner || generation != _presentationGeneration ||
          !identical(_inspectionStill, still) || !identical(_inspectionFeed, feed) ||
          !identical(_presented?.analysis, analysis) ||
          !identical(_presented?.image, image) || viewportContext.size != viewport ||
          _panGestures != gestures) {
        return;
      }
      var desired = _pan;
      if (still != null && !_stillPositionShown) {
        assert(identical(still, frame));
        _stillPositionShown = true;
        final barcodes = analysis.reply.decoded?.barcodes;
        if (analysis.operation == WorkbenchOperation.detect &&
            barcodes != null && barcodes.isNotEmpty) {
          final first = barcodes.first;
          desired = Offset(
            (first.left + first.right - viewport.width) / 2,
            (first.top + first.bottom - viewport.height) / 2,
          );
        }
      }
      _inspectionLayout = layout;
      _setPan(Offset(
        desired.dx.clamp(0.0, (raster.width - viewport.width).clamp(0.0, raster.width)).toDouble(),
        desired.dy.clamp(0.0, (raster.height - viewport.height).clamp(0.0, raster.height)).toDouble(),
      ));
    });
  }

  Future<void> _uploadAnalysis(AnalyzedFrame analysis, int generation) async {
    try {
      final image = await widget._rasterize(analysis.frame);
      if (!mounted || generation != _presentationGeneration ||
          _bench.mode != WorkbenchMode.scanner) {
        image.dispose();
        return;
      }
      // Finish this upload even if a newer frame has already been scanned.
      // The pixels, numbered geometry and aggregate counts change together.
      setState(() {
        _presented?.image.dispose();
        _presented = (analysis: analysis, image: image);
        _failedRaster = null;
      });
    } catch (_) {
      if (mounted && generation == _presentationGeneration) {
        setState(() => _failedRaster = analysis);
      }
    } finally {
      if (mounted && generation == _presentationGeneration) {
        _uploadingRaster = false;
        _syncAnalysis(); // Pick up only the latest completed scan.
      }
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    body: SafeArea(
      child: ListenableBuilder(
        listenable: _bench,
        builder: (context, _) => LayoutBuilder(builder: (context, constraints) {
          final wide = constraints.maxWidth >= 960 &&
              constraints.maxHeight >= 600 &&
              MediaQuery.textScalerOf(context).scale(14) <= 14 * 1.3;
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              _header(wide),
              const Divider(height: 1),
              Expanded(
                child: _bench.mode == WorkbenchMode.history
                    ? _historyBody()
                    : KeyedSubtree(
                        // Retire the source surface even if both mode changes
                        // occurred between Flutter frames.
                        key: ValueKey(_scannerSession),
                        child: _scannerBody(wide, constraints.maxHeight),
                      ),
              ),
            ],
          );
        }),
      ),
    ),
  );

  Widget _scannerBody(bool wide, double height) {
    final sourceToolbar = _sourceToolbar(wide);
    final source = _sourcePanel();
    final analysisToolbar = _analysisToolbar(wide);
    final canvas = _analyzedViewport();
    final summary = _scanSummary();
    if (wide) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
            child: sourceToolbar,
          ),
          const Divider(height: 1),
          Expanded(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [analysisToolbar, Expanded(child: canvas)],
                    ),
                  ),
                  const SizedBox(width: 16),
                  SizedBox(
                    width: 320,
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        source,
                        const Divider(height: 17),
                        Expanded(child: SingleChildScrollView(primary: false, child: summary)),
                      ],
                    ),
                  ),
                ],
              ),
            ),
          ),
        ],
      );
    }
    // Non-lazy: scrolling the monitor offscreen must not unmount live video.
    return SingleChildScrollView(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                sourceToolbar,
                const Divider(height: 17),
                analysisToolbar,
                SizedBox(
                  height: (height * 0.45).clamp(220, 440).toDouble(),
                  child: canvas,
                ),
                const SizedBox(height: 16),
                source,
                const Divider(height: 17),
                summary,
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _historyBody() => CustomScrollView(
    key: const ValueKey('result-details-scroll'),
    primary: false,
    slivers: [
      SliverPadding(
        padding: const EdgeInsets.fromLTRB(16, 16, 16, 0),
        sliver: SliverToBoxAdapter(child: _historyControls()),
      ),
      SliverPadding(
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
        sliver: SliverToBoxAdapter(child: _resultDetails(_bench.inspectionResult)),
      ),
      ..._historySlivers(),
    ],
  );

  Widget _header(bool wide) {
    final mode = _bench.mode;
    final title = Semantics(
      header: true,
      label: 'Barry Workbench',
      excludeSemantics: true,
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          const BarryLogo(height: 40),
          const SizedBox(width: 8),
          Flexible(child: Text('Workbench', style: Theme.of(context).textTheme.titleLarge)),
        ],
      ),
    );
    final licenses = TextButton.icon(
      onPressed: () => unawaited(showBarryLicenses(context)),
      icon: const Icon(Icons.info_outline),
      label: const Text('Offline licenses'),
    );
    final modes = Wrap(
      spacing: 8,
      runSpacing: 4,
      children: [
        ChoiceChip(
          label: const Text('Scanner'),
          showCheckmark: false,
          selected: mode == WorkbenchMode.scanner,
          onSelected: (_) => _bench.showScanner(),
        ),
        ChoiceChip(
          label: const Text('History'),
          selected: mode == WorkbenchMode.history,
          showCheckmark: false,
          onSelected: (_) => _bench.showHistory(),
        ),
      ],
    );
    final version = _barryVersion.isEmpty
        ? null
        : Text('Barry v$_barryVersion', style: _metadataStyle, textAlign: TextAlign.end);
    return Padding(
      padding: EdgeInsets.symmetric(horizontal: 16, vertical: wide ? 0 : 8),
      child: wide
          ? SizedBox(height: 56, child: Row(children: [
              title, const SizedBox(width: 24), modes, const Spacer(), licenses,
              if (version != null) ...[const SizedBox(width: 8), version],
            ]))
          : Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Row(children: [
                  Expanded(flex: 2, child: title),
                  if (version != null) ...[
                    const SizedBox(width: 8),
                    Flexible(child: Align(alignment: AlignmentDirectional.centerEnd, child: version)),
                  ],
                ]),
                Wrap(
                  spacing: 16,
                  runSpacing: 8,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [modes, licenses],
                ),
              ],
            ),
    );
  }

  Widget _sourceToolbar(bool wide) {
    final errors = [_bench.fileError, _bench.cameraListError, _bench.cameraError].nonNulls;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _sourceControls(),
        const SizedBox(height: 4),
        Text('Images and camera frames stay on this device.', style: _metadataStyle),
        if (errors.isNotEmpty)
          _statusArea(
            wide ? 44 : null,
            Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [for (final message in errors) _error(message)],
            ),
          ),
      ],
    );
  }

  Widget _sourceControls() {
    final bench = _bench;
    final freezing = bench.source == WorkbenchSource.freezing;
    final frozen = bench.source == WorkbenchSource.frozen;
    final selectedId = bench.devices.any((device) => device.id == bench.cameraId)
        ? bench.cameraId
        : null;
    return Wrap(
      spacing: 8,
      runSpacing: 4,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        FilledButton.tonalIcon(
          onPressed: () => unawaited(bench.openImages(
            () => openFiles(acceptedTypeGroups: const [_imageTypes]),
          )),
          icon: const Icon(Icons.folder_open),
          label: const Text('Open Images'),
        ),
        if (bench.fileCount != 0)
          Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              IconButton(
                tooltip: 'Previous image',
                onPressed: bench.fileIndex > 0 ? () => unawaited(bench.moveImage(-1)) : null,
                icon: const Icon(Icons.chevron_left),
              ),
              Text('${bench.fileIndex + 1} of ${bench.fileCount}', style: _metadataStyle),
              IconButton(
                tooltip: 'Next image',
                onPressed: bench.fileIndex + 1 < bench.fileCount
                    ? () => unawaited(bench.moveImage(1))
                    : null,
                icon: const Icon(Icons.chevron_right),
              ),
            ],
          ),
        ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 208),
          child: Semantics(
            label: 'Camera device',
            child: DropdownButton<String>(
              isExpanded: true,
              value: selectedId,
              items: [
                const DropdownMenuItem<String>(child: Text('Default camera')),
                for (final device in bench.devices)
                  DropdownMenuItem<String>(
                    value: device.id,
                    child: Tooltip(
                      message: device.label,
                      child: Text(device.label, overflow: TextOverflow.ellipsis),
                    ),
                  ),
              ],
              onChanged: bench.selectCamera,
            ),
          ),
        ),
        IconButton(
          tooltip: 'Refresh cameras',
          onPressed: bench.refreshingCameras
              ? null
              : () => unawaited(bench.refreshCameras()),
          icon: const Icon(Icons.refresh),
        ),
        OutlinedButton(
          onPressed: bench.cameraSelected
              ? () => unawaited(bench.stopCamera())
              : () => unawaited(bench.startCamera()),
          child: Text(bench.cameraSelected ? 'Stop camera' : 'Start camera'),
        ),
        if (bench.cameraSelected)
          OutlinedButton(
            onPressed: frozen || freezing
                ? bench.resume
                : bench.feed == null ? null : bench.freeze,
            child: Text(frozen || freezing ? 'Resume' : 'Freeze'),
          ),
      ],
    );
  }

  TextStyle? get _metadataStyle => Theme.of(context).textTheme.bodySmall?.copyWith(
    color: Theme.of(context).colorScheme.onSurfaceVariant,
  );

  Widget _heading(String title) => Semantics(
    header: true,
    child: Text(title, style: Theme.of(context).textTheme.titleMedium),
  );

  Widget _statusArea(double? maxHeight, Widget child) => maxHeight == null
      ? child
      : ConstrainedBox(
          constraints: BoxConstraints(maxHeight: maxHeight),
          child: SingleChildScrollView(primary: false, child: child),
        );

  Widget _error(String message) => Padding(
    padding: const EdgeInsets.only(top: 8),
    child: Semantics(
      liveRegion: true,
      child: SelectableText(
        message,
        style: _metadataStyle?.copyWith(color: Theme.of(context).colorScheme.error),
      ),
    ),
  );

  Widget _analysisToolbar(bool wide) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      _analysisControls(),
      const SizedBox(height: 4),
      _statusArea(wide ? 44 : null, _analysisProgress()),
      const SizedBox(height: 8),
      _heading('Analyzed frame'),
      Wrap(
        spacing: 16,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [_analyzedCaption(), _displayControls()],
      ),
      const SizedBox(height: 8),
    ],
  );

  Widget _analysisControls() => LayoutBuilder(
    builder: (context, constraints) {
      final actions = Wrap(
        spacing: 8,
        runSpacing: 6,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          FilledButton(
            onPressed: _bench.canAnalyze ? _bench.detect : null,
            child: const Text('Detect'),
          ),
          OutlinedButton(
            onPressed: _bench.canAnalyze ? _bench.findRegions : null,
            child: const Text('Find Regions'),
          ),
          if (_bench.canDecode)
            OutlinedButton(
              onPressed: _bench.decodeFoundRegions,
              child: const Text('Decode found regions'),
            ),
          OutlinedButton(
            style: OutlinedButton.styleFrom(padding: const EdgeInsets.symmetric(horizontal: 16)),
            onPressed: _bench.canCancel ? _bench.cancel : null,
            child: const Text('Cancel'),
          ),
        ],
      );
      final formats = TextButton.icon(
        style: TextButton.styleFrom(padding: const EdgeInsets.symmetric(horizontal: 8)),
        onPressed: () => unawaited(showDialog<void>(
          context: context,
          builder: (context) => _OptionsDialog(workbench: _bench),
        )),
        icon: const Icon(Icons.tune),
        label: const Text('Formats and limits'),
      );
      if (constraints.maxWidth < 480 || MediaQuery.textScalerOf(context).scale(14) > 14 * 1.3) {
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            actions,
            Align(alignment: AlignmentDirectional.centerEnd, child: formats),
          ],
        );
      }
      return Row(children: [Expanded(child: actions), const SizedBox(width: 8), formats]);
    },
  );

  Widget _analysisProgress() {
    if (_bench.analysisError case final message?) return _error(message);
    if (_failedRaster != null) return _error('Could not display the analyzed pixels.');
    final running = _bench.runningOperation;
    final waiting = _bench.waitingOperation;
    final frame = _bench.runningCameraFrame;
    return Text(switch ((running, waiting)) {
      _ when _uploadingRaster && _bench.analyzed != null => 'Preparing analyzed pixels…',
      (final operation?, _) when frame != null => '${operation.label}: analyzing camera frame #$frame…',
      (final operation?, _) => '${operation.label} running…',
      (null, final operation?) when _bench.source == WorkbenchSource.live =>
        '${operation.label}: waiting for a live frame…',
      (null, final operation?) => '${operation.label}: waiting for the previous call to drain…',
      _ when !_bench.hasFormats => 'No formats enabled. Choose Formats and limits to analyze.',
      _ => 'Run once on an image or continuously on live video.',
    }, style: _metadataStyle);
  }

  Widget _displayControls() => Wrap(
    spacing: 8,
    runSpacing: 6,
    crossAxisAlignment: WrapCrossAlignment.center,
    children: [
      ChoiceChip(
        label: const Text('Fit'),
        selected: !_actualSize,
        onSelected: (_) => setState(() => _actualSize = false),
      ),
      ChoiceChip(
        label: const Text('100%'),
        selected: _actualSize,
        onSelected: (_) => setState(() => _actualSize = true),
      ),
      for (final overlay in BarcodeOverlay.values)
        ChoiceChip(
          label: Text(switch (overlay) {
            BarcodeOverlay.none => 'None',
            BarcodeOverlay.bounds => 'Bounds',
            BarcodeOverlay.decodes => 'Decodes',
          }),
          selected: _overlay == overlay,
          onSelected: (selected) => setState(() {
            _overlay = selected ? overlay : BarcodeOverlay.none;
          }),
        ),
    ],
  );

  Widget _sourcePanel() {
    final frame = _bench.sourceFrame;
    final feed = _bench.feed;
    final source = _bench.source;
    final title = switch (source) {
      WorkbenchSource.image => 'Source image',
      WorkbenchSource.live || WorkbenchSource.freezing => 'Live source',
      WorkbenchSource.frozen => 'Frozen source',
      WorkbenchSource.none => 'Source',
    };
    final caption = switch (source) {
      WorkbenchSource.image => _bench.fileName,
      WorkbenchSource.freezing => 'Waiting for the next frame…',
      WorkbenchSource.frozen => 'Pinned camera pixels',
      WorkbenchSource.live => 'Unannotated preview',
      WorkbenchSource.none => null,
    };
    final still = frame == null ? null : GrayFrameView(frame: frame);
    final Widget content;
    if (feed != null) {
      // Keep the platform view attached while frozen. Chromium pauses the
      // video when detached even if its camera track remains live.
      content = Stack(
        fit: StackFit.expand,
        children: [
          ExcludeSemantics(
            excluding: still != null,
            child: Center(key: _livePreviewKey, child: feed.preview),
          ),
          if (still != null) ColoredBox(color: _stageColor, child: still),
        ],
      );
    } else if (still != null) {
      content = still;
    } else {
      content = _placeholder(switch (source) {
        WorkbenchSource.image when _bench.loadingImage => 'Reading image…',
        WorkbenchSource.image => 'No readable image.',
        WorkbenchSource.live when _bench.openingCamera => 'Opening camera…',
        _ => 'Open an image or start a camera.',
      });
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        _heading(title),
        if (caption != null)
          Tooltip(
            message: caption,
            child: Text(caption, maxLines: 1, overflow: TextOverflow.ellipsis, style: _metadataStyle),
          ),
        const SizedBox(height: 8),
        SizedBox(height: 160, child: _stage(const ValueKey('source-viewport'), content)),
      ],
    );
  }

  Widget _analyzedCaption() {
    final analyzed = _presented?.analysis;
    final cameraFrame = analyzed?.cameraFrame;
    return Text(
      analyzed == null
          ? 'No frame displayed'
          : '${analyzed.operation.label} · ${analyzed.frame.width} × ${analyzed.frame.height} px'
            '${cameraFrame == null ? '' : ' · camera frame #$cameraFrame'}',
      style: _metadataStyle,
    );
  }

  Widget _analyzedViewport() {
    final presented = _presented;
    return _stage(
      const ValueKey('analyzed-viewport'),
      presented == null
          ? _placeholder(switch ((_bench.analyzed, _bench.runningOperation, _bench.waitingOperation)) {
              _ when _failedRaster != null => 'Could not display the analyzed frame.',
              (_?, _, _) => 'Preparing analyzed pixels…',
              (_, _?, _) => 'Analyzing captured pixels…',
              (_, _, _?) => 'Waiting for the first analyzed frame…',
              _ => 'No analyzed frame. Choose Detect or Find Regions.',
            })
          : LayoutBuilder(builder: (context, constraints) {
              if (_actualSize) {
                _layoutInspection(context, constraints.biggest, presented.analysis, presented.image);
              }
              return Listener(
                onPointerDown: _actualSize ? (_) => _claimInspectionPosition() : null,
                onPointerPanZoomStart: _actualSize ? (_) => _claimInspectionPosition() : null,
                child: GrayRasterView(
                  image: presented.image,
                  regions: presented.analysis.regions,
                  actualSize: _actualSize,
                  displaySpace: true,
                  transformationController: _inspection,
                  showNumbers: true,
                  overlay: _overlay,
                ),
              );
            }),
    );
  }

  Widget _stage(Key key, Widget child) => DecoratedBox(
    key: key,
    decoration: BoxDecoration(
      border: Border.all(color: Theme.of(context).colorScheme.outlineVariant),
      borderRadius: BorderRadius.circular(12),
    ),
    child: Padding(
      padding: const EdgeInsets.all(1),
      child: ClipRRect(
        borderRadius: BorderRadius.circular(11),
        child: ColoredBox(color: _stageColor, child: child),
      ),
    ),
  );

  Widget _placeholder(String message) => Center(
    child: Padding(
      padding: const EdgeInsets.all(16),
      child: Text(message, textAlign: TextAlign.center, style: const TextStyle(color: Colors.white)),
    ),
  );

  Widget _scanSummary() {
    final analyzed = _presented?.analysis;
    final barcodes = analyzed?.reply.decoded?.barcodes;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _heading('Scan statistics'),
        const SizedBox(height: 8),
        if (analyzed == null)
          Text('No scan result yet.', style: _metadataStyle)
        else ...[
          Text(_resultCount(analyzed.regions.length,
            decoded: analyzed.reply.decoded != null, frame: analyzed.cameraFrame),
            style: _metadataStyle),
          Text(analyzed.status, style: _metadataStyle),
        ],
        if (barcodes != null && barcodes.isNotEmpty) ...[
          const Divider(height: 17),
          _heading('Decoded barcodes'),
          for (final (index, barcode) in barcodes.indexed)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text('${index + 1}. ${symbologyLabel(barcode.symbology)}'),
                  Text(switch (barcode.text) {
                    null => 'Text unavailable',
                    '' => '(Empty text)',
                    final text => displayText(text),
                  }, maxLines: 3, overflow: TextOverflow.ellipsis),
                ],
              ),
            ),
        ],
      ],
    );
  }

  Widget _historyControls() => Row(
    children: [
      _heading('Results'),
      const Spacer(),
      Flexible(
        flex: 3,
        child: CheckboxListTile(
          dense: true,
          contentPadding: EdgeInsets.zero,
          controlAffinity: ListTileControlAffinity.leading,
          title: Text('Keep history', style: _metadataStyle),
          value: _bench.keepHistory,
          onChanged: (value) => _bench.setKeepHistory(value!),
        ),
      ),
      IconButton(
        tooltip: 'Clear history',
        onPressed: _bench.history.isEmpty ? null : _bench.clearHistory,
        icon: const Icon(Icons.delete_outline),
      ),
    ],
  );

  String _resultCount(int length, {required bool decoded, required int? frame}) {
    final noun = decoded ? 'barcode' : 'region';
    final count = '$length $noun${length == 1 ? '' : 's'}';
    return frame == null ? count : '$count in camera frame #$frame';
  }

  List<Widget> _historySlivers() {
    final history = _bench.history;
    if (!_bench.keepHistory && history.isEmpty) return const [];
    return [
      SliverPadding(
        padding: const EdgeInsets.symmetric(horizontal: 16),
        sliver: SliverToBoxAdapter(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Divider(height: 24),
              _heading('Detection history'),
              if (history.isEmpty) const Text('No detections retained yet.'),
            ],
          ),
        ),
      ),
      SliverPadding(
        padding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
        sliver: SliverList.builder(
          itemCount: history.length,
          itemBuilder: (context, index) {
            final entry = history[index];
            final barcode = entry.barcode;
            return ExpansionTile(
              title: Text(symbologyLabel(barcode.symbology)),
              subtitle: Text('${barcodeText(barcode)}\n${entry.analyses} '
                  'scan${entry.analyses == 1 ? '' : 's'}', maxLines: 3, overflow: TextOverflow.ellipsis),
              expandedCrossAxisAlignment: CrossAxisAlignment.stretch,
              childrenPadding: const EdgeInsets.all(12),
              children: [BarcodeDetailsView(barcode: barcode), _geometry(barcode)],
            );
          },
        ),
      ),
    ];
  }

  Widget _resultDetails(WorkbenchInspectionResult? result) {
    if (result == null) return Text('No scan result yet.', style: _metadataStyle);
    final barcodes = result.barcodes;
    final regions = result.regions;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(_resultCount(regions.length, decoded: barcodes != null, frame: result.cameraFrame),
          style: _metadataStyle),
        SelectableText(result.status, style: _metadataStyle),
        const SizedBox(height: 8),
        if (regions.isEmpty)
          Text(barcodes == null ? 'No regions found.' : 'No barcodes detected.'),
        if (barcodes != null)
          for (var index = 0; index < barcodes.length; index++)
            _barcodeTile(barcodes[index], index)
        else
          for (var index = 0; index < regions.length; index++)
            _regionTile(regions[index], index),
      ],
    );
  }

  Widget _barcodeTile(Barcode barcode, int index) => ExpansionTile(
    key: ValueKey('barcode $index'),
    title: Text('${index + 1}. ${symbologyLabel(barcode.symbology)}'),
    subtitle: Text(barcodeText(barcode), maxLines: 2, overflow: TextOverflow.ellipsis),
    expandedCrossAxisAlignment: CrossAxisAlignment.stretch,
    childrenPadding: const EdgeInsets.all(12),
    children: [
      BarcodeDetailsView(barcode: barcode),
      _geometry(barcode),
    ],
  );

  Widget _regionTile(Region region, int index) => ExpansionTile(
    key: ValueKey('region $index'),
    title: Text('${index + 1}. Region'),
    subtitle: Text('${region.right - region.left} × ${region.bottom - region.top} px'),
    expandedCrossAxisAlignment: CrossAxisAlignment.stretch,
    childrenPadding: const EdgeInsets.all(12),
    children: [_geometry(region)],
  );

  Widget _geometry(Region region) => SelectableText(
    'Bounds: (${region.left}, ${region.top}) – (${region.right}, ${region.bottom})\n'
    'Corners: ${[
      for (var i = 0; i < region.corners.length; i += 2)
        '(${region.corners[i].toStringAsFixed(2)}, ${region.corners[i + 1].toStringAsFixed(2)})',
    ].join(', ')}',
  );
}

class _OptionsDialog extends StatefulWidget {
  const _OptionsDialog({required this.workbench});

  final Workbench workbench;

  @override
  State<_OptionsDialog> createState() => _OptionsDialogState();
}

class _OptionsDialogState extends State<_OptionsDialog> {
  final _form = GlobalKey<FormState>();
  final _expert = ExpansibleController();
  late SymbologySelection _formats = widget.workbench.formats;
  bool _formatsValid = true;
  late int _liveBudgetMs = widget.workbench.liveBudgetMs;
  late int _stillBudgetMs = widget.workbench.stillBudgetMs;
  late int _detectCap = widget.workbench.detectMaxRegions;
  late int? _findBudget = widget.workbench.findLimits.budgetMs;
  late int _findCap = widget.workbench.findLimits.maxRegions;
  late int? _decodeBudget = widget.workbench.decodeBudgetMs;

  @override
  void dispose() {
    _expert.dispose();
    super.dispose();
  }

  void _apply() {
    final form = _form.currentState!;
    if (!_formatsValid) return;
    if (!form.validate()) {
      _expert.expand();
      return;
    }
    form.save();
    widget.workbench.configure(
      formats: _formats,
      liveBudgetMs: _liveBudgetMs,
      stillBudgetMs: _stillBudgetMs,
      detectMaxRegions: _detectCap,
      findLimits: (budgetMs: _findBudget, maxRegions: _findCap),
      decodeBudgetMs: _decodeBudget,
    );
    Navigator.of(context).pop();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Formats and limits'),
    scrollable: true,
    content: SizedBox(
      width: 520,
      child: Form(
        key: _form,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            CameraDeadlineSlider(
              valueMs: _liveBudgetMs,
              onChanged: (valueMs) => setState(() => _liveBudgetMs = valueMs),
            ),
            CameraDeadlineSlider(
              label: 'Still image deadline',
              valueMs: _stillBudgetMs,
              onChanged: (valueMs) => setState(() => _stillBudgetMs = valueMs),
            ),
            ExpansionTile(
              controller: _expert,
              maintainState: true,
              title: const Text('Expert Configuration'),
              expandedCrossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                const Text(
                  'Leave a budget blank to inherit the source deadline. Enter 0 for Unlimited.',
                ),
                _number('Detect region cap', _detectCap, (value) => _detectCap = value!, cap: true),
                _number('Find Regions budget (ms)', _findBudget, (value) => _findBudget = value),
                _number('Find Regions cap', _findCap, (value) => _findCap = value!, cap: true),
                _number('Supplied decode budget (ms)', _decodeBudget, (value) => _decodeBudget = value),
              ],
            ),
            const Divider(),
            FormatEditor(
              initial: _formats,
              onChanged: (formats) => _formats = formats,
              onValidityChanged: (valid) => setState(() => _formatsValid = valid),
            ),
          ],
        ),
      ),
    ),
    actions: [
      TextButton(onPressed: () => Navigator.of(context).pop(), child: const Text('Cancel')),
      FilledButton(onPressed: _formatsValid ? _apply : null, child: const Text('Apply')),
    ],
  );

  Widget _number(String label, int? initial, ValueChanged<int?> save,
      {bool cap = false}) =>
      TextFormField(
        initialValue: initial?.toString(),
        decoration: InputDecoration(labelText: label, hintText: cap ? null : 'Source deadline'),
        keyboardType: TextInputType.number,
        inputFormatters: [FilteringTextInputFormatter.digitsOnly],
        validator: (text) {
          if (!cap && (text == null || text.isEmpty)) return null;
          final value = int.tryParse(text ?? '');
          if (cap) return value != null && value >= 1 && value <= 128 ? null : 'Enter 1–128.';
          return value != null && value >= 0 && value <= 9007199254740991
              ? null
              : 'Enter a nonnegative millisecond budget.';
        },
        onSaved: (text) => save(int.tryParse(text ?? '')),
      );
}
