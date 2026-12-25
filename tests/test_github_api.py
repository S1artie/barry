# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Exercise the real HTTP client against in-memory GitHub exchanges, never a network."""
import hashlib
from http.client import HTTPConnection, parse_headers
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import github_api
import release_packages


REPO = "owner/barry"
TAG = "v1.1.3"
SHA = "c" * 40
NOTES = "### Changes\n\n- Markdown and Unicode: café\n- `$(false)`"
URL = f"https://github.com/{REPO}/releases/tag/{TAG}"
NEXT = '<https://other.invalid/repositories/123/releases?page=2>; rel="next"'


def response(data, status=200, **headers):
    body = data if isinstance(data, bytes) else json.dumps(data).encode()
    headers.setdefault("Content-Length", len(body))
    head = f"HTTP/1.1 {status} Reply\r\n" + "".join(f"{key}: {value}\r\n" for key, value in headers.items())
    return BytesIO(head.encode() + b"\r\n" + body)


def offline(handler):
    """Keep http.client's serialization, streaming, header handling and disconnect behavior."""
    class Socket(BytesIO):
        sendall = BytesIO.write

        def makefile(self, mode):
            self.seek(0)
            method, target, _ = self.readline().decode().split()
            headers = parse_headers(self)
            return handler(method, target, headers, self.read())

    class OfflineConnection(HTTPConnection):
        default_port = 443

        def connect(self):
            self.sock = Socket()

    return patch.object(github_api, "HTTPSConnection", OfflineConnection)


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.api = github_api.GitHub(REPO, "private-token")
        self.requests = []
        self.replies = []

        def exchange(method, path, headers, body):
            self.requests.append((path, headers))
            return self.replies.pop(0)

        self.enterContext(offline(exchange))
        self.dest = Path(self.enterContext(tempfile.TemporaryDirectory())) / "artifact.zip"

    def test_signed_download_uses_no_github_credentials_and_never_extracts(self):
        target = "https://production.blob.core.windows.net/container/file?sig=private%2Bsignature"
        raw = b"PK\x03\x04\x00\xff"
        self.replies.extend([response(b"", 302, Location=target), response(raw), response(b"replaced")])
        self.api.download("actions/artifacts/9/zip", self.dest)
        self.assertEqual(self.dest.read_bytes(), raw)
        (path, first), (resource, second) = self.requests
        self.assertEqual(path, f"/repos/{REPO}/actions/artifacts/9/zip")
        self.assertEqual(first["Authorization"], "Bearer private-token")
        self.assertEqual(first["Accept"], "application/vnd.github+json")
        self.assertEqual(resource, "/container/file?sig=private%2Bsignature")
        self.assertEqual(second["Host"], "production.blob.core.windows.net")
        self.assertNotIn("Authorization", second)
        with self.assertRaises(RuntimeError):
            self.api.download("actions/artifacts/9/zip", self.dest)
        self.assertEqual(self.dest.read_bytes(), raw)

    def test_artifact_media_type_error_stops_before_writing(self):
        self.replies.append(response({"message": "Unsupported Media Type"}, 415))
        with self.assertRaisesRegex(RuntimeError, "HTTP 415"):
            self.api.download("actions/artifacts/9/zip", self.dest)
        self.assertFalse(self.dest.exists())

    def test_redirect_policy_http_errors_and_truncation(self):
        for origin in ("http://release-assets.githubusercontent.com", "https://objects.githubusercontent.com.evil.test",
                       "https://user@production.blob.core.windows.net", "https://127.0.0.1"):
            self.replies.append(response(b"", 302, Location=origin + "/file?sig=private"))
            with self.subTest(origin=origin), self.assertRaises(RuntimeError) as caught:
                self.api.download("actions/artifacts/9/zip", self.dest)
            self.assertNotIn("private", str(caught.exception))
        self.replies.append(response(b"private-token", 403))
        with self.assertRaisesRegex(RuntimeError, "403") as caught:
            self.api.get("releases")
        self.assertNotIn("private", str(caught.exception))
        self.replies.append(response(b"partial", **{"Content-Length": 100}))
        with self.assertRaisesRegex(RuntimeError, "truncated"):
            self.api.download("actions/artifacts/9/zip", self.dest)

    def test_asset_pages_stay_on_github_and_reject_malformed_inventory(self):
        path = "releases/42/assets"
        self.replies.extend([response([{"id": 7}], Link=NEXT), response([{"id": 9}]),
                             response({"error": "inventory unavailable"})])
        self.assertEqual(list(self.api.pages(path)), [{"id": 7}, {"id": 9}])
        self.assertEqual(self.requests[-1][0], f"/repos/{REPO}/{path}?per_page=100&page=2")
        self.assertEqual(self.requests[-1][1]["Host"], "api.github.com")
        with self.assertRaisesRegex(ValueError, "list response"):
            list(self.api.pages(path))

    def test_annotated_tag_chain_and_invalid_targets(self):
        first, second = "a" * 40, "b" * 40
        ref = {"ref": f"refs/tags/{TAG}", "object": {"type": "tag", "sha": first}}
        self.replies.extend([response(ref), response({"sha": first, "object": {"type": "tag", "sha": second}}),
                             response({"sha": second, "object": {"type": "commit", "sha": SHA}})])
        self.assertEqual(github_api.resolve_tag(self.api, TAG), SHA)
        self.assertEqual([path for path, _ in self.requests], [f"/repos/{REPO}/git/ref/tags/{TAG}",
                         f"/repos/{REPO}/git/tags/{first}", f"/repos/{REPO}/git/tags/{second}"])
        for target in ({"type": "tree", "sha": SHA}, {"type": "tag", "sha": first},
                       {"type": "commit", "sha": "short"}):
            self.replies.extend([response(ref), response({"sha": first, "object": target})])
            with self.subTest(target=target), self.assertRaises(ValueError):
                github_api.resolve_tag(self.api, TAG)


class Repository:
    """Remote release state is independent of the approved files and the publisher."""

    def __init__(self):
        self.sha = SHA
        self.release = None
        self.other = None
        self.files = {}
        self.writes = []
        self.readbacks = []

    def request(self, method, target, headers, body):
        url = urlsplit(target)
        path = url.path.removeprefix(f"/repos/{REPO}/")
        query = parse_qs(url.query)
        upload = method == "POST" and path == "releases/17/assets"
        if headers["Host"] != ("uploads.github.com" if upload else "api.github.com"):
            raise AssertionError("unexpected request origin")
        if headers["Authorization"] != "Bearer private-token":
            raise AssertionError("missing authentication")
        if method != "GET":
            self.writes.append((method, path))
        if method == "GET" and path == f"git/ref/tags/{TAG}":
            if self.sha is None:
                return response({}, 404)
            return response({"ref": f"refs/tags/{TAG}", "object": {"type": "commit", "sha": self.sha}})
        if method == "GET" and path == "releases":
            if query["page"] == ["2"]:
                return response([self.other])
            current = [self.release] if self.release else [{"id": 1, "tag_name": "v1.0.0", "draft": False}]
            return response(current, Link=NEXT if self.other else "")
        if method == "POST" and path == "releases":
            self.release = {**json.loads(body), "id": 17, "assets": [], "html_url": URL}
            return response(self.release, 201)
        if upload:
            if not self.release["draft"] or int(headers["Content-Length"]) != len(body):
                raise AssertionError("upload to published release or wrong length")
            name = query["name"][0]
            if name in self.files:
                return response({}, 422)
            self.files[name] = body
            item = {"name": name, "id": 70 + len(self.files), "size": len(body), "state": "uploaded",
                    "digest": "sha256:" + hashlib.sha256(body).hexdigest()}
            self.release["assets"].append(item)
            return response(item, 201)
        if method == "GET" and path == "releases/17/assets":
            self.readbacks.append(self.release["draft"])
            return response(self.release["assets"])
        if method == "GET" and path == "releases/assets/71":
            asset = self.release["assets"][0]
            return response(self.files[asset["name"]] if headers["Accept"] == "application/octet-stream" else asset)
        if method == "GET" and path == "releases/17":
            return response(self.release)
        if method == "PATCH" and path == "releases/17" and json.loads(body) == {"draft": False}:
            if self.other or not self.release["draft"] or self.readbacks != [True]:
                raise AssertionError("conflicting, repeated or premature publication")
            self.release["draft"] = False
            return response(self.release)
        raise AssertionError(f"unexpected request {method} {target}")


class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.files = {name: b"\x00\xff" + name.encode() for name in release_packages.downloads(TAG[1:], tested=True)}
        assets = {}
        for index, (name, data) in enumerate(self.files.items(), 1):
            (self.directory / name).write_bytes(data)
            assets[name] = {"id": index, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        self.candidate = {"repository": REPO, "sha": SHA, "version": TAG[1:], "tag": TAG, "assets": assets,
                          "notes_sha256": hashlib.sha256(NOTES.encode()).hexdigest()}

    def publish(self, remote, *, after_upload=None, after_publish=None, lose=None):
        def exchange(method, target, headers, body):
            reply = remote.request(method, target, headers, body)
            if method != "GET":
                if len(remote.writes) == 14 and after_upload:
                    after_upload(remote)
                if method == "PATCH" and after_publish:
                    after_publish(remote)
                if len(remote.writes) == lose:
                    return BytesIO()  # Peer closed after the write, before the HTTP status line.
            return reply

        with offline(exchange):
            api = github_api.GitHub(REPO, "private-token")
            return github_api.publish(api, self.candidate, self.directory, NOTES)

    def test_publish_exact_downloads_and_read_back_missing_server_digest(self):
        remote = Repository()
        result = self.publish(remote, after_upload=lambda r: r.release["assets"][0].pop("digest"))
        self.assertEqual(result, URL)
        self.assertEqual(remote.release["name"], TAG)
        self.assertEqual(remote.release["tag_name"], TAG)
        self.assertEqual(remote.release["body"], NOTES)
        self.assertIs(remote.release["prerelease"], False)
        self.assertEqual(remote.readbacks, [True, False])
        self.assertEqual(remote.files, self.files)
        self.assertEqual(remote.writes, [("POST", "releases")] + [("POST", "releases/17/assets")] * 13
                         + [("PATCH", "releases/17")])

    def test_collision_on_later_page_before_and_after_creation(self):
        for draft in (True, False):
            collision = {"id": 99, "tag_name": TAG, "draft": draft}
            with self.subTest(draft=draft):
                remote = Repository()
                remote.other = collision
                with self.assertRaisesRegex(ValueError, "conflicting release 99"):
                    self.publish(remote)
                self.assertEqual(remote.writes, [])
                remote = Repository()
                with self.assertRaisesRegex(RuntimeError, "conflicting release 99"):
                    self.publish(remote, after_upload=lambda r: setattr(r, "other", collision))
                self.assertIs(remote.release["draft"], True)

    def test_missing_or_moved_ref_never_creates_a_tag_or_publishes(self):
        for sha in (None, "d" * 40):
            with self.subTest(sha=sha):
                remote = Repository()
                remote.sha = sha
                with self.assertRaises((ValueError, RuntimeError)):
                    self.publish(remote)
                self.assertEqual(remote.writes, [])
                remote = Repository()
                with self.assertRaisesRegex(RuntimeError, "verifying draft"):
                    self.publish(remote, after_upload=lambda r: setattr(r, "sha", sha))
                self.assertIs(remote.release["draft"], True)

    def test_remote_drift_leaves_the_new_draft_unpublished(self):
        def substitute(remote):
            item = remote.release["assets"][0]
            item["digest"] = None
            remote.files[item["name"]] = b"substituted"

        for change in (lambda r: r.release.update(name="Barry 1.1.3"), lambda r: r.release.update(body="other"),
                       lambda r: r.release.update(tag_name="v1.1.4"), lambda r: r.release.update(prerelease=True),
                       lambda r: r.release["assets"].pop(), lambda r: r.release["assets"].append(r.release["assets"][0]),
                       lambda r: r.release["assets"][0].update(name="extra"), lambda r: r.release["assets"][0].update(id=9),
                       lambda r: r.release["assets"][0].update(size=999), lambda r: r.release["assets"][0].update(state="starter"),
                       lambda r: r.release["assets"][0].update(digest="sha256:" + "0" * 64), substitute):
            remote = Repository()
            with self.subTest(change=change), self.assertRaisesRegex(RuntimeError, "verifying draft"):
                self.publish(remote, after_upload=change)
            self.assertIs(remote.release["draft"], True)

    def test_upload_error_leaves_only_the_acknowledged_assets(self):
        class FailedUpload(Repository):
            def request(self, method, target, headers, body):
                if method == "POST" and len(self.files) == 2:
                    self.writes.append((method, target))
                    return response(b"private-token", 502)
                return super().request(method, target, headers, body)

        remote = FailedUpload()
        with self.assertRaisesRegex(RuntimeError, "HTTP 502.*draft, 2 assets") as caught:
            self.publish(remote)
        self.assertNotIn("private-token", str(caught.exception))
        self.assertEqual(len(remote.writes), 4)

    def test_lost_create_partial_upload_and_lost_publication_are_only_reconciled(self):
        for write, state in ((1, "draft, 0 assets"), (4, "draft, 3 assets"), (15, "published, 13 assets")):
            remote = Repository()
            with self.subTest(write=write), self.assertRaises(RuntimeError) as caught:
                self.publish(remote, lose=write)
            self.assertIn(f"Observed: release 17 ({state})", str(caught.exception))
            self.assertNotIn("private-token", str(caught.exception))
            self.assertEqual(len(remote.writes), write)

    def test_final_readback_drift_cannot_report_success_or_trigger_repairs(self):
        remote = Repository()
        with self.assertRaisesRegex(RuntimeError, "published, 12 assets"):
            self.publish(remote, after_publish=lambda r: r.release["assets"].pop())
        self.assertEqual(remote.writes.count(("PATCH", "releases/17")), 1)


if __name__ == "__main__":
    unittest.main()
