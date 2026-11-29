// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

@TestOn('vm')
library;

import 'dart:async';

import 'package:barry/barry.dart';
import 'package:barry_flutter_gui/capture.dart';
import 'package:camera_desktop/camera_desktop.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('desktop capture skips busy frames and releases on device error', () async {
    const channel = MethodChannel('plugins.flutter.io/camera_desktop');
    final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    CameraDesktopPlugin.registerWith();
    final calls = <String>[];
    messenger.setMockMethodCallHandler(channel, (call) async {
      calls.add(call.method);
      return switch (call.method) {
        'availableCameras' => [
          {'name': 'Test camera', 'lensDirection': 2, 'sensorOrientation': 0},
        ],
        'create' => {'cameraId': 1, 'textureId': 42},
        'initialize' => {'previewWidth': 2.0, 'previewHeight': 2.0},
        _ => null,
      };
    });
    addTearDown(() {
      messenger.setMockMethodCallHandler(channel, null);
      messenger.setMessageHandler(channel.name, null);
    });

    final failed = Completer<Object>();
    var offers = 0;
    GrayFrame? owned;
    final feed = await openCamera(
      'Test camera',
      onFrame: (read) {
        // Busy work would reject the first offer before checking short pixels.
        if (++offers == 2) owned = read();
      },
      onError: failed.complete,
    );
    addTearDown(feed.close);

    Future<void> send(String method, Map<String, Object> args) async {
      await messenger.handlePlatformMessage(
        channel.name,
        const StandardMethodCodec().encodeMethodCall(MethodCall(method, args)),
        null,
      );
      await pumpEventQueue();
    }

    Future<void> frame(Uint8List bytes) => send('imageStreamFrame', {
      'cameraId': 1,
      'width': 2,
      'height': 2,
      'bytesPerRow': 10,
      'bytes': bytes,
    });

    // Let the desktop plugin install its message-channel fallback for frames.
    await pumpEventQueue();
    await frame(Uint8List(1));
    expect(offers, 1);
    expect(failed.isCompleted, isFalse);
    await frame(Uint8List.fromList([
      0, 0, 255, 255, 0, 255, 0, 255, 77, 77,
      255, 0, 0, 255, 0, 0, 0, 0,
    ]));
    expect(owned?.bytes, [76, 150, 29, 255]);
    expect((owned?.width, owned?.height, owned?.stride), (2, 2, 2));

    await send('cameraError', {'cameraId': 1, 'description': 'Device unplugged'});
    expect(failed.isCompleted, isTrue);
    expect('${await failed.future}', contains('Device unplugged'));
    expect(calls.where((call) => call == 'stopImageStream' || call == 'dispose'),
        ['stopImageStream', 'dispose']);
    await feed.close();
    await frame(Uint8List(1));
    expect(offers, 2);
  });
}
