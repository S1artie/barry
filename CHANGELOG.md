# Changelog

## Next

## v1.2.0

- Large restructuring of SDK download packages to make them more usable for devs
  and more easy to access!
- SDK tarballs now unpack into `barry-<id>-<version>/` and include a file
  manifest. Start with `README.md` to run your first scan and verify it locally.
- You can now download the XCFramework as a ZIP for Swift Package Manager.
  The SHA-256 checksum list covers the ZIP and all SDK archives.
- Of the native test programs, only the C program for shared libraries now
  ships in the SDK. Use a standalone build for the others.
- The Flutter SDK now collects third-party license terms in
  `flutter/THIRD-PARTY-NOTICES.txt`.
- Removed the Python and Java desktop apps. For image files, use the
  [Python CLI](examples/python/README.md) or [Java CLI](examples/java/README.md).
  The libraries still support all six desktop platforms.

## v1.1.3

- Initialized changelog
