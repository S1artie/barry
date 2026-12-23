#!/usr/bin/env python3
# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Opt-in, offline OpenSSH signatures for final Barry download checksums."""
import argparse
import os
from pathlib import Path
import re
import stat
import subprocess


NAMESPACE = "barry-downloads"
PRINCIPAL = "barry-release"
HELP = f"""\
Requires OpenSSH 8.2+ ssh-keygen on PATH. Builds do not sign or need keys.
Use the final barry-distribution-<version><suffix>-SHA256SUMS, unchanged.
Only a separately authorized operator should sign, after verifying the final
selection and its hashes. Use a dedicated local private key outside downloads;
no SSH agent or key lookup service is used. A passphrase may require a terminal.
Write the detached signature to a fresh path in an existing external directory.

Example (POSIX shell, from the project directory):
  sums=downloads/barry-distribution-1.2.3-SHA256SUMS
  sig=signatures/$(basename "$sums").sig
  python3 tools/sign_downloads.py sign "$sums" --key /secure/release --signature "$sig"

Consumers: obtain the authorized release public key independently. Compare
  ssh-keygen -lf release.pub
with a fingerprint pinned through a trusted channel, then create a protected
allowed_signers file outside downloads, e.g. in a fresh trusted directory:
  (printf '{PRINCIPAL} '; cat release.pub) > /trusted/allowed_signers
Never trust a key just because it came with the download or signature.
  python3 tools/sign_downloads.py verify "$sums" --allowed-signers /trusted/allowed_signers --signature "$sig"
Equivalent verification without this script or a checkout:
  ssh-keygen -Y verify -f /trusted/allowed_signers -I {PRINCIPAL} -n {NAMESPACE} -s "$sig" < "$sums"

Stop on any nonzero exit, including a missing requested signature. A signature
covers only the exact list bytes, not freshness, test success or redistribution
rights. Check the expected release and final filenames. Before opening files,
compare each download to its signed SHA-256 row (for the complete set on GNU:
  (cd downloads && sha256sum --strict -c "$(basename "$sums")")
). A checksum alone cannot authenticate a publisher.
"""


def _checksums(path: Path) -> bytes:
    if not re.fullmatch(r"barry-distribution-[0-9]+\.[0-9]+\.[0-9]+[-a-zA-Z0-9]*-SHA256SUMS", path.name):
        raise ValueError("expected barry-distribution-<version><suffix>-SHA256SUMS")
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("expected a regular checksum file, not a link")
    # Even twelve maximum-length download names fit well below 8 KiB.
    with path.open("rb") as stream:
        data = stream.read(8193)
    if len(data) > 8192:
        raise ValueError("oversized SHA256SUMS")
    if not data:
        raise ValueError("empty SHA256SUMS")
    # The installer owns exact membership. Refuse unrelated or unsafe input
    # here, and feed the same bytes to OpenSSH without newline conversion.
    name = path.name.encode()
    names = {name, name + b".sig"}
    for row in data.splitlines():
        match = re.fullmatch(rb"[0-9a-f]{64} [ *]([A-Za-z0-9][A-Za-z0-9_.-]*)", row)
        if not match or match[1] in names:
            raise ValueError("invalid or duplicate SHA256SUMS entry")
        names.add(match[1])
    return data


def _external(path: Path, downloads: Path) -> Path:
    resolved = path.resolve(strict=True)
    if any(parent.samefile(downloads) for parent in (resolved, *resolved.parents)):
        raise ValueError(f"must be outside the download directory: {path}")
    return resolved


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog=HELP,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="action", required=True)
    sign = commands.add_parser("sign", help="sign a verified list with a local private key")
    verify = commands.add_parser("verify", help="authenticate the list before checking downloads")
    for command in (sign, verify):
        command.add_argument("checksums", type=Path, help="final versioned SHA256SUMS file")
        command.add_argument("--signature", required=True, type=Path, help="detached signature file")
    sign.add_argument("--key", required=True, type=Path, help="operator's private key outside downloads")
    verify.add_argument("--allowed-signers", required=True, type=Path,
                        help=f"independently trusted OpenSSH allowed_signers file for {PRINCIPAL}")
    args = parser.parse_args()
    try:
        data = _checksums(args.checksums)
        downloads = args.checksums.parent
        if args.action == "sign":
            key = _external(args.key, downloads)
            output = _external(args.signature.parent, downloads) / args.signature.name
            env = os.environ.copy()
            env.pop("SSH_AUTH_SOCK", None)
            env["SSH_ASKPASS_REQUIRE"] = "never"
            # Signing stdin writes to stdout, never a sidecar in the verified set.
            result = subprocess.run(["ssh-keygen", "-Y", "sign", "-f", key, "-n", NAMESPACE],
                                    input=data, stdout=subprocess.PIPE, env=env, check=True)
            with output.open("xb") as stream:
                stream.write(result.stdout)
            print(f"Detached signature: {output}")
        else:
            trusted = _external(args.allowed_signers, downloads)
            subprocess.run(["ssh-keygen", "-Y", "verify", "-f", trusted, "-I", PRINCIPAL,
                            "-n", NAMESPACE, "-s", args.signature], input=data, check=True)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{args.action}: {error}\n")


if __name__ == "__main__":
    main()
