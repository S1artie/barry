// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:barry/barry.dart';
import 'package:material_ui/material_ui.dart';

/// Upload a pitched Gray8 raster. The caller owns the returned image handle.
Future<ui.Image> rasterizeGrayFrame(GrayFrame frame) async {
  final rgba = Uint8List(frame.width * frame.height * 4);
  final output = Uint32List.view(rgba.buffer);
  // Repeated Gray8 channels are endian independent; only alpha moves.
  final alpha = Endian.host == Endian.little ? 0xff000000 : 0xff;
  final gray = Endian.host == Endian.little ? 0x010101 : 0x01010100;
  final bytes = frame.bytes;
  for (var y = 0, index = 0; y < frame.height; y++) {
    final end = y * frame.stride + frame.width;
    for (var source = y * frame.stride; source < end; source++) {
      output[index++] = bytes[source] * gray + alpha;
    }
  }
  final buffer = await ui.ImmutableBuffer.fromUint8List(rgba);
  try {
    final descriptor = ui.ImageDescriptor.raw(buffer, width: frame.width,
        height: frame.height, pixelFormat: ui.PixelFormat.rgba8888);
    try {
      final codec = await descriptor.instantiateCodec();
      try {
        return (await codec.getNextFrame()).image;
      } finally {
        codec.dispose();
      }
    } finally {
      descriptor.dispose();
    }
  } finally {
    buffer.dispose();
  }
}

/// Which barcode geometry to draw over a raster.
enum BarcodeOverlay { none, bounds, decodes }

/// Pixels and every geometry layer live in one unrotated raster coordinate
/// space. Layout, clipping, rotation and reflection apply to the whole surface.
class GrayFrameView extends StatefulWidget {
  const GrayFrameView({super.key, required this.frame, this.regions = const [],
    this.quarterTurns = 0, this.mirrored = false, this.fit = BoxFit.contain,
    this.overlay = BarcodeOverlay.decodes, this.actualSize = false,
    this.showNumbers = false});

  final GrayFrame frame;
  final List<Region> regions;
  final int quarterTurns;
  final bool mirrored;
  final BoxFit fit;
  final BarcodeOverlay overlay;
  final bool actualSize, showNumbers;

  @override
  State<GrayFrameView> createState() => _GrayFrameViewState();
}

class _GrayFrameViewState extends State<GrayFrameView> {
  ui.Image? _image;
  Object? _error;
  int _generation = 0;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void didUpdateWidget(covariant GrayFrameView oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!identical(oldWidget.frame, widget.frame)) {
      _image?.dispose();
      _image = null;
      _error = null;
      _load();
    }
  }

  Future<void> _load() async {
    final generation = ++_generation;
    try {
      final image = await rasterizeGrayFrame(widget.frame);
      if (!mounted || generation != _generation) {
        image.dispose();
      } else {
        setState(() => _image = image);
      }
    } catch (error) {
      if (mounted && generation == _generation) setState(() => _error = error);
    }
  }

  @override
  void dispose() {
    ++_generation;
    _image?.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final image = _image;
    if (image == null) {
      return _error == null ? const SizedBox.expand() :
          const Center(child: Text('Could not display analyzed pixels.'));
    }
    return GrayRasterView(image: image, regions: widget.regions,
        overlay: widget.overlay,
        showNumbers: widget.showNumbers, quarterTurns: widget.quarterTurns,
        mirrored: widget.mirrored, fit: widget.fit, actualSize: widget.actualSize);
  }
}

/// Paint an already uploaded raster and the geometry measured on those pixels.
/// The caller retains ownership of [image].
class GrayRasterView extends StatelessWidget {
  const GrayRasterView({super.key, required this.image, this.regions = const [],
    this.quarterTurns = 0, this.mirrored = false, this.fit = BoxFit.contain,
    this.overlay = BarcodeOverlay.decodes, this.actualSize = false,
    this.showNumbers = false, this.displaySpace = false,
    this.transformationController});

  final ui.Image image;
  final List<Region> regions;
  final int quarterTurns;
  final bool mirrored;
  final BoxFit fit;
  final BarcodeOverlay overlay;
  final bool actualSize, showNumbers;

  /// Keep fitted overlays at a fixed logical size in a bounded viewport.
  final bool displaySpace;

  /// Controls the actual-size scene. The caller retains ownership.
  final TransformationController? transformationController;

  @override
  Widget build(BuildContext context) {
    final sourceSize = Size(image.width.toDouble(), image.height.toDouble());
    if (displaySpace && !actualSize) {
      return _oriented(_displayFit(sourceSize));
    }
    final oriented = _oriented(SizedBox.fromSize(size: sourceSize, child: _surface()));
    return actualSize
        ? InteractiveViewer(constrained: false, scaleEnabled: false,
            alignment: Alignment.topLeft, transformationController: transformationController,
            child: oriented)
        : FittedBox(fit: fit, clipBehavior: Clip.hardEdge, child: oriented);
  }

  Widget _oriented(Widget surface) => Transform.flip(flipX: mirrored,
    child: RotatedBox(quarterTurns: quarterTurns, child: surface));

  Widget _displayFit(Size sourceSize) => LayoutBuilder(builder: (context, constraints) {
    final viewport = constraints.biggest;
    if (viewport.isEmpty) return const SizedBox.shrink();
    // Layout happens before rotation, so swap directional fits in quarter turns.
    final localFit = quarterTurns.isEven ? fit : switch (fit) {
      BoxFit.fitWidth => BoxFit.fitHeight,
      BoxFit.fitHeight => BoxFit.fitWidth,
      _ => fit,
    };
    final fitted = applyBoxFit(localFit, sourceSize, viewport);
    // For clipping fits, place the entire raster at the same centered scale.
    // The stack clips any part of that rectangle extending outside the stage.
    final rasterSize = fitted.source == sourceSize ? fitted.destination : Size(
      sourceSize.width * (fitted.destination.width / fitted.source.width),
      sourceSize.height * (fitted.destination.height / fitted.source.height),
    );
    final destination = Alignment.center.inscribe(rasterSize, Offset.zero & viewport);
    return Stack(children: [
      Positioned.fromRect(rect: destination, child: _surface(
        scaleX: destination.width / sourceSize.width,
        scaleY: destination.height / sourceSize.height,
      )),
    ]);
  });

  Widget _surface({double scaleX = 1, double scaleY = 1}) {
    final surface = CustomPaint(
      foregroundPainter: overlay == BarcodeOverlay.none || regions.isEmpty
          ? null
          : _GeometryPainter(regions, overlay, showNumbers, scaleX: scaleX, scaleY: scaleY),
      child: RawImage(image: image, fit: BoxFit.fill, filterQuality: FilterQuality.low),
    );
    return displaySpace ? ClipRect(child: surface) : surface;
  }
}

class _GeometryPainter extends CustomPainter {
  const _GeometryPainter(this.regions, this.overlay, this.numbers,
    {required this.scaleX, required this.scaleY});

  final List<Region> regions;
  final BarcodeOverlay overlay;
  final bool numbers;
  final double scaleX, scaleY;

  @override
  void paint(Canvas canvas, Size size) {
    final decodes = overlay == BarcodeOverlay.decodes;
    final line = Paint()
      ..color = decodes ? Colors.deepOrangeAccent : Colors.cyanAccent
      ..style = PaintingStyle.stroke
      ..strokeWidth = decodes ? 2 : 1;
    for (var i = 0; i < regions.length; i++) {
      final region = regions[i];
      if (decodes) {
        if (region is! Barcode) continue;
        final p = region.corners;
        canvas.drawPath(Path()
          ..moveTo(p[0] * scaleX, p[1] * scaleY)
          ..lineTo(p[2] * scaleX, p[3] * scaleY)
          ..lineTo(p[4] * scaleX, p[5] * scaleY)
          ..lineTo(p[6] * scaleX, p[7] * scaleY)..close(), line);
      } else {
        canvas.drawRect(Rect.fromLTRB(
          scaleX * region.left, scaleY * region.top,
          scaleX * region.right, scaleY * region.bottom), line);
      }
      if (numbers) {
        final label = TextPainter(text: TextSpan(text: '${i + 1}',
          style: const TextStyle(fontSize: 14, color: Colors.white,
            backgroundColor: Colors.black)), textDirection: TextDirection.ltr)..layout();
        label.paint(canvas, Offset(scaleX * region.left, scaleY * region.top));
        label.dispose();
      }
    }
  }

  @override
  bool shouldRepaint(covariant _GeometryPainter oldDelegate) =>
      oldDelegate.regions != regions || oldDelegate.overlay != overlay ||
      oldDelegate.numbers != numbers ||
      oldDelegate.scaleX != scaleX || oldDelegate.scaleY != scaleY;
}
