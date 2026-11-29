# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Private build state follows the bounded clean allowlist, not release history."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import build_clean


class PrivateBuildStateTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()

    def file(self, relative, data=b"contents"):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def receipt(self, **extra):
        value = {"schema_version": 3, "target": "rust", "target_scope": ["rust"],
                 "sources": {}, "assets": {}, "toolchains": {"files": {}},
                 "artifact_inventory": {}, **extra}
        return self.file("build/releases/current/rust/build.json", json.dumps(value).encode())

    def test_private_caches_follow_release_ownership_and_leave_diagnostics(self):
        receipt = self.receipt()
        candidates = ["build/work/current/java/maven/src/java", "build/work/current/linux-arm64/zig-cache",
                      "build/work/current/rust/cargo", "build/work/current/wasm/threads/cargo"]
        for candidate in candidates:
            self.file(candidate + "/object")
        preserved = [receipt, *(self.file(path) for path in (
            "build/releases/current/failure.json", "build/releases/old/rust/snapshot/tool.rs",
            "build/logs/current/rust/build.log", "build/transactions/current/prior-dist/old.bin",
            "build/work/current/desktop/pyinstaller/Analysis-00.toc", "build/work/current/unknown/cargo/object",
            "build/work/unowned/rust/cargo/object"))]
        before = {path: path.read_bytes() for path in preserved}
        preview = build_clean.clean(self.root, dry_run=True)
        self.assertEqual(candidates, preview["roots"])
        self.assertEqual(0, preview["removed"]["files"])
        self.assertTrue(all((self.root / name / "object").is_file() for name in candidates))
        result = build_clean.clean(self.root)
        self.assertEqual(preview["planned"], result["removed"])
        self.assertTrue(all(not (self.root / name).exists() for name in candidates))
        self.assertEqual(before, {path: path.read_bytes() for path in preserved})
        self.assertEqual([], build_clean.clean(self.root)["roots"])

    def test_schema_three_inventory_protects_private_cache_and_rejects_snapshot(self):
        relative = "build/work/current/rust/cargo/config.toml"
        config = self.file(relative, b"bound config")
        direct = self.file("target/stale")
        self.receipt(execution_config={"cargo_config": {relative: {
            "sha256": hashlib.sha256(config.read_bytes()).hexdigest(), "size": config.stat().st_size}}})
        with self.assertRaisesRegex(build_clean.CleanError, "protected inventory overlap"):
            build_clean.clean(self.root)
        self.receipt(build_snapshot={})
        with self.assertRaisesRegex(build_clean.CleanError, "unexpected build snapshot"):
            build_clean.clean(self.root)
        self.assertEqual(b"bound config", config.read_bytes())
        self.assertEqual(b"contents", direct.read_bytes())

    def test_symlinked_private_work_generation_blocks_entire_cleanup(self):
        self.receipt()
        direct = self.file("target/stale")
        kept = self.file("unrelated/rust/cargo/keep")
        alias = self.root / "build/work/current"
        alias.parent.mkdir()
        alias.symlink_to(self.root / "unrelated", target_is_directory=True)
        with self.assertRaisesRegex(build_clean.CleanError, "symlinked root or ancestor"):
            build_clean.clean(self.root)
        self.assertTrue(alias.is_symlink())
        self.assertEqual(b"contents", direct.read_bytes())
        self.assertEqual(b"contents", kept.read_bytes())
