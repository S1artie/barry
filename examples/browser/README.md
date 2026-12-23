# Scan an image in a browser

This example has one file input and one **Scan** button. It turns a local PNG
or JPEG into grayscale, sends one frame to a reused serial Barry worker and
prints the reads. No upload, camera access, bundler or cross-origin isolation
is needed. Selecting a file does not scan it.

## No-bundler picker

From the standalone Barry repository root, serve the example with an existing
complete Wasm package (use an absolute path):

```sh
python3 examples/browser/serve.py --package "$PWD/dist/wasm" --port 8000
```

Open <http://127.0.0.1:8000/>, choose an image and click **Scan**. Try another
image without reloading. Each submission has a 5,000 ms budget. The page shows
all committed reads, even on a partial stop, with geometry in the oriented
image, exact byte arrays where supplied and `null` for unavailable text. An
empty result means no reads from that call, not proof that the image contains
no barcode. Bad images leave a healthy worker reusable. After worker failure,
click **Scan** to create a fresh worker and submit your selected image;
nothing is retried automatically. Stop the local server with Ctrl-C.

If you need to build the package, follow the
[build prerequisites](../../docs/native-build.md#build-prerequisites), then
provision and build just the Wasm product:

```sh
.venv/bin/python tools/provision_native.py --scope wasm
.venv/bin/python tools/build.py --target wasm
```

[Read the page](index.html) and [scan code](example.mjs) together. The server
maps `./barry/` to the complete package. You can also serve both files and that
package directory over HTTPS or loopback on your own server. Don't use `file://`
or copy only the entry module. See the [browser library guide](../../docs/browser-library.md)
for options, payloads, and deployment. The example is [MIT-licensed](../../LICENSE);
keep the browser package's bundled notices.

## Production build at a subpath

The separate [TypeScript app](production/) demonstrates camera preview,
Find Regions, supplied decoding, explicit threaded execution, and a bundled app
mounted at `/lab/scanner/`. The small picker above does none of those things.

From the public repository root, start with a complete Wasm package, stable
Node 20+, npm, host `tar`, and the project's provisioned esbuild and TypeScript
in `tools/browser/node_modules`. This recipe uses the local package without
fetching from a registry:

```sh
ROOT=$PWD
PRODUCT="$ROOT/dist/wasm"
work=$(mktemp -d)
mkdir "$work/pkg"
archive=$(cd "$PRODUCT" && npm pack --offline --pack-destination "$work/pkg")
tgz="$work/pkg/$archive"
cp -R "$ROOT/examples/browser/production" "$work/app"
cd "$work/app"
npm install --offline --ignore-scripts --no-audit --no-fund --no-save "$tgz"
PATH="$ROOT/tools/browser/node_modules/.bin:$PATH" node build.mjs --tarball "$tgz"

mkdir -p "$work/site/lab"
cp -R dist "$work/site/lab/scanner"
python3 -m http.server 8001 --bind 127.0.0.1 --directory "$work/site"
```

Open <http://127.0.0.1:8001/lab/scanner/> with the trailing slash. This plain
server is for serial mode. The build type-checks the app, bundles the app code
and copies the entire Barry package to a content-addressed asset directory.
See the [deployment checklist](../../docs/browser-library.md#deploy-a-bundled-or-threaded-app)
for MIME, caching, CSP and the extra headers needed for threads.

For the maintained browser smoke, use the [provisioned engines](../../docs/browser-library.md#portable-browser-provisioning-and-authentication)
and run `tools/verify_browser_app.py --product "$PWD/dist/wasm"` with the project
interpreter from the public root. This checks the separate production sample,
not physical camera capture.
