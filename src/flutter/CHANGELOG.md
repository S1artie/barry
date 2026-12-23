## Current release (see pubspec.yaml)

- Use the local path package for a camera-free first scan on native and web targets.
- Read Han Xin Code with exact bytes, ECI transitions and optional text.
- Document platform restrictions, offline prerequisites and notice handling.

## 1.0.1

- Link to the Barry homepage and source repository from package metadata.
- Document the scanner API and include a runnable grayscale scan example.

## 1.0.0

- Use the shared Barry library release version for the Flutter and embedded browser packages.

## 0.1.0

- Grayscale scanning, localization and supplied-region decoding on Android arm64, iOS arm64, macOS, Linux, Windows and the web.
- Typed, independent result snapshots and one reusable asynchronous owner. Web uses the serial module worker by default with an explicit isolated threaded mode.
- Added the per-call `dataBarReadLinkedComponent` option (on by default) for reading a linked DataBar primary without its secondary.
