#!/usr/bin/env python3
# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Run a built Flutter app, verify its observed process ABI and loaded assets."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

PASS = "BARRY_FLUTTER_PASS "
FAIL = "BARRY_FLUTTER_FAIL "


def loaded_assets(pid, platform, logs):
    if platform == "macos":
        view = subprocess.run(["vmmap", "-w", str(pid)], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        result = view.stdout if view.returncode == 0 else "\n".join(line for line in logs if line.startswith(f"dyld[{pid}]:"))
    elif platform == "linux":
        result = Path(f"/proc/{pid}/maps").read_text(encoding="utf-8")
    else:
        result = subprocess.check_output(["powershell", "-NoProfile", "-Command",
                                         f"(Get-Process -Id {pid}).Modules | ForEach-Object {{$_.FileName}}"], text=True)
    rows = [line for line in result.splitlines() if any(name in line for name in (
        "barry.framework/", "libbarry.framework/", "libbarry.so", "barry.dll", "libbarry.dylib",
        "barry_owner.framework/", "libbarry_owner.framework/", "libbarry_owner.so", "barry_owner.dll", "libbarry_owner.dylib"))]
    if platform == "windows":
        paths = set(rows)
    elif platform == "linux":
        paths = {row.split(maxsplit=5)[5] for row in rows}
    else:
        paths = {match.group() for row in rows if (match := re.search(r"(?<!\S)/.+", row))}
    assert any("barry_owner" in path for path in paths), "no mapped Barry owner asset"
    assert any("barry_owner" not in path for path in paths), "no mapped Barry core asset"
    return sorted(paths)


def run(app, expected, prefix, output):
    platform = expected.partition('_')[0]
    env = dict(os.environ)
    if platform == "macos":
        # Emitted by dyld in the process, with the actual loaded framework path.
        env["DYLD_PRINT_LIBRARIES"] = "1"
    else:
        # No console is required, and a child that keeps a log descriptor open
        # cannot extend the test past its original deadline.
        env["BARRY_FLUTTER_RESULT"] = str(output)
    log = output.with_name("process.log")
    with log.open("wb") as target:
        process = subprocess.Popen([*prefix, app], stdout=target, stderr=subprocess.STDOUT, env=env)
    deadline = time.monotonic() + 120
    try:
        with log.open(encoding="utf-8", errors="replace") as stream:
            while time.monotonic() < deadline:
                offset = stream.tell()
                line = stream.readline()
                if not line.endswith("\n"):
                    stream.seek(offset)
                    line = output.read_text(encoding="utf-8") if output.is_file() else ""
                    if not line.endswith("\n"):
                        if (status := process.poll()) is not None:
                            raise RuntimeError(f"Flutter app exited before reporting a result ({status})")
                        time.sleep(0.05)
                        continue
                if FAIL in line:
                    raise RuntimeError(line)
                if PASS not in line:
                    continue
                result = json.loads(line.split(PASS, 1)[1])
                assert result == {"abi": expected, "dart2wasm": False, "threads": False,
                                  "initializationFailure": False, "ean": "4006381333931", "dotcode": "00ff4100",
                                  "dataBarLinkage": ["ccA", "linkedUnread", "ccA"],
                                  "hanXinPayloads": ["00ff1d", "e6b189c3a9", "4142431d3132333435363738", ""]}, result
                logs = log.read_text(encoding="utf-8", errors="replace").splitlines() if platform == "macos" else []
                return {"pid": process.pid, "observed": result, "loaded_assets": loaded_assets(process.pid, platform, logs)}
        raise RuntimeError("timed out waiting on the running Flutter app")
    except BaseException:
        sys.stderr.write("\n".join(log.read_text(encoding="utf-8", errors="replace").splitlines()[-100:]) + "\n")
        raise
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--abi", required=True, choices=("macos_arm64", "macos_x64", "linux_arm64", "linux_x64",
                                                        "windows_arm64", "windows_x64"))
    parser.add_argument("--rosetta", action="store_true")
    args = parser.parse_args()
    if args.rosetta and args.abi != "macos_x64":
        parser.error("Rosetta is a distinct macOS x64 process lane")
    with TemporaryDirectory(prefix="barry-desktop-result-") as work:
        info = run(args.binary.resolve(strict=True), args.abi, ["arch", "-x86_64"] if args.rosetta else [],
                   Path(work) / "result.txt")
    print(json.dumps({**info, "rosetta": args.rosetta}, sort_keys=True))


if __name__ == "__main__":
    main()
