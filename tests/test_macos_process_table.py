# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Keep kernel-observed unreaped births inside browser ownership containment."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from macos_process_table import snapshot


class MacProcessTableTests(unittest.TestCase):
    def test_real_unreaped_birth_survives_until_parent_waits(self):
        if sys.platform != "darwin":
            with self.assertRaisesRegex(RuntimeError, "macOS process observer required"):
                snapshot()
            return
        # Fork only in a fresh single-threaded process, never the GUI/test owner.
        program = r'''
import json, os, select, subprocess, sys

def rows():
    return json.loads(subprocess.check_output([sys.executable, sys.argv[1]], text=True, timeout=5))

def find(pid):
    return next(row for row in rows() if row['pid'] == pid)

read_fd, write_fd = os.pipe()
pid = os.fork()
if pid == 0:
    os.close(write_fd)
    os.read(read_fd, 1)
    os._exit(0)
os.close(read_fd)
queue = select.kqueue()
reaped = False
try:
    first, second = find(pid), find(pid)
    queue.control([select.kevent(pid, filter=select.KQ_FILTER_PROC,
                  flags=select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                  fflags=select.KQ_NOTE_EXIT)], 0, 0)
    os.write(write_fd, b'x')
    events = queue.control([], 1, 5)
    exit_seen = bool(events and events[0].ident == pid and events[0].fflags & select.KQ_NOTE_EXIT)
    if not exit_seen:
        raise RuntimeError('owned child exit was not observed')
    unreaped = find(pid)
    waited, status = os.waitpid(pid, 0)
    reaped = True
    after = [row for row in rows() if row['pid'] == pid and row['started'] == first['started']]
    print(json.dumps({'pid': pid, 'parent': os.getpid(), 'first': first, 'second': second,
                      'unreaped': unreaped, 'exit_seen': exit_seen, 'waited': waited,
                      'status': status, 'after': after}))
finally:
    os.close(write_fd)
    queue.close()
    if not reaped:
        try:
            os.kill(pid, 9)
        except ProcessLookupError:
            pass
        os.waitpid(pid, 0)
'''
        result = subprocess.run([sys.executable, "-c", program,
                                 str(ROOT / "tools/macos_process_table.py")],
                                check=True, capture_output=True, text=True, timeout=30)
        value = json.loads(result.stdout)
        self.assertEqual(value["pid"], value["waited"])
        self.assertEqual(0, value["status"])
        self.assertTrue(value["exit_seen"])
        self.assertEqual(value["pid"], value["first"]["pid"])
        self.assertEqual(value["parent"], value["first"]["parent"])
        self.assertEqual(value["first"], value["second"])
        self.assertEqual(value["first"], value["unreaped"])
        self.assertEqual([], value["after"])


if __name__ == "__main__":
    unittest.main()
