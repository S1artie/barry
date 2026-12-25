# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Repository-scoped GitHub REST access and one-way, draft-first release publication."""
from collections.abc import Iterator
from contextlib import closing, contextmanager
import hashlib
from http.client import HTTPException, HTTPResponse, HTTPSConnection
import json
import os
from pathlib import Path
import re
import shutil
from urllib.parse import quote, urlsplit

_API = "api.github.com"
_UPLOADS = "uploads.github.com"
_GITHUB_JSON = "application/vnd.github+json"
_STORAGE = re.compile(r"(?:release-assets|objects)\.githubusercontent\.com|"
                      r"[a-z0-9-]+\.(?:blob\.core\.windows\.net|actions\.githubusercontent\.com)")


@contextmanager
def _request(host, method, path, headers, body=None) -> Iterator[HTTPResponse]:
    # No automatic redirects, proxy credentials or replay of a disconnected write.
    try:
        with closing(HTTPSConnection(host, timeout=120, blocksize=256 * 1024)) as connection:
            connection.request(method, path, body=body, headers=headers)
            with connection.getresponse() as response:
                yield response
    except (HTTPException, OSError, ValueError):
        # Even exception text can contain a signed URL, a header or response bytes.
        raise RuntimeError(f"GitHub {method} transfer or response failed") from None


def _status(response, expected):
    if response.status != expected:
        raise RuntimeError(f"GitHub returned HTTP {response.status}, expected {expected}")


class GitHub:
    """Use only fixed GitHub origins for authenticated requests, including uploads."""

    def __init__(self, repository: str, token: str):
        if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", repository) or not token:
            raise ValueError("GitHub repository and token required")
        self.repository = repository
        self._headers = {"User-Agent": "barry-release", "Authorization": f"Bearer {token}",
                         "X-GitHub-Api-Version": "2022-11-28"}

    def _path(self, path):
        if path.startswith("/") or ".." in path.partition("?")[0].split("/"):
            raise ValueError("expected a repository-relative API path")
        return f"/repos/{self.repository}/{path}"

    def _json(self, method, path, *, data=None, stream=None):
        headers = {**self._headers, "Accept": _GITHUB_JSON}
        host, body = _API, None
        if stream is not None:
            host, body = _UPLOADS, stream
            headers["Content-Type"] = "application/octet-stream"
            headers["Content-Length"] = str(os.fstat(stream.fileno()).st_size)
        elif data is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(data).encode()
        with _request(host, method, self._path(path), headers, body) as response:
            _status(response, 201 if method == "POST" else 200)
            return json.load(response), 'rel="next"' in response.getheader("Link", "")

    def get(self, path: str):
        return self._json("GET", path)[0]

    def pages(self, path: str) -> Iterator[dict]:
        """Iterate list endpoints; never send credentials to a server-supplied Link URL."""
        number = 1
        while True:
            values, more = self._json("GET", f"{path}?per_page=100&page={number}")
            if not isinstance(values, list):
                raise ValueError("expected a GitHub list response")
            for item in values:
                yield _object(item)
            if not more:
                return
            number += 1

    @contextmanager
    def _binary(self, path: str, *, accept: str) -> Iterator[HTTPResponse]:
        headers = {**self._headers, "Accept": accept}
        with _request(_API, "GET", self._path(path), headers) as response:
            if response.status == 200:
                yield response
                return
            _status(response, 302)
            target = urlsplit(response.getheader("Location", ""))
            if target.scheme != "https" or not _STORAGE.fullmatch(target.netloc) or target.fragment:
                raise RuntimeError("unexpected GitHub download redirect")
        # The signed storage URL needs neither the token nor any other GitHub headers.
        resource = target.path + ("?" + target.query if target.query else "")
        with _request(target.netloc, "GET", resource, {}) as response:
            _status(response, 200)
            yield response

    def download(self, path: str, dest: Path) -> None:
        # Actions negotiates the signed redirect with the REST media type, not the file type.
        with self._binary(path, accept=_GITHUB_JSON) as response, dest.open("xb") as output:
            shutil.copyfileobj(response, output, length=1024 * 1024)
            if response.length:
                raise RuntimeError("truncated GitHub download")

    def asset_digest(self, asset_id: int) -> str:
        with self._binary(f"releases/assets/{asset_id}", accept="application/octet-stream") as response:
            return "sha256:" + hashlib.file_digest(response, "sha256").hexdigest()

    def create_draft(self, tag: str, notes: str) -> dict:
        data = {"tag_name": tag, "name": tag, "body": notes, "draft": True, "prerelease": False}
        return _object(self._json("POST", "releases", data=data)[0])

    def upload(self, release_id: int, file: Path) -> dict:
        path = f"releases/{release_id}/assets?name={quote(file.name, safe='')}"
        with file.open("rb") as stream:
            return _object(self._json("POST", path, stream=stream)[0])

    def publish_draft(self, release_id: int) -> dict:
        return _object(self._json("PATCH", f"releases/{release_id}", data={"draft": False})[0])


def _object(value) -> dict:
    if not isinstance(value, dict):
        raise ValueError("expected a GitHub object")
    return value


def _id(item: dict) -> int:
    value = item.get("id")
    if type(value) is not int or value <= 0:
        raise ValueError("invalid GitHub object ID")
    return value


def producer_run(api, repository, run_id):
    run = _object(api.get(f"actions/runs/{run_id}"))
    if (_id(run) != run_id or run["repository"]["full_name"] != repository
            or run["path"] != ".github/workflows/docker-build.yml"
            or type(run["run_attempt"]) is not int or run["run_attempt"] < 1
            or not re.fullmatch("[a-f0-9]{40}", run["head_sha"])):
        raise ValueError("Expected the selected Docker full build in this repository")
    return run


def require_tag(run, repository, tag, sha):
    # The REST head_branch can be null for tags. Both callers also check the exact Actions ref.
    if (run["event"] != "push" or run["head_repository"]["full_name"] != repository
            or run["head_branch"] not in (None, tag) or run["head_sha"] != sha
            or run["status"] not in ("waiting", "in_progress") or run["conclusion"] is not None):
        raise ValueError("Expected the active tagged producer at the selected commit")


def resolve_tag(api: GitHub, tag: str) -> str:
    """Peel the exact remote ref, including nested annotated tags, to a commit."""
    ref = _object(api.get(f"git/ref/tags/{quote(tag, safe='')}"))
    if ref.get("ref") != f"refs/tags/{tag}":
        raise ValueError("GitHub returned another tag")
    seen = set()
    while True:
        target = _object(ref.get("object"))
        sha = target.get("sha")
        if not isinstance(sha, str) or not re.fullmatch("[0-9a-f]{40}", sha) or sha in seen:
            raise ValueError("invalid GitHub tag target")
        if target.get("type") == "commit":
            return sha
        if target.get("type") != "tag":
            raise ValueError("GitHub tag does not resolve to a commit")
        seen.add(sha)
        ref = _object(api.get(f"git/tags/{sha}"))
        if ref.get("sha") != sha:
            raise ValueError("GitHub returned another annotated tag")


def _matching(api, tag):
    # Unlike GET releases/tags/{tag}, the write-authorized listing also includes drafts.
    for item in api.pages("releases"):
        if not isinstance(item.get("tag_name"), str):
            raise ValueError("missing GitHub release tag")
        if item["tag_name"] == tag:
            yield item


def _state(item):
    draft = item.get("draft")
    status = "draft" if draft is True else "published" if draft is False else "unknown"
    assets = item.get("assets")
    count = f", {len(assets)} assets" if isinstance(assets, list) else ""
    return f"release {_id(item)} ({status}{count})"


def _check_tag(api, tag, sha, draft_id=None):
    found = False
    for item in _matching(api, tag):
        if found or _id(item) != draft_id or item.get("draft") is not True:
            raise ValueError(f"conflicting {_state(item)} for {tag}")
        found = True
    if draft_id is not None and not found:
        raise ValueError("new draft no longer listed for this tag")
    # Do this last before each state transition. Protected refs and serialized
    # writers are essential: the release API has no atomic ref precondition.
    if resolve_tag(api, tag) != sha:
        raise ValueError("GitHub tag moved from the tested commit")


def _metadata(release, release_id, tag, notes, *, draft):
    if (_id(release) != release_id or release.get("tag_name") != tag or release.get("name") != tag
            or release.get("body") != notes or release.get("draft") is not draft
            or release.get("prerelease") is not False):
        raise ValueError("GitHub release identity, notes or publication state changed")


def _verify(api, release_id, candidate, notes, uploaded, *, draft):
    expected = candidate["assets"]
    seen = set()
    for item in api.pages(f"releases/{release_id}/assets"):
        name = item.get("name")
        if (not isinstance(name, str) or name in seen or uploaded.get(_id(item)) != name
                or item.get("state") != "uploaded" or type(item.get("size")) is not int
                or item["size"] != expected[name]["size"]):
            raise ValueError("unexpected, duplicate or incomplete GitHub release asset")
        seen.add(name)
        digest = item.get("digest")
        if digest is None:
            digest = api.asset_digest(item["id"])
        if digest != "sha256:" + expected[name]["sha256"]:
            raise ValueError(f"GitHub release digest differs for {name}")
    if seen != expected.keys():
        raise ValueError("missing GitHub release assets")
    release = _object(api.get(f"releases/{release_id}"))
    _metadata(release, release_id, candidate["tag"], notes, draft=draft)
    assets = release.get("assets")
    if (not isinstance(assets, list) or len(assets) != len(uploaded)
            or {_id(_object(item)): item.get("name") for item in assets} != uploaded):
        raise ValueError("GitHub release inventory changed during verification")
    return release


def _observe(api, tag, release_id):
    """Read only. Even a matching draft after a lost POST isn't ours to adopt."""
    try:
        if release_id is not None:
            return _state(_object(api.get(f"releases/{release_id}")))
        return ", ".join(_state(item) for item in _matching(api, tag)) or "no matching release observed"
    except (RuntimeError, ValueError, OSError):
        return "remote state unavailable"


def publish(api: GitHub, candidate: dict, directory: Path, notes: str) -> str:
    """Promote an authorized, locally verified candidate. Never resume or replace a draft."""
    from release_packages import downloads

    tag, sha = candidate["tag"], candidate["sha"]
    if (candidate["repository"] != api.repository or tag != "v" + candidate["version"]
            or candidate["assets"].keys() != downloads(candidate["version"], tested=True)
            or hashlib.sha256(notes.encode()).hexdigest() != candidate["notes_sha256"]):
        raise ValueError("GitHub release does not match the approved candidate")
    _check_tag(api, tag, sha)
    release_id = None
    step = "creating draft"
    try:
        draft = api.create_draft(tag, notes)
        release_id = _id(draft)
        _metadata(draft, release_id, tag, notes, draft=True)
        if draft.get("assets") != []:
            raise ValueError("expected a new, empty GitHub draft")
        uploaded = {}
        for name in sorted(candidate["assets"]):
            step = f"uploading {name}"
            item = api.upload(release_id, directory / name)
            if item.get("name") != name or item.get("state") != "uploaded" or _id(item) in uploaded:
                raise ValueError("unexpected GitHub upload acknowledgement")
            uploaded[item["id"]] = name
        step = "verifying draft"
        _verify(api, release_id, candidate, notes, uploaded, draft=True)
        _check_tag(api, tag, sha, release_id)
        step = "publishing draft"
        _metadata(api.publish_draft(release_id), release_id, tag, notes, draft=False)
        step = "verifying publication"
        release = _verify(api, release_id, candidate, notes, uploaded, draft=False)
        url = f"https://github.com/{api.repository}/releases/tag/{tag}"
        if release.get("html_url") != url or resolve_tag(api, tag) != sha:
            raise ValueError("published URL or tag differs from candidate")
        return url
    except (RuntimeError, ValueError, OSError) as exc:
        observed = _observe(api, tag, release_id)
        identity = tag if release_id is None else f"{tag}, release {release_id}"
        raise RuntimeError(f"Stopped {step} ({identity}): {exc}. Observed: {observed}. "
                           "Reconcile on GitHub before any further writes.") from exc
