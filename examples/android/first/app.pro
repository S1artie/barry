# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
# Keep the app's own JNI bridge, and retain the result sink even in the C-only scan build.
-keepclasseswithmembers class example.Scan { native <methods>; }
-keep class * implements de.firehead.barry.internal.NativeBridge$ResultSink {
    public void barcode(...);
    public void region(...);
    public void finish(...);
}
