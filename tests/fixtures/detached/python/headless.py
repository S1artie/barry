# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Run with a fresh no-deps wheel and a public generated-controls directory."""
import hashlib
import json
import sys
from importlib.util import find_spec
from pathlib import Path
from time import perf_counter

import barry
from barry import GrayFrame, Region, SymbologySelection
from barry.errors import BackendError, OwnerError, RequestError
from barry.native import NativeScanner, inspect_backend


def read_control(root, controls, name):
    control = next(c for c in controls if c['file'] == name)
    pixels = (root / name).read_bytes()
    assert hashlib.sha256(pixels).hexdigest() == control['sha256']
    frame = GrayFrame.packed(pixels, width=control['width'], height=control['height'])
    return frame, Region.from_quad(control['corners'], width=frame.width, height=frame.height)


def main(root):
    assert sys.prefix != sys.base_prefix and Path(barry.__file__).resolve().is_relative_to(Path(sys.prefix).resolve())
    assert find_spec('PIL') is None and find_spec('PySide6') is None, 'start in a new no-deps venv'
    identity = inspect_backend()
    bundled = Path(barry.__file__).resolve().parent / '_native' / identity.platform_key
    assert identity.path.is_relative_to(bundled)
    assert (identity.abi_version, identity.options_contract, identity.capability_mask) == (16, 6, 0xfee70)
    # An invalid explicit path must not fall back to the bundled library.
    for bad, code in ((root / 'no-such-backend', 'not_found'), (root / 'controls.json', 'load_failed')):
        try:
            inspect_backend(bad)
        except BackendError as exc:
            assert exc.code == code
        else:
            raise AssertionError(f'explicit bad backend accepted: {bad}')
    controls = json.loads((root / 'controls.json').read_bytes())['controls']
    frame, quad = read_control(root, controls, 'ean-independent.gray')
    dm, dm_quad = read_control(root, controls, 'dm-binary.gray')
    # A Y-plane view starting inside a padded parent; final-row padding is absent.
    pitch, offset = frame.width + 13, 7
    span = (frame.height - 1) * pitch + frame.width
    parent = bytearray(offset + span)
    for row in range(frame.height):
        start = offset + row * pitch
        parent[start:start + frame.width] = frame.pixels[row * frame.width:(row + 1) * frame.width]
    window = GrayFrame.from_buffer(memoryview(parent)[offset:], width=frame.width, height=frame.height, stride=pitch)
    parent[:] = bytes(len(parent))  # The validated snapshot must remain independent.
    with NativeScanner(max_participants=1) as owner:
        assert owner.backend_info == identity
        submitted = perf_counter()
        try:
            owner.scan_gray(b'', 1, 1, 1)
        except RequestError as exc:
            assert exc.code == 'invalid_field'
        else:
            raise AssertionError('short storage accepted')
        binary, = owner.decode_regions_gray(*dm.gray_args, [dm_quad]).barcodes
        proposals = owner.find_regions_gray(*frame.gray_args, submitted_at=submitted)
        found = owner.decode_regions_gray(*frame.gray_args, proposals.regions)
        assert found.localization_ms == 0 and any(b.text_or_none == '4006381333931' for b in found.barcodes)
        unread = Region.from_quad((-3, -1, 8, -1, 8, 8, -3, 8), width=frame.width, height=frame.height)
        assert unread.corners[:2] == (-3, -1) and (unread.left, unread.top) == (0, 0)
        packed = owner.decode_regions_gray(*frame.gray_args, (unread, quad))
        padded = owner.decode_regions_gray(*window.gray_args, (unread, quad))
        assert packed.barcodes == padded.barcodes and packed.localization_ms == padded.localization_ms == 0
        empty = owner.scan_gray(*frame.gray_args, symbologies=SymbologySelection(()))
        assert empty.complete and not empty.barcodes
        deadline = owner.scan_gray(*frame.gray_args, budget_ms=1, submitted_at=submitted)
        assert not deadline.complete and deadline.stop_reason == 'deadline' and not deadline.barcodes
    try:
        owner.scan_gray(*frame.gray_args)
    except OwnerError as exc:
        assert exc.code == 'closed'
    else:
        raise AssertionError('closed owner accepted another call')
    record, = padded.barcodes
    assert record.symbology == 'EAN_UPC' and record.text_or_none == '4006381333931' and record.payload_bytes_or_none is None
    assert binary.text_or_none is None and binary.payload_bytes_or_none == bytes((0, 255, 128, 29, 1, 254)) * 4
    assert 'PIL' not in sys.modules and 'PySide6' not in sys.modules
    print(f'{identity.path}: EAN={record.text_or_none}, binary={binary.payload_bytes_or_none.hex()}, {deadline.stop_reason}')


if __name__ == '__main__':
    main(Path(sys.argv[1]))
