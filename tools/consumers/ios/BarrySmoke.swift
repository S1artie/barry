// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

// Synchronous integration proof over generated, explicitly supplied grayscale controls.
// The C module comes from the selected XCFramework slice, not another Swift wrapper.
// File loading and allocation precede processing; one thread owns each scanner and
// each native call borrows immutable input only until return. No camera/SDK data is read.

import Foundation
import CryptoKit
import Barry

/// A failed input contract or observed native result; printed on stderr before exit 1.
private struct SmokeFailure: Error, CustomStringConvertible {
    let description: String
    init(_ description: String) { self.description = description }
}

/// Throw rather than use assertions, which an optimized Swift build can remove.
private func require(_ condition: @autoclosure () -> Bool, _ message: String) throws {
    if !condition() { throw SmokeFailure(message) }
}

/// One clean generated barcode, with counted bytes independent of its optional text.
/// Coordinates use normalized full-image pixels (sample centers x+.5,y+.5).
/// Corners are fitted geometry, not clipped bounds; only integer bounds use
/// exclusive right/bottom edges. `file` is relative to the supplied input root.
private struct Control: Decodable {
    let file: String
    let width: Int
    let height: Int
    let stride: Int
    let symbology: UInt32
    let text: String?
    let payloadHex: String?
    let role: String
    let corners: [Double]
    let decode_corners: [[Double]]?
    let qr_subtype: String?
    let qr_version: Int32?
    let qr_error: String?
    let qr_mask: Int32?
    let encoding: String?
    let pdf417_subtype: String?
    let variant: String?
    let rows: Int32?
    let columns: Int32?
    let compact: Bool?
    let layers: Int?
    let mode: UInt32?
    let postal_code: String?
    let country_code: String?
    let service_class: String?
    let primary_corrected_codewords: UInt32?
    let secondary_corrected_codewords: UInt32?
    let eci_controls: [[UInt32]]?
    let sequence_index: Int32?
    let sequence_count: UInt32?
    let data_bar_info: DataBarInfo?
    let dotcode_info: DotCodeInfo?
    let han_xin_info: HanXinMetadata?
    let retailSubtype: String?
    let retailPrimary: String?
    let retailSupplement: String?
    let itfSubtype: String?
    let corrected_codewords: UInt32?
    let sha256: String?
}

private let familyIDs: Set<UInt32> = [5, 6, 7, 10, 11, 12, 14, 15, 16, 17, 18, 19, 20]
private let itfSubtypes = ["STANDARD", "IATA_2_OF_5", "ITF_14"]
private let qrSubtypes = ["MODEL_1", "MODEL_2", "MICRO_QR"]
private let qrLevels = ["L", "M", "Q", "H", "DETECTION_ONLY"]
private let microQrLimits: [[Int32]] = [
    [-1, -1, -1, -1, 0], [5, 6, -1, -1, -1],
    [6, 8, -1, -1, -1], [8, 10, 14, -1, -1]
]
private let qrCharsets: [String: String.Encoding] = [
    "ascii": .ascii, "utf-8": .utf8, "iso8859-1": .isoLatin1, "shift_jis": .shiftJIS
]
private let pdfVariants = ["full", "compact", "micro"]
private let microPdfRows: [[Int32]] = [
    [11, 14, 17, 20, 24, 28], [8, 11, 14, 17, 20, 23, 26],
    [6, 8, 10, 12, 15, 20, 26, 32, 38, 44], [4, 6, 8, 10, 12, 15, 20, 26, 32, 38, 44]
]

private func qrCorrectionLimit(_ subtype: String, _ version: Int32, _ level: String, _ mask: Int32) -> Int32 {
    guard let kind = qrSubtypes.firstIndex(of: subtype), let ecc = qrLevels.firstIndex(of: level),
          version >= 1 && mask >= 0 else { return -1 }
    if kind == 2 {
        guard version <= 4 && mask <= 3 else { return -1 }
        return microQrLimits[Int(version) - 1][ecc]
    }
    guard version <= (kind == 0 ? 14 : 40) && ecc < 4 && mask <= 7 else { return -1 }
    return kind == 0 ? 396 : 3706
}

private func validPdfLayout(_ variant: String, _ subtype: String, _ rows: Int32, _ columns: Int32) -> Bool {
    if variant == "micro" {
        return subtype == "MICROPDF417" && (1...4).contains(columns)
            && microPdfRows[Int(columns) - 1].contains(rows)
    }
    return (variant == "full" || variant == "compact") && subtype == "STANDARD"
        && (3...90).contains(rows) && (1...30).contains(columns) && rows * columns <= 928
}

private struct HanXinMetadata: Decodable, Equatable {
    struct ECI: Decodable, Equatable {
        let offset: UInt16
        let assignment: UInt32
    }
    let version: UInt32
    let level: UInt32
    let mask: UInt32
    let gs1: Bool
    let eci_controls: [ECI]
    let corrected_codewords: UInt32?

    init(_ info: UnsafePointer<BarryHanXinInfo>) throws {
        version = info.pointee.version
        level = info.pointee.level
        mask = info.pointee.mask
        gs1 = info.pointee.gs1 == 1
        corrected_codewords = info.pointee.corrected_codewords
        guard let offset = MemoryLayout<BarryHanXinInfo>.offset(of: \.eci_count) else {
            throw SmokeFailure("Swift cannot locate Han Xin controls")
        }
        let entries = UnsafeRawPointer(info).advanced(by: offset + 4).assumingMemoryBound(to: BarryHanXinECI.self)
        eci_controls = UnsafeBufferPointer(start: entries, count: Int(info.pointee.eci_count))
            .map { ECI(offset: $0.offset, assignment: $0.assignment) }
    }
}

private struct DotCodeInfo: Decodable, Equatable {
    let rows: UInt32; let columns: UInt32; let mask: UInt32
    let gs1: Bool; let reader_programming: Bool
    let macro_format: String?
    let eci_controls: [[UInt32]]
    let sequence_index: UInt32?; let sequence_count: UInt32?

    init(_ info: UnsafePointer<BarryDotCodeInfo>) throws {
        guard let macroOffset = MemoryLayout<BarryDotCodeInfo>.offset(of: \.macro_format),
              let countOffset = MemoryLayout<BarryDotCodeInfo>.offset(of: \.eci_count) else {
            throw SmokeFailure("Swift cannot locate counted DotCode fields")
        }
        let base = UnsafeRawPointer(info)
        let macro = base.advanced(by: macroOffset).assumingMemoryBound(to: UInt8.self)
        let controls = base.advanced(by: countOffset + MemoryLayout<UInt32>.size)
            .assumingMemoryBound(to: BarryDotCodeECI.self)
        let count = Int(info.pointee.eci_count)
        rows = info.pointee.rows; columns = info.pointee.columns; mask = info.pointee.mask
        gs1 = info.pointee.gs1 == 1; reader_programming = info.pointee.reader_programming == 1
        macro_format = macro[0] == 0 ? nil : String(decoding: UnsafeBufferPointer(start: macro, count: 2), as: UTF8.self)
        sequence_index = info.pointee.sequence_index == 0 ? nil : info.pointee.sequence_index
        sequence_count = info.pointee.sequence_count == 0 ? nil : info.pointee.sequence_count
        eci_controls = UnsafeBufferPointer(start: controls, count: count).map { [$0.offset, $0.assignment] }
        for index in count..<735 {
            try require(controls[index].offset == 0 && controls[index].assignment == 0, "stale DotCode ECI tail")
        }
    }
}

private struct DataBarInfo: Decodable, Equatable {
    struct Packet: Decodable, Equatable { let identifier: String; let bytes_hex: String }
    let layout: String
    let data_rows: UInt8
    let linkage: String
    let primary_length: Int
    let secondary_offset: Int?
    let extra_packets: [Packet]

    init(_ info: UnsafePointer<BarryDataBarInfo>) throws {
        let layouts = ["OMNIDIRECTIONAL_OR_TRUNCATED", "STACKED", "STACKED_OMNIDIRECTIONAL",
                       "LIMITED", "EXPANDED", "EXPANDED_STACKED", "STACKED_UNSPECIFIED"]
        let linkages = ["STANDALONE", "LINKED_UNREAD", "CC_A", "CC_B"]
        let layoutIndex = Int(info.pointee.layout) - 1, linkageIndex = Int(info.pointee.linkage)
        let count = Int(info.pointee.packet_count), length = Int(info.pointee.packet_bytes_length)
        let spanCapacity = Int(BARRY_DATABAR_MAX_PACKETS), byteCapacity = Int(BARRY_DATABAR_MAX_PACKET_BYTES)
        guard layouts.indices.contains(layoutIndex), linkages.indices.contains(linkageIndex),
              count <= spanCapacity, length <= byteCapacity,
              let spansOffset = MemoryLayout<BarryDataBarInfo>.offset(of: \.packets),
              let bytesOffset = MemoryLayout<BarryDataBarInfo>.offset(of: \.packet_bytes) else {
            throw SmokeFailure("invalid native GS1 DataBar layout or count")
        }
        layout = layouts[layoutIndex]; linkage = linkages[linkageIndex]
        data_rows = info.pointee.data_rows
        primary_length = Int(info.pointee.primary_length)
        secondary_offset = info.pointee.secondary_offset == 0 ? nil : Int(info.pointee.secondary_offset)
        let base = UnsafeRawPointer(info)
        let spans = base.advanced(by: spansOffset).assumingMemoryBound(to: BarryDataBarPacketSpan.self)
        let bytes = base.advanced(by: bytesOffset)
        var cursor = 0
        var packets: [Packet] = []
        packets.reserveCapacity(count)
        for i in 0..<count {
            let span = spans[i], n = Int(spans[i].length)
            try require(Int(span.offset) == cursor && n <= length - cursor
                        && (span.identifier == 1 || span.identifier == 2) && span.reserved == 0,
                        "invalid packed GS1 DataBar transmission span")
            let data = UnsafeRawBufferPointer(start: bytes.advanced(by: cursor), count: n)
            packets.append(Packet(identifier: "]e\(span.identifier)",
                                  bytes_hex: data.map { String(format: "%02x", $0) }.joined()))
            cursor += n
        }
        try require(cursor == length, "invalid final GS1 DataBar transmission extent")
        for i in count..<spanCapacity {
            let span = spans[i]
            try require(span.offset == 0 && span.length == 0 && span.identifier == 0 && span.reserved == 0,
                        "GS1 DataBar span tail retained stale values")
        }
        try require(UnsafeRawBufferPointer(start: bytes.advanced(by: length), count: byteCapacity - length)
                        .allSatisfy { $0 == 0 }, "GS1 DataBar packet bank retained stale bytes")
        extra_packets = packets
    }
}

/// Ordered controls: a binary Data Matrix must immediately precede a shorter one.
/// Ordering is input truth, never selected by whether a decoder succeeds.
private struct Manifest: Decodable {
    let schema_version: Int
    let controls: [Control]
    let generation: Generation?
    struct Generation: Decodable {
        let count: Int
        let seed: Int
        let indices: [Int]
        let itf_count: Int
        let itf_indices: [Int]
    }
}

/// Validated metadata plus independent raw pixels and authoritative expected payload bytes.
private struct Input {
    let control: Control
    let pixels: [UInt8]
    let expected: Data
}

/// Parse exact hexadecimal bytes; unlike C strings, NUL/high bytes are ordinary data.
private func unhex(_ text: String) throws -> Data {
    let bytes = Array(text.utf8)
    try require(bytes.count % 2 == 0, "payloadHex must have an even length")
    func digit(_ c: UInt8) throws -> UInt8 {
        switch c {
        case 48...57: return c - 48
        case 65...70: return c - 55
        case 97...102: return c - 87
        default: throw SmokeFailure("payloadHex contains a non-hexadecimal byte")
        }
    }
    var result = Data()
    result.reserveCapacity(bytes.count / 2)
    for i in stride(from: 0, to: bytes.count, by: 2) {
        result.append(try (digit(bytes[i]) << 4) | digit(bytes[i + 1]))
    }
    return result
}

private func validateQuad(_ q: [Double]) throws {
    try require(q.count == 8 && q.allSatisfy { $0.isFinite },
                "corners must contain eight finite pixel coordinates")
    // A strictly convex quad prevents a malformed supplied request from
    // being mistaken for a decoding failure. Native code still validates it.
    let crosses = (0..<4).map { i in
        let a = i * 2, b = ((i + 1) % 4) * 2, d = ((i + 2) % 4) * 2
        return (q[b] - q[a]) * (q[d + 1] - q[b + 1])
             - (q[b + 1] - q[a + 1]) * (q[d] - q[b])
    }
    try require(crosses.allSatisfy { $0 > 0 } || crosses.allSatisfy { $0 < 0 },
                "supplied geometry is not a nondegenerate convex quad")
}

/// Load only manifest-selected raw files, rejecting paths escaping the supplied root.
/// The final row may omit padding: exactly (height-1)*stride+width bytes are required.
/// A malformed manifest fails before scanner creation or inference.
private func loadInputs(manifest: URL, root: URL) throws -> [Input] {
    let decoded = try JSONDecoder().decode(Manifest.self, from: Data(contentsOf: manifest))
    try require(decoded.schema_version == 1, "controls.json requires schema_version 1")
    if let generation = decoded.generation {
        try require(generation.count == 30 && generation.seed == 0 && generation.indices == [0, 10, 20]
                    && generation.itf_count == 60 && generation.itf_indices == [0, 40, 50],
                    "invalid generated control selection")
    }
    let directory = root.resolvingSymlinksInPath().standardizedFileURL
    var inputs: [Input] = []
    for c in decoded.controls {
        try require((1...65535).contains(c.width) && (1...65535).contains(c.height),
                    "invalid dimensions for \(c.file)")
        try require(c.width * c.height <= 100_000_000 && c.stride >= c.width,
                    "invalid image area/stride for \(c.file)")
        let (rows, overflow1) = (c.height - 1).multipliedReportingOverflow(by: c.stride)
        let (length, overflow2) = rows.addingReportingOverflow(c.width)
        try require(!overflow1 && !overflow2, "image storage length overflow")
        try require(familyIDs.contains(c.symbology), "invalid C ABI family ID")
        try require(c.symbology >= 14 || c.symbology == 10 || c.symbology == 12
                    ? !c.role.isEmpty : ["clean", "binary", "short"].contains(c.role), "unknown control role")
        if c.symbology == 14 {
            try require(c.compact != nil && c.layers != nil, "Aztec controls require layout truth")
        }
        try validateQuad(c.corners)
        if let supplied = c.decode_corners {
            try require(supplied.count == 1, "single-body control must supply exactly one quadrilateral")
            try validateQuad(supplied[0])
        }
        try require(!c.file.isEmpty && !c.file.hasPrefix("/") && !c.file.contains("\\")
                    && !c.file.split(separator: "/").contains(".."), "unsafe raw file path")
        let file = directory.appendingPathComponent(c.file).resolvingSymlinksInPath().standardizedFileURL
        try require(file.path.hasPrefix(directory.path + "/"), "raw file escapes --inputs-root")
        let raw = try Data(contentsOf: file)
        if let sha = c.sha256 {
            try require(SHA256.hash(data: raw).map { String(format: "%02x", $0) }.joined() == sha,
                        "raw SHA-256 mismatch for \(c.file)")
        } else {
            try require(decoded.generation == nil, "generated raw control lacks SHA-256")
        }
        let pixels = [UInt8](raw)
        try require(pixels.count == length, "raw byte length mismatch for \(c.file)")
        let matrixPayload = [11, 12, 14, 15, 17, 20].contains(c.symbology)
        try require(!matrixPayload || c.payloadHex != nil, "matrix controls require payloadHex, not text guessing")
        try require(matrixPayload || c.text != nil, "linear/QR/GS1 DataBar controls require exact text")
        if c.symbology == 18 {
            try require(c.retailSubtype != nil && c.retailPrimary != nil &&
                        c.text == (c.retailPrimary ?? "") + (c.retailSupplement ?? ""), "missing retail truth")
        }
        if c.symbology == 19 {
            try require(c.itfSubtype.map(itfSubtypes.contains) == true, "missing ITF subtype truth")
        } else {
            try require(c.itfSubtype == nil, "ITF truth on a non-ITF control")
        }
        let bytes = try c.payloadHex.map(unhex) ?? Data((c.text ?? "").utf8)
        var expected = bytes
        if c.symbology == 10 {
            guard let subtype = c.qr_subtype, let version = c.qr_version, let level = c.qr_error,
                  let mask = c.qr_mask, let text = c.text, let encoding = c.encoding, c.payloadHex != nil else {
                throw SmokeFailure("missing QR text, bytes or physical truth for \(c.file)")
            }
            try require(qrCorrectionLimit(subtype, version, level, mask) >= 0, "invalid QR truth for \(c.file)")
            try require(qrCharsets[encoding].flatMap { text.data(using: $0) } == bytes,
                        "QR authored bytes and text disagree for \(c.file)")
            // The C API returns QR text only, not the original segment octets.
            expected = Data(text.utf8)
        } else {
            try require(c.qr_subtype == nil && c.qr_version == nil && c.qr_error == nil && c.qr_mask == nil,
                        "QR truth on a non-QR control")
        }
        if c.symbology == 12 {
            guard let variant = c.variant, let subtype = c.pdf417_subtype, let rows = c.rows,
                  let columns = c.columns else { throw SmokeFailure("missing PDF417 truth for \(c.file)") }
            try require(validPdfLayout(variant, subtype, rows, columns), "invalid PDF417 truth for \(c.file)")
        } else {
            try require(c.pdf417_subtype == nil, "PDF417 subtype on a non-PDF417 control")
        }
        if !matrixPayload && c.symbology != 10 {
            try require(expected == Data((c.text ?? "").utf8), "text and payloadHex disagree")
        }
        if c.symbology == 15 {
            try require(c.mode.map { (2...6).contains($0) } == true && expected.count <= 144
                        && c.eci_controls != nil && c.sequence_index != nil && c.sequence_count != nil,
                        "invalid MaxiCode mode, payload, ECI or append truth")
        }
        if c.symbology == 16 {
            try require(c.data_bar_info != nil && c.payloadHex != nil,
                        "GS1 DataBar controls require counted payload and component truth")
            for packet in c.data_bar_info?.extra_packets ?? [] {
                _ = try unhex(packet.bytes_hex)
            }
        } else {
            try require(c.data_bar_info == nil, "non-DataBar control supplied DataBar truth")
        }
        try require((c.dotcode_info != nil) == (c.symbology == 17), "invalid DotCode fixture tag")
        if let dot = c.dotcode_info {
            try require((5...200).contains(dot.rows) && (5...200).contains(dot.columns)
                        && (dot.rows + dot.columns) % 2 == 1 && dot.mask <= 3
                        && expected.count <= 3685 && dot.eci_controls.count <= 735, "invalid DotCode fixture ranges")
        }
        try require((c.han_xin_info != nil) == (c.symbology == 20), "invalid Han Xin fixture tag")
        inputs.append(Input(control: c, pixels: pixels, expected: expected))
    }
    for symbology in familyIDs.sorted() {
        let cleanCount = inputs.reduce(0) { count, input in
            count + (input.control.symbology == symbology && input.control.role == "clean" ? 1 : 0)
        }
        try require(cleanCount >= 3, "include the three predetermined clean controls for C format \(symbology)")
    }
    try require(inputs.contains { $0.control.symbology == 18 && $0.control.retailSubtype == "EAN_13" && $0.control.text == "4006381333931" },
                "include an independent EAN_13 control with value 4006381333931")
    try require(Set(inputs.compactMap(\.control.itfSubtype)) == Set(itfSubtypes),
                "include exact witnesses for all ITF subtypes")
    let equalDigits = inputs.filter { $0.control.text == "10012345000017" && $0.control.symbology == 19 }
    try require(Set(equalDigits.compactMap(\.control.itfSubtype)) == ["IATA_2_OF_5", "ITF_14"],
                "include independent IATA and ITF-14 witnesses with equal digit text")
    var reusePair = false
    for i in inputs.indices where i + 1 < inputs.count {
        let a = inputs[i], b = inputs[i + 1]
        if a.control.role == "binary" && a.control.symbology == 11 {
            try require(a.expected.contains(0) && a.expected.contains { $0 >= 128 },
                        "binary DM control must contain NUL and a high byte")
            if b.control.role == "short" && b.control.symbology == 11
                && b.expected.count < a.expected.count { reusePair = true }
        }
    }
    try require(reusePair, "include adjacent binary/short Data Matrix controls in that order")
    let aztec = inputs.filter { $0.control.symbology == 14 }
    let ticket = Data([0, 255, 65, 0])
    try require(aztec.contains { $0.control.role == "binary" && $0.control.compact == true
                    && $0.control.text == nil && $0.expected == ticket },
                "missing independent Compact binary Aztec control")
    try require(aztec.contains { $0.control.role == "long-binary" && $0.control.compact == false
                    && $0.control.text == nil && $0.expected.count == 768 },
                "missing independent Full long binary Aztec control")
    try require(aztec.contains { $0.control.role == "compact" && $0.control.compact == true
                    && $0.control.text == "BARRY42" }
                && aztec.contains { $0.control.role == "full" && $0.control.compact == false
                    && $0.control.text == "BARRY42" }, "missing Compact and Full Aztec witnesses")
    let maxiCodeFiles: Set<String> = ["maxicode-carrier.gray", "maxicode-mode3.gray", "maxicode-mode5.gray",
        "maxicode-mode6.gray", "maxicode-opaque-eci.gray", "maxicode-append-first.gray",
        "maxicode-append-second.gray", "maxicode-mode4-single-secondary-error.gray"]
    let maxiCode = inputs.filter { $0.control.symbology == 15 }
    try require(maxiCodeFiles.isSubset(of: Set(maxiCode.map { $0.control.file })),
                "missing independent MaxiCode witnesses")
    try require(maxiCode.contains { $0.control.file == "maxicode-carrier.gray" && $0.expected == Data([65, 29, 66])
                    && $0.control.mode == 2 && $0.control.postal_code == "001234567"
                    && $0.control.country_code == "840" && $0.control.service_class == "007" },
                "invalid independent MaxiCode carrier witness")
    let dotFiles = Set(inputs.filter { $0.control.symbology == 17 }.map { $0.control.file })
    let dotWitnesses = Set(["barry42", "binary-opaque", "latin1", "gs1-separator", "ordered-eci", "append",
                           "reader-programming", "macro-05", "one-word", "two-interleaves"].map { "dotcode-\($0).gray" })
    try require(dotWitnesses.isSubset(of: dotFiles), "missing independent DotCode witnesses")
    let reuseFiles = ["aztec-full-binary.gray", "aztec-binary.gray", "ean-independent.gray"]
    let final = reuseFiles.compactMap { name in inputs.first { $0.control.file == name } }
    try require(final.count == reuseFiles.count, "missing Aztec long/binary/other-family reuse sequence")
    return inputs.filter { !reuseFiles.contains($0.control.file) } + final
}

/// Fixed caller-provided output allocation, deliberately reused without growth/rescanning.
/// Large C records live on the heap rather than the Swift stack. All allocations
/// are disjoint from pixels, handles and scalar outputs; none escapes a native call.
private final class Scratch {
    let capacity = 32
    let barcodes: UnsafeMutablePointer<BarryBarcode>
    let regions: UnsafeMutablePointer<BarryRegion>
    let supplied: UnsafeMutablePointer<BarryRegion>

    init() {
        barcodes = .allocate(capacity: capacity)
        regions = .allocate(capacity: capacity)
        supplied = .allocate(capacity: 1)
        barcodes.initialize(repeating: BarryBarcode(), count: capacity)
        regions.initialize(repeating: BarryRegion(), count: capacity)
        supplied.initialize(to: BarryRegion())
    }

    deinit {
        barcodes.deinitialize(count: capacity); barcodes.deallocate()
        regions.deinitialize(count: capacity); regions.deallocate()
        supplied.deinitialize(count: 1); supplied.deallocate()
    }
}

private struct MaxiCodeMetadata {
    let mode: UInt32
    let postal: String?
    let country: String?
    let service: String?
    let primary: UInt32
    let secondary: UInt32
    let eci: [BarryMaxiCodeECI]
    let index: Int32
    let count: UInt32

    init(_ native: UnsafePointer<BarryMaxiCodeInfo>) throws {
        mode = native.pointee.mode; index = native.pointee.sequence_index; count = native.pointee.sequence_count
        primary = native.pointee.primary_corrected_codewords; secondary = native.pointee.secondary_corrected_codewords

        let base = UnsafeRawPointer(native)
        func offset<T>(_ keyPath: KeyPath<BarryMaxiCodeInfo, T>) throws -> Int {
            guard let offset = MemoryLayout<BarryMaxiCodeInfo>.offset(of: keyPath) else {
                throw SmokeFailure("Swift cannot locate active MaxiCode field")
            }
            return offset
        }
        func carrier<T>(_ keyPath: KeyPath<BarryMaxiCodeInfo, T>, length: Int, capacity: Int) throws -> String? {
            let start = base.advanced(by: try offset(keyPath)).assumingMemoryBound(to: UInt8.self)
            let value = UnsafeBufferPointer(start: start, count: length)
            let tail = UnsafeBufferPointer(start: start.advanced(by: length), count: capacity - length)
            try require(tail.allSatisfy { $0 == 0 }, "MaxiCode carrier tail retained stale values")
            return length == 0 ? nil : String(decoding: value, as: UTF8.self)
        }
        let length = Int(native.pointee.postal_code_length)
        postal = try carrier(\.postal_code, length: length, capacity: 9)
        country = try carrier(\.country_code, length: mode <= 3 ? 3 : 0, capacity: 3)
        service = try carrier(\.service_class, length: mode <= 3 ? 3 : 0, capacity: 3)

        let nativeEci = base.advanced(by: try offset(\.eci_controls)).assumingMemoryBound(to: BarryMaxiCodeECI.self)
        let controls = Int(native.pointee.eci_count)
        let tail = UnsafeBufferPointer(start: nativeEci.advanced(by: controls), count: 144 - controls)
        try require(tail.allSatisfy { $0.offset == 0 && $0.assignment == 0 }, "MaxiCode ECI tail retained stale values")
        eci = Array(UnsafeBufferPointer(start: nativeEci, count: controls))
    }

    func check(_ control: Control) throws {
        try require(mode == control.mode && postal == control.postal_code && country == control.country_code
                    && service == control.service_class && index == control.sequence_index && count == control.sequence_count
                    && eci.elementsEqual(control.eci_controls ?? [], by: {
                        $1.count == 2 && $0.offset == $1[0] && $0.assignment == $1[1]
                    }), "MaxiCode carrier/ECI/append metadata mismatch for \(control.file)")
        try require((control.primary_corrected_codewords == nil || primary == control.primary_corrected_codewords)
                    && (control.secondary_corrected_codewords == nil || secondary == control.secondary_corrected_codewords),
                    "MaxiCode correction mismatch for \(control.file)")
    }
}

/// Copied Swift result bytes, not pointers into reusable C output or scanner scratch.
/// Keeping these through the next call and scanner destruction exercises value ownership.
private struct Snapshot {
    let symbology: UInt32
    let text: Data
    let payload: Data
    let hasText: Bool
    let compact: Bool?
    let layers: Int?
    let maxicode: MaxiCodeMetadata?
    let dataBar: DataBarInfo?
    let dotCode: DotCodeInfo?
    let dotCodeCorrections: UInt32?
    let hanXin: HanXinMetadata?
    let retailSubtype: String?
    let retailSupplement: String?
    let itfSubtype: String?
    let qrSubtype: String?
    let qrVersion: Int32?
    let qrError: String?
    let qrMask: Int32?
    let pdfSubtype: String?
    let pdfVariant: String?
    let pdfRows: Int32?
    let pdfColumns: Int32?

    /// Copy counted arrays by record address: Swift may omit enormous imported C
    /// tuple fields. Key paths locate length fields; typed C accessors select a
    /// pointer to the active anonymous union member without copying it.
    init(_ record: UnsafePointer<BarryBarcode>) throws {
        let format = record.pointee.symbology
        symbology = format
        let nativeHanXin = barry_barcode_han_xin(record)
        try require((format == 20) == (nativeHanXin != nil), "invalid Han Xin record tag")
        hanXin = try nativeHanXin.map(HanXinMetadata.init)
        let base = UnsafeRawPointer(record)
        let textLength = Int(record.pointee.text_length)
        try require(textLength <= (format == 20 ? 13056 : 8192), "invalid native text length")
        let decodedText = Data(bytes: base, count: textLength)
        text = decodedText
        try require(String(data: decodedText, encoding: .utf8) != nil, "native text is not UTF-8")
        let textTail = UnsafeRawBufferPointer(start: base.advanced(by: textLength), count: 13057 - textLength)
        try require(textTail.allSatisfy { $0 == 0 }, "text tail retained stale bytes")
        let qr = record.pointee.qr_info
        if format == 10 {
            try require((1...3).contains(qr.subtype) && (0...4).contains(qr.level), "invalid QR subtype/level tag")
            let subtype = qrSubtypes[Int(qr.subtype) - 1], level = qrLevels[Int(qr.level)]
            try require(qr.corrected_codewords >= 0
                        && qr.corrected_codewords <= qrCorrectionLimit(subtype, qr.version, level, qr.mask)
                        && record.pointee.votes == 1 && record.pointee.scanlines == 0,
                        "invalid QR physical evidence")
            if qr.subtype == BARRY_QR_MICRO_QR {
                try require(qr.fnc1 == 0 && qr.application_indicator == -1 && qr.sequence_count == 0
                            && qr.sequence_index == -1 && qr.sequence_parity == -1, "invalid Micro QR controls")
            }
            qrSubtype = subtype
            qrVersion = qr.version
            qrError = level
            qrMask = qr.mask
        } else {
            try require(qr.subtype == 0 && qr.version == 0 && qr.level == -1 && qr.mask == -1
                        && qr.corrected_codewords == 0 && qr.fnc1 == 0 && qr.application_indicator == -1
                        && qr.sequence_index == -1 && qr.sequence_count == 0 && qr.sequence_parity == -1,
                        "non-QR record carried QR evidence")
            qrSubtype = nil
            qrVersion = nil
            qrError = nil
            qrMask = nil
        }
        let nativePdf = barry_barcode_pdf417(record)
        try require((format == 12) == (nativePdf != nil), "invalid PDF417 record tag")
        if let p = nativePdf {
            let kind = p.pointee.variant, rows = p.pointee.rows, columns = p.pointee.columns
            try require((1...3).contains(kind), "invalid PDF417 variant")
            let variant = pdfVariants[Int(kind) - 1]
            let subtype = variant == "micro" ? "MICROPDF417" : "STANDARD"
            try require(validPdfLayout(variant, subtype, rows, columns)
                        && record.pointee.votes == 1 && record.pointee.scanlines == 0,
                        "invalid PDF417 physical evidence")
            pdfSubtype = subtype
            pdfVariant = variant
            pdfRows = rows
            pdfColumns = columns
        } else {
            pdfSubtype = nil
            pdfVariant = nil
            pdfRows = nil
            pdfColumns = nil
        }
        let payloadBase: UnsafeRawPointer
        let payloadLength: Int
        let binaryLength: Int
        let limit: Int
        let available: Bool
        var aztecLayout: (Bool, Int)?
        var maxiCodeMetadata: MaxiCodeMetadata?
        let dataBarInfo = barry_barcode_data_bar(record)
        try require((format == 16) == (dataBarInfo != nil), "invalid GS1 DataBar record tag")
        dataBar = try dataBarInfo.map(DataBarInfo.init)
        if format == 16 {
            let votes = record.pointee.votes, scanlines = record.pointee.scanlines
            try require(2 <= votes && votes <= scanlines && scanlines <= 21, "invalid GS1 DataBar physical evidence")
        }
        let nativeDot = barry_barcode_dotcode(record)
        try require((format == 17) == (nativeDot != nil), "invalid DotCode record tag")
        dotCode = try nativeDot.map(DotCodeInfo.init)
        dotCodeCorrections = nativeDot?.pointee.corrected_codewords
        let retail = barry_barcode_ean_upc(record)
        try require((format == 18) == (retail != nil), "invalid retail record tag")
        if let retail {
            let subtypes = ["EAN_13", "EAN_8", "UPC_A", "UPC_E"]
            let subtype = Int(retail.pointee.subtype) - 1
            let length = Int(retail.pointee.supplement_length)
            try require(subtypes.indices.contains(subtype) && [0, 2, 5].contains(length)
                        && length <= textLength, "invalid retail subtype or length")
            retailSubtype = subtypes[subtype]
            retailSupplement = length == 0 ? nil : String(decoding: decodedText.suffix(length), as: UTF8.self)
        } else {
            retailSubtype = nil
            retailSupplement = nil
        }
        let itf = barry_barcode_itf(record)
        try require((format == 19) == (itf != nil), "invalid ITF record tag")
        if let itf {
            let subtype = Int(itf.pointee.subtype) - 1
            let votes = record.pointee.votes, scanlines = record.pointee.scanlines
            try require(itfSubtypes.indices.contains(subtype) && 2 <= votes && votes <= scanlines && scanlines <= 21,
                        "invalid ITF subtype or physical evidence")
            itfSubtype = itfSubtypes[subtype]
        } else { itfSubtype = nil }
        switch format {
        case 11:
            guard let offset = MemoryLayout<BarryBarcode>.offset(of: \BarryBarcode.dm_payload_length) else {
                throw SmokeFailure("Swift cannot locate DM length field")
            }
            payloadBase = base.advanced(by: offset - 4096)
            payloadLength = Int(record.pointee.dm_payload_length)
            binaryLength = payloadLength
            limit = 4096
            let flag = record.pointee.dm_info.has_text
            available = flag == 1
            try require(flag == 0 || flag == 1, "invalid DM has_text")
        case 12:
            guard let pdf = nativePdf,
                  let offset = MemoryLayout<BarryPdf417Info>.offset(of: \BarryPdf417Info.payload_length) else {
                throw SmokeFailure("Swift cannot locate active PDF payload")
            }
            payloadBase = UnsafeRawPointer(pdf).advanced(by: offset - 4096)
            payloadLength = Int(pdf.pointee.payload_length)
            binaryLength = payloadLength
            limit = 4096
            let flag = pdf.pointee.has_text
            available = flag == 1
            try require(flag == 0 || flag == 1, "invalid PDF has_text")
        case 14:
            guard let aztec = barry_barcode_aztec(record) else {
                throw SmokeFailure("Swift cannot locate active Aztec payload")
            }
            // BarryAztecInfo begins with its combined payload/append-ID bank.
            payloadBase = UnsafeRawPointer(aztec)
            payloadLength = Int(aztec.pointee.payload_length)
            binaryLength = payloadLength + Int(aztec.pointee.sequence_id_length)
            limit = 8192
            available = aztec.pointee.has_text == 1
            try require(aztec.pointee.has_text <= 1 && aztec.pointee.compact <= 1, "invalid Aztec flags")
            aztecLayout = (aztec.pointee.compact == 1, Int(aztec.pointee.layers))
        case 15:
            guard let maxi = barry_barcode_maxicode(record) else { throw SmokeFailure("Swift cannot locate active MaxiCode payload") }
            // BarryMaxiCodeInfo begins with the fixed, counted payload bank.
            maxiCodeMetadata = try MaxiCodeMetadata(maxi)
            payloadBase = UnsafeRawPointer(maxi)
            payloadLength = Int(maxi.pointee.payload_length)
            binaryLength = payloadLength
            limit = 144
            available = maxi.pointee.has_text == 1
        case 17:
            guard let nativeDot else { throw SmokeFailure("Swift cannot locate active DotCode payload") }
            try require(record.pointee.votes == 1 && record.pointee.scanlines == 0, "invalid DotCode matrix evidence")
            payloadBase = UnsafeRawPointer(nativeDot)
            payloadLength = Int(nativeDot.pointee.payload_length)
            binaryLength = payloadLength
            limit = 3685
            available = nativeDot.pointee.has_text == 1
        case 20:
            guard let nativeHanXin else { throw SmokeFailure("Swift cannot locate active Han Xin payload") }
            payloadBase = UnsafeRawPointer(nativeHanXin)
            payloadLength = Int(nativeHanXin.pointee.payload_length)
            binaryLength = payloadLength
            limit = 7827
            available = nativeHanXin.pointee.has_text == 1
        default:
            payload = decodedText
            hasText = true
            compact = nil
            layers = nil
            maxicode = nil
            return
        }
        compact = aztecLayout?.0
        layers = aztecLayout?.1
        maxicode = maxiCodeMetadata
        hasText = available
        try require(binaryLength <= limit, "invalid native binary bank length")
        payload = Data(bytes: payloadBase, count: payloadLength)
        let tail = UnsafeRawBufferPointer(start: payloadBase.advanced(by: binaryLength), count: limit - binaryLength)
        try require(tail.allSatisfy { $0 == 0 }, "binary tail retained stale bytes after reuse")
        try require(available || decodedText.isEmpty, "absent text must have zero counted length")
    }

    /// Compare authoritative bytes and exact format/multiplicity, never C-string prefixes.
    func check(_ input: Input) throws {
        try require(symbology == input.control.symbology, "wrong symbology for \(input.control.file)")
        try require(payload == input.expected, "payload byte mismatch for \(input.control.file)")
        try require(hasText == (input.control.text != nil), "text-presence mismatch for \(input.control.file)")
        try require(text == Data((input.control.text ?? "").utf8), "counted text mismatch for \(input.control.file)")
        try require(qrSubtype == input.control.qr_subtype && qrVersion == input.control.qr_version
                    && qrError == input.control.qr_error && qrMask == input.control.qr_mask,
                    "QR metadata mismatch for \(input.control.file)")
        if input.control.symbology == 12 {
            try require(pdfSubtype == input.control.pdf417_subtype && pdfVariant == input.control.variant
                        && pdfRows == input.control.rows && pdfColumns == input.control.columns,
                        "PDF417 metadata mismatch for \(input.control.file)")
        }
        if let expectedCompact = input.control.compact, input.control.symbology == 14 {
            try require(compact == expectedCompact, "Aztec variant mismatch for \(input.control.file)")
        }
        if let expectedLayers = input.control.layers, input.control.symbology == 14 {
            try require(layers == expectedLayers, "Aztec layer mismatch for \(input.control.file)")
        }
        if input.control.symbology == 15 {
            guard let maxicode else { throw SmokeFailure("missing MaxiCode metadata") }
            try maxicode.check(input.control)
        }
        try require(dataBar == input.control.data_bar_info, "GS1 DataBar metadata mismatch for \(input.control.file)")
        try require(dotCode == input.control.dotcode_info, "DotCode metadata mismatch for \(input.control.file)")
        try require(retailSubtype == input.control.retailSubtype && retailSupplement == input.control.retailSupplement,
                    "retail subtype or supplement mismatch for \(input.control.file)")
        try require(itfSubtype == input.control.itfSubtype, "ITF subtype mismatch for \(input.control.file)")
        if let expected = input.control.han_xin_info {
            try require(hanXin?.version == expected.version && hanXin?.level == expected.level
                        && hanXin?.mask == expected.mask && hanXin?.gs1 == expected.gs1
                        && hanXin?.eci_controls == expected.eci_controls
                        && (expected.corrected_codewords == nil || hanXin?.corrected_codewords == expected.corrected_codewords),
                        "Han Xin metadata mismatch for \(input.control.file)")
        } else {
            try require(hanXin == nil, "foreign record exposed Han Xin metadata")
        }
        if let expected = input.control.corrected_codewords {
            try require(dotCodeCorrections == expected, "DotCode correction count mismatch for \(input.control.file)")
        }
    }
}

/// Three independent public operations; supplied decoding must not run localization.
private enum Operation: String { case scan, localize, supplied }

/// Scalar outputs belong to this invocation, including partial/deadline status.
private struct Outcome {
    let count: Int
    let complete: UInt8
    let stop: UInt32
    let elapsed: Double
    let localization: Double
    let execution: BarryExecutionInfo
}

/// Perform one synchronous operation with the original entry clock and full budget.
/// Budget 0 is unlimited; 1 is the ABI's validated empty-deadline control. Never
/// restart the clock or convert an expired positive duration to unlimited zero.
private func invoke(_ operation: Operation, scanner: OpaquePointer, input: Input,
                    scratch: Scratch, mask: UInt32 = 0xfee70, budget: UInt64 = 0,
                    itfMask: UInt32 = 7, itfMinimum: Int32 = 0, itfMaximum: Int32 = -1,
                    qrMask: UInt32 = 7, pdfMask: UInt32 = 3, dataBarMask: UInt32 = 127,
                    expectedStatus: Int32 = 0) throws -> Outcome {
    var count = 0
    var complete: UInt8 = 0
    var stop: UInt32 = 0
    var elapsed = 0.0, localization = 0.0
    var execution = BarryExecutionInfo()
    let c = input.control
    let selection = BarrySymbologySelection(enabled: mask, ean_upc_subtypes: 15,
        supplement_policy: c.symbology == 18 ? UInt32(BARRY_EAN_UPC_READ_IF_FOUND) : UInt32(BARRY_EAN_UPC_IGNORE),
        itf_subtypes: itfMask, itf_min_length: itfMinimum, itf_max_length: itfMaximum,
        qr_subtypes: qrMask, pdf417_subtypes: pdfMask, databar_subtypes: dataBarMask,
        databar_read_linked_component: 1)
    let q = c.decode_corners?.first ?? c.corners
    scratch.supplied.pointee = BarryRegion()
    scratch.supplied.pointee.corners = (q[0], q[1], q[2], q[3], q[4], q[5], q[6], q[7])
    let originalEntry = barry_clock_now()
    let status = input.pixels.withUnsafeBufferPointer { pixels -> Int32 in
        // The buffer borrow encloses the complete native call, including helper
        // draining and final copying. No output points into these immutable pixels.
        switch operation {
        case .scan:
            return barry_scan_gray(scanner, pixels.baseAddress, pixels.count,
                UInt32(c.width), UInt32(c.height), c.stride, budget, selection, originalEntry,
                UInt32(scratch.capacity), scratch.barcodes, scratch.capacity, &count,
                &complete, &stop, &elapsed, &localization, &execution)
        case .localize:
            return barry_find_regions_gray(scanner, pixels.baseAddress, pixels.count,
                UInt32(c.width), UInt32(c.height), c.stride, budget, selection, originalEntry,
                UInt32(scratch.capacity), scratch.regions, scratch.capacity, &count,
                &complete, &stop, &elapsed, &execution)
        case .supplied:
            return barry_decode_regions_gray(scanner, pixels.baseAddress, pixels.count,
                UInt32(c.width), UInt32(c.height), c.stride, scratch.supplied, 1,
                budget, selection, originalEntry, scratch.barcodes, scratch.capacity, &count,
                &complete, &stop, &elapsed, &localization, &execution)
        }
    }
    try require(status == expectedStatus, "\(operation.rawValue) returned C status \(status) for \(c.file)")
    if expectedStatus != 0 {
        try require(count == 0, "rejected call exposed stale results")
        return Outcome(count: count, complete: complete, stop: stop,
                       elapsed: elapsed, localization: localization, execution: execution)
    }
    try require(count >= 0 && count <= scratch.capacity, "native count exceeds output storage")
    try require(stop <= 3 && complete == (stop == 0 ? 1 : 0), "inconsistent completion status")
    try require(elapsed.isFinite && elapsed >= 0 && localization.isFinite && localization >= 0,
                "invalid elapsed milliseconds")
    try require(operation != .supplied || localization == 0, "supplied decode localized unexpectedly")
    return Outcome(count: count, complete: complete, stop: stop,
                   elapsed: elapsed, localization: localization, execution: execution)
}

/// Verify one finished barcode and copy it before another call overwrites the output.
/// Search may stop at a work limit after committing this exact independent record.
private func decoded(_ result: Outcome, input: Input, scratch: Scratch) throws -> Snapshot {
    try require(result.count == 1,
                "expected one barcode for \(input.control.file); count=\(result.count), stop=\(result.stop)")
    let snapshot = try Snapshot(UnsafePointer(scratch.barcodes))
    try snapshot.check(input)
    return snapshot
}

/// Execute all controls on one owner, then free it before returning independent snapshots.
/// No concurrency crosses this handle. A second round creates a new owner; shared
/// execution helpers are managed by Barry, not manually stopped by this consumer.
private func round(_ inputs: [Input], index: Int) throws -> [(Snapshot, Input)] {
    guard let scanner = barry_scanner_new(0) else { throw SmokeFailure("scanner construction failed") }
    defer { barry_scanner_free(scanner) }
    let scratch = Scratch()
    var saved: [(Snapshot, Input)] = []
    for input in inputs {
        let scanned = try invoke(.scan, scanner: scanner, input: input, scratch: scratch)
        saved.append((try decoded(scanned, input: input, scratch: scratch), input))
        let localized = try invoke(.localize, scanner: scanner, input: input, scratch: scratch)
        try require(localized.count > 0,
                    "localization produced no finished region for \(input.control.file)")
        for i in 0..<localized.count {
            let r = scratch.regions[i]
            try require(r.left < r.right && r.top < r.bottom
                        && r.right <= UInt32(input.control.width) && r.bottom <= UInt32(input.control.height),
                        "localization bounds are not image-clipped exclusive edges")
            let q = r.corners
            try require([q.0, q.1, q.2, q.3, q.4, q.5, q.6, q.7].allSatisfy { $0.isFinite },
                        "localization returned nonfinite corners")
        }
        let supplied = try invoke(.supplied, scanner: scanner, input: input, scratch: scratch)
        saved.append((try decoded(supplied, input: input, scratch: scratch), input))
        // Emit separate observed operation scopes, not a combined quality/timing score.
        print("round=\(index) file=\(input.control.file) scan_count=\(scanned.count) scan_complete=\(scanned.complete) scan_stop=\(scanned.stop) scan_elapsed_ms=\(scanned.elapsed) localization_regions=\(localized.count) localization_complete=\(localized.complete) localization_stop=\(localized.stop) localization_elapsed_ms=\(localized.elapsed) supplied_count=\(supplied.count) supplied_complete=\(supplied.complete) supplied_stop=\(supplied.stop) supplied_elapsed_ms=\(supplied.elapsed)")
    }
    guard let hanXin = inputs.first(where: { $0.control.file == "hanxin-utf8-eci.gray" }) else {
        throw SmokeFailure("missing independent Han Xin UTF-8/ECI control")
    }
    for operation in [Operation.scan, .supplied, .localize] {
        let legacy = try invoke(operation, scanner: scanner, input: hanXin, scratch: scratch, mask: 0x7ee70)
        try require(legacy.count == 0, "explicit previous default admitted Han Xin")
    }
    let ean = inputs.first { $0.control.symbology == 18 && $0.control.text == "4006381333931" }!
    let paddedStride = ean.control.width + 7
    var padded = [UInt8](repeating: 0xA5, count: (ean.control.height - 1) * paddedStride + ean.control.width)
    for y in 0..<ean.control.height {
        let source = y * ean.control.stride, destination = y * paddedStride
        padded.replaceSubrange(destination..<(destination + ean.control.width),
                               with: ean.pixels[source..<(source + ean.control.width)])
    }
    let c = ean.control
    let paddedControl = Control(file: c.file, width: c.width, height: c.height,
        stride: paddedStride, symbology: c.symbology, text: c.text, payloadHex: c.payloadHex,
        role: c.role, corners: c.corners, decode_corners: nil,
        qr_subtype: nil, qr_version: nil, qr_error: nil, qr_mask: nil, encoding: nil, pdf417_subtype: nil,
        variant: nil, rows: nil, columns: nil, compact: c.compact, layers: c.layers,
        mode: nil, postal_code: nil, country_code: nil, service_class: nil, primary_corrected_codewords: nil,
        secondary_corrected_codewords: nil, eci_controls: nil, sequence_index: nil, sequence_count: nil,
        data_bar_info: nil, dotcode_info: nil, han_xin_info: nil, retailSubtype: c.retailSubtype,
        retailPrimary: c.retailPrimary, retailSupplement: c.retailSupplement, itfSubtype: nil,
        corrected_codewords: nil, sha256: nil)
    let paddedInput = Input(control: paddedControl, pixels: padded, expected: ean.expected)
    let paddedResult = try invoke(.scan, scanner: scanner, input: paddedInput, scratch: scratch)
    saved.append((try decoded(paddedResult, input: paddedInput, scratch: scratch), paddedInput))
    let aztec = inputs.first { $0.control.file == "aztec-binary.gray" }!
    let legacy = try invoke(.scan, scanner: scanner, input: aztec, scratch: scratch, mask: 0x20e70)
    try require(legacy.complete == 1 && legacy.count == 0, "explicit old subset decoded Aztec")
    let only = try invoke(.scan, scanner: scanner, input: aztec, scratch: scratch, mask: 8192)
    saved.append((try decoded(only, input: aztec, scratch: scratch), aztec))
    let carrier = inputs.first { $0.control.file == "maxicode-carrier.gray" }!
    let previousAll = try invoke(.scan, scanner: scanner, input: carrier, scratch: scratch, mask: 0x22e70)
    try require(previousAll.count == 0, "explicit subset decoded a MaxiCode-only input")
    let maxiOnly = try invoke(.scan, scanner: scanner, input: carrier, scratch: scratch, mask: 0x4000)
    saved.append((try decoded(maxiOnly, input: carrier, scratch: scratch), carrier))
    if let dataBar = inputs.first(where: { $0.control.file == "databar-limited-iso-cc-a.gray" })
        ?? inputs.first(where: { $0.control.symbology == 16 }) {
        let legacyAll = try invoke(.scan, scanner: scanner, input: dataBar, scratch: scratch, mask: 0x26e70)
        for i in 0..<legacyAll.count {
            try require(scratch.barcodes[i].symbology != 16, "explicit subset decoded GS1 DataBar")
        }
        let dataBarOnly = try invoke(.scan, scanner: scanner, input: dataBar, scratch: scratch, mask: 0x8000)
        saved.append((try decoded(dataBarOnly, input: dataBar, scratch: scratch), dataBar))
    }
    guard let dotBinary = inputs.first(where: { $0.control.file == "dotcode-binary-opaque.gray" }),
          let dotText = inputs.first(where: { $0.control.file == "dotcode-gs1-separator.gray" }) else {
        throw SmokeFailure("missing DotCode text or binary witness")
    }
    for dot in [dotBinary, dotText] {
        let previous = try invoke(.scan, scanner: scanner, input: dot, scratch: scratch, mask: 0x2ee70)
        for i in 0..<previous.count {
            try require(scratch.barcodes[i].symbology != 17, "explicit subset decoded DotCode")
        }
        for operation in [Operation.scan, .supplied] {
            let only = try invoke(operation, scanner: scanner, input: dot, scratch: scratch, mask: 0x10000)
            saved.append((try decoded(only, input: dot, scratch: scratch), dot))
        }
    }
    _ = try invoke(.scan, scanner: scanner, input: dotBinary, scratch: scratch,
                   mask: 0x100000, expectedStatus: Int32(BARRY_INVALID_ARGUMENT))
    let empty = try invoke(.scan, scanner: scanner, input: ean, scratch: scratch, mask: 0)
    try require(empty.count == 0 && empty.complete == 1 && empty.execution.participants_used == 0,
                "empty format selection retained work/results")
    let expired = try invoke(.scan, scanner: scanner, input: ean, scratch: scratch, budget: 1)
    try require(expired.count == 0 && expired.complete == 0 && expired.stop == 1
                && expired.execution.participants_used == 0, "1-ms deadline did not return validated empty output")
    guard let iata = inputs.first(where: { $0.control.file == "itf-iata-00123.gray" }),
          iata.control.itfSubtype == "IATA_2_OF_5", iata.control.text == "00123" else {
        throw SmokeFailure("missing independent IATA digit-limit witness")
    }
    for operation in [Operation.scan, .supplied] {
        let exact = try invoke(operation, scanner: scanner, input: iata, scratch: scratch,
                               mask: 0x40000, itfMask: 2, itfMinimum: 5, itfMaximum: 5)
        saved.append((try decoded(exact, input: iata, scratch: scratch), iata))
        for maximum in [Int32(4), 0] {
            let filtered = try invoke(operation, scanner: scanner, input: iata, scratch: scratch,
                                      mask: 0x40000, itfMask: 2, itfMaximum: maximum)
            try require(filtered.count == 0, "IATA decoded outside requested bounds")
        }
        let wrong = try invoke(operation, scanner: scanner, input: iata, scratch: scratch,
                               mask: 0x40000, itfMask: 1)
        try require(wrong.count == 0, "IATA decoded with wrong subtype")
        let restored = try invoke(operation, scanner: scanner, input: iata, scratch: scratch,
                                  mask: 0x40000, itfMask: 2)
        saved.append((try decoded(restored, input: iata, scratch: scratch), iata))
    }
    let located = try invoke(.localize, scanner: scanner, input: iata, scratch: scratch,
                             mask: 0x40000, itfMask: 2, itfMaximum: 0)
    try require(located.count > 0, "maximum zero inhibited ITF localization")
    for operation in [Operation.scan, .localize, .supplied] {
        _ = try invoke(operation, scanner: scanner, input: iata, scratch: scratch,
                       mask: 0, itfMinimum: 5, itfMaximum: 4, expectedStatus: Int32(BARRY_INVALID_ARGUMENT))
        _ = try invoke(operation, scanner: scanner, input: iata, scratch: scratch,
                       mask: 0x180, expectedStatus: Int32(BARRY_INVALID_ARGUMENT))
    }
    let subtypeControls: [(String, UInt32, UInt32, UInt32, UInt32, UInt32, UInt32, UInt32)] = [
        ("qr-micro-m1-12345.gray", 0x200, 4, 3, 127, 2, 3, 127),
        ("pdf417-compact-barry-417.gray", 0x800, 7, 1, 127, 7, 2, 127),
        ("databar-omnidirectional-standalone.gray", 0x8000, 7, 3, 1, 7, 3, 16)
    ]
    for (name, mask, qrMask, pdfMask, dataBarMask, wrongQr, wrongPdf, wrongDataBar) in subtypeControls {
        guard let input = inputs.first(where: { $0.control.file == name }) else {
            throw SmokeFailure("missing named subtype control \(name)")
        }
        let c = input.control
        try require(UInt32(1) << (c.symbology - 1) == mask, "wrong family for subtype control \(name)")
        switch c.symbology {
        case 10:
            try require(c.text == "12345" && c.qr_subtype == "MICRO_QR" && c.qr_version == 1
                        && c.qr_error == "DETECTION_ONLY" && c.qr_mask == 0, "wrong Micro QR M1 truth")
        case 12:
            try require(c.text == "BARRY-417" && c.pdf417_subtype == "STANDARD" && c.variant == "compact"
                        && c.rows == 6 && c.columns == 5, "wrong Compact PDF417 truth")
        default:
            try require(c.text == "0113112345678906" && c.data_bar_info?.layout == "OMNIDIRECTIONAL_OR_TRUNCATED"
                        && c.data_bar_info?.linkage == "STANDALONE", "wrong Omnidirectional DataBar truth")
        }
        for operation in [Operation.scan, .localize, .supplied] {
            let selected = try invoke(operation, scanner: scanner, input: input, scratch: scratch,
                                      mask: mask, qrMask: qrMask, pdfMask: pdfMask, dataBarMask: dataBarMask)
            if operation == .localize {
                try require(selected.count == 1 && selected.complete == 1, "selected subtype did not localize: \(name)")
            } else {
                saved.append((try decoded(selected, input: input, scratch: scratch), input))
            }
            let wrong = try invoke(operation, scanner: scanner, input: input, scratch: scratch,
                                   mask: mask, qrMask: wrongQr, pdfMask: wrongPdf, dataBarMask: wrongDataBar)
            let empty = try invoke(operation, scanner: scanner, input: input, scratch: scratch,
                                   mask: mask, qrMask: c.symbology == 10 ? 0 : 7,
                                   pdfMask: c.symbology == 12 ? 0 : 3, dataBarMask: c.symbology == 16 ? 0 : 127)
            try require(wrong.count == 0 && wrong.complete == 1 && empty.count == 0 && empty.complete == 1
                        && empty.execution.participants_used == 0,
                        "excluded subtype emitted results or an empty selector did work in \(operation.rawValue): \(name)")
            _ = try invoke(operation, scanner: scanner, input: input, scratch: scratch,
                           mask: 0x1000, expectedStatus: Int32(BARRY_INVALID_ARGUMENT))
        }
    }
    return saved
}

/// Command-line entrypoint: explicit manifest/raw-root arguments, two full owner lifetimes.
/// Exit 0 is printed only after decoding, localization and post-free ownership checks.
@main
private enum BarrySmoke {
    static func main() {
        do {
            let args = Array(CommandLine.arguments.dropFirst())
            try require(args.count == 4 && args[0] == "--manifest" && args[2] == "--inputs-root",
                        "usage: BarrySmoke --manifest /absolute/controls.json --inputs-root /absolute/raw-directory")
            try require(args[1].hasPrefix("/") && args[3].hasPrefix("/"), "input arguments must be absolute paths")
            try require(barry_abi_version() == 16 && barry_options_contract_version() == 6
                        && barry_supported_symbologies() == 0xfee70
                        && MemoryLayout<BarryBarcode>.stride == 42632 && MemoryLayout<BarryBarcode>.alignment == 8
                        && MemoryLayout<BarryBarcode>.offset(of: \.qr_info) == 13168
                        && MemoryLayout<BarryHanXinInfo>.stride == 25268
                        && MemoryLayout<BarryHanXinInfo>.offset(of: \.eci_count) == 7856
                        && MemoryLayout<BarryHanXinECI>.stride == 8
                        && MemoryLayout<BarryHanXinECI>.offset(of: \.assignment) == 4
                        && MemoryLayout<BarryQRInfo>.size == 40
                        && MemoryLayout<BarryQRInfo>.offset(of: \.subtype) == 36
                        && MemoryLayout<BarrySymbologySelection>.size == 40
                        && MemoryLayout<BarrySymbologySelection>.alignment == 4
                        && MemoryLayout<BarrySymbologySelection>.offset(of: \.enabled) == 0
                        && MemoryLayout<BarrySymbologySelection>.offset(of: \.ean_upc_subtypes) == 4
                        && MemoryLayout<BarrySymbologySelection>.offset(of: \.supplement_policy) == 8
                        && MemoryLayout<BarrySymbologySelection>.offset(of: \.itf_subtypes) == 12
                        && MemoryLayout<BarrySymbologySelection>.offset(of: \.itf_min_length) == 16
                        && MemoryLayout<BarrySymbologySelection>.offset(of: \.itf_max_length) == 20
                        && MemoryLayout<BarrySymbologySelection>.offset(of: \.qr_subtypes) == 24
                        && MemoryLayout<BarrySymbologySelection>.offset(of: \.pdf417_subtypes) == 28
                        && MemoryLayout<BarrySymbologySelection>.offset(of: \.databar_subtypes) == 32
                        && MemoryLayout<BarrySymbologySelection>.offset(of: \.databar_read_linked_component) == 36,
                        "ABI16/options6 and matched selection/record layouts are required")
            let defaults = barry_symbology_selection_default()
            try require(defaults.enabled == 0xfee70 && defaults.ean_upc_subtypes == 15 && defaults.supplement_policy == 0
                        && defaults.itf_subtypes == 7 && defaults.itf_min_length == 0 && defaults.itf_max_length == -1
                        && defaults.qr_subtypes == 7 && defaults.pdf417_subtypes == 3 && defaults.databar_subtypes == 127
                        && defaults.databar_read_linked_component == 1,
                        "invalid ABI16 default selection")
            let inputs = try loadInputs(manifest: URL(fileURLWithPath: args[1]), root: URL(fileURLWithPath: args[3]))
            var retained: [(Snapshot, Input)] = []
            for index in 1...2 { retained += try round(inputs, index: index) }
            // Both owners and their C output allocations have been destroyed. These
            // are still counted copied Swift bytes, including the earlier long payload.
            for (snapshot, input) in retained { try snapshot.check(input) }
            let dataBarCount = inputs.filter { $0.control.symbology == 16 }.count
            let dotCount = inputs.filter { $0.control.symbology == 17 }.count
            let itfCount = inputs.filter { $0.control.symbology == 19 }.count
            let hanXinCount = inputs.filter { $0.control.symbology == 20 }.count
            print("Barry iOS smoke passed: ABI16/options6; two create/free cycles; \(hanXinCount) Han Xin, \(itfCount) ITF, \(dotCount) DotCode and \(dataBarCount) GS1 DataBar controls; owned snapshots; padded final row; QR, PDF417 and DataBar same-pixel subtype controls; explicit mask and length filters; 1-ms deadline")
        } catch {
            FileHandle.standardError.write(Data("Barry iOS smoke failed: \(error)\n".utf8))
            exit(1)
        }
    }
}
