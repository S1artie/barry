# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Lossless first scan and independent application cases. No encoder or decoder dependency."""
import json
from pathlib import Path
import re
from struct import pack
import zlib


def _chunk(kind, payload):
    return pack('>I', len(payload)) + kind + payload + pack('>I', zlib.crc32(payload, zlib.crc32(kind)))


def first_gray() -> bytes:
    source = Path(__file__).resolve().parents[1] / 'src/flutter/example/main.dart'
    frame = source.read_text(encoding='utf-8').split('GrayFrame _code39Frame() {')[-1].split('return GrayFrame')[0]
    words = re.findall(r"'([13]{9})'", frame)
    if len(words) != 7 or any(word.count('3') != 3 for word in words) or words[0] != words[-1]:
        raise ValueError('the public Code 39 example no longer matches the SDK fixture layout')
    quiet = b'\xff' * 36
    bars = b'\xff\xff\xff'.join(b''.join(bytes([255 * (i % 2)]) * (3 * int(n))
                                       for i, n in enumerate(word)) for word in words)
    row = quiet + bars + quiet
    white = b'\xff' * len(row)
    return white * 12 + row * 76 + white * 12


def _png(gray, width):
    height = len(gray) // width
    raw = b''.join(b'\0' + gray[i:i+width] for i in range(0, len(gray), width))
    # Stored DEFLATE blocks keep the output stable across producer zlib versions.
    stream = bytearray(b'\x78\x01')
    # The Dart web PNG decoder caps each inflater read at 8 KiB. Its stored-block
    # reader consumes the whole block in one read, unlike native zlib.
    block_size = 8192
    for start in range(0, len(raw), block_size):
        block = raw[start:start+block_size]
        stream.extend(pack('<BHH', start + len(block) == len(raw), len(block), 65535 - len(block)))
        stream.extend(block)
    stream.extend(pack('>I', zlib.adler32(raw)))
    return (b'\x89PNG\r\n\x1a\n' + _chunk(b'IHDR', pack('>IIBBBBB', width, height, 8, 0, 0, 0, 0))
            + _chunk(b'IDAT', stream) + _chunk(b'IEND', b''))


def _matrix(rows, columns):
    # Independent Zint 2.15 ECC200 controls from the Rust protocol consumer,
    # MSB first, with two padding bits on the right of each row.
    pixels = bytearray(b'\xff' * (256 * 192))
    for y, row in enumerate(rows):
        for x in range(columns):
            if row & (1 << (columns + 1 - x)):
                for dy in range(6):
                    i = (64 + 6*y + dy) * 256 + 64 + 6*x
                    pixels[i:i+6] = b'\0' * 6
    return bytes(pixels)


def files() -> dict[str, bytes]:
    first = first_gray()
    output = {'examples/barry.gray': first, 'examples/barry.png': _png(first, 405)}
    cases = {}

    def add(name, gray, width, reads):
        base = f'examples/cases/{name}'
        output[base + '.gray'] = gray
        output[base + '.png'] = _png(gray, width)
        cases[name] = dict(file=base + '.gray', width=width, height=len(gray) // width, stride=width,
                           budget_ms=0, stop='complete', reads=reads)

    other = _matrix((0xAA8, 0xA5C, 0x988, 0xE8C, 0x900, 0xC74, 0x9A8, 0xF54, 0x838, 0xFFC), 10)
    binary = _matrix((0xAAAA8, 0xE0014, 0xD4C68, 0xBC504, 0xA7160, 0xFDEC4, 0xD0858, 0xFFFFC), 18)
    dm = dict(family='DATA_MATRIX', text='DM', hex='444d')
    add('other', other, 256, [dm])
    add('binary', binary, 256, [dict(family='DATA_MATRIX', text=None, hex='00ff')])
    add('blank', b'\xff' * (256 * 192), 256, [])
    combined = b''.join(other[y*256:(y+1)*256] + (first[(y-46)*405:(y-45)*405] if 46 <= y < 146
                                                 else b'\xff' * 405) for y in range(192))
    add('multiple', combined, 661, [dm, dict(family='CODE_39', text='BARRY', hex=None)])
    cases['partial'] = dict(cases['other'], stop='deadline', budget_ms=1, reads=[])
    cases['invalid'] = dict(cases['other'], file='examples/cases/invalid.gray', stop='invalid', reads=[])
    output[cases['invalid']['file']] = other[:-1]
    output['examples/cases.json'] = (json.dumps(cases, indent=2) + '\n').encode()
    return output


def check_result(case: dict, *, stop: str, reads: list[dict]) -> None:
    """Compare only after a real scan; ordering can vary, multiplicity and bytes cannot."""
    def records(items):
        return sorted(json.dumps(item, sort_keys=True) for item in items)

    if stop != case['stop'] or records(reads) != records(case['reads']):
        raise ValueError(f"{case['file']}: unexpected stop or records: {stop}, {reads!r}")
