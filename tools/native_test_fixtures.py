# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Independent, structured native binary fixtures; never invoke a compiler.

These encoders supply real object/header/symbol records to the production audit,
not mocked audit results. They are deliberately not executable Barry libraries.
Release fixtures record synthetic producer identities at nonexistent paths so a
consumer test cannot accidentally depend on this workstation's compiler or NDK.
"""
import hashlib
import json
from pathlib import Path
import struct
import shlex

EXPORTS = ("barry_abi_version", "Java_de_firehead_barry_internal_NativeBridge_abiVersion")


def macho(architecture="arm64", platform=1, minimum=(11, 0, 0), dependencies=(),
          exports=EXPORTS, legacy_command=None, *, kind=6,
          install_id="@rpath/libbarry.dylib", two_level=True, rpaths=(), undefined=()):
    """Encode thin Mach-O; kind 6 is a dylib, kind 1 a relocatable object.

    Undefined entries are (name, one-based dependency ordinal) pairs. Passing
    ordinal zero intentionally models forbidden flat/dynamic-lookup imports.
    Objects omit LC_ID_DYLIB; all symbol names use Mach-O's leading underscore.
    """
    exports = tuple(exports)
    undefined = tuple(undefined)
    encoded = (minimum[0] << 16) | (minimum[1] << 8) | minimum[2]
    commands = [struct.pack("<6I", 0x32, 24, platform, encoded, 0, 0)] if legacy_command is None else [
        struct.pack("<4I", legacy_command, 16, encoded, 0)]

    def dylib(command, name):
        """Encode an eight-byte-aligned synthetic dylib load/ID command."""
        value = name.encode() + b"\0"
        size = (24 + len(value) + 7) & ~7
        return struct.pack("<6I", command, size, 24, 0, 0, 0) + value + bytes(size - 24 - len(value))

    for name in dependencies:
        commands.append(dylib(0xc, name))
    if kind == 6 and install_id is not None:
        commands.append(dylib(0xd, install_id))
    for name in rpaths:
        value = name.encode() + b"\0"
        size = (12 + len(value) + 7) & ~7
        commands.append(struct.pack("<3I", 0x8000001c, size, 12) + value + bytes(size - 12 - len(value)))
    # A real section accompanies N_SECT symbols, including in MH_OBJECT files.
    segment_size = 72 + 80
    code_offset = 32 + sum(map(len, commands)) + segment_size + 24
    code = b"\xc0\x03\x5f\xd6" if architecture == "arm64" else b"\xc3"
    commands.append(struct.pack("<II16sQQQQiiII", 0x19, segment_size, b"__TEXT", 0,
                                len(code), code_offset, len(code), 7, 5, 1, 0)
                    + struct.pack("<16s16sQQIIIIIIII", b"__text", b"__TEXT", 0, len(code),
                                  code_offset, 2 if architecture == "arm64" else 0, 0, 0, 0x80000400, 0, 0, 0))
    strings, symbols = bytearray(b"\0"), bytearray()
    for name in exports:
        symbols.extend(struct.pack("<IBBHQ", len(strings), 0xf, 1, 0, 0))
        strings.extend(b"_" + name.encode() + b"\0")
    for name, ordinal in undefined:
        symbols.extend(struct.pack("<IBBHQ", len(strings), 1, 0, ordinal << 8, 0))
        strings.extend(b"_" + name.encode() + b"\0")
    symoff = (code_offset + len(code) + 7) & ~7
    commands.append(struct.pack("<6I", 2, 24, symoff, len(exports) + len(undefined), symoff + len(symbols), len(strings)))
    header = struct.pack("<8I", 0xfeedfacf, 0x100000c if architecture == "arm64" else 0x1000007,
                         0 if architecture == "arm64" else 3, kind, len(commands), sum(map(len, commands)),
                         0x80 if two_level else 0, 0)
    prefix = header + b"".join(commands) + code
    return prefix + bytes(symoff - len(prefix)) + symbols + strings


def elf(architecture="x86_64", glibc="2.17", dependencies=("libc.so.6",), alignment=16384,
        undefined=(), weak_undefined=(), *, exports=EXPORTS, kind=3, soname="libbarry.so",
        android_api=None, relro=True, rpaths=(), relro_end=32768, load_address=0):
    """Encode ELF64 shared or ET_REL symbols, loader records and Android notes.

    A shared fixture has a writable LOAD starting at file/address 0 and enough
    zero-filled memory for page-ended RELRO. Mutations can independently change
    alignment, virtual/file congruence, API note and RELRO containment. Relocatable
    objects instead use SHT_SYMTAB and no dynamic or program-header records.
    """
    exports = tuple(exports)
    phnum = (2 if relro else 1) if kind == 3 else 0
    data = bytearray(64 + phnum * 56)
    data[:16] = b"\x7fELF\x02\x01\x01" + bytes(9)
    strings = bytearray(b"\0")

    def string(value):
        """Append one NUL-terminated ELF string and return its table offset."""
        offset = len(strings)
        strings.extend(value.encode() + b"\0")
        return offset

    dynamic = bytearray()
    if kind == 3:
        for name in dependencies:
            dynamic.extend(struct.pack("<qQ", 1, string(name)))
        if soname is not None:
            dynamic.extend(struct.pack("<qQ", 14, string(soname)))
        for name in rpaths:
            dynamic.extend(struct.pack("<qQ", 29, string(name)))
        dynamic.extend(struct.pack("<qQ", 0, 0))
    symbols = bytearray(24)
    for name in exports:
        symbols.extend(struct.pack("<IBBHQQ", string(name), 0x11, 0, 1, 0, 1))
    for name in undefined:
        symbols.extend(struct.pack("<IBBHQQ", string(name), 0x12, 0, 0, 0, 0))
    for name in weak_undefined:
        symbols.extend(struct.pack("<IBBHQQ", string(name), 0x22, 0, 0, 0, 0))
    if glibc:
        string("GLIBC_" + glibc)
    # Section zero is followed by data, its strings and symbols; sh_link is an
    # actual section index, not a parser-specific shortcut into arbitrary bytes.
    sections = [(".data", 1, b"\0", 0, 0, 3),
                (".dynstr" if kind == 3 else ".strtab", 3, bytes(strings), 0, 0, 2),
                (".dynsym" if kind == 3 else ".symtab", 11 if kind == 3 else 2, bytes(symbols), 2, 24, 2)]
    if kind == 3:
        sections.append((".dynamic", 6, bytes(dynamic), 2, 16, 3))
    if android_api is not None:
        note = struct.pack("<III", 8, 4, 1) + b"Android\0" + struct.pack("<I", android_api)
        sections.append((".note.android.ident", 7, note, 0, 0, 2))
    names = b"\0" + b"".join(name.encode() + b"\0" for name, *_ in sections) + b".shstrtab\0"
    sections.append((".shstrtab", 3, names, 0, 0, 0))
    records = [bytes(64)]
    for name, typ, content, link, entrysize, flags in sections:
        data.extend(bytes((-len(data)) % 8))
        offset = len(data)
        data.extend(content)
        records.append(struct.pack("<IIQQQQIIQQ", names.index(name.encode() + b"\0"), typ, flags,
                                   offset + load_address if kind == 3 and flags & 2 else 0,
                                   offset, len(content), link, 1 if typ == 2 else 0,
                                   4 if typ == 7 else 8, entrysize))
    data.extend(bytes((-len(data)) % 8))
    shoff = len(data)
    data.extend(b"".join(records))
    struct.pack_into("<HHIQQQIHHHHHH", data, 16, kind, 62 if architecture == "x86_64" else 183, 1,
                     0, 64 if phnum else 0, shoff, 0, 64, 56 if phnum else 0, phnum, 64, len(records), len(records) - 1)
    if phnum:
        struct.pack_into("<IIQQQQQQ", data, 64, 1, 6, 0, load_address, load_address, len(data), 32768, alignment)
        if relro:
            struct.pack_into("<IIQQQQQQ", data, 120, 0x6474e552, 4, 0, load_address, load_address,
                             len(data), relro_end - load_address, 1)
    return bytes(data)


def pe(architecture="x86_64", dependencies=("kernel32.dll",), *, exports=EXPORTS, minimum=(6, 0)):
    """Encode PE32+ DLL export/import tables with architecture-specific headers."""
    exports = tuple(exports)
    names_at = 0x40
    imports_at = (names_at + len(exports) * 4 + 63) & ~63
    strings_at = imports_at + 20 * (len(dependencies) + 1)
    payload = bytearray(strings_at)
    struct.pack_into("<I", payload, 24, len(exports))
    struct.pack_into("<I", payload, 32, 0x1000 + names_at)

    def string(value):
        """Append one NUL-terminated PE name and return its synthetic section RVA."""
        rva = 0x1000 + len(payload)
        payload.extend(value.encode() + b"\0")
        return rva

    for index, name in enumerate(exports):
        struct.pack_into("<I", payload, names_at + index * 4, string(name))
    for index, name in enumerate(dependencies):
        struct.pack_into("<5I", payload, imports_at + index * 20, 0, 0, 0, string(name), 0)
    data = bytearray(512)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 0x3c, 128)
    data[128:132] = b"PE\0\0"
    struct.pack_into("<HHIIIHH", data, 132, 0x8664 if architecture == "x86_64" else 0xaa64, 1, 0, 0, 0, 240, 0x2000)
    optional = 152
    struct.pack_into("<H", data, optional, 0x20b)
    struct.pack_into("<HH", data, optional + 48, *minimum)
    struct.pack_into("<I", data, optional + 108, 16)
    struct.pack_into("<4I", data, optional + 112, 0x1000, imports_at, 0x1000 + imports_at, 20 * (len(dependencies) + 1))
    struct.pack_into("<8sIIIIIIHHI", data, optional + 240, b".rdata\0\0", len(payload), 0x1000, len(payload), 512, 0, 0, 0, 0, 0x40000040)
    return bytes(data + payload)


def ar(*objects):
    """Wrap unchanged native object bytes in a deterministic System V archive."""
    result = bytearray(b"!<arch>\n")
    for index, content in enumerate(objects):
        header = (f"object{index}.o/".ljust(16) + "0".ljust(12) + "0".ljust(6) + "0".ljust(6)
                  + "100644".ljust(8) + str(len(content)).ljust(10) + "`\n")
        result.extend(header.encode() + content + (b"\n" if len(content) & 1 else b""))
    return bytes(result)


def coff(architecture="x86_64", exports=EXPORTS):
    """Encode a regular COFF implementation object with external definitions."""
    symbols, strings = bytearray(), bytearray(4)
    for name in exports:
        encoded = name.encode()
        if len(encoded) <= 8:
            symbol = encoded.ljust(8, b"\0")
        else:
            symbol = struct.pack("<II", 0, len(strings))
            strings.extend(encoded + b"\0")
        symbols.extend(symbol + struct.pack("<IhHBB", 0, 1, 0x20, 2, 0))
    struct.pack_into("<I", strings, 0, len(strings))
    header = struct.pack("<HHIIIHH", 0x8664 if architecture == "x86_64" else 0xaa64, 1, 0, 64, len(symbols) // 18, 0, 0)
    section = struct.pack("<8sIIIIIIHHI", b".text\0\0\0", 0, 0, 4, 60, 0, 0, 0, 0, 0x60000020)
    return header + section + bytes(4) + symbols + strings


def coff_imports(architecture="x86_64", exports=EXPORTS, dll="barry.dll"):
    """Encode LLVM short-import objects; these are not static implementations."""
    objects = []
    for symbol in exports:
        strings = symbol.encode() + b"\0" + dll.encode() + b"\0"
        objects.append(struct.pack("<HHHHIIHH", 0, 0xffff, 0, 0x8664 if architecture == "x86_64" else 0xaa64,
                                   0, len(strings), 0, 4) + strings)
    return ar(*objects)


def linux_link_fixture(command, target):
    """Encode fictional link evidence for portable validation, not a compiler run."""
    effective = [arg for arg in command if arg != "-Wl,-O1"]
    record = {"kind": "zig-driver", "incoming_command": command, "effective_command": effective,
              "driver_command": effective, "driver_exit_code": 0, "driver_stdout": "", "driver_stderr": ""}
    if target.startswith("aarch64-"):
        fix = "--fix-cortex-a53-843419"
        index = effective.index("-o") + 1
        out = effective[index]
        temporary = out + ".zig-driver-" + "0" * 32
        driver = effective.copy()
        driver[index] = temporary
        driver.remove(f"-Wl,{fix}")
        driver.append("-v")
        rendered = ["ld.lld", "-o", temporary]
        record.update(kind="zig-driver-embedded-lld-a53", required_fix=fix,
                      driver_command=driver, driver_stderr=shlex.join(rendered) + "\n",
                      final_command=[command[0], "ld.lld", "-o", out, fix],
                      final_exit_code=0, final_stdout="", final_stderr="")
    return record


def create_native_release(directory, inputs, source_identity, exports=None, keys=None):
    """Write a versioned JNI release using public inputs and fictional producer facts.

    Returns its mutable manifest; callers patch source_inputs/required_exports to
    their explicit inputs when appropriate, never the parser or provenance audit.
    No compiler, provisioner or external producer path is opened. Only JNI keys
    are accepted here; iOS packaging has separate archive/plist regressions.
    """
    import native_build as native
    import rust_build_proof as proof
    from native_tools import JNI_PLATFORMS, targets

    directory = Path(directory)
    exports = native.required_exports(True) if exports is None else tuple(exports)
    directory.mkdir(parents=True, exist_ok=True)
    requested = JNI_PLATFORMS if keys is None else tuple(keys)
    if not requested or len(set(requested)) != len(requested) or set(requested) - set(JNI_PLATFORMS):
        raise ValueError("invalid synthetic JNI release scope")
    scope = [key for key in JNI_PLATFORMS if key in requested]
    version = inputs["library_version"]
    manifest = {"schema_version": 3, "library_version": version, "source_identity": source_identity,
                "target_scope": scope, "artifacts": {}}
    guide = f"# Native test fixture\n\nLibrary release: `{version}`.\n\nSynthetic non-executable libraries.\n"
    readme = directory / "README.md"
    readme.write_text(guide, encoding="utf-8")
    manifest["documentation"] = {"README.md": proof.facts(readme)}

    def fact(content):
        """Describe in-memory fixture bytes, not a measured executable product."""
        return {"sha256": hashlib.sha256(content).hexdigest(), "size": len(content)}

    def write_json(path, value):
        """Write fixture metadata only; this is not an authenticated release writer."""
        path.write_text(json.dumps(value), encoding="utf-8")

    for key in scope:
        definition = targets()[key]
        architecture, family = definition["architecture"], definition["family"]
        product = directory / key
        product.mkdir()
        (product / "README.md").write_text(guide, encoding="utf-8")
        binary = product / definition["output"]
        if family == "apple":
            binary.write_bytes(macho(architecture, exports=exports))
            static = ar(macho(architecture, exports=exports, kind=1))
            flags = "-lSystem -lobjc -liconv"
        elif family == "mingw":
            binary.write_bytes(pe(architecture, exports=exports))
            static = ar(coff(architecture, exports))
            flags = "-lkernel32 -luserenv -lws2_32 -lntdll -lucrt"
            (product / "barry.def").write_text(native.windows_definition(), encoding="utf-8")
            (product / "barry.lib").write_bytes(coff_imports(architecture, exports))
        else:
            android = family == "android"
            binary.write_bytes(elf(architecture, glibc=None if android else "2.17",
                                   dependencies=("libc.so",) if android else ("libc.so.6",), exports=exports,
                                   android_api=24 if android else None))
            static = ar(elf(architecture, glibc=None, dependencies=(), exports=exports, kind=1))
            flags = "-ldl -lm -lc" if android else "-lgcc_eh -lpthread -lm -ldl -lc"
        (product / ("barry-static.lib" if family == "mingw" else "libbarry.a")).write_bytes(static)
        (product / "barry.h").write_bytes((native.ROOT / "bindings/c/barry.h").read_bytes())
        write_json(product / "link-settings.json", {"target": key, "triple": definition["triple"], "native_static_libs": flags})
        if (native.ROOT / "LICENSE").is_file():
            (product / "LICENSE").write_bytes((native.ROOT / "LICENSE").read_bytes())
        for path in proof.asset_paths():
            if "assets" not in path.parts:
                destination = product / "notices/barry" / path.name
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(path.read_bytes())
        rust_notice = product / "notices/rust/LICENSE-MIT"
        rust_notice.parent.mkdir(parents=True)
        rust_notice.write_bytes(b"Synthetic Rust redistribution notice for this non-executable fixture.\n")
        tool_notice = product / "notices/toolchains/fixture/LICENSE"
        tool_notice.parent.mkdir(parents=True)
        notice_bytes = b"Synthetic compiler redistribution notice for this fixture.\n"
        tool_notice.write_bytes(notice_bytes)
        # Fingerprints describe nonexistent producer paths intentionally: receipt
        # consumption must validate identities without consulting these paths.
        notice_origin = "/nonexistent-barry-fixture-producer/licenses/LICENSE"
        tool_origin = "/nonexistent-barry-fixture-producer/bin/compiler"
        inventory = {notice_origin: fact(notice_bytes), tool_origin: fact(b"synthetic compiler")}
        versions = ({"zig": "0.14.1", "cargo-zigbuild": "0.20.1"} if family in ("apple", "zig") else
                    {"llvm-mingw": "20261104"} if family == "mingw" else {"ndk": "27.2.12479018"})
        command = {"command": [tool_origin, "--target", definition["triple"]],
                   "exit_code": 0, "environment": {"RUSTFLAGS": "-C panic=unwind --print=native-static-libs"}}
        if family == "zig":
            work = Path(tool_origin).parents[1] / "build/work/fixture" / key
            cargo = work / "cargo"
            target = f"{definition['triple'].split('-')[0]}-linux-gnu.2.17"
            command.update(lane=key, purpose="compile", log=f"build/logs/fixture/{key}/build.log")
            command["environment"].update(CARGO_TARGET_DIR=str(cargo), BARRY_REAL_ZIG=tool_origin,
                                          BARRY_ZIG_LINK_TARGET=target, BARRY_ZIG_LINK_LOGS=str(work / "linker-logs"),
                                          CARGO_ZIGBUILD_ZIG_PATH=str(work / "zig-driver"))
            linker = "CARGO_TARGET_" + definition["triple"].upper().replace("-", "_") + "_LINKER"
            command["environment"][linker] = str(work / "zig-clang")
            output = cargo / definition["triple"] / "release/deps/libbarry.so"
            incoming = [tool_origin, "cc", "-target", target, "-shared", "-Wl,-O1", str(output.with_suffix(".o"))]
            if key == "linux-arm64":
                incoming.append("-Wl,--fix-cortex-a53-843419")
            else:
                incoming.append("-m64")
            logs = product / "linker-commands"
            logs.mkdir()
            write_json(logs / "fixture.json", linux_link_fixture([*incoming, "-o", str(output)], target))
        symbols = ["malloc"] if family == "android" else None
        receipt = {"schema_version": 3, "target": key, "target_scope": scope, "source_identity": source_identity, **inputs,
                   "features": ["c-abi", "jni"], "tools": inventory, "tool_inventories": {key: inventory}, "sdks": {},
                   "provisioning": {key: {"rust": proof.STABLE, "versions": versions, "files_identity": proof.digest(inventory)}},
                   "link_flags": {key: flags}, "commands": [command],
                   "notice_sources": {str(tool_notice.relative_to(product)): {"producer_path": notice_origin, **fact(notice_bytes)}},
                   "artifact": {"path": binary.name, **proof.facts(binary)},
                   "audit": native.inspect(binary, key, symbols=symbols),
                   "static_audit": native.inspect(product / ("barry-static.lib" if family == "mingw" else "libbarry.a"), key, static=True),
                   "inventory": proof.inventory(proof.files(product), product), "runtime_verification": "not-executed"}
        if symbols is not None:
            receipt["android_symbols"] = symbols
            receipt["provisioning"][key]["host_execution"] = {"mode": "direct", "producer_host": "linux-x86_64"}
        receipt["receipt_identity"] = proof.digest(receipt)
        write_json(product / "build.json", receipt)
        manifest["artifacts"][key] = {"path": f"{key}/{binary.name}", **proof.facts(binary), "abi": 16, "jni": 12,
                                       "options_contract": 6, "supported_symbologies": 0xfee70, "receipt": f"{key}/build.json"}
    write_json(directory / "native-manifest.json", manifest)
    return manifest
