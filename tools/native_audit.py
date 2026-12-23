# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Parse untrusted foreign artifacts without tools, execution or producer paths.

Archive members are audited individually: a correct outer filename cannot hide
a foreign architecture, an iOS device object in a simulator, or LLVM bitcode.
Shared images additionally constrain dependencies, runtime paths and page layout.
"""
from __future__ import annotations

import fnmatch
import hashlib
import re
import struct


def unpack(data, fmt, offset):
    """Read a bounded binary record and normalize truncation to ValueError."""
    try:
        return struct.unpack_from(fmt, data, offset)
    except struct.error as error:
        raise ValueError("truncated native binary metadata") from error


def cstring(data, offset):
    """Decode a terminated UTF-8 binary string without accepting negative offsets."""
    end = data.find(b"\0", offset)
    if offset < 0 or end < 0:
        raise ValueError("invalid native string table")
    return data[offset:end].decode("utf-8", errors="strict")


def version(value):
    """Compare dotted deployment versions numerically, never lexicographically."""
    return tuple(int(bit) for bit in value.split("."))


def macho(data):
    """Read Mach-O symbols, platform/deployment commands and loader paths."""
    if data[:4] != b"\xcf\xfa\xed\xfe":
        raise ValueError("expected thin little-endian 64-bit Mach-O")
    cpu, subtype, kind, count, length, flags, reserved = unpack(data, "<7I", 4)
    arch = {0x01000007: "x86_64", 0x0100000c: "arm64"}.get(cpu)
    offset, dependencies, minimum, platform, exports, undefined = 32, [], None, None, set(), set()
    install_id, rpaths = None, []
    undefined_ordinals = set()
    platform_command = None
    for _ in range(count):
        command, size = unpack(data, "<II", offset)
        if size < 8 or offset + size > len(data):
            raise ValueError("invalid Mach-O load command")
        if command in (0xc, 0x18, 0x80000018, 0x8000001f, 0x20, 0x80000023):
            name_offset = unpack(data, "<I", offset + 8)[0]
            dependencies.append(cstring(data, offset + name_offset))
        if command in (0xd, 0x8000001c):
            name = cstring(data, offset + unpack(data, "<I", offset + 8)[0])
            if command == 0xd:
                if install_id is not None:
                    raise ValueError("duplicate Mach-O install ID")
                install_id = name
            else:
                rpaths.append(name)
        if command == 0x32:
            platform_command = command
            platform, encoded = unpack(data, "<II", offset + 8)
            minimum = f"{encoded >> 16}.{(encoded >> 8) & 255}.{encoded & 255}"
        elif command in (0x24, 0x25):
            encoded = unpack(data, "<I", offset + 8)[0]
            platform_command = command
            # Legacy iOS metadata predates an explicit simulator platform ID.
            # x86_64 iOS objects can only be simulator objects; arm64 cannot.
            platform = 1 if command == 0x24 else 7 if arch == "x86_64" else 2
            minimum = f"{encoded >> 16}.{(encoded >> 8) & 255}.{encoded & 255}"
        elif command == 2:
            symoff, nsyms, stroff, strsize = unpack(data, "<IIII", offset + 8)
            strings = data[stroff:stroff + strsize]
            for index in range(nsyms):
                string_index, typ, sect, desc, val = unpack(data, "<IBBHQ", symoff + index * 16)
                if typ & 0xe0 or not typ & 1 or not string_index:
                    continue
                name = cstring(strings, string_index).removeprefix("_")
                (undefined if typ & 0xe == 0 else exports).add(name)
                if typ & 0xe == 0:
                    undefined_ordinals.add(desc >> 8)
        offset += size
    return {"format": "macho", "architecture": arch, "dependencies": sorted(dependencies),
            "minimum": minimum, "apple_platform": platform, "exports": sorted(exports),
            "apple_version_command": platform_command,
            "install_id": install_id, "rpaths": rpaths,
            "two_level_namespace": bool(flags & 0x80), "undefined_ordinals": sorted(undefined_ordinals),
            "undefined": sorted(undefined), "kind": kind, "cpu_subtype": subtype & 0xffffff}


def elf(data):
    """Read ELF64 symbol/dependency, SONAME, runtime-path and segment metadata."""
    if data[:6] != b"\x7fELF\x02\x01":
        raise ValueError("expected little-endian ELF64")
    machine = unpack(data, "<H", 18)[0]
    phoff, shoff = unpack(data, "<QQ", 32)
    phsize, phnum, shsize, shnum, shstr = unpack(data, "<5H", 54)
    sections = []
    for index in range(shnum):
        sections.append(unpack(data, "<IIQQQQIIQQ", shoff + index * shsize))
    names = data[sections[shstr][4]:sections[shstr][4] + sections[shstr][5]]
    named = {cstring(names, item[0]): item for item in sections}
    exports, undefined, dependencies = set(), set(), []
    soname, rpaths = None, []
    weak_undefined, required_undefined = set(), set()
    for item in sections:
        if item[1] not in ((2, 6, 11) if unpack(data, "<H", 16)[0] == 1 else (6, 11)):
            continue
        strings_item = sections[item[6]]
        strings = data[strings_item[4]:strings_item[4] + strings_item[5]]
        if item[1] == 6:
            for offset in range(item[4], item[4] + item[5], item[9] or 16):
                tag, val = unpack(data, "<qQ", offset)
                if tag == 1:
                    dependencies.append(cstring(strings, val))
                elif tag == 14:
                    if soname is not None:
                        raise ValueError("duplicate ELF SONAME")
                    soname = cstring(strings, val)
                elif tag in (15, 29):
                    rpaths.append(cstring(strings, val))
        else:
            for offset in range(item[4], item[4] + item[5], item[9] or 24):
                name, info, other, section, val, size = unpack(data, "<IBBHQQ", offset)
                if name and info >> 4 in (1, 2) and other & 3 in (0, 3):
                    symbol = cstring(strings, name)
                    if section:
                        exports.add(symbol)
                    else:
                        undefined.add(symbol)
                        (weak_undefined if info >> 4 == 2 else required_undefined).add(symbol)
    aligns, loads, relro = [], [], []
    for index in range(phnum):
        entry = unpack(data, "<IIQQQQQQ", phoff + index * phsize)
        if entry[0] == 1:
            aligns.append(entry[7])
            loads.append({"offset": entry[2], "address": entry[3], "file_size": entry[5], "memory_size": entry[6], "alignment": entry[7], "flags": entry[1]})
        elif entry[0] == 0x6474e552:
            relro.append({"offset": entry[2], "address": entry[3], "file_size": entry[5], "memory_size": entry[6]})
    dynstr = named.get(".dynstr")
    strings = data[dynstr[4]:dynstr[4] + dynstr[5]] if dynstr else b""
    glibc = sorted({m.decode() for m in re.findall(rb"GLIBC_(\d+(?:\.\d+)+)", strings)}, key=version)
    unknown_glibc = sorted({m.decode() for m in re.findall(rb"GLIBC_([A-Za-z0-9_.]+)", strings)
                            if not re.fullmatch(rb"\d+(?:\.\d+)+", m)})
    android_api = None
    for item in sections:
        if item[1] != 7:
            continue
        offset, end = item[4], item[4] + item[5]
        # ELF64 Qt plugin notes use eight-byte alignment. GNU build IDs and
        # Android identifiers conventionally use four, even within ELF64.
        alignment = max(item[8], 4)
        if alignment not in (4, 8) or end > len(data):
            raise ValueError("invalid ELF note section")
        mask = alignment - 1
        while offset < end:
            namesz, descsz, typ = unpack(data, "<III", offset)
            name_at = offset + 12
            desc_at = offset + ((12 + namesz + mask) & ~mask)
            next_offset = desc_at + ((descsz + mask) & ~mask)
            if next_offset > end:
                raise ValueError("truncated ELF note")
            if data[name_at:name_at + namesz].rstrip(b"\0") == b"Android" and typ == 1:
                if descsz < 4 or android_api is not None:
                    raise ValueError("invalid/duplicate Android API note")
                android_api = unpack(data, "<I", desc_at)[0]
            offset = next_offset
    return {"format": "elf", "architecture": {62: "x86_64", 183: "arm64"}.get(machine),
            "dependencies": sorted(dependencies), "exports": sorted(exports), "undefined": sorted(undefined),
            "weak_undefined": sorted(weak_undefined - required_undefined),
            "load_alignments": aligns, "glibc_versions": glibc, "glibc_unknown_versions": unknown_glibc,
            "soname": soname, "rpaths": rpaths, "loads": loads, "relro": relro,
            "android_api": android_api,
            "kind": unpack(data, "<H", 16)[0]}


def pe(data):
    """Read PE32+ architecture, normal/delay imports and exported symbols."""
    if data[:2] != b"MZ":
        raise ValueError("expected PE image")
    offset = unpack(data, "<I", 0x3c)[0]
    if data[offset:offset + 4] != b"PE\0\0":
        raise ValueError("invalid PE signature")
    machine, nsections, timestamp, symptr, symbols, optional_size, flags = unpack(data, "<HHIIIHH", offset + 4)
    optional = offset + 24
    if unpack(data, "<H", optional)[0] != 0x20b:
        raise ValueError("expected PE32+ image")
    sections = [unpack(data, "<8sIIIIIIHHI", optional + optional_size + i * 40) for i in range(nsections)]
    def address(rva):
        """Translate a declared section RVA to its file offset; reject no match."""
        for item in sections:
            if item[2] <= rva < item[2] + max(item[1], item[3]):
                return item[4] + rva - item[2]
        raise ValueError("invalid PE virtual address")
    export_rva, export_size, import_rva, import_size = unpack(data, "<4I", optional + 112)
    dependencies, exports = [], []
    if export_rva:
        base = address(export_rva)
        count = unpack(data, "<I", base + 24)[0]
        names = address(unpack(data, "<I", base + 32)[0])
        exports = [cstring(data, address(unpack(data, "<I", names + i * 4)[0])) for i in range(count)]
    if import_rva:
        base = address(import_rva)
        for i in range(import_size // 20):
            entry = unpack(data, "<5I", base + i * 20)
            if not any(entry):
                break
            dependencies.append(cstring(data, address(entry[3])).lower())
    delay_rva, delay_size = unpack(data, "<II", optional + 112 + 13 * 8)
    if delay_rva:
        base = address(delay_rva)
        for index in range(delay_size // 32):
            entry = unpack(data, "<8I", base + index * 32)
            if not any(entry):
                break
            name_rva = entry[1] if entry[0] & 1 else entry[1] - unpack(data, "<Q", optional + 24)[0]
            dependencies.append(cstring(data, address(name_rva)).lower())
    return {"format": "pe", "architecture": {0x8664: "x86_64", 0xaa64: "arm64"}.get(machine),
            "dependencies": sorted(dependencies), "exports": sorted(exports),
            "subsystem_version": ".".join(map(str, unpack(data, "<HH", optional + 48))), "dll": bool(flags & 0x2000)}


def coff(data):
    """Read regular/bigobj COFF archive members, including defined externals."""
    big = data[:4] == b"\0\0\xff\xff"
    if big:
        machine = unpack(data, "<H", 6)[0]
        if len(data) < 56 or unpack(data, "<H", 4)[0] < 2:
            raise ValueError("import object is not a static implementation object")
        symoff, count = unpack(data, "<II", 48)
        stride = 20
    else:
        machine = unpack(data, "<H", 0)[0]
        symoff, count = unpack(data, "<II", 8)
        stride = 18
    arch = {0x8664: "x86_64", 0xaa64: "arm64"}.get(machine)
    if arch is None:
        raise ValueError("unsupported COFF archive member")
    strings = data[symoff + count * stride:]
    exports, index = set(), 0
    while index < count:
        offset = symoff + index * stride
        name = data[offset:offset + 8]
        if len(name) != 8:
            raise ValueError("truncated COFF symbol")
        section = unpack(data, "<i" if big else "<h", offset + 12)[0]
        storage, auxiliary = unpack(data, "<BB", offset + (18 if big else 16))
        if storage == 2 and section > 0:
            if name[:4] == b"\0" * 4:
                symbol = cstring(strings, unpack(name, "<I", 4)[0])
            else:
                symbol = name.rstrip(b"\0").decode("utf-8")
            exports.add(symbol)
        index += 1 + auxiliary
    return {"format": "coff", "architecture": arch, "exports": sorted(exports), "dependencies": []}


def coff_import(data):
    """Parse a short COFF dependency reference, never implementation exports.

    Rust staticlibs legitimately contain raw-dylib references to system DLLs.
    Their machine/dependency facts remain audited, but imported names must not
    satisfy required C/JNI definitions in a static implementation.
    """
    if len(data) < 20 or data[:6] != b"\0\0\xff\xff\0\0":
        raise ValueError("invalid short COFF import header")
    machine, size, flags = unpack(data, "<H", 6)[0], unpack(data, "<I", 12)[0], unpack(data, "<H", 18)[0]
    architecture = {0x8664: "x86_64", 0xaa64: "arm64"}.get(machine)
    name_type = (flags >> 2) & 7
    if architecture is None or size != len(data) - 20 or flags & ~31 or (flags & 3) == 3 or name_type > 4:
        raise ValueError("invalid short COFF import metadata")
    symbol = cstring(data, 20)
    dll = cstring(data, 21 + len(symbol.encode()))
    end = 22 + len(symbol.encode()) + len(dll.encode())
    if name_type == 4:
        exported_name = cstring(data, end)
        if not exported_name:
            raise ValueError("empty COFF export-as name")
        end += len(exported_name.encode()) + 1
    if not symbol or not dll or end != len(data):
        raise ValueError("invalid short COFF import strings")
    return {"format": "coff-import", "architecture": architecture, "exports": [],
            "dependencies": [dll.lower()], "symbol": symbol}


def archive(data):
    """Read implementations/dependency references; reject import-only archives."""
    if data[:8] != b"!<arch>\n":
        raise ValueError("expected static archive")
    offset, members = 8, []
    while offset < len(data):
        header = data[offset:offset + 60]
        if len(header) != 60 or header[58:] != b"`\n":
            raise ValueError("invalid archive member")
        size = int(header[48:58].strip())
        name = header[:16].strip()
        body = data[offset + 60:offset + 60 + size]
        if len(body) != size:
            raise ValueError("truncated static archive member")
        if name.startswith(b"#1/"):
            length = int(name[3:])
            body = body[length:]
        if body[:4] == b"\xcf\xfa\xed\xfe":
            members.append(macho(body))
        elif body[:4] == b"\x7fELF":
            member = elf(body)
            if member["kind"] != 1:
                raise ValueError("static archive contains a non-relocatable ELF member")
            members.append(member)
        elif body[:6] == b"\0\0\xff\xff\0\0":
            members.append(coff_import(body))
        elif body[:2] in (b"\x64\x86", b"\x64\xaa") or body[:4] == b"\0\0\xff\xff":
            members.append(coff(body))
        elif body[:4] in (b"BC\xc0\xde", b"\xde\xc0\x17\x0b"):
            raise ValueError("bitcode-only archive cannot authenticate architecture/platform")
        elif name not in (b"/", b"//", b"/SYM64/") and not name.startswith(b"__.SYMDEF") and body.strip(b"\0"):
            # BSD extended names were stripped above; its symbol table has that name.
            original_name = data[offset + 60:offset + 60 + int(name[3:])] if name.startswith(b"#1/") else name
            if not original_name.startswith(b"__.SYMDEF"):
                raise ValueError("unrecognized static archive member")
        offset += 60 + size + (size & 1)
    if not any(member["format"] != "coff-import" for member in members):
        raise ValueError("static archive contains no native implementation objects")
    return {"format": "archive", "members": members, "exports": sorted({s for m in members for s in m["exports"]}),
            "architecture": members[0]["architecture"],
            "dependencies": sorted({dependency for member in members for dependency in member["dependencies"]})}


def import_library(path, architecture, required_exports=()):
    """Check COFF archive machines and LLVM short-import records."""
    data = path.read_bytes()
    if data[:8] != b"!<arch>\n":
        raise ValueError("expected Windows COFF import archive")
    offset, machines, symbols = 8, [], set()
    while offset < len(data):
        header = data[offset:offset + 60]
        if len(header) != 60 or header[58:] != b"`\n":
            raise ValueError("invalid Windows import archive member")
        length = int(header[48:58].strip())
        name = header[:16].strip()
        body = data[offset + 60:offset + 60 + length]
        if len(body) != length:
            raise ValueError("truncated Windows import archive")
        if name not in (b"/", b"//", b"/SYM64/"):
            short = body[:6] == b"\0\0\xff\xff\0\0"
            member = coff_import(body) if short else coff(body)
            if member["architecture"] != architecture:
                raise ValueError(f"wrong Windows import-library architecture in {path}")
            machines.append(member["architecture"])
            if short:
                if member["dependencies"] != ["barry.dll"]:
                    raise ValueError("Windows import library references a foreign DLL")
                symbols.add(member["symbol"])
        offset += 60 + length + (length & 1)
    if not machines or set(required_exports) - symbols:
        raise ValueError("Windows import library is empty or lacks C ABI imports")
    return {"architecture": architecture, "dll": "barry.dll", "imports": sorted(symbols), "object_count": len(machines)}


def _region(data, offset, size):
    if offset < 0 or size < 0 or offset + size > len(data):
        raise ValueError("native binary region exceeds its file")
    return data[offset:offset + size]


def _macho_signature(data, offset, size):
    """Verify the primary ad-hoc CodeDirectory and its signed executable pages."""
    blob = _region(data, offset, size)
    magic, length, count = unpack(blob, ">III", 0)
    if magic != 0xfade0cc0 or not 12 + count * 8 <= length <= size:
        raise ValueError("invalid Mach-O code signature container")
    directories = [position for slot, position in struct.iter_unpack(">II", blob[12:12 + count * 8])
                   if slot == 0]
    if len(directories) != 1 or directories[0] < 12 + count * 8:
        raise ValueError("missing primary Mach-O CodeDirectory")
    position = directories[0]
    magic, length_cd, _, flags, hashes, _, _, slots, limit = unpack(blob, ">9I", position)
    hash_size, hash_type, _, page_shift = unpack(blob, ">4B", position + 36)
    if (magic != 0xfade0c02 or length_cd < 44 or position + length_cd > length
            or not flags & 2 or limit != offset or not 0 < page_shift <= 16
            or (hash_type, hash_size) not in ((2, 32), (3, 20))
            or hashes < 44 or hashes + slots * hash_size > length_cd):
        raise ValueError("invalid ad-hoc Mach-O CodeDirectory")
    page = 1 << page_shift
    if slots != (limit + page - 1) // page:
        raise ValueError("Mach-O signature does not cover its executable")
    view = memoryview(data)
    for index in range(slots):
        start = index * page
        expected = hashlib.sha256(view[start:min(start + page, limit)]).digest()[:hash_size]
        recorded = position + hashes + index * hash_size
        if blob[recorded:recorded + hash_size] != expected:
            raise ValueError("Mach-O signature does not match its executable")


def _macho_executable(data, target):
    meta = macho(data)
    if (meta["kind"] != 2 or meta["cpu_subtype"] != (0 if target["architecture"] == "arm64" else 3)
            or meta["install_id"] is not None or meta["rpaths"] or not meta["two_level_namespace"]
            or any(not 1 <= ordinal <= len(meta["dependencies"]) for ordinal in meta["undefined_ordinals"])):
        raise ValueError("Mach-O product is not a relocatable, two-level executable")
    if meta["apple_platform"] != 1 or meta["minimum"] != target["minimum"] + ".0":
        raise ValueError("Mach-O executable deployment floor differs from the target")
    count, length = unpack(data, "<II", 16)
    end = 32 + length
    if end > len(data):
        raise ValueError("truncated Mach-O load commands")
    offset, entries, loaders, signatures, text = 32, [], [], [], []
    for _ in range(count):
        command, size = unpack(data, "<II", offset)
        if size < 8 or size % 8 or offset + size > end:
            raise ValueError("invalid Mach-O executable load command bounds")
        if command in (0xc, 0x18, 0x80000018, 0x8000001f, 0x20, 0x80000023):
            name = unpack(data, "<I", offset + 8)[0]
            if not 24 <= name < size or data.find(b"\0", offset + name, offset + size) < 0:
                raise ValueError("Mach-O dependency name escapes its load command")
        if command == 0x80000028 and size == 24:  # LC_MAIN
            entries.append(unpack(data, "<Q", offset + 8)[0])
        elif command == 0xe and size >= 16:  # LC_LOAD_DYLINKER
            name = unpack(data, "<I", offset + 8)[0]
            if not 12 <= name < size:
                raise ValueError("invalid Mach-O dynamic loader path")
            loaders.append(cstring(data[offset:offset + size], name))
        elif command == 0x1d and size == 16:  # LC_CODE_SIGNATURE
            signatures.append(unpack(data, "<II", offset + 8))
        elif command == 0x19 and size >= 72:  # LC_SEGMENT_64
            segment, _, memory, start, length, _, protect, sections, _ = unpack(data, "<16s4Q4I", offset + 8)
            if 72 + sections * 80 != size or start + length > len(data) or length > memory:
                raise ValueError("invalid Mach-O executable segment bounds")
            if segment.rstrip(b"\0") == b"__TEXT" and protect & 4:
                text.append((start, length))
        offset += size
    if (offset != end or len(entries) != 1 or loaders != ["/usr/lib/dyld"] or len(text) != 1
            or text[0][0] != 0 or not end <= entries[0] < text[0][1]):
        raise ValueError("Mach-O executable has an invalid entry point or loader")
    if len(signatures) > 1 or (target["architecture"] == "arm64" and not signatures):
        raise ValueError("Mach-O executable lacks a unique ARM64 code signature")
    if signatures:
        _macho_signature(data, *signatures[0])
    return {name: meta[name] for name in ("format", "architecture", "kind", "minimum", "dependencies")} | {
        "entry": entries[0], "loader": loaders[0], "ad_hoc_signature": bool(signatures)}


def _elf_executable(data, target):
    """Read the kernel and dynamic loader's program tables, not optional sections."""
    if data[:7] != b"\x7fELF\x02\x01\x01":
        raise ValueError("expected little-endian ELF64 executable")
    kind, machine, file_version, entry, phoff, _, _, ehsize, phsize, phnum = unpack(data, "<HHIQQQIHHH", 16)
    if (kind not in (2, 3) or file_version != 1 or ehsize != 64 or phsize != 56
            or phoff < ehsize or not phnum or phoff + phnum * phsize > len(data)):
        raise ValueError("invalid ELF executable header")
    loads, interpreters, dynamic = [], [], []
    for index in range(phnum):
        typ, flags, offset, address, _, file_size, memory_size, align = unpack(data, "<II6Q", phoff + index * phsize)
        if offset + file_size > len(data) or file_size > memory_size:
            raise ValueError("invalid ELF program segment bounds")
        if typ == 1:
            if align > 1 and (align & (align - 1) or (address - offset) % align):
                raise ValueError("unaligned ELF LOAD segment")
            loads.append((address, file_size, offset, flags))
        elif typ == 3:
            interpreters.append(_region(data, offset, file_size))
        elif typ == 2:
            dynamic.append((offset, address, file_size))
    loader = {"x86_64": "/lib64/ld-linux-x86-64.so.2", "arm64": "/lib/ld-linux-aarch64.so.1"}[target["architecture"]]
    if (interpreters != [loader.encode() + b"\0"] or len(dynamic) != 1 or not entry
            or not any(flags & 1 and address <= entry < address + size for address, size, _, flags in loads)):
        raise ValueError("ELF executable has an invalid entry point or interpreter")

    def mapping(address, size):
        for start, length, offset, _ in loads:
            if start <= address and address + size <= start + length:
                return offset + address - start
        raise ValueError("ELF dynamic data outside a file-backed LOAD segment")

    offset, address, size = dynamic[0]
    if not size or size % 16 or mapping(address, size) != offset:
        raise ValueError("invalid ELF dynamic segment bounds")
    needed, tags = [], {}
    unique = {5, 10, 0x6ffffffb, 0x6ffffffe, 0x6fffffff}
    for tag, value in struct.iter_unpack("<qQ", memoryview(data)[offset:offset + size]):
        if tag == 0:
            break
        if tag in (14, 15, 29, 0x6ffffefb, 0x6ffffefc, 0x7ffffffd, 0x7fffffff):
            raise ValueError("ELF executable redirects loader dependency resolution")
        if tag == 1:
            needed.append(value)
        elif tag in unique:
            if tag in tags:
                raise ValueError("duplicate ELF dynamic declaration")
            tags[tag] = value
    else:
        raise ValueError("unterminated ELF dynamic table")
    if not needed or (kind == 3 and not tags.get(0x6ffffffb, 0) & 0x08000000):
        raise ValueError("ELF ET_DYN executable is not marked as PIE")
    strsize = tags[10]
    strings = _region(data, mapping(tags[5], strsize), strsize)
    dependencies = sorted(cstring(strings, name) for name in needed)
    need, providers = tags[0x6ffffffe], tags[0x6fffffff]
    glibc = set()
    for index in range(providers):
        revision, count, provider, aux, advance = unpack(data, "<HHIII", mapping(need, 16))
        if (revision != 1 or not count or aux < 16 or cstring(strings, provider) not in dependencies
                or (advance < 16 if index + 1 < providers else advance != 0)):
            raise ValueError("invalid ELF symbol-version provider")
        aux += need
        for item in range(count):
            _, _, _, name, next_aux = unpack(data, "<IHHII", mapping(aux, 16))
            name = cstring(strings, name)
            if (not re.fullmatch(r"GLIBC_\d+(?:\.\d+)+", name)
                    or (next_aux < 16 if item + 1 < count else next_aux != 0)):
                raise ValueError("unexpected ELF symbol-version requirement")
            glibc.add(name.removeprefix("GLIBC_"))
            aux += next_aux
        need += advance
    if not glibc or max(map(version, glibc)) > version(target["minimum"]):
        raise ValueError("ELF executable GLIBC requirements exceed or omit the declared floor")
    return {"format": "elf", "architecture": {62: "x86_64", 183: "arm64"}.get(machine),
            "kind": kind, "dependencies": dependencies, "entry": entry, "loader": loader,
            "glibc_versions": sorted(glibc, key=version)}


def _pe_executable(data, target):
    header = unpack(data, "<I", 0x3c)[0]
    if data[:2] != b"MZ" or data[header:header + 4] != b"PE\0\0":
        raise ValueError("expected PE executable")
    machine, nsections, _, _, _, size, flags = unpack(data, "<HHIIIHH", header + 4)
    optional = header + 24
    entry, = unpack(data, "<I", optional + 16)
    os_version = unpack(data, "<HH", optional + 40)
    subsystem_version = unpack(data, "<HH", optional + 48)
    subsystem, = unpack(data, "<H", optional + 68)
    directories, = unpack(data, "<I", optional + 108)
    if (unpack(data, "<H", optional)[0] != 0x20b or not 2 <= directories <= 16 or size < 112 + directories * 8
            or flags & 0x2000 or not flags & 2 or subsystem != 3 or not entry
            or max(os_version, subsystem_version) > version(target["minimum"])):
        raise ValueError("PE product is not a compatible Windows console executable")
    sections = [unpack(data, "<8sIIIIIIHHI", optional + size + i * 40) for i in range(nsections)]
    if (any(row[3] and row[4] + row[3] > len(data) for row in sections)
            or not any(row[-1] & 0x20000000 and row[2] <= entry < row[2] + min(row[1], row[3]) for row in sections)):
        raise ValueError("PE executable entry point is outside its file-backed code")

    def mapped(rva, length=1):
        for section in sections:
            start, available, offset = section[2], min(section[1], section[3]), section[4]
            if start <= rva and rva + length <= start + available:
                return offset + rva - start, offset + available
        raise ValueError("PE import table or string is outside its file-backed section")

    dependencies = set()
    for index, stride, fmt in ((1, 20, "<5I"), (13, 32, "<8I")):
        if index >= directories:
            continue
        rva, length = unpack(data, "<II", optional + 112 + index * 8)
        if not rva and not length:
            continue
        if not rva or length < stride:
            raise ValueError("invalid PE import directory size")
        offset, _ = mapped(rva, length)
        for position in range(offset, offset + length - stride + 1, stride):
            row = unpack(data, fmt, position)
            if not any(row):
                break
            if index == 1:
                name = row[3]
            elif row[0] == 1:
                name = row[1]
            elif row[0] == 0:
                name = row[1] - unpack(data, "<Q", optional + 24)[0]
            else:
                raise ValueError("invalid PE delay import flags")
            start, stop = mapped(name)
            end = data.find(b"\0", start, stop)
            dll = data[start:end].lower() if end >= 0 else b""
            if not re.fullmatch(rb"[a-z0-9_-]+\.dll", dll):
                raise ValueError("PE import name is not a system DLL basename")
            dependencies.add(dll.decode("ascii"))
        else:
            raise ValueError("unterminated PE import table")
    if not dependencies:
        raise ValueError("PE executable lacks its system runtime imports")
    return {"format": "pe", "architecture": {0x8664: "x86_64", 0xaa64: "arm64"}.get(machine),
            "subsystem_version": ".".join(map(str, subsystem_version)), "dependencies": sorted(dependencies),
            "entry": entry, "subsystem": subsystem, "os_version": ".".join(map(str, os_version))}


def inspect_executable(path, target):
    """Prove a thin desktop runner is a bounded, target-specific loader product."""
    parsers = {"macho": _macho_executable, "elf": _elf_executable, "pe": _pe_executable}
    try:
        result = parsers[target["format"]](path.read_bytes(), target)
    except (ValueError, IndexError, KeyError, struct.error) as error:
        raise ValueError(f"invalid {target['format']} executable {path}: {error}") from error
    if result["architecture"] != target["architecture"]:
        raise ValueError(f"wrong executable architecture in {path}: {result['architecture']}")
    allowed = target["dependencies"] + (["/usr/lib/libc++.1.dylib"] if target["format"] == "macho" else [])
    for dependency in result["dependencies"]:
        if not any(fnmatch.fnmatchcase(dependency, pattern) for pattern in allowed):
            raise ValueError(f"undeclared executable dependency in {path}: {dependency}")
    return {**result, "runtime_verification": "not-executed"}


def inspect_rlib(path, target):
    """Require a rustc rlib's metadata and every Barry code object for this target."""
    data = path.read_bytes()
    if data[:8] != b"!<arch>\n":
        raise ValueError(f"expected a Rust archive: {path}")
    expected = {"macho": "macho", "elf": "elf", "pe": "coff"}[target["format"]]
    parse = {"macho": macho, "elf": elf, "coff": coff}[expected]
    metadata = {b"lib.rmeta", b"lib.rmeta-link"}
    offset, names, strings = 8, set(), b""
    while offset < len(data):
        header = _region(data, offset, 60)
        if header[58:] != b"`\n":
            raise ValueError(f"invalid rlib archive header: {path}")
        count = int(header[48:58].strip())
        start = offset + 60
        stop = start + count
        offset = stop + (count & 1)
        if count < 0 or offset > len(data):
            raise ValueError(f"truncated rlib archive member: {path}")
        name = header[:16].strip()
        if name == b"//":
            strings = data[start:stop]
            continue
        if name in (b"/", b"/SYM64/"):
            continue
        if name.startswith(b"#1/"):
            size = int(name[3:])
            name = _region(data, start, size).rstrip(b"\0")
            if not 0 < size < count:
                raise ValueError(f"invalid BSD rlib member name: {path}")
            start += size
        elif name.startswith(b"/"):
            index = int(name[1:])
            if not 0 <= index < len(strings) or (index and strings[index - 1:index] not in (b"\n", b"\0")):
                raise ValueError(f"invalid GNU rlib member name: {path}")
            name = strings[index:].split(b"\n", 1)[0].split(b"\0", 1)[0].removesuffix(b"/")
        else:
            name = name.removesuffix(b"/")
        if name in (b"__.SYMDEF", b"__.SYMDEF SORTED", b"__.SYMDEF_64", b"__.SYMDEF_64 SORTED"):
            continue
        if name in names or (name not in metadata and not re.fullmatch(rb"barry[.-][A-Za-z0-9_.-]+\.rcgu\.o", name)):
            raise ValueError(f"unexpected or duplicate Rust archive member: {name!r}")
        try:
            member = parse(data[start:stop])
        except (IndexError, KeyError, UnicodeError, struct.error) as error:
            raise ValueError(f"invalid Rust archive object in {path}") from error
        if (member["architecture"] != target["architecture"] or member.get("kind", 1) != 1
                or member.get("cpu_subtype", 0 if target["architecture"] == "arm64" else 3) !=
                (0 if target["architecture"] == "arm64" else 3)
                or any(symbol == "barry_abi_version" or symbol.startswith("Java_") for symbol in member["exports"])):
            raise ValueError(f"wrong machine, object kind or standalone Rust feature scope in {path}")
        names.add(name)
    if not metadata < names:
        raise ValueError(f"Rust archive lacks required metadata or code objects: {path}")
    return {"format": "rlib", "object_format": expected, "architecture": target["architecture"],
            "code_objects": len(names - metadata), "runtime_verification": "not-executed"}

def inspect(path, target, required_exports, *, android_symbols=None):
    """Enforce target architecture, ABI exports and platform loader constraints."""
    data = path.read_bytes()
    try:
        result = {"macho": macho, "elf": elf, "pe": pe, "archive": archive}[target["format"]](data)
    except (IndexError, KeyError, UnicodeError, struct.error) as error:
        raise ValueError(f"invalid native binary metadata: {path}") from error
    if result["architecture"] != target["architecture"]:
        raise ValueError(f"wrong architecture in {path}: {result['architecture']}")
    if result["format"] == "elf" and result["kind"] != 3 or result["format"] == "pe" and not result["dll"]:
        raise ValueError("native shared-library product is not a shared library")
    if set(required_exports) - set(result["exports"]):
        raise ValueError(f"missing ABI/JNI exports in {path}: {sorted(set(required_exports) - set(result['exports']))}")
    if target["format"] == "archive":
        if any(member["architecture"] != target["architecture"] for member in result["members"]):
            raise ValueError("mixed architecture static archive")
        formats = {"apple": {"macho"}, "mingw": {"coff", "coff-import"},
                   "zig": {"elf"}, "android": {"elf"}}[target["family"]]
        if any(member["format"] not in formats for member in result["members"]):
            raise ValueError("wrong native object format for static target")
        if target["triple"].endswith(("apple-ios", "apple-ios-sim")) and any(symbol.startswith("Java_") for symbol in result["exports"]):
            raise ValueError("iOS static archives must not contain JNI exports")
    for dependency in result["dependencies"]:
        if not any(fnmatch.fnmatchcase(dependency, allowed) for allowed in target["dependencies"]):
            raise ValueError(f"undeclared non-system dependency in {path}: {dependency}")
    family = target["family"]
    members = result.get("members", [result])
    if family == "apple":
        expected_platform = target.get("apple_platform", 1)
        for member in members:
            if member["architecture"] != target["architecture"]:
                raise ValueError("mixed architecture static archive")
            if member["kind"] != (1 if target["format"] == "archive" else 6):
                raise ValueError("wrong Mach-O object/shared-library kind")
            if member["cpu_subtype"] != (0 if target["architecture"] == "arm64" else 3):
                raise ValueError("unsupported specialized Mach-O CPU subtype")
            if member["apple_platform"] != expected_platform:
                raise ValueError(f"wrong Apple device/simulator platform in {path}")
            if member["minimum"] is None or version(member["minimum"]) > version(target["minimum"] + ".0"):
                raise ValueError(f"Apple deployment floor exceeds contract in {path}")
        if max(version(member["minimum"]) for member in members) != version(target["minimum"] + ".0"):
            raise ValueError("Apple product does not declare the required deployment minimum")
    if result["format"] == "macho":
        if result["install_id"] != "@rpath/libbarry.dylib" or result["rpaths"]:
            raise ValueError("Mach-O library has a nonrelocatable install ID or runtime search path")
        if not result["two_level_namespace"] or any(ordinal < 1 or ordinal > len(result["dependencies"]) for ordinal in result["undefined_ordinals"]):
            raise ValueError("Mach-O imports use dynamic lookup, executable lookup or an undeclared provider")
    if result["format"] == "elf" and result["kind"] == 3:
        if result["soname"] != "libbarry.so" or result["rpaths"]:
            raise ValueError("ELF library has wrong SONAME or embedded runtime search paths")
    if family == "zig" and any(member["glibc_unknown_versions"] or any(version(v) > version(target["minimum"]) for v in member["glibc_versions"]) for member in members):
        raise ValueError(f"GLIBC symbol version exceeds/violates {target['minimum']}: {path}")
    if family == "mingw" and result["format"] == "pe" and version(result["subsystem_version"]) > version(target["minimum"]):
        raise ValueError("PE subsystem minimum exceeds declared Windows compatibility")
    if family == "android" and result["format"] == "elf":
        if result["android_api"] != int(target["minimum"]):
            raise ValueError("Android ELF API note differs from the API24 contract")
        if not result["loads"] or any(load["alignment"] < 16384 or load["alignment"] & (load["alignment"] - 1) or (load["address"] - load["offset"]) % 16384 for load in result["loads"]):
            raise ValueError("Android LOAD segments do not support 16KiB pages")
        if not result["relro"]:
            raise ValueError("Android shared library lacks GNU_RELRO protection")
        for segment in result["relro"]:
            start, end = segment["address"], segment["address"] + segment["memory_size"]
            # ELF maps complete pages: RELRO may include the zero-filled tail
            # beyond p_memsz, but must not protect memory outside that mapping.
            contained = any(
                load["flags"] & 2 and load["address"] <= start < end
                and end <= ((load["address"] + load["memory_size"] + 16383) & ~16383)
                for load in result["loads"])
            if not segment["memory_size"] or end % 16384 or not contained:
                raise ValueError("Android RELRO is not contained in a writable LOAD mapping with a 16KiB-aligned end")
        required = set(result["undefined"]) - set(result["weak_undefined"])
        if android_symbols is None or required - set(android_symbols):
            raise ValueError(f"Android imports unavailable at API{target['minimum']}: {sorted(required - set(android_symbols or ())) }")
    result["runtime_verification"] = "not-executed"
    return result
