# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Exercise the delivered inspector with changed APKs, not just unchanged producer inputs."""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
import runpy
import struct
import sys
import tempfile
import unittest
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import indexed_notices
import sdk_android
import sdk_java


def archive(path, files):
    with ZipFile(path, "w") as output:
        for name, data in files.items():
            output.writestr(name, data)
    return path


def elf(machine, alignment=16384):
    data = bytearray(120)
    data[:6] = b"\x7fELF\x02\x01"
    struct.pack_into("<H", data, 18, machine)
    struct.pack_into("<Q", data, 32, 64)
    struct.pack_into("<HH", data, 54, 56, 1)
    struct.pack_into("<II6Q", data, 64, 1, 5, 0, 0, 0, 120, 120, alignment)
    return bytes(data)


class AndroidDeliveryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        checker = self.root / "check_android.py"
        checker.write_bytes(sdk_android.files("1.2.3")["examples/android/check_android.py"])
        self.tools = runpy.run_path(str(checker))
        self.arm = elf(183)
        self.x86 = elf(62)
        metadata = "platforms=android-arm64,android-x86_64\nabi=16\noptions_contract=6\nsupported_symbologies=1044080\n"
        for key, data in (("android-arm64", self.arm), ("android-x86_64", self.x86)):
            metadata += f"{key}.size={len(data)}\n{key}.sha256={hashlib.sha256(data).hexdigest()}\n"
        self.metadata = {"META-INF/barry/native.properties": metadata.encode()}
        origins = {(abi, path): data for abi in ("android-arm64", "android-x86_64") for path, data in (
            ("notices/barry/LICENSE", b"Grant"),
            ("notices/crates/lib/NOTICE", b"Retain this text"),
            ("notices/toolchains/site/index.html", b'<a href="info.txt">See terms</a>'),
            ("notices/toolchains/site/info.txt", b"These terms are linked."))}
        self.logical = indexed_notices.render(origins, b"Grant")
        self.notices = {indexed_notices.aar_path(key): data for key, data in self.logical.items()}
        self.notice = next(path for path in self.notices if path.endswith("/NOTICE"))
        self.base = {**self.metadata, **{"assets/barry/" + name: data for name, data in self.notices.items()}}
        classes = archive(io.BytesIO(), self.metadata).getvalue()
        files = {"classes.jar": classes, **self.notices}
        for abi, data in (("arm64-v8a", self.arm), ("x86_64", self.x86)):
            files[f"jni/{abi}/libbarry.so"] = data
            files[f"prefab/modules/barry/libs/android.{abi}/libbarry.so"] = data
        self.aar = archive(self.root / "barry.aar", files)
        self.files = files
        self.split = {"lib/arm64-v8a/libbarry.so": self.arm}

    def inspect(self, *parts, abis=("arm64-v8a",), prefab=False):
        apks = [archive(self.root / f"{index}.apk", members) for index, members in enumerate(parts)]
        self.tools["check_contents"](self.aar, "aar", apks, abis, prefab)

    def test_detached_notice_resolver_preserves_links_deduplicated_origins_and_grant(self):
        mapping = self.tools["resolve_notices"](self.notices)
        self.tools["stage"](self.aar, "aar", self.root)
        staged = self.root / "assets/barry"
        for row in json.loads(self.logical[indexed_notices.INDEX])["documents"]:
            path = mapping["documents"][row["path"]]
            self.assertEqual(self.logical[row["path"]], (staged / path).read_bytes())
        for row in mapping["origins"]:
            with self.subTest(row=row):
                if row["original_path"].endswith("index.html"):
                    self.assertEqual(b"These terms are linked.", (staged / row["path"]).with_name("info.txt").read_bytes())
                elif row["original_path"].endswith("/LICENSE"):
                    self.assertEqual("LICENSE", row["path"])
                elif row["original_path"].endswith("/NOTICE"):
                    self.assertEqual(self.notice, row["path"])
        self.assertEqual({(item["platform"], item["original_path"]) for item in mapping["origins"]},
                         {(item["platform"], item["original_path"])
                          for item in json.loads(self.logical[indexed_notices.INDEX])["origins"]})

    def test_staging_rejects_bad_origin_or_indexed_bytes_before_writing(self):
        index = json.loads(self.notices["notices/index.json"])
        index["origins"][0]["document"] = "META-INF/barry/notices/missing"
        broken = {"notices/index.json": json.dumps(index)}
        unsafe = json.loads(self.notices["notices/index.json"])
        unsafe["documents"][0]["path"] = "META-INF/barry/notices/../LICENSE"
        for changes, reason in ((broken, "notice origin"), ({self.notice: b"Change this text"}, "Changed notice"),
                                ({"notices/index.json": json.dumps(unsafe)}, "Unsafe notice path"),
                                ({"notices/orphan": b"extra"}, "Unindexed notice"),
                                ({"notices/index.json": b'{"documents":[],"documents":[]}'}, "Duplicate notice key")):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                self.tools["stage"](archive(self.aar, self.files | changes), "aar", self.root / "failed")
            self.assertFalse((self.root / "failed").exists())

    def test_aar_cannot_be_substituted_for_either_jar_route(self):
        for route in ("packaged", "private"):
            with self.subTest(route=route), self.assertRaisesRegex(ValueError, "matching product"):
                self.tools["stage"](self.aar, route, self.root / "wrong-route")

    def test_selected_split_must_preserve_bytes_and_every_notice(self):
        self.inspect(self.base, self.split)
        self.inspect({**self.base, **self.split, "lib/x86_64/libbarry.so": self.x86}, abis=("arm64-v8a", "x86_64"))
        missing = dict(self.base)
        missing.pop("assets/barry/" + self.notice)
        for notice in self.notices:
            with self.subTest(notice=notice), self.assertRaisesRegex(ValueError, "Changed bytes"):
                self.inspect({**self.base, **self.split, "assets/barry/" + notice: b"rewritten"})
            with self.subTest(notice=notice), self.assertRaisesRegex(ValueError, "Missing entries"):
                self.inspect({key: value for key, value in self.base.items() if key != "assets/barry/" + notice},
                             self.split)
        for base, split, reason in (
                (missing, self.split, "Missing entries"),
                ({**self.base, "assets/barry/LICENSE": b"changed"}, self.split, "Changed bytes"),
                (self.base, {"lib/arm64-v8a/libbarry.so": self.arm + b"rewrite"}, "Changed bytes"),
                (self.base, {"lib/x86_64/libbarry.so": self.x86}, "Unexpected ABI"),
                (self.base, {"lib/arm64-v8a/libbarry.so": self.x86}, "Wrong ELF"),
                (self.base, {"lib/arm64-v8a/libbarry.so": elf(183, 4096)}, "Unaligned LOAD"),
                (self.base, {}, "Missing entries")):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                self.inspect(base, split)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.inspect(self.base, self.split, self.split)
        with self.assertRaisesRegex(ValueError, "libfirst_scan"):
            self.inspect(self.base, self.split, prefab=True)

    def test_jar_routes_cannot_substitute_for_each_other(self):
        checker = self.root / "jar_check.py"
        checker.write_bytes(sdk_java.files("1.2.3")["examples/android/check_android.py"])
        tools = runpy.run_path(str(checker))
        natives = {"META-INF/barry/native/android-arm64/libbarry.so": self.arm,
                   "META-INF/barry/native/android-x86_64/libbarry.so": self.x86}
        entries = {**self.metadata, **natives, **self.logical}
        jar = archive(self.root / "android.jar", entries)
        stage = self.root / "packaged"
        tools["stage"](jar, "packaged", stage)
        self.assertEqual(self.arm, (stage / "jniLibs/arm64-v8a/libbarry.so").read_bytes())
        self.assertEqual(self.x86, (stage / "jniLibs/x86_64/libbarry.so").read_bytes())
        self.assertEqual(b"Retain this text", (stage / "assets/barry" / self.notice).read_bytes())
        with self.assertRaisesRegex(ValueError, "matching product"):
            tools["stage"](jar, "aar", self.root / "wrong")
        private = archive(self.root / "private.apk", {**self.base, **natives})
        packaged = archive(self.root / "packaged.apk", {**self.base, **self.split})
        tools["check_contents"](jar, "private", [private], {"arm64-v8a"})
        tools["check_contents"](jar, "packaged", [packaged], {"arm64-v8a"})
        with self.assertRaisesRegex(ValueError, "Prefab requires"):
            tools["check_contents"](jar, "packaged", [packaged], {"arm64-v8a"}, prefab=True)
        for route, other in (("private", packaged), ("packaged", private)):
            with self.assertRaisesRegex(ValueError, "Unexpected"):
                tools["check_contents"](jar, route, [other], {"arm64-v8a"})
        key = "META-INF/barry/native/android-x86_64/libbarry.so"
        del entries[key]
        with self.assertRaises(KeyError):
            tools["stage"](archive(jar, entries), "packaged", self.root / "missing")
        with self.assertRaisesRegex(ValueError, "Wrong JNI bytes"):
            tools["stage"](archive(jar, {**entries, key: self.arm}), "private", self.root / "changed")

    def test_r8_must_retain_native_and_result_callback_declarations(self):
        def method(name, flags):
            return f"name : '{name}'\ntype : '()I'\naccess : 0x1 ({flags})\n"
        methods = ("abiVersion", "bridgeVersion", "optionsContractVersion", "supportedSymbologyMask",
                   "create", "executionInfo", "close", "process")
        native = "Class #1 -\nClass descriptor : 'Lde/firehead/barry/internal/NativeBridge;'\n" + "".join(
            method(name, "PUBLIC STATIC NATIVE") for name in methods)
        sink = "Class #2 -\nClass descriptor : 'Lexample/a;'\n" + "".join(
            method(name, "PUBLIC") for name in ("barcode", "region", "finish"))
        self.tools["check_dex"]([native, sink])
        for change in (native.replace("NATIVE", "") + sink, native + sink.replace("finish", "a")):
            with self.assertRaisesRegex(ValueError, "R8"):
                self.tools["check_dex"]([change])
