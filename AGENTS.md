# Agent instructions for Barry

Scope: this standalone public source tree. Start with [README.md](README.md) for application routes and supported platforms, the [source guide](docs/source-guide.md) for code ownership, and the [test guide](docs/testing.md) for the narrowest applicable check. Keep consumer instructions, contributor commands, and observable behavior in the READMEs; put agent-specific change and evidence rules here.

## Source and workspace boundaries

- Make public changes here. Keep generated-data automation in this tree; keep proprietary SDK integration, photographic qualification adapters, and private report discovery out of it. The public Qt launcher must not discover a parent workspace. Flutter apps consume the assembled package, not a second decoder or a private workspace.
- Use standard Python installation (editable for source development). Do not add `src/python/src` or the runtime package directory to `PYTHONPATH`; only the documented source-only helper roots may be exposed as needed. Do not add an import shim or a parent-workspace fallback. Keep generated output under this checkout's `build/` by default.
- Preserve the byte-preserving Git attributes: no LFS or text normalization. In a parent workspace, use its recorded submodule pin (`git submodule update --init --recursive` from the parent root when explicitly updating a checkout). When commits are authorized, commit public source before updating the parent gitlink. Publishing is separately authorized; the public pinned commit must be available before publishing the parent reference.
- Put new public non-code files in `LICENSE-ASSETS.json`; keep the standalone sdist manifest in sync where applicable. Use the [source audit](docs/release-check.md#check-and-export) for changes to the export surface.

## Build and tool custody

- Provision explicitly, then build and verify offline with the smallest applicable target. Keep maintained contents, membership, and executable modes unchanged during ordinary setup, preparation, builds, and tests. Track shared versions, locks, and upstream checksums; keep installations, machine observations, and receipts local.
- The authoritative library version is `[workspace.package].version` in
  [`Cargo.toml`](Cargo.toml). For a requested bump, run
  `python3 tools/release_version.py set X.Y.Z` from this project root to
  update the authority and its package metadata and lockfile mirrors together.
  Do not edit the mirrors independently. Verify with
  `python3 tools/release_version.py check`. A bump does not authorize tagging
  or publishing. See [Library release version](README.md#library-release-version).
- Keep `tools/browser_runtime_pins.json` as the portable schema 3 browser recipe
  and the Node floor in `tools/native-provision.json`. Only explicit browser
  provisioning may write the ignored `.tools/browser-runtime/receipt.json`
  (schema 1 envelope, closure 2). Preserve malformed receipts, do not import
  historical host inventories, and restart a command if its loaded recipe
  changes. After reprovisioning, prepare fresh commands; do not rewrite prior
  byte-exact `<output-filename>.receipts/browser-runtime.json` snapshots or use
  them in place of live authentication. Source exports and sdists carry the
  recipe, not local receipts or installations. See
  [browser custody](docs/browser-library.md#portable-browser-provisioning-and-authentication)
  for release evidence requirements.
- Allow the standard `CARGO_BUILD_JOBS` limit without changing native Rust codegen-units 1 or ThinLTO, or adding a second product scheduler. Do not claim a build or runtime speedup without measurement.
- A cross-host Apple consumption check uses the authenticated product from the selected producer, not a locally rebuilt substitute. An enabled CI lane or an emulated Android host-tool probe does not establish full-build or platform runtime acceptance. Keep the [legal and authorization boundaries](docs/native-build.md#licensing-and-authorization-boundaries) separate from verification. For Flutter registry validation, use the actual project homepage and repository rather than placeholder metadata.

## Test and evidence boundaries

- Functional checks, compile/link checks, shown UI, controlled camera ingress, physical-device execution, performance, and photographic quality are separate evidence. Report only what ran and what it proved. Use independent generated truth, never decoder outputs to select or relabel controls. Keep named-case gates separate from random percentages and benchmark samples.
- Use the opt-in quality lane only when the task calls for it. Keep frozen campaigns out of ordinary discovery; do not substitute current inputs or verdicts, overwrite original manifests/results, or erase failures and deadline misses. Read historical raw9/options5 evidence under its original schema, never as a live protocol peer.
- For source-bound mobile smokes, keep the generated manifests and sidecars with the observed output, actual commands, link receipts, and target identity (including simulator UDID, OS, and architecture where applicable). See the [Android](tools/consumers/android/README.md) and [iOS](tools/consumers/ios/README.md) harnesses for runnable checks.
