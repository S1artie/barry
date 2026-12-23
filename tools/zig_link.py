# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Pinned Linux Zig driver, with embedded LLD replay for the A53 erratum fix.

Zig 0.14.1 ignores the deprecated linker optimization level 1 and rejects
the Cortex-A53 workaround, even though its embedded LLD implements the fix.
Drop only the ignored token. On AArch64 let the driver resolve its glibc,
CRT and unwind inputs into an unpublished intermediate, then replay that
exact link with the workaround.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import posixpath
import re
import shlex
import subprocess
import sys
import uuid

FIX = "-Wl,--fix-cortex-a53-843419"
LLD_FIX = "--fix-cortex-a53-843419"
IGNORED = "-Wl,-O1"
ARM_TARGET = "aarch64-linux-gnu.2.17"
LINUX_TARGETS = {ARM_TARGET, "x86_64-linux-gnu.2.17"}
NONLINK = {"-c", "-E", "-S", "-fsyntax-only", "-M", "-MM"}
TOOL_QUERY = {"--version", "-version", "-dumpversion", "-dumpmachine", "--help",
              "-print-search-dirs", "-print-resource-dir", "-print-target-triple"}
DRIVER_OPERANDS = {"-D", "-I", "-L", "-U", "-include", "-isystem", "-iquote",
                   "-l", "-x", "-z"}


def _arguments(value):
    if not isinstance(value, list) or not all(isinstance(arg, str) and arg and "\0" not in arg for arg in value):
        raise ValueError("invalid Zig command arguments")
    return value


def _nonlink(args):
    if not args or args[0] not in {"cc", "c++"}:
        return True
    if "--" in args:
        # A filename following the option terminator is not a phase flag.
        options = args[1:args.index("--")]
        return bool(NONLINK.intersection(options) or TOOL_QUERY.intersection(options))
    return bool(NONLINK.intersection(args[1:]) or TOOL_QUERY.intersection(args[1:])
                or args[1:] == ["-v"]
                or (len(args) == 4 and args[1] == "-target" and args[3] == "-v")
                or any(arg.startswith(("-print-file-name=", "-print-prog-name=")) for arg in args[1:]))


def _operand(args, flag):
    if args.count(flag) != 1:
        raise ValueError(f"expected exactly one Zig {flag} argument")
    index = args.index(flag) + 1
    if index == len(args) or args[index].startswith(("-", "@")):
        raise ValueError(f"missing Zig {flag} operand")
    return index


def _link_shape(args, target):
    """Validate the observed Linux CC link and return the output index."""
    if not isinstance(target, str) or target not in LINUX_TARGETS or _nonlink(args) or "--" in args:
        raise ValueError("unsupported pinned Zig driver link shape")
    if args[_operand(args, "-target")] != target:
        raise ValueError("unexpected pinned Zig driver target")
    output_index = _operand(args, "-o")
    if args.count(IGNORED) > 1 or args.count(FIX) != (target == ARM_TARGET):
        raise ValueError("unexpected Linux linker optimization or A53 fix flags")
    for index, arg in enumerate(args[1:], 1):
        # Pinned rustc's x86_64 GNU driver also passes the matching word size.
        if arg == "-m64" and target != ARM_TARGET and args.count(arg) == 1:
            continue
        if arg in DRIVER_OPERANDS and (index + 1 == len(args) or args[index + 1].startswith(("-", "@"))):
            raise ValueError(f"missing Zig {arg} operand")
        if arg.startswith(("@", "--target", "-target=", "-target-", "--output", "-Xlinker",
                           "--config", "--sysroot", "-isysroot", "-fuse-ld", "--ld-path",
                           "-B", "-m32", "-m64")) or (arg.startswith("-o") and arg != "-o"):
            raise ValueError(f"unsupported pinned Zig driver argument: {arg}")
        if arg.startswith("-Wl,") and arg not in {FIX, IGNORED}:
            parts = arg[4:].split(",")
            if any(part.startswith(("@", "-o", "--output", "--sysroot", "--fix-cortex-a53-843419"))
                   or part in {"", "-O", "-O1", "-O=1", "--", "-m"} for part in parts):
                raise ValueError(f"ambiguous forwarded Zig linker argument: {arg}")
        if arg == LLD_FIX:
            raise ValueError("A53 fix must use the exact driver spelling")
    return output_index


def _driver_command(effective, intermediate):
    driver = effective.copy()
    driver[_operand(driver, "-o")] = intermediate
    driver.remove(FIX)
    if "-v" not in driver:
        driver.append("-v")
    return driver


def _final_command(zig, streams, intermediate, output):
    commands = []
    # Zig 0.14.1 prints raw path operands, not shell-escaped argv. The
    # provisioned tools, Cargo inputs, Zig cache and output share the same
    # producer root. Protect that exact prefix, never guess which adjacent
    # words are files (receipt replay must also work away from the producer).
    root = posixpath.commonpath((zig, intermediate)).rstrip("/") + "/"
    prefix = None
    if shlex.quote(root) != root:
        prefix = re.compile(r"(?<!\S)(-L|--version-script=)?" + re.escape(root))
    # Zig renders the final command on a separate line; identify it by the
    # private output, not by guessing its libraries or scraping partial flags.
    for stream in streams:
        for line in stream.splitlines():
            if not line.startswith("ld.lld "):
                continue
            if prefix:
                line = prefix.sub(lambda m: (m[1] or "") + shlex.quote(root), line)
            command = _arguments(shlex.split(line))
            index = _operand(command, "-o")
            if os.path.normpath(command[index]) == os.path.normpath(intermediate):
                commands.append((command, index))
    if len(commands) != 1:
        raise ValueError("pinned Zig did not render exactly one final LLVM link command")
    command, index = commands[0]
    if any(arg.startswith(("@", "--output", LLD_FIX)) or arg == "--"
           or (arg.startswith("-o") and arg != "-o") for arg in command[1:]):
        raise ValueError("unsupported embedded LLVM link arguments")
    command[index] = output
    return [zig, *command, LLD_FIX]


def _zig_path(zig):
    if not isinstance(zig, str) or "\0" in zig or not os.path.isabs(zig):
        raise ValueError("expected absolute pinned Zig executable path")
    return zig


def validate_record(record, *, target, zig):
    """Verify a successful receipt without accessing the producer filesystem.

    Both targets require kind, incoming_command, effective_command, and
    driver_command/driver_exit_code/driver_stdout/driver_stderr. AArch64 also
    requires required_fix and final_command/final_exit_code/final_stdout/
    final_stderr. Return the incoming output path; raise ValueError for any
    invalid receipt, including a recorded failure.
    """
    zig = _zig_path(zig)
    arm = target == ARM_TARGET
    fields = {"kind", "incoming_command", "effective_command", "driver_command",
              "driver_exit_code", "driver_stdout", "driver_stderr"}
    if arm:
        fields.update(("required_fix", "final_command", "final_exit_code", "final_stdout", "final_stderr"))
    if not isinstance(record, dict) or record.keys() != fields:
        raise ValueError("invalid pinned Zig receipt fields")
    if record["kind"] != ("zig-driver-embedded-lld-a53" if arm else "zig-driver"):
        raise ValueError("invalid pinned Zig receipt kind")
    for stage in ("driver", "final") if arm else ("driver",):
        code = record[f"{stage}_exit_code"]
        if type(code) is not int or code != 0:
            raise ValueError(f"unsuccessful Zig {stage} link")
        if not all(isinstance(record[f"{stage}_{stream}"], str) for stream in ("stdout", "stderr")):
            raise ValueError(f"invalid Zig {stage} output streams")
    incoming = _arguments(record["incoming_command"])
    if not incoming or incoming[0] != zig:
        raise ValueError("unexpected Zig executable in receipt")
    output = incoming[1 + _link_shape(incoming[1:], target)]
    effective = [arg for arg in incoming if arg != IGNORED]
    if record["effective_command"] != effective:
        raise ValueError("unexpected effective Zig link arguments")
    driver = _arguments(record["driver_command"])
    if arm:
        intermediate = driver[_operand(driver, "-o")]
        if not re.fullmatch(re.escape(output + ".zig-driver-") + "[0-9a-f]{32}", intermediate):
            raise ValueError("invalid private Zig intermediate output path")
        if driver != _driver_command(effective, intermediate) or record["required_fix"] != LLD_FIX:
            raise ValueError("invalid A53 driver command")
        final = _final_command(zig, (record["driver_stdout"], record["driver_stderr"]), intermediate, output)
        if record["final_command"] != final:
            raise ValueError("invalid A53 final command")
    elif driver != effective:
        raise ValueError("invalid x86_64 Zig driver command")
    return output


def _run(record, stage, *, forward):
    result = subprocess.run(record[f"{stage}_command"], capture_output=True)
    record[f"{stage}_exit_code"] = result.returncode
    for stream in ("stdout", "stderr"):
        data = getattr(result, stream)
        record[f"{stage}_{stream}"] = data.decode("utf-8", errors="surrogateescape")
        if forward or result.returncode:
            destination = getattr(sys, stream).buffer
            destination.write(data)
            destination.flush()
    return result.returncode


def rust_cc():
    """Delegate the Rust-only compiler-driver alias to cargo-zigbuild."""
    target = os.environ["BARRY_ZIG_LINK_TARGET"]
    if target not in LINUX_TARGETS:
        raise ValueError("unexpected Rust Zig linker target")
    triple, _, floor = target.replace("-linux-", "-unknown-linux-", 1).partition(".")
    wrapper = Path(os.environ["CC_" + triple.replace("-", "_")])
    cache = Path(sys.argv[0]).parent / "zigbuild-cache/cargo-zigbuild/0.20.1"
    if (wrapper.parent != cache or not re.fullmatch(rf"zigcc-{re.escape(triple + '.' + floor)}-[0-9a-f]{{1,4}}\.sh", wrapper.name)
            or wrapper.is_symlink() or not wrapper.is_file()):
        raise ValueError("unexpected cargo-zigbuild CC wrapper for the Rust link")
    os.execv(wrapper, [str(wrapper), *sys.argv[1:]])


def main():
    zig = _zig_path(os.environ["BARRY_REAL_ZIG"])
    args = sys.argv[1:]
    if _nonlink(args):
        os.execv(zig, [zig, *args])
    target = os.environ["BARRY_ZIG_LINK_TARGET"]
    output = args[_link_shape(_arguments(args), target)]
    effective = [zig, *(arg for arg in args if arg != IGNORED)]
    arm = target == ARM_TARGET
    log_dir = Path(os.environ["BARRY_ZIG_LINK_LOGS"])
    log_dir.mkdir(parents=True, exist_ok=True)
    record = {
        "kind": "zig-driver-embedded-lld-a53" if arm else "zig-driver",
        "incoming_command": [zig, *args],
        "effective_command": effective,
        "driver_command": effective,
    }
    intermediate = output + ".zig-driver-" + uuid.uuid4().hex if arm else None
    if arm:
        record["required_fix"] = LLD_FIX
        record["driver_command"] = _driver_command(effective, intermediate)
    try:
        status = _run(record, "driver", forward=not arm)
        if status or not arm:
            return status
        record["final_command"] = _final_command(
            zig, (record["driver_stdout"], record["driver_stderr"]), intermediate, output,
        )
        return _run(record, "final", forward=True)
    finally:
        if intermediate is not None:
            Path(intermediate).unlink(missing_ok=True)
        with (log_dir / (uuid.uuid4().hex + ".json")).open("x", encoding="utf-8") as stream:
            json.dump(record, stream, sort_keys=True, indent=2)
            stream.write("\n")


if __name__ == "__main__":
    raise SystemExit(main())
