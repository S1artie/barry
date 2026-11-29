# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Exercise exact-release source acquisition and offline legal payload replay."""
from __future__ import annotations

import base64
from contextlib import contextmanager, ExitStack
import hashlib
import io
import json
from pathlib import Path
import tarfile
import tempfile
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import urllib.error

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import provision_desktop_notices as notices


class DesktopNoticeTests(unittest.TestCase):
    """Source identity and complete grants must survive acquisition and replay."""

    def archive(self, directory, members):
        path = Path(directory) / "upstream.tar"
        with tarfile.open(path, "w") as archive:
            for name, data in members:
                member = tarfile.TarInfo(name)
                member.size = len(data)
                archive.addfile(member, io.BytesIO(data))
        return path

    def test_complete_grants_and_legal_documents_survive_without_source_bodies(self):
        grant = b"/* Copyright Example contributor.\nPermission is granted subject to this complete condition.\n*/"
        exception = b"/* License exception: preserve this separate warranty clause. */"
        license_text = b"Complete upstream license\nwith all conditions intact.\n"
        with tempfile.TemporaryDirectory() as directory:
            archive = self.archive(directory, [
                ("upstream/LICENSE", license_text),
                ("upstream/source.c", grant + b"\nint unrelated_body = 7;\n" + exception),
                ("upstream/asset.bin", b"\xffCopyright embedded in a binary asset"),
            ])
            destination = Path(directory) / "notices"
            notices._notices(archive, destination)
            self.assertEqual(license_text, (destination / "upstream/LICENSE").read_bytes())
            self.assertEqual(grant + b"\n\n" + exception + b"\n",
                             (destination / "upstream/source.c").read_bytes())
            self.assertFalse((destination / "upstream/asset.bin").exists())

    def test_traversing_and_duplicate_archive_members_are_rejected(self):
        for members in ([('../LICENSE', b'grant')],
                        [('source/LICENSE', b'grant'), ('source/LICENSE', b'other grant')]):
            with self.subTest(members=members), tempfile.TemporaryDirectory() as directory:
                archive = self.archive(directory, members)
                with self.assertRaises(ValueError):
                    notices._notices(archive, None)

    legal_text = b"Complete upstream license\nwith all conditions intact.\n"

    @contextmanager
    def source_fixture(self, version="3.14.4"):
        """Replace only acquisition and maintained non-Python archive digests."""
        pins = {key: dict(pin) for key, pin in notices._pins().items()
                if not key.startswith("python-")}
        self.assertEqual(set(pins), {
            "pyside-setup", "qtbase", "qtmultimedia", "qtsvg",
            "qtimageformats", "ffmpeg", "zstd",
        })
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:xz") as archive:
            for name, data in [
                ("upstream/LICENSE", self.legal_text),
                ("upstream/source.c", b"int unrelated_body = 7;\n"),
            ]:
                member = tarfile.TarInfo(name)
                member.size = len(data)
                archive.addfile(member, io.BytesIO(data))
        source = buffer.getvalue()
        digest = hashlib.sha256(source).digest()
        metadata = json.dumps({
            "mediaType": "application/vnd.dev.sigstore.bundle.v0.3+json",
            "messageSignature": {"messageDigest": {
                "algorithm": "SHA2_256",
                "digest": base64.b64encode(digest).decode("ascii"),
            }},
        }).encode("utf-8")
        archive_url = f"https://www.python.org/ftp/python/{version}/Python-{version}.tar.xz"
        metadata_url = archive_url + ".sigstore"
        payloads = {archive_url: source, metadata_url: metadata}
        for pin in pins.values():
            pin["sha256"] = digest.hex()
            payloads[pin["url"]] = source
            payloads[pin["metadata_url"]] = b"Retained upstream acquisition metadata\n"

        def download(url, path, *, allowed_host=None):
            expected_host = "www.python.org" if url in (archive_url, metadata_url) else None
            self.assertEqual(allowed_host, expected_host)
            with path.open("xb") as stream:
                stream.write(payloads[url])

        with ExitStack() as stack:
            stack.enter_context(patch.object(notices, "_pins", return_value=pins))
            downloads = stack.enter_context(patch.object(notices, "_download", side_effect=download))
            stack.enter_context(patch.object(
                notices.urllib.request, "urlopen", side_effect=AssertionError("Unexpected network access")))
            yield SimpleNamespace(
                pins=pins, payloads=payloads, source=source, metadata=metadata,
                archive_url=archive_url, metadata_url=metadata_url, downloads=downloads,
            )

    def rewrite_manifest(self, pack, manifest):
        """Refresh byte inventory so consistency failures cannot hide behind it."""
        manifest["files"] = notices._inventory(pack)
        (pack / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    def assert_fresh_pack_remediation(self, error, version):
        message = str(error)
        self.assertIn("tools/provision_desktop_notices.py", message)
        self.assertIn("--destination /absolute/fresh-pack", message)
        self.assertIn("--python-version " + version, message)
        self.assertIn("BARRY_DESKTOP_NOTICES=/absolute/fresh-pack", message)

    def test_python_releases_round_trip_without_checked_in_python_pins(self):
        self.assertFalse(any(key.startswith("python-") for key in notices._pins()))
        for version in ("3.14.4", "3.12.0"):
            with self.subTest(version=version), tempfile.TemporaryDirectory() as directory:
                with self.source_fixture(version) as fixture:
                    root = Path(directory)
                    pack = notices.provision(root / "pack", version)
                    python_key = "python-" + version
                    required = {python_key: version}
                    with patch.object(notices, "_download", side_effect=AssertionError("Offline replay")):
                        manifest = notices.load(pack, required)
                        with patch.object(notices.platform, "python_version", return_value=version), \
                                patch.object(notices.importlib.metadata, "version",
                                             return_value=fixture.pins["pyside-setup"]["version"]):
                            copied = notices.copy(pack, root / "copied", required)
                    self.assertEqual(manifest["schema"], 2)
                    self.assertEqual(copied["schema"], 2)
                    self.assertEqual(set(manifest["packages"]), set(fixture.pins) | {python_key})
                    row = manifest["packages"][python_key]
                    self.assertEqual(row["pin"], {
                        "version": version, "url": fixture.archive_url,
                        "metadata_url": fixture.metadata_url,
                        "sha256": hashlib.sha256(fixture.source).hexdigest(),
                    })
                    self.assertEqual(row["archive"], f"{python_key}/Python-{version}.tar.xz")
                    self.assertEqual(row["metadata"], f"{python_key}/acquisition-metadata.txt")
                    self.assertEqual((pack / row["archive"]).read_bytes(), fixture.source)
                    self.assertEqual((pack / row["metadata"]).read_bytes(), fixture.metadata)
                    self.assertEqual(manifest["files"][row["archive"]]["sha256"],
                                     hashlib.sha256(fixture.source).hexdigest())
                    self.assertEqual(row["binary_correspondence"], "not-established")
                    self.assertEqual(row["notices"], [f"{python_key}/notices/upstream/LICENSE"])
                    self.assertEqual((root / "copied" / row["notices"][0]).read_bytes(), self.legal_text)
                    self.assertEqual((root / "copied" / row["metadata"]).read_bytes(), fixture.metadata)
                    self.assertFalse((root / "copied" / row["archive"]).exists())
                    self.assertEqual(copied["sources"][python_key]["identity"],
                                     manifest["files"][row["archive"]])
                    self.assertEqual(copied["source_pack_manifest"], notices.identity(pack / "manifest.json"))
                    self.assertEqual(copied["required_versions"][python_key], version)
                    self.assertEqual(copied["installed_versions"]["python"], version)
                    urls = [call.args[0] for call in fixture.downloads.call_args_list]
                    self.assertEqual(urls.count(fixture.metadata_url), 1)
                    self.assertLess(urls.index(fixture.metadata_url), urls.index(fixture.archive_url))

    def test_requested_and_running_python_patch_must_match_offline(self):
        with tempfile.TemporaryDirectory() as directory, self.source_fixture() as fixture:
            pack = notices.provision(Path(directory) / "pack", "3.14.4")
            with patch.object(notices, "_download", side_effect=AssertionError("Offline replay")):
                with self.assertRaisesRegex(ValueError, r"(?i)(missing|python).*3\.14\.5") as error:
                    notices.load(pack, {"python-3.14.5": "3.14.5"})
                self.assert_fresh_pack_remediation(error.exception, "3.14.5")
                with patch.object(notices.platform, "python_version", return_value="3.14.5"), \
                        patch.object(notices.importlib.metadata, "version",
                                     return_value=fixture.pins["pyside-setup"]["version"]):
                    with self.assertRaisesRegex(ValueError, r"3\.14\.5") as error:
                        notices.copy(pack, Path(directory) / "wrong-runtime")
                    self.assert_fresh_pack_remediation(error.exception, "3.14.5")
                with patch.object(notices.platform, "python_version", return_value="3.14.4"), \
                        patch.object(notices.importlib.metadata, "version",
                                     return_value=fixture.pins["pyside-setup"]["version"]):
                    with self.assertRaisesRegex(ValueError, r"(?i)(runtime|installed|disagree)"):
                        notices.copy(pack, Path(directory) / "wrong-request",
                                     {"python-3.14.4": "3.14.5"})
            self.assertFalse((Path(directory) / "wrong-runtime").exists())
            self.assertFalse((Path(directory) / "wrong-request").exists())

    def test_tampered_python_evidence_is_rejected_after_inventory_refresh(self):
        cases = (
            ("archive", r"(?i)(archive|identity|hash|authentic)"),
            ("metadata", r"(?i)(python|pin|metadata|digest)"),
            ("pin-sha256", r"(?i)(python|pin|digest)"),
            ("pin-url", r"(?i)(python|pin|provenance)"),
            ("pin-metadata_url", r"(?i)(python|pin|provenance)"),
            ("pin-version", r"(?i)(python|pin|version)"),
            ("legal", r"(?i)(notice|legal|source)"),
            ("archive-path", r"(?i)(path|provenance|python)"),
            ("metadata-path", r"(?i)(path|provenance|python)"),
        )
        for mutation, pattern in cases:
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as directory:
                with self.source_fixture():
                    pack = notices.provision(Path(directory) / "pack", "3.14.4")
                    manifest = json.loads((pack / "manifest.json").read_text(encoding="utf-8"))
                    row = manifest["packages"]["python-3.14.4"]
                    if mutation == "archive":
                        with (pack / row["archive"]).open("ab") as stream:
                            stream.write(b"changed source bytes")
                    elif mutation == "metadata":
                        metadata = json.loads((pack / row["metadata"]).read_bytes())
                        metadata["messageSignature"]["messageDigest"]["digest"] = base64.b64encode(b"x" * 32).decode()
                        (pack / row["metadata"]).write_text(json.dumps(metadata), encoding="utf-8")
                    elif mutation.startswith("pin-"):
                        field = mutation.removeprefix("pin-")
                        row["pin"][field] = {
                            "sha256": "00" * 32, "url": "https://attacker.invalid/Python-3.14.4.tar.xz",
                            "metadata_url": "https://attacker.invalid/metadata",
                            "version": "3.14.5",
                        }[field]
                    elif mutation == "legal":
                        (pack / row["notices"][0]).write_bytes(b"Changed legal conditions\n")
                    elif mutation == "archive-path":
                        row["archive"] = "../outside.tar.xz"
                    else:
                        row["metadata"] = "../outside-metadata.json"
                    self.rewrite_manifest(pack, manifest)
                    with patch.object(notices, "_download", side_effect=AssertionError("Offline replay")):
                        with self.assertRaisesRegex(ValueError, pattern):
                            notices.load(pack, {"python-3.14.4": "3.14.4"})

    def test_invalid_official_digest_metadata_fails_without_completed_manifest(self):
        valid_digest = base64.b64encode(b"x" * 32).decode("ascii")
        valid = {"algorithm": "SHA2_256", "digest": valid_digest}
        bundles = [
            b"{",
            b"[]",
            b"null",
            b"{}",
            b'{"messageSignature":[]}',
            b'{"messageSignature":{"messageDigest":[]}}',
            b'{"messageSignature":{"messageDigest":null}}',
            b'{"messageSignature":{"messageDigest":{}}}',
            json.dumps({"messageSignature": {"messageDigest": {"digest": valid_digest}}}).encode(),
            json.dumps({"messageSignature": {"messageDigest": {"algorithm": "SHA2_256"}}}).encode(),
            json.dumps({"messageSignature": {"messageDigest": {"algorithm": "SHA256", "digest": valid_digest}}}).encode(),
            json.dumps({"messageSignature": {"messageDigest": {**valid, "digest": "not base64!"}}}).encode(),
            json.dumps({"messageSignature": {"messageDigest": {**valid, "digest": valid_digest + "\n"}}}).encode(),
            json.dumps({"messageSignature": {"messageDigest": {**valid, "digest": base64.b64encode(b"x" * 31).decode()}}}).encode(),
            json.dumps({"messageSignature": {"messageDigest": {**valid, "digest": 42}}}).encode(),
            json.dumps({"messageSignature": {"messageDigest": {**valid, "algorithm": None}}}).encode(),
            ('{"messageSignature":{"messageDigest":{"algorithm":"SHA2_256",'
             '"digest":"' + valid_digest + '","digest":"' + valid_digest + '"}}}').encode(),
            ('{"messageSignature":{},"messageSignature":{"messageDigest":'
             + json.dumps(valid) + '}}').encode(),
        ]
        for index, metadata in enumerate(bundles):
            with self.subTest(case=index), tempfile.TemporaryDirectory() as directory:
                with self.source_fixture() as fixture:
                    fixture.payloads[fixture.metadata_url] = metadata
                    with self.assertRaises(ValueError):
                        notices._python_pin("3.14.4", metadata)
                    pack = Path(directory) / "pack"
                    with self.assertRaisesRegex(ValueError, r"(?i)(3\.14\.4|python.*sigstore|metadata)"):
                        notices.provision(pack, "3.14.4")
                    self.assertFalse((pack / "manifest.json").exists())
                    self.assertNotIn(fixture.archive_url, [
                        call.args[0] for call in fixture.downloads.call_args_list])
                    self.assertEqual((pack / "python-3.14.4/acquisition-metadata.txt").read_bytes(), metadata)

    def test_python_pin_accepts_bundle_variants_without_claiming_signature_verification(self):
        for media_type in (None, "application/vnd.dev.sigstore.bundle+json;version=0.1",
                           "application/vnd.dev.sigstore.bundle.v0.3+json"):
            with self.subTest(media_type=media_type), self.source_fixture() as fixture:
                metadata = json.loads(fixture.metadata)
                metadata.pop("mediaType")
                if media_type is not None:
                    metadata["mediaType"] = media_type
                metadata["unrelatedFutureField"] = {"preserved": True}
                pin = notices._python_pin("3.14.4", json.dumps(metadata).encode())
                self.assertEqual(pin["sha256"], hashlib.sha256(fixture.source).hexdigest())
                self.assertEqual(set(pin), {"version", "url", "metadata_url", "sha256"})

    def test_unavailable_python_release_retains_partial_evidence_without_manifest(self):
        for target in ("metadata_url", "archive_url"):
            with self.subTest(target=target), tempfile.TemporaryDirectory() as directory:
                with self.source_fixture() as fixture:
                    url = getattr(fixture, target)
                    original = fixture.downloads.side_effect

                    def unavailable(requested, path, *, allowed_host=None):
                        if requested == url:
                            error = urllib.error.HTTPError(requested, 404, "Not Found", {}, None)
                            self.addCleanup(error.close)
                            raise error
                        original(requested, path, allowed_host=allowed_host)

                    fixture.downloads.side_effect = unavailable
                    pack = Path(directory) / "pack"
                    with self.assertRaises((ValueError, OSError)) as error:
                        notices.provision(pack, "3.14.4")
                    self.assertIn("3.14.4", str(error.exception))
                    self.assertIn(url, str(error.exception))
                    self.assertTrue(pack.is_dir())
                    self.assertFalse((pack / "manifest.json").exists())
                    if target == "archive_url":
                        self.assertEqual((pack / "python-3.14.4/acquisition-metadata.txt").read_bytes(),
                                         fixture.metadata)

    def test_python_archive_checksum_mismatch_is_not_accepted_as_its_own_pin(self):
        with tempfile.TemporaryDirectory() as directory, self.source_fixture() as fixture:
            fixture.payloads[fixture.archive_url] += b"not the published archive"
            pack = Path(directory) / "pack"
            with self.assertRaisesRegex(ValueError, r"(?i)(archive|hash|authentic|identity|checksum)") as error:
                notices.provision(pack, "3.14.4")
            self.assertIn("3.14.4", str(error.exception))
            self.assertFalse((pack / "manifest.json").exists())
            self.assertFalse((pack / "python-3.14.4/notices").exists())

    def test_invalid_python_versions_do_not_create_destinations_or_acquire(self):
        versions = (
            "3.11.99", "2.7.18", "3.12", "3.12.0.0", "03.12.0", "3.012.0",
            "3.12.00", "3.14.4rc1", "3.15.0a1", "3.14.4.dev1", "3.14.4+local",
            " 3.14.4", "3.14.4\n", "3.14.4 ", "../3.14.4", "3.14/4", "",
        )
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(notices, "_download", side_effect=AssertionError("Invalid version acquisition")) as download, \
                patch.object(notices.urllib.request, "urlopen", side_effect=AssertionError("Unexpected network")):
            for index, version in enumerate(versions):
                with self.subTest(version=version):
                    destination = Path(directory) / str(index) / "pack"
                    with self.assertRaises(ValueError):
                        notices._python_urls(version)
                    with self.assertRaises(ValueError):
                        notices.provision(destination, version)
                    self.assertFalse(destination.parent.exists())
            download.assert_not_called()

    def test_occupied_destination_is_never_replaced_or_acquired(self):
        with tempfile.TemporaryDirectory() as directory, self.source_fixture() as fixture:
            pack = Path(directory) / "occupied"
            pack.mkdir()
            sentinel = pack / "existing-evidence"
            sentinel.write_bytes(b"Must not change\n")
            with self.assertRaises(FileExistsError):
                notices.provision(pack, "3.14.4")
            fixture.downloads.assert_not_called()
            self.assertEqual(list(pack.iterdir()), [sentinel])
            self.assertEqual(sentinel.read_bytes(), b"Must not change\n")

    def test_schema_one_requires_explicit_fresh_path_and_preserves_existing_pack(self):
        with tempfile.TemporaryDirectory() as directory, self.source_fixture():
            pack = notices.provision(Path(directory) / "pack", "3.14.4")
            manifest = json.loads((pack / "manifest.json").read_text(encoding="utf-8"))
            manifest["schema"] = 1
            self.rewrite_manifest(pack, manifest)
            before = {path.relative_to(pack).as_posix(): path.read_bytes()
                      for path in pack.rglob("*") if path.is_file()}
            with patch.object(notices, "_download", side_effect=AssertionError("Offline replay")):
                with self.assertRaisesRegex(ValueError, r"(?i)(schema|legacy|old|fresh)") as error:
                    notices.load(pack, {"python-3.14.4": "3.14.4"})
            self.assert_fresh_pack_remediation(error.exception, "3.14.4")
            self.assertEqual(before, {path.relative_to(pack).as_posix(): path.read_bytes()
                                      for path in pack.rglob("*") if path.is_file()})

    def test_schema_two_incomplete_membership_fails_offline_with_remediation(self):
        for missing in ("python-3.14.4", "qtbase"):
            with self.subTest(missing=missing), tempfile.TemporaryDirectory() as directory:
                with self.source_fixture():
                    pack = notices.provision(Path(directory) / "pack", "3.14.4")
                    manifest = json.loads((pack / "manifest.json").read_text(encoding="utf-8"))
                    del manifest["packages"][missing]
                    self.rewrite_manifest(pack, manifest)
                    with patch.object(notices, "_download", side_effect=AssertionError("Offline replay")):
                        with self.assertRaisesRegex(ValueError, r"(?i)(python|complete|missing|closure)") as error:
                            notices.load(pack, {"python-3.14.4": "3.14.4"})
                    self.assert_fresh_pack_remediation(error.exception, "3.14.4")

    def test_python_download_rejects_unsafe_request_and_final_response_urls(self):
        official = "https://www.python.org/ftp/python/3.14.4/Python-3.14.4.tar.xz"
        unsafe = (
            "http://www.python.org/file",
            "https://python.org/file",
            "https://www.python.org.attacker.invalid/file",
            "https://attacker.invalid/file",
            "https://user:password@www.python.org/file",
            "https://www.python.org:444/file",
        )
        with tempfile.TemporaryDirectory() as directory:
            for index, url in enumerate(unsafe):
                with self.subTest(request=url), \
                        patch.object(notices.urllib.request, "urlopen",
                                     side_effect=AssertionError("Unsafe request must fail before network")) as open_url:
                    path = Path(directory) / f"request-{index}"
                    with self.assertRaisesRegex(ValueError, r"(?i)(https|host|origin|url|credential|port)"):
                        notices._download(url, path, allowed_host="www.python.org")
                    open_url.assert_not_called()
                    self.assertFalse(path.exists())
            for index, url in enumerate(unsafe):
                response = io.BytesIO(b"Untrusted redirected payload")
                response.url = url
                with self.subTest(response=url), \
                        patch.object(notices.urllib.request, "urlopen", return_value=response):
                    path = Path(directory) / f"response-{index}"
                    with self.assertRaisesRegex(ValueError, r"(?i)(https|host|origin|url|credential|port|redirect)"):
                        notices._download(official, path, allowed_host="www.python.org")
                    self.assertFalse(path.exists())

    def test_python_download_keeps_timeout_and_exclusive_writes(self):
        official = "https://www.python.org/ftp/python/3.14.4/Python-3.14.4.tar.xz"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "source.tar.xz"
            response = io.BytesIO(b"Official source bytes")
            response.url = official
            with patch.object(notices.urllib.request, "urlopen", return_value=response) as open_url:
                notices._download(official, path, allowed_host="www.python.org")
            open_url.assert_called_once_with(official, timeout=180)
            self.assertEqual(path.read_bytes(), b"Official source bytes")
            response = io.BytesIO(b"Must not overwrite")
            response.url = official
            with patch.object(notices.urllib.request, "urlopen", return_value=response):
                with self.assertRaises(FileExistsError):
                    notices._download(official, path, allowed_host="www.python.org")
            self.assertEqual(path.read_bytes(), b"Official source bytes")


if __name__ == "__main__":
    unittest.main()
