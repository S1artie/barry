#!/usr/bin/env python3
# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Launch the detached Android or iOS Flutter smoke app on an explicit device."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import plistlib
from queue import Empty, Queue
import re
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
import time

from run_desktop import FAIL, PASS, loaded_assets


def command(argv):
    return subprocess.check_output(argv, text=True, stderr=subprocess.STDOUT).strip()


def process_facts(line, expected):
    if FAIL in line:
        raise RuntimeError(line)
    assert PASS in line, line
    facts = json.loads(line.split(PASS, 1)[1])
    observed = dict(facts)
    if expected == "android_arm64":
        paths = observed.pop("loadedAssets")
        assert {path.rsplit("/", 1)[-1] for path in paths} == {"libbarry.so", "libbarry_owner.so"}, paths
    assert observed == {"abi": expected, "dart2wasm": False, "threads": False,
                        "initializationFailure": False, "ean": "4006381333931", "dotcode": "00ff4100",
                        "dataBarLinkage": ["ccA", "linkedUnread", "ccA"],
                        "hanXinPayloads": ["00ff1d", "e6b189c3a9", "4142431d3132333435363738", ""]}, facts
    return facts


def observe(argv, expected):
    with subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                          encoding="utf-8", errors="replace") as p:
        events = Queue()

        def receive():
            for line in p.stdout:
                events.put(line.rstrip())
            events.put(None)

        thread = Thread(target=receive, daemon=True)
        thread.start()
        end = time.monotonic() + 120
        try:
            while True:
                try:
                    line = events.get(timeout=max(0, end - time.monotonic()))
                except Empty as error:
                    raise RuntimeError("timed out waiting for the actual mobile Flutter app") from error
                if line is None:
                    raise RuntimeError(f"mobile launch ended without a Barry result ({p.wait()})")
                print(line, flush=True)
                if FAIL in line or PASS in line:
                    return process_facts(line, expected)
        finally:
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
            thread.join(timeout=2)


def android(adb, device, apk, application_id):
    prefix = [adb, "-s", device]
    query = lambda *args: command(prefix + list(args))
    system_abi = query("shell", "getprop", "ro.product.cpu.abi")
    if system_abi != "arm64-v8a":
        raise ValueError(f"expected an arm64 Android device, got {system_abi}")
    present = subprocess.run([*prefix, "shell", "pm", "path", application_id],
                             text=True, capture_output=True)
    if present.returncode == 0 or present.stdout:
        raise ValueError(f"refusing to overwrite the installed app {application_id}")
    if present.returncode != 1 or present.stderr:
        raise ValueError(f"could not determine whether {application_id} is installed: {present.stderr}")
    query("install", apk)
    component = query("shell", "cmd", "package", "resolve-activity", "--brief", application_id).splitlines()[-1]
    if not component.startswith(application_id + "/"):
        raise ValueError(f"unexpected launch component: {component}")
    query("shell", "am", "start", "-W", "-n", component)
    try:
        pid = query("shell", "pidof", "-s", application_id)
        assert re.fullmatch(r"\d+", pid), pid
        loaded = query("shell", "dumpsys", "package", application_id)
        assert re.search(r"primaryCpuAbi=arm64-v8a\b", loaded), "installed app has the wrong ABI"
        result = observe([*prefix, "logcat", "--pid", pid, "-v", "brief", "flutter:I", "*:S"], "android_arm64")
        return {"process": result, "pid": int(pid), "system_abi": system_abi,
                "emulator": query("shell", "getprop", "ro.kernel.qemu") == "1",
                "api": int(query("shell", "getprop", "ro.build.version.sdk")),
                "page_size": int(query("shell", "getconf", "PAGE_SIZE"))}
    finally:
        query("shell", "am", "force-stop", application_id)


def ios(mode, device, app):
    application_id = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    if mode == "ios-simulator":
        prefix = ["xcrun", "simctl"]
        present = command([*prefix, "listapps", device])
        if re.search(rf'^\s*"{re.escape(application_id)}"\s*=', present, re.MULTILINE):
            raise ValueError(f"refusing to overwrite the installed simulator app {application_id}")
        command([*prefix, "install", device, app])
        data = Path(command([*prefix, "get_app_container", device, application_id, "data"]))
        with TemporaryDirectory(dir=data / "tmp", prefix="barry-sim-launch-") as directory:
            work = Path(directory)
            errors = work / "stderr"
            env = dict(os.environ, SIMCTL_CHILD_DYLD_PRINT_LIBRARIES="1")
            argv = [*prefix, "launch", "--arch=arm64", f"--stdout={work / 'stdout'}", f"--stderr={errors}", device, application_id]
            launched = subprocess.check_output(argv, env=env, text=True).strip()
            pid = int(launched.rsplit(":", 1)[-1])
            try:
                # Flutter's iOS print goes to the unified log, not the
                # stdout/stderr pipe used by simctl launch --console.
                query = [*prefix, "spawn", device, "log", "show", "--last", "5m", "--style", "compact",
                         "--predicate", f'processIdentifier == {pid} AND '
                         f'(eventMessage CONTAINS "{PASS}" OR eventMessage CONTAINS "{FAIL}")']
                end = time.monotonic() + 120
                while time.monotonic() < end:
                    for line in command(query).splitlines():
                        if FAIL in line or PASS in line:
                            facts = process_facts(line, "ios_arm64")
                            logs = errors.read_text(encoding="utf-8", errors="replace").splitlines() if errors.is_file() else []
                            return {"process": facts, "pid": pid, "simulator": True,
                                    "loaded_assets": loaded_assets(pid, "macos", logs)}
                    time.sleep(0.5)
                raise RuntimeError(f"simulator app {pid} did not report a Dart result")
            finally:
                subprocess.run([*prefix, "terminate", device, application_id], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, check=False)
    prefix = ["xcrun", "devicectl", "device"]
    command(["codesign", "--verify", "--strict", "--deep", app])
    installed = command([*prefix, "info", "apps", "--device", device])
    if application_id in installed:
        raise ValueError(f"refusing to overwrite the installed device app {application_id}")
    command([*prefix, "install", "app", "--device", device, app])
    return {"process": observe([*prefix, "process", "launch", "--device", device, "--console", application_id], "ios_arm64"),
            "simulator": False}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("platform", choices=("android", "ios-device", "ios-simulator"))
    p.add_argument("app", type=Path)
    p.add_argument("--device", required=True)
    p.add_argument("--adb", default="adb")
    p.add_argument("--application-id", default="de.firehead.barry.smoke.barry_consumer")
    a = p.parse_args()
    app = a.app.resolve(strict=True)
    result = android(a.adb, a.device, app, a.application_id) if a.platform == "android" else ios(a.platform, a.device, app)
    print(json.dumps({"platform": a.platform, **result}, sort_keys=True))


if __name__ == "__main__":
    main()
