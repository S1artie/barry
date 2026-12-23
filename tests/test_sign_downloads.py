# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Offline interoperability tests with disposable OpenSSH identities only."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


TOOL = Path(__file__).resolve().parents[1] / "tools/sign_downloads.py"


@unittest.skipUnless(shutil.which("ssh-keygen"), "optional signing needs OpenSSH ssh-keygen")
class DownloadSignatureTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.downloads = self.root / "verified downloads"
        self.downloads.mkdir()
        version = "1.2.3-202612221010-a12bc34"
        archive = self.downloads / f"barry-native-{version}.tar.zst"
        archive.write_bytes(b"selected download")
        self.sums = self.downloads / f"barry-distribution-{version}-SHA256SUMS"
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        self.sums.write_bytes(f"{digest}  {archive.name}\n".encode())
        self.signature = self.root / f"{self.sums.name}.sig"
        self.key, self.trust = self.identity("publisher")

    def identity(self, name):
        key = self.root / name
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", name, "-f", key],
                       stdin=subprocess.DEVNULL, check=True)
        trust = self.root / f"{name}.allowed_signers"
        trust.write_bytes(b"barry-release " + key.with_suffix(".pub").read_bytes())
        return key, trust

    def invoke(self, action, *options, succeeds=True):
        result = subprocess.run([sys.executable, TOOL, action, self.sums, *options], cwd=self.root,
                                stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, succeeds, result.stdout + result.stderr)

    def sign(self):
        self.invoke("sign", "--key", self.key, "--signature", self.signature)

    def verify(self, trust, *, succeeds=True):
        self.invoke("verify", "--allowed-signers", trust, "--signature", self.signature, succeeds=succeeds)

    def test_external_signature_verifies_without_checkout_and_preserves_selection(self):
        before = {path: path.read_bytes() for path in self.downloads.iterdir()}
        self.sign()
        self.verify(self.trust)
        subprocess.run(["ssh-keygen", "-Y", "verify", "-f", self.trust, "-I", "barry-release",
                        "-n", "barry-downloads", "-s", self.signature], cwd=self.root,
                       input=before[self.sums], capture_output=True, check=True)
        self.assertEqual({path: path.read_bytes() for path in self.downloads.iterdir()}, before)

    def test_wrong_trust_changed_list_and_missing_signature_fail_closed(self):
        self.sign()
        _, other = self.identity("unrelated")
        self.verify(other, succeeds=False)
        original = self.sums.read_bytes()
        self.sums.write_bytes(original.replace(b"  barry-native-", b"  barry-python-"))
        self.verify(self.trust, succeeds=False)
        self.sums.write_bytes(original)
        self.signature.unlink()
        self.verify(self.trust, succeeds=False)

    def test_no_implicit_identity_or_trust_from_downloads(self):
        self.invoke("sign", "--signature", self.signature, succeeds=False)
        self.assertFalse(self.signature.exists())
        self.sign()
        self.invoke("verify", "--signature", self.signature, succeeds=False)
        supplied = self.downloads / "allowed_signers"
        shutil.copyfile(self.trust, supplied)
        self.verify(supplied, succeeds=False)

    def test_cannot_add_to_verified_set_or_replace_an_existing_signature(self):
        internal = self.downloads / self.signature.name
        self.invoke("sign", "--key", self.key, "--signature", internal, succeeds=False)
        self.assertFalse(internal.exists())
        self.signature.write_bytes(b"prior signature")
        self.invoke("sign", "--key", self.key, "--signature", self.signature, succeeds=False)
        self.assertEqual(self.signature.read_bytes(), b"prior signature")

    def test_refuses_unsafe_or_duplicate_rows_before_signing(self):
        original = self.sums.read_bytes()
        for invalid in (b"", original * 2, original.replace(b"barry-", b"../barry-")):
            with self.subTest(data=invalid):
                self.sums.write_bytes(invalid)
                self.invoke("sign", "--key", self.key, "--signature", self.signature, succeeds=False)
                self.assertFalse(self.signature.exists())
