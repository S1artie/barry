# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Bounded PNG/JPEG EXIF validation before the public Pillow normalizer.

Codec APIs can silently treat malformed EXIF as absent. This sample validates
only classic-TIFF IFD0 orientation, without reading a frame or buffering metadata.
"""
from __future__ import annotations

from pathlib import Path


def orientation(path: str | Path) -> int:
    """Return EXIF1..8 (absent=1); reject malformed encountered metadata.

    All offsets stay inside the enclosing JPEG APP1/PNG eXIf chunk and actual
    file. Pixel decoding, alpha conversion and orientation remain load_gray's job.
    """
    with open(path, "rb") as stream:
        stream.seek(0, 2)
        size = stream.tell()

        def read_at(offset: int, count: int, end: int = size) -> bytes:
            if offset < 0 or offset > end or count > end - offset or end > size:
                raise ValueError("truncated image orientation metadata")
            stream.seek(offset)
            data = stream.read(count)
            if len(data) != count:
                raise ValueError("truncated image orientation metadata")
            return data

        def tiff(base: int, end: int) -> int:
            header = read_at(base, 8, end)
            if header[:2] not in (b"II", b"MM"):
                raise ValueError("invalid EXIF byte order")
            order = "little" if header[:2] == b"II" else "big"
            number = lambda data: int.from_bytes(data, order)
            if number(header[2:4]) != 42:
                raise ValueError("expected classic TIFF EXIF")
            offset = number(header[4:8])
            if offset < 8:
                raise ValueError("invalid EXIF directory offset")
            count = number(read_at(base + offset, 2, end))
            directory = base + offset + 2
            if 12 * count > end - directory:
                raise ValueError("truncated EXIF directory")
            for index in range(count):
                entry = read_at(directory + 12 * index, 12, end)
                if number(entry[:2]) == 0x112:
                    value = number(entry[8:10])
                    if number(entry[2:4]) != 3 or number(entry[4:8]) != 1 or not 1 <= value <= 8:
                        raise ValueError("invalid EXIF orientation; expected inline SHORT1..8")
                    return value
            return 1

        first = read_at(0, 2)
        if first == b"\xff\xd8":
            cursor = 2
            while cursor < size:
                if read_at(cursor, 1) != b"\xff":
                    raise ValueError("malformed JPEG metadata marker")
                cursor += 1
                marker = read_at(cursor, 1)[0]
                while marker == 255:
                    cursor += 1
                    marker = read_at(cursor, 1)[0]
                cursor += 1
                if marker in (0xDA, 0xD9):
                    return 1
                if marker == 1 or 0xD0 <= marker <= 0xD7:
                    continue
                length = int.from_bytes(read_at(cursor, 2), "big")
                if length < 2 or length > size - cursor:
                    raise ValueError("malformed or truncated JPEG metadata segment")
                start, end = cursor + 2, cursor + length
                if marker == 0xE1 and end - start >= 4 and read_at(start, 4, end) == b"Exif":
                    if end - start < 6 or read_at(start + 4, 2, end) != b"\0\0":
                        raise ValueError("malformed JPEG EXIF header")
                    return tiff(start + 6, end)
                cursor = end
            raise ValueError("truncated JPEG metadata")
        if read_at(0, 8) != b"\x89PNG\r\n\x1a\n":
            raise ValueError("expected PNG or JPEG image")
        cursor = 8
        while cursor < size:
            header = read_at(cursor, 8)
            length = int.from_bytes(header[:4], "big")
            start = cursor + 8
            if length > 0x7FFFFFFF or size - start < 4 or length > size - start - 4:
                raise ValueError("malformed or truncated PNG metadata chunk")
            if header[4:] == b"eXIf":
                return tiff(start, start + length)
            if header[4:] in (b"IDAT", b"IEND"):
                return 1
            cursor = start + length + 4
        raise ValueError("truncated PNG metadata")
