# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Pinned Zig driver + embedded LLVM LLD for Rust's A53 erratum fix.

Zig0.14.1's cc argument parser rejects --fix-cortex-a53-843419 even
though its embedded `zig ld.lld` implements it. Let the driver resolve
its exact glibc/CRT/unwind inputs into an unpublished intermediate,
then run that same LLVM link command with the required workaround.
Never publish or execute the intermediate; never discard the fix.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import uuid

FIX = "-Wl,--fix-cortex-a53-843419"
# Match the driver's exact forwarded spelling; ordinary invocations are exec'd
# unchanged rather than routed through a different linker configuration.


def main():
    """Replay only the pinned cc link shape that needs the Linux ARM A53 fix.

    BARRY_REAL_ZIG selects the actual driver; BARRY_ZIG_LINK_LOGS receives
    exclusive, uniquely named JSON command evidence. The driver pass resolves
    its own CRT, glibc and unwind arguments, but its output is disposable and
    must never become the published library. Only embedded LLD's replay writes
    the requested output, with the workaround restored.
    """
    zig = os.environ["BARRY_REAL_ZIG"]
    args = sys.argv[1:]
    if FIX not in args:
        os.execv(zig, [zig, *args])
    if not args or args[0] not in {"cc", "c++"} or args.count(FIX) != 1 or args.count("-o") != 1:
        raise ValueError("unsupported pinned Zig driver link shape")
    output_index = args.index("-o") + 1
    output = Path(args[output_index])
    intermediate = output.with_name(output.name + ".zig-driver-" + uuid.uuid4().hex)
    log_dir = Path(os.environ["BARRY_ZIG_LINK_LOGS"])
    log_dir.mkdir(parents=True, exist_ok=True)
    record = {"kind": "zig-driver-embedded-lld-a53", "required_fix": "--fix-cortex-a53-843419"}
    driver = list(args)
    driver[output_index] = str(intermediate)
    driver.remove(FIX)
    driver.append("-v")
    record["driver_command"] = [zig, *driver]
    try:
        result = subprocess.run(record["driver_command"], text=True, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT)
        record.update(driver_exit_code=result.returncode, driver_output=result.stdout)
        if result.returncode:
            sys.stderr.write(result.stdout)
            return result.returncode
        commands = []
        # Do not guess libraries or scrape a partial invocation: identify exactly
        # one rendered final linker command whose output is our private file.
        for line in result.stdout.splitlines():
            if not line.startswith("ld.lld "):
                continue
            command = shlex.split(line)
            if command.count("-o") == 1:
                index = command.index("-o") + 1
                if Path(command[index]).resolve() == intermediate.resolve():
                    commands.append((command, index))
        if len(commands) != 1:
            raise ValueError("pinned Zig did not render exactly one final LLVM link command")
        command, index = commands[0]
        command[index] = str(output)
        # Preserve the complete resolved argument order and all driver-selected
        # inputs; only output and the previously rejected fix differ.
        final = [zig, "ld.lld", *command[1:], "--fix-cortex-a53-843419"]
        record["final_command"] = final
        result = subprocess.run(final, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        record.update(final_exit_code=result.returncode, final_output=result.stdout)
        sys.stderr.write(result.stdout)
        return result.returncode
    finally:
        # Record both passes even on failure and remove the unsafe intermediate.
        # These are command/exit/output receipts, not a claim of runtime proof.
        intermediate.unlink(missing_ok=True)
        with (log_dir / (uuid.uuid4().hex + ".json")).open("x", encoding="utf-8") as stream:
            json.dump(record, stream, sort_keys=True, indent=2)
            stream.write("\n")


if __name__ == "__main__":
    raise SystemExit(main())
