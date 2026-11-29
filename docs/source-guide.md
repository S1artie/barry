# Source guide

One maintained Rust implementation owns recognition and coordination. Bindings validate transport/lifetime rules and copy independent results; they do not implement alternate readers.

| Path | Responsibility |
| --- | --- |
| `src/rust/src/linear` | Linear run/gray decoding and physical-line consensus |
| `src/rust/src/{qr,datamatrix,pdf417,aztec,maxicode}` | Pixel-derived geometry, correction, validation and payload parsing |
| `src/rust/src/cnn` | Selected binary32 CNN and bounded reusable activation arena |
| `src/rust/src/{execution,pipeline}` | Shared caller-inclusive pool, family actors, original deadlines, deterministic retirement |
| `src/rust/src/assets` | Immutable parameters/tables; bracket-only array fragments are data |
| `src/rust/src/{lib,options,ffi,jni}.rs` | Independent Rust records and options, C ABI16 and JNI12 boundaries |
| `src/rust/src/databar` | Borrowed grayscale DataBar fits, primary/row assembly and linked Composite association |
| `src/rust/src/dotcode` | Original-pixel alternating dot lattice, grid/priming validation and payload grammar |
| `src/rust/src/hanxin` | Han Xin Code finder geometry and source-backed interoperability decoding |
| `src/rust/src/prime_rs.rs` | Shared shortened prime-field error/erasure correction for PDF417 and DotCode |
| `bindings/c/barry.h` | C/C++ allocation, buffer and result contract |
| `src/java` | Java8 public facade and authenticated packaged native loading |
| `src/wasm` | SIMD Wasm, ESM/types and explicit serial/threaded workers |
| `src/flutter` | Dart API, ABI16 bindings, native thread-owner and code-asset hook, browser worker integration |
| `src/python/src/barry` | ML-free runtime package under the standard `src/python/src` setuptools package root |
| `tests/barry_testdata` | Source-only deterministic random generators and authenticated named deviations in `special_cases` |
| `tools/developer/barry_developer` | Source-only optional offline checkpoint/training support, never production decoding |
| `cnn/models` | Retained selected checkpoints; not runtime package data |
| `apps/barry-python-gui/src/barry_gui` | Independent Qt app: exact analyzed-frame presentation and asynchronous owner draining |
| `apps/barry-java-gui` | Separate Swing sample |
| `apps/barry-flutter-mobile`, `apps/barry-flutter-gui` | Independent Flutter scanner and workbench consumers of the assembled package |
| `apps/barry-flutter-common` | Shared pixels, format options, exact-result display and geometry for the Flutter samples |
| `tools` | Public provisioning, offline builds, artifact audits and functional consumer preparation |
| `tools/generated_special_cases.py` | Shared independent special truth, fresh-owner execution, durable exact coverage and replay |
| `examples` | Independent consumers of the public APIs |

The five language directories above are the maintained library roots in `src/`;
Python's package lives under `src/python/src/barry`. Install the runtime
with the selected interpreter's standard editable installation for development;
applications can use the [platform wheel with bundled native library](python-desktop.md) without
a checkout. Never add runtime source paths to `PYTHONPATH` as a substitute. Generators, developer tools and app
source tests explicitly expose `tests`, `tools/developer`, and the app's `src`,
respectively. The library wheel contains only `barry`; the full-source sdist
retains the helpers, checkpoints and independently packaged app.

Recognition preserves separately rounded binary32 operations and ordered reductions; geometry/decoder stages use their declared precision. Parameters are immutable/shared, not copied per scanner. Fixed scratch belongs to its execution owner; borrowed image readers drain before public return or resource release.

EAN/UPC recovery samples source-valid grayscale rays, lightly smooths the
observations, and interpolates thresholds from overlapping local extrema
windows. Hysteresis admits measured subpixel crossings. If that misses, an
image-side slope filter finds weak but still observable transitions. Forward
and reverse width sequences enter the shared retail run reader. It checks observed guards
and quiet runs, compares widths to the standard module counts, then validates
the independently selected parity and digits by checksum. Recovery requires
agreement across separated physical lines; a second threshold on the same ray
does not add a vote. Recovery does not infer missing transitions when blur
merges narrow bars and spaces.

Keep the boundary between extracting image evidence and recognizing a symbol.
No EAN/UPC path may score observed or transformed intensities against a
pattern-derived intensity waveform, whether stored, generated, reconstructed
or expressed as an equivalent transform. This includes candidate screening,
guard acquisition, cached-geometry revalidation, retries and final validation
on all targets. Review the inputs to those decisions when changing retail
code or assets. Standard run-width tables and independently generated test
images remain allowed.

Full and Compact PDF417 use observed guard-edge slopes to direct the far-edge
search. If the initial start-bar trace fails, recovery reuses the verified
guard normal and fits a straight line to original-pixel crossings, preventing
nearby label edges from pulling the trace around a corner. Every recovered
proposal still needs opposite framing, layout and quiet-zone evidence under the
original deadline. MicroPDF417 retains its separate RAP admission.

Tests use generated/embedded vectors and temporary constructed files. The standalone
desktop launcher does not discover reports; an embedding application may supply a provider.

Build and test outputs are not source. Tool acquisition is explicit except for required Android NDK setup; default caches and outputs live inside this project. Android-selected builds may acquire the verified pinned NDK and accept only its package-required agreement. Releasing source and testing an artifact are separate actions: package inventories, exact target scope, dependencies and real consumers must all be verified before claiming a distribution works.
