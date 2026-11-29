// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:ffi';
import 'dart:io';

import 'package:ffi/ffi.dart';
import 'package:flutter/foundation.dart';

String processAbi() => Abi.current().toString();

final class _LinkImage extends Struct {
  external Pointer<Utf8> path;
  external Pointer<Void> imageBase;
  external Pointer<Utf8> symbol;
  external Pointer<Void> symbolAddress;
}

@Native<Uint32 Function()>(assetId: 'package:barry/barry_core', symbol: 'barry_abi_version')
external int _coreVersion();

@Native<Uint8 Function(Pointer<Void>)>(assetId: 'package:barry/barry_owner', symbol: 'barry_owner_destroy')
external int _ownerDestroy(Pointer<Void> owner);

List<String>? loadedAndroidAssets() {
  if (!Platform.isAndroid) return null;
  final resolve = DynamicLibrary.process().lookupFunction<
      Int Function(Pointer<Void>, Pointer<_LinkImage>),
      int Function(Pointer<Void>, Pointer<_LinkImage>)>('dladdr');
  final info = calloc<_LinkImage>();
  try {
    return [
      for (final address in [
        Native.addressOf<NativeFunction<Uint32 Function()>>(_coreVersion).cast<Void>(),
        Native.addressOf<NativeFunction<Uint8 Function(Pointer<Void>)>>(_ownerDestroy).cast<Void>(),
      ])
        if (resolve(address, info) != 0 && info.ref.path != nullptr) info.ref.path.toDartString(),
    ];
  } finally {
    calloc.free(info);
  }
}

void emitResult(String message) {
  if (Platform.environment['BARRY_FLUTTER_RESULT'] case final path?) {
    File(path).writeAsStringSync('$message\n', flush: true);
  }
  debugPrint(message, wrapWidth: 1000);
}
