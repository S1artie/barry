# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Explicitly acquire the official Gradle8.9 binary distribution, never an Android SDK."""
import argparse
import hashlib
from pathlib import Path
import urllib.request
import zipfile

# Primary source: https://services.gradle.org/distributions/gradle-8.9-bin.zip.sha256
SHA256 = 'd725d707bfabd4dfdc958c624003b3c80accc03f7037b5122c4b1d0ef15cecab'


def main():
    """Refuse an existing destination, authenticate the archive, then extract only inside it."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--destination', required=True, type=Path)
    args = parser.parse_args()
    if args.destination.exists():
        parser.error('Destination must not exist')
    data = urllib.request.urlopen('https://services.gradle.org/distributions/gradle-8.9-bin.zip').read()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise SystemExit('Official Gradle archive SHA256 mismatch')
    import io
    destination = args.destination.resolve()
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for entry in archive.infolist():
            if not (destination / entry.filename).resolve().is_relative_to(destination):
                raise SystemExit('Unsafe archive path')
        archive.extractall(destination)
    executable = destination / 'gradle-8.9/bin/gradle'
    executable.chmod(0o755)
    print(executable)


if __name__ == '__main__':
    main()
