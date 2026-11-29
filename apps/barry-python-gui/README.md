# barry-python-gui

Barry's GUI code is licensed under the [MIT License](LICENSE). Qt, PySide, Python
and other bundled components in frozen builds retain their own terms and notices.

[Barry on GitHub](https://github.com/S1artie/barry)

## Run the Qt app

The Qt app is a separate `barry-python-gui` distribution. For installed
use, take its local wheel and the exact `barry-scanner` version required in
its wheel metadata. Use the matching platform wheel for the Python process.
`WHEELHOUSE` below is a local directory with compatible Pillow, PySide6 and
their dependencies.
In an activated Python 3.12+ environment:

```sh
python -m pip install --no-index --find-links "$WHEELHOUSE" "$LIBRARY_WHEEL" "$GUI_WHEEL"
barry-backend-info
python -m barry_gui /absolute/image.png
```

The diagnostic reports the library path, process platform, ABI16, options 6
and the thirteen-family capability (`0xfee70`) without allocating a scanner.
Correct a missing or incompatible library before launching; there is no Python
decoder fallback. For headless use, [install just the platform wheel](../../docs/python-desktop.md);
no Qt distribution is needed.

If you have the matching **frozen** `desktop` product instead, use its bundled
library and GUI directly; no wheel installation is necessary.

On macOS:

```sh
dist/desktop/barry-python-gui.app/Contents/MacOS/barry-python-gui /absolute/image.png
```

On Linux:

```sh
dist/desktop/barry-python-gui/barry-python-gui /absolute/image.png
```

To produce the frozen app rather than run an existing one, explicitly provision
the `desktop` scope from the public project root as described in
[native-build](../../docs/native-build.md), then run
`.venv/bin/python tools/build.py --target desktop` offline. No `all` build is
required. The Qt source is under `apps/barry-python-gui/src/barry_gui`.

For contributor source use, install both distributions from the public project root:

```sh
.venv/bin/python -m pip install -e '.[dev]' -e ./apps/barry-python-gui
```

With dependencies and setuptools already provisioned in that interpreter, an
explicit offline editable refresh is:

```sh
.venv/bin/python -m pip install --no-index --no-deps --no-build-isolation \
  -e . -e ./apps/barry-python-gui
```

## Scan and interpret a result

Opening an image performs no inference. **Detect** requests a scan; **Find
Regions** returns geometry without payloads. The app reuses a `NativeScanner`
on its worker thread. Consume the displayed records even if the stop reason is
a deadline. A completed empty scan finished with no reads; an incomplete empty
scan stopped without a committed read. Neither proves the image has no barcode.
An unavailable text view is not an empty string; preserve binary payload bytes
independently of any display text.

For live preview the app bounds pending work, retaining at most the newest
waiting frame. A finite budget starts at submission, not camera acquisition or
worker dispatch. The analyzed image, settings generation and result belong
together; changing settings invalidates that delivery rather than interrupting
the native call. Closing stops admission and drains the worker before releasing
its owner. See the [Qt-free live example](../../examples/python/live_frames.py)
for a dedicated owner driven by `asyncio`.

Formats lists the [thirteen supported families](../../README.md#formats), including
Han Xin Code, ITF, EAN/UPC, DotCode, DataBar and MaxiCode, enabled by default.
Han Xin Code has no subtypes; Detect shows exact bytes if strict text is unavailable.
EAN/UPC options enable each subtype
independently and select a supplement policy for Detect; Find Regions ignores
the policy. Disabling EAN/UPC keeps those settings for when it is enabled again.
ITF options independently select Standard ITF, IATA 2 of 5 and ITF-14, all on
by default. Empty digit bounds impose no restriction at that end; maximum zero
excludes all ITF decodes. Invalid bounds prevent either operation from starting;
valid bounds affect only Detect, not region geometry. Disabling ITF preserves its
settings. Changes clear old results without starting a scan.
QR Code, PDF417 and GS1 DataBar have their own options submenus. QR Code
offers Model 1, Model 2 and Micro QR. Standard PDF417 includes both Full and
Compact; MicroPDF417 is a separate choice under PDF417. GS1 DataBar offers
seven choices: an Omnidirectional or Truncated result matches either switch,
and a Stacked (unspecified) result matches either Stacked switch. The result
still shows the ambiguity rather than guessing a subtype. Clear **Read linked
component** to decode only the DataBar primary, without changing Find Regions.
The switch is checked by default. The preference and subtype choices are
preserved when their parent family is turned off.

Reset formats restores all families and subtypes, reads linked components, ignores
supplements and clears digit bounds. ITF results show the physical subtype and exact digits.
EAN/UPC results show combined digits, the physical subtype and any exact suffix.
QR and PDF417 results label the observed model or variant separately from the
exact payload cell.
DotCode shows exact bytes when text is
unavailable and keeps programming data inert. DataBar results show the layout and
CC-A/CC-B status, or **Linked component unread — primary only** when only the
primary decoded. Group separators are shown as `<GS>` and additional packet IDs
and bytes are shown separately. To copy the exact text with its original group
separators, select the **Text / binary** cell in **Native results** and use
**Copy selected cells** or Ctrl+C / Cmd+C. The JSON metadata also preserves the
original text and separate packet bytes. MaxiCode includes encoded carrier
codes for modes 2/3. Mode 6 is labeled as scanner-programming data and never
executed. Find Regions shows only geometry; changing the source or filters, or
cancelling, clears decoded details.

The app's wheel and sdist can also be built independently, with the existing
provisioned packaging tools, from this app directory:

```sh
../../.venv/bin/python -m build --no-isolation --outdir /absolute/fresh/app-artifacts
```

Its metadata uses only this directory's README, local MIT `LICENSE`, and
`src/barry_gui` package (including `native/*/*` resources when present); it does
not package a duplicate `barry` runtime. The root `python` build target still
publishes only the library wheel and standalone full-source archive.

See [desktop use](../../docs/python-desktop.md) and
[distribution obligations](../../docs/gui-distribution.md), including camera
launcher metadata, Qt notices and corresponding-source/replacement requirements.
The `desktop` scope needs host native/Python/Qt prerequisites only, not Java or
independent examples. Build success does not grant publication permission.
