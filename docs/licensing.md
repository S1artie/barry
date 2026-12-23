# Licensing and package contents

The canonical Barry grant is the complete [root MIT license](../LICENSE): `Copyright (c) 2026 Barry contributors`. Barry code carries the requested first-comment sentence, SPDX identifier and copyright. JSON/lockfiles, bracket-only immutable arrays and binary/generated resources instead have exact path entries in [LICENSE-ASSETS.json](../LICENSE-ASSETS.json); no blanket suffix exemption changes their license. Third-party attributions remain independent of Barry's source headers.

## Immutable data

Immutable lookup tables and fixture data retain the path-specific licenses and
provenance recorded in the asset index.

Code128 and Code39/Code93/ITF constants retain Apache-2.0 attribution. PDF417, DataBar, MaxiCode and DotCode symbol facts and named vectors retain their applicable BSD-3-Clause grants. The root [third-party summary](../THIRD-PARTY-NOTICES.md) links the retained full texts. Java grayscale controls and QR/numerical fixtures are releasable generated resources; source paths in their recorded provenance do not need to exist to run the tests.
Han Xin capacity/layout facts and pinned BWIPP GS1 test vectors retain their BSD-3-Clause and MIT notices in [NOTICE-HanXin](../src/rust/NOTICE-HanXin); no reference writer ships in Barry's runtime.

The charset fragments are Barry's packed representations of Python standard-codec mapping facts. The original `src/barry_datamatrix_tables.py`, commit `f036febde507824c9759283d1e098f0a86f27e0c`, SHA256 `ba354d67bc8c0f4aea2b2789bcbc59ed1b077472bbdeea24ff016df2a2cdc372`, documents offline Python-codec generation at lines114–117; its1707/32088/621 integer words match the three retained fragments exactly. The original `src/barry_qr_tables.py`, SHA256 `dfadb9eb02cdead55ae603d8f6a35472978daa30fb3f897d895742934c609449`, documents Shift-JIS/GB2312 generation at lines1–14; all2961/2726 packed words also match independent standard-codec regeneration. Three21-bit scalars share each packed word, with2097151 denoting an unmapped value. MIT covers Barry's representation; it is not a license grant over Python's codec implementation or ISO publications.

## Package inclusion

- **Cargo:** `src/rust/Cargo.toml` declares MIT and points `license-file` at the canonical root license. Cargo brings that external license into the packaged crate as `LICENSE`. The include list retains all Rust modules, immutable arrays and applicable barcode data notices; it does not include a parent workspace or compiled `target` tree. The resulting library crate can build outside this workspace with its declared dependencies.
- **Python library:** PEP639 metadata declares MIT and retains the root grant, asset index, third-party summary and full applicable notices. Each desktop wheel carries the `barry` runtime, the matching authenticated native library and its native notices, not generators or test tools. `MANIFEST.in` retains standalone sources, bindings, public tools/tests/examples/docs and generator notices in the local source archive; it excludes historical research, compiled results, caches and installed tools. Generator-only synthetic-testdata and retained static-vector Segno notices stay in the source archive, not library-wheel metadata or runtime package data. Installing a wheel does not compile the scanner or download a separate backend.
- **Java/AAR:** Maven declares MIT and stages the canonical license at `META-INF/LICENSE`; runtime/source/Javadoc products retain their relevant license/notices. Native dependency notices are authenticated and staged under `META-INF/barry/notices`. The Android AAR includes the license and both ABIs' notice closure, not a desktop-only license assumption. The source-tree summary/index is not needed in that exact packaged-resource contract: the actual grants and native dependency notices ship instead. Android scope changes neither the terms of the Java source nor any native dependency.
- **Browser:** the npm manifest declares MIT and limits package members to the assembled runnable closure and notices. `package_browser.mjs` copies the exact root license, boundary summary/index and authenticated dependency texts, including all core barcode data notices. Generated Wasm/glue retain the actual linked dependency obligations; npm's `license` field is not an override.
- **Flutter library:** `pub.dev` reads the package's root `LICENSE`. The assembled
  staged and registry package retains native and browser notice inventories.
  The downloadable SDK instead ships one Barry grant at `flutter/LICENSE`
  and combines the required third-party texts. Keep those texts accessible
  in the downstream app. The raw build retains the per-input evidence;
  reducing file count does not waive obligations or clear Apple rights.
- **Native/mobile:** native staging carries the canonical license and actual core/compiler/runtime/toolchain notices with its products, including static archives and XCFramework slices. Consumer system-link metadata is not a redistribution grant for operating-system libraries.
- **Flutter apps:** only standalone app source, maintained runners and grants are in the sdist. Consumer builds combine Flutter's license registry with actual staged Barry and dependency notices; template/artwork and the build-time Gradle wrapper retain their original grants. See [local Flutter app builds](flutter-apps.md); local packaging is not a distribution clearance.

Package inventories must be inspected from actual built archives. These inclusion rules are not evidence that an unbuilt product has already passed its packaging or runtime gates.

## External components and unresolved review

All 15 generated families use developer-only `zint-bindings==1.2.2` under Apache-2.0, with its bundled libzint 2.15.0 under BSD-3-Clause. Install its wheel through `.[dev]`; no separate Zint source build, CLI or writer environment variables are required. The installed distribution retains its own grants and notices; redistribution of the binding/native library has those obligations, not Barry's MIT terms. Neither is bundled in Barry's runtime library. Segno is no longer a current generation/loading dependency; its BSD-3-Clause notice remains for unchanged static QR vectors and their recorded provenance. Retained ZXing-derived decoder constants and independent regression fixtures likewise keep their notices, not a maintained hand-written dataset encoder. Other Python/npm/Cargo/Maven packages retain their own licenses and copyrights; installed dependency trees are not exported as Barry source.

For historical artifacts, retain the notices and obligations of the original release. See [earlier frozen bundles only](../THIRD-PARTY-NOTICES.md#earlier-frozen-bundles-only).

Zig's MIT grant does not implicitly cover every Apple declaration. Its0.14.1 `libSystem.tbd` has no inline grant and was last updated from SDK15.1 by commit `a68119f8f1d54b70e713e1e8ce07491ddba0f093`. Cargo-zigbuild0.20.1 also embeds iconv/charset declaration texts. Their path-specific redistribution basis remains unlocated; neighboring headers' APSL/Berkeley notices cannot establish a grant for an unmarked file. Installed tools/declarations are excluded from this source export, not distributed as BarryMIT data. This unresolved tool/declaration review is not a blanket claim that Barry binaries contain Apple implementation code; compiled runtime components and notices require their own inventory.
