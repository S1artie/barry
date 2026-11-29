// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

export 'capture_native.dart' if (dart.library.js_interop) 'capture_web.dart'
    show cameraDevices, openCamera;
export 'capture_types.dart';
