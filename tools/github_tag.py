# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Select a release only from the protected creation push for its checked-out tag."""
from collections.abc import Mapping
import json
from pathlib import Path
import subprocess

import release_version


def _version(tag: str) -> str:
    if not tag.startswith("v"):
        raise ValueError("expected a vX.Y.Z release tag")
    return release_version.validate_version(tag[1:], "release tag")


def notes(root: Path, tag: str) -> str:
    """Return the tagged chapter, without its heading or surrounding blank lines."""
    return release_version.release_notes(root, _version(tag))


def _object(root: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=root, text=True, capture_output=True)
    if result.returncode:
        raise ValueError(f"cannot resolve {args[-1]} in the checkout")
    return result.stdout.strip()


def commit(root: Path) -> str:
    """Return the tested commit, never an annotated tag object ID."""
    return _object(root, "rev-parse", "--verify", "HEAD^{commit}")


def select(root: Path, env: Mapping[str, str]) -> str | None:
    """Return the release tag or None for a snapshot; never downgrade an invalid tag."""
    event = env.get("GITHUB_EVENT_NAME")
    if event in ("pull_request", "workflow_dispatch"):
        return None
    if event != "push":
        raise ValueError("expected a push, pull request or manual dispatch")

    ref = env.get("GITHUB_REF", "")
    push = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_bytes())
    if not isinstance(push, dict) or push.get("ref") != ref:
        raise ValueError("push ref does not match the workflow ref")
    if ref.startswith("refs/heads/") and ref not in ("refs/heads/", "refs/heads/gh-pages"):
        return None
    if not ref.startswith("refs/tags/"):
        raise ValueError("ineligible push ref")
    tag = ref.removeprefix("refs/tags/")
    version = _version(tag)
    if (env.get("GITHUB_REF_PROTECTED") != "true" or push.get("created") is not True
            or push.get("deleted") is not False or push.get("forced") is not False
            or push.get("before") != "0" * 40):
        raise ValueError("release requires a protected tag creation push")

    # An annotated push can identify the ref object or its peeled commit. Do not
    # accept another object just because it also happens to peel to this commit.
    raw = _object(root, "show-ref", "--verify", "--hash", ref)
    head = commit(root)
    if raw != head and _object(root, "rev-parse", "--verify", f"{raw}^{{commit}}") != head:
        raise ValueError("tag does not resolve to the checked-out commit")
    if push.get("after") not in (raw, head) or env.get("GITHUB_SHA") not in (raw, head):
        raise ValueError("tag does not match the push and workflow SHA")
    if release_version.check_versions(root) != version:
        raise ValueError("release tag does not match the checked version")
    release_version.release_notes(root, version)
    return tag
