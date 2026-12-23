# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Exercise tag routing against disposable release metadata and local object identities."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import github_tag
import release_version


class GitHubTagTests(unittest.TestCase):
    HEAD = "a" * 40
    ANNOTATED = "b" * 40
    OTHER = "c" * 40

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.event = self.root / "event.json"
        self.changelog = self.root / release_version.CHANGELOG
        self.tag = "v" + release_version.library_version(ROOT)
        self.ref = "refs/tags/" + self.tag
        self.env = {"GITHUB_EVENT_NAME": "push", "GITHUB_EVENT_PATH": str(self.event),
                    "GITHUB_REF": self.ref, "GITHUB_SHA": self.HEAD, "GITHUB_REF_PROTECTED": "true"}
        self.push = dict(ref=self.ref, after=self.HEAD, before="0" * 40,
                         created=True, forced=False, deleted=False)
        self.objects = {self.ref: self.HEAD, "HEAD^{commit}": self.HEAD,
                        self.ANNOTATED + "^{commit}": self.HEAD, self.OTHER + "^{commit}": self.OTHER}
        self.enterContext(patch.object(subprocess, "run", self.git))

    def git(self, command, **kwargs):
        # Only the read-only local ref/object queries are available to these tests.
        if command[:-1] not in (["git", "show-ref", "--verify", "--hash"], ["git", "rev-parse", "--verify"]):
            self.fail(f"unexpected process: {command}")
        oid = self.objects.get(command[-1])
        return subprocess.CompletedProcess(command, 0 if oid else 1, f"{oid}\n" if oid else "")

    def checkout(self):
        _, sources, _ = release_version._plan(ROOT)
        for name, contents in sources.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(contents)
        self.changelog.write_text(f"## Next\n\n## {self.tag}\n\n- Tagged.\n", encoding="utf-8")

    def select(self, **push):
        self.event.write_text(json.dumps(self.push | push), encoding="utf-8")
        return github_tag.select(self.root, self.env)

    def test_only_new_protected_lightweight_or_annotated_tag_selects_release(self):
        self.checkout()
        self.assertEqual(self.select(), self.tag)
        self.objects[self.ref] = self.ANNOTATED
        for sha in (self.HEAD, self.ANNOTATED):
            for after in (self.HEAD, self.ANNOTATED):
                with self.subTest(sha=sha, after=after):
                    self.env["GITHUB_SHA"] = sha
                    self.assertEqual(self.select(after=after), self.tag)
                    self.assertEqual(github_tag.commit(self.root), self.HEAD)

    def test_snapshots_do_not_require_release_metadata_even_at_tagged_head(self):
        for event, ref in (("push", "refs/heads/main"), ("push", "refs/heads/" + self.tag),
                           ("pull_request", "refs/pull/42/merge"), ("workflow_dispatch", self.ref)):
            with self.subTest(event=event, ref=ref):
                self.env.update(GITHUB_EVENT_NAME=event, GITHUB_REF=ref)
                self.assertIsNone(self.select(ref=ref))

    def test_excluded_and_malformed_refs(self):
        for ref in ("refs/heads/gh-pages", "refs/pull/42/merge", "refs/tags/other", "refs/tags/1.1.3",
                    "refs/tags/v01.1.3", "refs/tags/v1.1.3-rc", "refs/tags/v1.1.３", "refs/tags/v1.1.3/x"):
            with self.subTest(ref=ref), self.assertRaisesRegex(ValueError, "ref|tag"):
                self.env["GITHUB_REF"] = ref
                self.select(ref=ref)

    def test_no_updates_deletions_or_unprotected_tags(self):
        for fields in (dict(created=False), dict(created=1), dict(deleted=True), dict(forced=True),
                       dict(before=self.OTHER), dict(ref="refs/heads/main")):
            with self.subTest(fields=fields), self.assertRaisesRegex(ValueError, "push"):
                self.select(**fields)
        self.env["GITHUB_REF_PROTECTED"] = "false"
        with self.assertRaisesRegex(ValueError, "protected"):
            self.select()

    def test_missing_moved_and_mismatched_objects(self):
        for raw, head, sha, after in ((None, self.HEAD, self.HEAD, self.HEAD),
                                      (self.OTHER, self.HEAD, self.HEAD, self.HEAD),
                                      (self.ANNOTATED, self.OTHER, self.ANNOTATED, self.ANNOTATED),
                                      (self.ANNOTATED, self.HEAD, self.OTHER, self.HEAD),
                                      (self.ANNOTATED, self.HEAD, self.HEAD, self.OTHER),
                                      (self.HEAD, self.HEAD, self.HEAD, self.ANNOTATED)):
            with self.subTest(raw=raw, head=head, sha=sha, after=after):
                self.objects[self.ref] = raw
                self.objects["HEAD^{commit}"] = head
                self.env["GITHUB_SHA"] = sha
                with self.assertRaisesRegex(ValueError, "resolve|SHA"):
                    self.select(after=after)

    def test_mismatch_and_projection_drift_fail_before_build(self):
        self.checkout()
        other = "refs/tags/v0.0.0" if self.tag != "v0.0.0" else "refs/tags/v0.0.1"
        self.env["GITHUB_REF"] = other
        self.objects[other] = self.HEAD
        with self.assertRaisesRegex(ValueError, "checked version"):
            self.select(ref=other)
        self.env["GITHUB_REF"] = self.ref
        manifest = self.root / release_version.NPM
        data = json.loads(manifest.read_bytes())
        data["version"] = other.split("/v")[1]
        manifest.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "package.json"):
            self.select()

    def test_notes_are_required_only_for_release_not_check_or_set(self):
        self.checkout()
        self.changelog.write_text(f"## Next\n## {self.tag}\n\n", encoding="utf-8")
        self.assertEqual(release_version.check_versions(self.root), self.tag[1:])
        self.assertEqual(release_version._plan(self.root, self.tag[1:])[0], self.tag[1:])
        with self.assertRaisesRegex(ValueError, "empty notes"):
            self.select()

    def test_exact_chapter_through_next_heading_or_eof(self):
        body = ("  - Überprüfung ✓  \r\n\r\n### Usage\r\n````md\r\n```\r\n## v1.1.3\r\n````\r\n"
                "~~~md\r\n## v1.0.0\r\n~~~\r\n- End.  ")
        for suffix in ("", "\r\n \t\r\n## v1.1.2\r\n- Older."):
            with self.subTest(suffix=suffix):
                text = ("# Changes\r\n## Next\r\nPending.\r\n```md\r\n## v2.0.0\r\n```\r\n"
                        "## v1.1.3\r\n \t\r\n" + body + suffix)
                self.changelog.write_bytes(text.encode())
                self.assertEqual(github_tag.notes(self.root, "v1.1.3"), body)

    def test_missing_empty_ambiguous_or_misordered_chapters(self):
        with self.assertRaisesRegex(ValueError, "missing release input"):
            github_tag.notes(self.root, "v1.1.3")
        for text in ("## Next\n", "## v1.1.3\nNotes", "## Next\n## v1.1.3\n \t\n## Older\nOld",
                     "## Next\n## v1.1.4\nNew\n## v1.1.3\nNotes",
                     "## Next\n## v1.1.3\nNotes\n## Older\nOld\n## v1.1.3\nMore",
                     "## Next\n~~~\n## v1.1.3\nExample\n~~~"):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "CHANGELOG.md"):
                self.changelog.write_text(text, encoding="utf-8")
                github_tag.notes(self.root, "v1.1.3")
