# Changelog

## Next

- Large restructuring of SDK download packages to make them more usable for devs
  and more easy to access!
- SDK tarballs now unpack into `barry-<id>-<version>/`. Each includes a first
  scan, a manifest and local verification. Downloads add a SwiftPM framework ZIP
  and SHA-256 list. The native SDK keeps only the shared C control; standalone
  builds retain the other controls. Flutter consolidates required notices.
- Removed the Python and Java desktop apps. For image files, use the
  [Python CLI](examples/python/README.md) or [Java CLI](examples/java/README.md).
  The libraries still support all six desktop platforms.

## v1.1.3

- Initialized changelog
