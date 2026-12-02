# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Install an explicit APK on one explicit adb device and collect three real JSON outcomes."""
import argparse
import json
from pathlib import Path
import subprocess
import time


def main():
    """Use fresh processes for poisoned-load cases; never interpret missing output as success."""
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--adb', required=True)
    p.add_argument('--serial', required=True)
    p.add_argument('--apk', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    a.output.mkdir(parents=True, exist_ok=False)
    adb = [a.adb, '-s', a.serial]
    def command(*words, check=True):
        """Capture this serial's real adb result; unchecked calls are explicit polls."""
        return subprocess.run(adb + list(words), capture_output=True, text=True, check=check)
    command('install', '-r', str(a.apk))
    for mode in ('hash', 'abi', 'valid'):
        command('shell', 'am', 'force-stop', 'org.barry.smoke')
        command('shell', 'run-as', 'org.barry.smoke', 'rm', '-f', 'files/result.json')
        command('shell', 'am', 'start', '-W', '-n', 'org.barry.smoke/.MainActivity', '--es', 'mode', mode)
        deadline = time.monotonic() + 600
        while True:
            result = command('shell', 'run-as', 'org.barry.smoke', 'cat', 'files/result.json', check=False)
            if result.returncode == 0:
                report = json.loads(result.stdout)
                (a.output / (mode + '.json')).write_text(json.dumps(report, indent=2) + '\n')
                if report.get('ok') is not True or report.get('mode') != mode:
                    raise SystemExit('Android control failed: ' + result.stdout)
                if mode == 'valid' and (report.get('familySubtypeControls') != 3
                        or report.get('javaFormats') != 13 or report.get('nativeFormats') != 13):
                    raise SystemExit('Android evidence is missing the current thirteen families and named subtype checks')
                break
            if time.monotonic() >= deadline:
                raise SystemExit('No actual result.json; inspect adb logcat -s BarrySmoke AndroidRuntime')
            time.sleep(1)
    command('shell', 'am', 'force-stop', 'org.barry.smoke')


if __name__ == '__main__':
    main()
