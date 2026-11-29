# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Serve only this example and one explicit Wasm package on loopback.

No build, discovery, package rewriting or parent-workspace access is performed.
Every requested file is resolved inside its selected root, including symlinks.
"""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import mimetypes
from pathlib import Path
from urllib.parse import unquote, urlsplit


def main():
    """Parse an absolute existing package directory and serve until interrupted."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--package', required=True, type=Path)
    parser.add_argument('--port', type=int, default=8000)
    args = parser.parse_args()
    if not args.package.is_absolute() or not args.package.is_dir():
        parser.error('--package must be an absolute existing Wasm package directory')
    if not (args.package / 'index.mjs').is_file():
        parser.error('--package must contain the real package/index.mjs')
    if not 1 <= args.port <= 65535:
        parser.error('--port must be in 1..65535')
    package = args.package.resolve()
    example = Path(__file__).resolve().parent

    class Handler(BaseHTTPRequestHandler):
        """Serve regular files only; isolation headers cover errors and modules too."""
        def end_headers(self):
            """Enable explicit shared-memory workers without cross-origin resources."""
            self.send_header('Cross-Origin-Opener-Policy', 'same-origin')
            self.send_header('Cross-Origin-Embedder-Policy', 'require-corp')
            self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Cache-Control', 'no-store')
            super().end_headers()

        def do_GET(self):
            """Map /barry to the exact package, rejecting traversal/symlink escape."""
            self.serve_file(False)

        def do_HEAD(self):
            """Return the same resource metadata without its body."""
            self.serve_file(True)

        def serve_file(self, head):
            """Confine decoded paths before reading; never provide directory listings."""
            path = unquote(urlsplit(self.path).path)
            if '\\' in path or '\x00' in path:
                self.send_error(400); return
            if path.startswith('/barry/'):
                root, relative = package, path[len('/barry/'):]
            else:
                root, relative = example, path.lstrip('/') or 'index.html'
                if relative not in {'index.html', 'example.mjs'}:
                    self.send_error(404); return
            try:
                selected = (root / relative).resolve(strict=True)
                if not selected.is_relative_to(root) or not selected.is_file():
                    self.send_error(404); return
                body = selected.read_bytes()
            except (OSError, ValueError, RuntimeError):
                self.send_error(404); return
            mime = {'.wasm': 'application/wasm', '.mjs': 'text/javascript'}.get(
                selected.suffix, mimetypes.guess_type(str(selected))[0] or 'application/octet-stream')
            self.send_response(200)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            if not head:
                self.wfile.write(body)

    server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    print(f'Open http://127.0.0.1:{args.port}/ — package: {package}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
