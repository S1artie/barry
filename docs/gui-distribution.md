# Frozen GUI: source, licenses and replacement

Barry's GUI and native core are MIT. Qt, Python, Pillow, FFmpeg and their dependencies are not relicensed by Barry. The frozen product carries the applicable license texts under `notices/`; copying those texts is only one part of the distributor's obligations.

## Component boundary

The sample uses Qt Core, Gui, Widgets and Multimedia, plus their required platform/network/OpenGL dependencies and plugins. It does not use Charts, Graphs, DataVisualization, PDF, WebEngine, Quick3D or VirtualKeyboard. Packaging excludes those optional components and audits the actual output inventory. Installed development packages may contain more modules; that does not authorize bundling them.
The member audit recognizes both PySide module names (`QtCharts`) and native
library/framework names (`libQt6Charts`), without relying on a paired Python
extension being present.
The Barry PyInstaller QtGui hook retains the pinned upstream collector but removes
the unused `qpdf` and `qtvirtualkeyboardplugin` plugin roots before native dependency
analysis. This prevents their PDF/VirtualKeyboard libraries from entering the
bundle; it does not delete dependencies from an already frozen application.

Qt's applicable LGPL/commercial terms and individual third-party notices must be reviewed for the exact distributed binaries. The build records packaged Qt members and the actual bundled FFmpeg license/configuration. GPL/nonfree-enabled FFmpeg or an unclassified optional Qt component is a distribution blocker, not a warning to ignore. Hardware camera access, platform permission and physical-camera acceptance are separate from packaging.

The FFmpeg metadata probe uses local/lazy loading, matching
[QLibrary's default](https://doc.qt.io/qt-6/qlibrary.html#loadHints-prop).
Qt's [optional OpenSSL/VAAPI stubs](https://doc.qt.io/qt-6/qtmultimedia-ffmpeg-stubs.html)
need not resolve every optional media symbol during a license query. The audit
still calls the actual bundled library's license/configuration functions and
rejects GPL/nonfree flags. It does not qualify media features or relax Barry's
native linker/import checks; actual GUI execution remains a separate gate.

## Explicit notice/source acquisition

`tools/provision_native.py --scope desktop` (or `all`) explicitly acquires the
version-bound upstream notice/source pack after installing desktop dependencies.
Non-Python sources retain checked-in pins; Python resolves the selected canonical
final CPython version >=3.12.0 from official HTTPS metadata without a patch allowlist.
It is separate from offline builds. To acquire only that pack:

```sh
.venv/bin/python tools/provision_desktop_notices.py --destination .tools/desktop-notices
```

Provisioning and builds automatically use `.tools/desktop-notices` under the
public project root, independently of the working directory; no environment
export is needed. `BARRY_DESKTOP_NOTICES` selects an absolute alternative path.
Archives remain in that pack, while frozen products receive
their legal documents, complete source-license comment blocks, acquisition
identities and source/replacement instructions—not unrelated source bodies.
The actual running Python and installed PySide/shiboken versions must match.
Missing coverage or notices fails; the build does not download, substitute a
version or silently omit a dependency. Record-only prerequisite actions stay offline.

Python acquisition uses the exact official tar.xz URL and its `.sigstore` bundle,
requires the official credential-free HTTPS requested/final origin, and compares
the bundle's SHA2_256 digest with the archive before processing legal material.
Metadata is retained in schema2 for offline consistency replay. Reading this
published checksum does **not** verify certificates, transparency logs or publisher
signatures; a coherently rewritten unsigned pack is not publisher authentication.
Unavailable releases, invalid metadata and checksum mismatches fail without fallback.
This source coverage does not promise PyInstaller or third-party wheel compatibility.

Old schema1 packs remain unchanged and are rejected. For old, incomplete or
wrong-version packs, acquire into a fresh destination with the required exact
interpreter version, then select it explicitly:

```sh
.venv/bin/python tools/provision_desktop_notices.py --destination /absolute/fresh-pack --python-version X.Y.Z
export BARRY_DESKTOP_NOTICES=/absolute/fresh-pack
```

Never remove/repair an old pack merely to reuse its path. Acquisition failures
retain partial evidence without a completed manifest; retries also need a fresh path.

`notices/dependency-notices.json` binds every actual frozen native member to its
finalized PyInstaller source, exact wheel RECORD owner or host package owner.
Wheel metadata and available SBOMs are retained separately from actual membership.
Source and packaged hashes are separate because thinning, relocation and signing
can change binaries. The final signed launcher's hash is in the external
publication inventory, avoiding a circular signature inside its own resources.

Debian-family hosts preserve exact installed binary/source package versions,
copyrights and referenced common-license texts. For portable archive paths,
architecture separators in staged notice filenames are percent-encoded; the
receipt retains the original paths and exact bytes. Homebrew hosts preserve the
selected Cellar package's notices, recipe, receipt, source SBOM and configuration;
zstd's embedded MIT attribution is preserved in addition to its BSD license.
Other host/vendor libraries require the explicit hash-bound schema1
`BARRY_DESKTOP_SYSTEM_NOTICES` manifest documented by
`tools/desktop_linux_licenses.py` and `tools/desktop_macos_licenses.py`.
Unknown or ambiguous ownership is an error, not an implied MIT/LGPL grant.

The retained upstream packs explicitly mark vendor binary/source correspondence
as **not established**. They do not replace the distributor's exact source,
patches, build configuration and installation-information obligations below.

## Corresponding source

A binary distributor must provide the corresponding library source, including modifications, patches and build configuration, by a mechanism permitted by the applicable license. Preserve the exact wheel/tool identities and packaged audit alongside that source. An upstream version number or a link alone does not prove correspondence to a modified binary, and this document is not a grant for undocumented third-party changes.

Upstream source/navigation:

- Qt and Qt for Python: <https://www.qt.io/licensing/open-source-lgpl-obligations>, <https://download.qt.io/archive/qt/>, <https://code.qt.io/cgit/pyside/pyside-setup.git/>.
- FFmpeg: <https://ffmpeg.org/download.html> and <https://ffmpeg.org/legal.html>. Match the recorded version and configure flags; include any distributor patches.
- Python: <https://www.python.org/downloads/source/>. Pillow: <https://pillow.readthedocs.io/en/stable/about.html#license>.

Barry source is independently buildable with its pinned provisioning/build instructions. Distribution rights for selected model assets cover Barry's models, not these external libraries.

## Replacing/relinking Qt and codecs

The frozen application uses shared Qt/codec libraries, not an inseparable static Qt application link. Keep an unpacked copy; replace compatible shared libraries/frameworks and their required plugins in the packaged PySide6/Qt directory. On Linux that directory is below `barry-python-gui/_internal`; on macOS it is below `barry-python-gui.app/Contents/Frameworks`. Preserve compatible ABI versions and plugin layout. Library replacement is not permission to bypass Barry's C ABI validation or to claim the modified application still matches the original build receipt.

macOS signatures may need to be regenerated for replaced frameworks and the outer bundle. An owner can apply ad-hoc signatures locally; a distributor's signing/notarization is a separate operation. Do not require a signing credential from a user merely to rebuild the source or consume the unsigned static XCFramework. Document any installation/signing information necessary for the actual distributed product. Rebuilding with compatible Qt source is an alternative to drop-in replacement; do not impose restrictions on the LGPL-permitted debugging/reverse-engineering needed for those modifications.

Preserve original distribution evidence separately. A replaced library intentionally changes package hashes; do not rewrite original receipts or present modified binaries as the authenticated original release. Before distributing a binary, complete the corresponding-source, notice, replacement and installation-information review for its exact component closure. A successful Barry build or module audit alone is not legal-compliance certification.
