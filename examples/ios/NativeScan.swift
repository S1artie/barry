// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
import Foundation
import Barry

/// One synchronous call owns creation, borrowed input, output copying and destruction.
/// Call this entire function inside one queue block, never across async suspension.
enum NativeScan {
    private static let names: [UInt32: String] = [
        UInt32(BARRY_CODE_128): "CODE_128", UInt32(BARRY_CODE_39): "CODE_39", UInt32(BARRY_CODE_93): "CODE_93",
        UInt32(BARRY_ITF): "ITF", UInt32(BARRY_QR_CODE): "QR_CODE",
        UInt32(BARRY_DATA_MATRIX): "DATA_MATRIX", UInt32(BARRY_PDF417): "PDF417",
        UInt32(BARRY_AZTEC): "AZTEC", UInt32(BARRY_MAXICODE): "MAXICODE",
        UInt32(BARRY_GS1_DATABAR): "GS1_DATABAR", UInt32(BARRY_DOTCODE): "DOTCODE",
        UInt32(BARRY_EAN_UPC): "EAN_UPC", UInt32(BARRY_HAN_XIN): "HAN_XIN"
    ]
    private static let retailSubtypes: [UInt8: String] = [
        UInt8(BARRY_EAN_UPC_EAN_13): "EAN_13", UInt8(BARRY_EAN_UPC_EAN_8): "EAN_8",
        UInt8(BARRY_EAN_UPC_UPC_A): "UPC_A", UInt8(BARRY_EAN_UPC_UPC_E): "UPC_E"
    ]
    private static let itfSubtypes: [UInt8: String] = [
        UInt8(BARRY_ITF_STANDARD): "STANDARD",
        UInt8(BARRY_ITF_IATA_2_OF_5): "IATA_2_OF_5",
        UInt8(BARRY_ITF_ITF_14): "ITF_14"
    ]
    private static let qrSubtypes: [Int: String] = [
        BARRY_QR_MODEL_1: "MODEL_1", BARRY_QR_MODEL_2: "MODEL_2", BARRY_QR_MICRO_QR: "MICRO_QR"
    ]
    private static let qrLevels = ["L", "M", "Q", "H", "DETECTION_ONLY"]
    private static let pdfVariants = [1: "FULL", 2: "COMPACT", 3: "MICRO"]

    static func run(_ image: ImageInput, selection: BarrySymbologySelection) throws -> String {
        guard barry_abi_version() == 16, barry_options_contract_version() == 6,
              barry_supported_symbologies() == 0xfee70,
              MemoryLayout<BarrySymbologySelection>.stride == 40,
              MemoryLayout<BarrySymbologySelection>.offset(of: \.databar_read_linked_component) == 36,
              MemoryLayout<BarryBarcode>.stride == 42632,
              MemoryLayout<BarryBarcode>.alignment == 8 else {
            throw ExampleFailure("Incompatible Barry library: rebuild with C ABI 16, options 6 and family mask 0xfee70.")
        }
        guard let scanner = barry_scanner_new(0) else {
            throw ExampleFailure("Barry scanner creation failed.")
        }
        defer { barry_scanner_free(scanner) }
        // The large records must not be stack-allocated. Do not retry for capacity.
        let records = UnsafeMutablePointer<BarryBarcode>.allocate(capacity: 32)
        records.initialize(repeating: BarryBarcode(), count: 32)
        defer { records.deinitialize(count: 32); records.deallocate() }
        var count = 0
        var complete: UInt8 = 0
        var stop: UInt32 = 0
        var elapsed = 0.0, localization = 0.0
        var execution = BarryExecutionInfo()
        let status = image.pixels.withUnsafeBytes { (storage: UnsafeRawBufferPointer) -> Int32 in
            let pixels = storage.bindMemory(to: UInt8.self)
            return barry_scan_gray(scanner, pixels.baseAddress, pixels.count,
                UInt32(image.width), UInt32(image.height), image.width,
                0, selection, 0, 32, records, 32, &count, &complete, &stop,
                &elapsed, &localization, &execution)
        }
        guard status == 0 else {
            throw ExampleFailure("barry_scan_gray failed with C status \(status). Check the supplied native product.")
        }
        guard (0...32).contains(count) else { throw ExampleFailure("Invalid native result count.") }
        var barcodes: [[String: Any]] = []
        for index in 0..<count {
            barcodes.append(try present(UnsafePointer(records.advanced(by: index)), selection: selection))
        }
        let stops = ["complete", "deadline", "region_limit", "work_limit"]
        let result: [String: Any] = [
            "width": image.width, "height": image.height,
            "complete": complete != 0, "stop_reason": stop,
            "stop_name": Int(stop) < stops.count ? stops[Int(stop)] : "unknown",
            "elapsed_ms": elapsed, "localization_ms": localization,
            "execution": ["available_cpus": execution.available_cpus,
                "participant_limit": execution.participant_limit, "pool_helpers": execution.pool_helpers,
                "participants_used": execution.participants_used, "peak_participants": execution.peak_participants],
            "barcodes": barcodes
        ]
        let data = try JSONSerialization.data(withJSONObject: result, options: [.prettyPrinted, .sortedKeys])
        guard let text = String(data: data, encoding: .utf8) else { throw ExampleFailure("Cannot format results.") }
        return text
    }

    private static func offset<T, V>(_ key: KeyPath<T, V>) throws -> Int {
        guard let value = MemoryLayout<T>.offset(of: key) else {
            throw ExampleFailure("Swift cannot locate the selected ABI16 field.")
        }
        return value
    }

    /// Imported Swift may omit enormous C tuple arrays. Use the imported length
    /// field's key-path offset, as in the protocol consumer, not hard-coded offsets.
    private static func bytes(_ base: UnsafeRawPointer, endingAt end: Int,
                              capacity: Int, count: UInt32) throws -> [UInt8] {
        guard Int(count) <= capacity else { throw ExampleFailure("Invalid counted native byte array.") }
        return Array(UnsafeRawBufferPointer(start: base.advanced(by: end - capacity), count: Int(count)))
    }

    private static func pdfDetails(_ p: UnsafePointer<BarryPdf417Info>) throws -> [String: Any] {
        let base = UnsafeRawPointer(p)
        guard let variant = pdfVariants[Int(p.pointee.variant)] else { throw ExampleFailure("Unknown native PDF417 variant.") }
        let payload = try bytes(base, endingAt: offset(\BarryPdf417Info.payload_length),
                                capacity: 4096, count: p.pointee.payload_length)
        let fileStart = try offset(\BarryPdf417Info.macro_last_segment) + MemoryLayout<Int32>.size
        let fileID = try bytes(base, endingAt: fileStart + 2785,
                               capacity: 2785, count: p.pointee.macro_file_id_length)
        guard p.pointee.eci_control_count <= 928, p.pointee.macro_optional_count <= 928 else {
            throw ExampleFailure("Invalid native PDF counted metadata.")
        }
        let controlsEnd = try offset(\BarryPdf417Info.eci_control_count)
        let controls = base.advanced(by: controlsEnd - 928 * MemoryLayout<BarryPdf417ECI>.stride)
            .assumingMemoryBound(to: BarryPdf417ECI.self)
        let eci = (0..<Int(p.pointee.eci_control_count)).map { index in
            ["offset": controls[index].offset, "control": controls[index].control,
             "assignment": controls[index].assignment]
        }
        let optionalEnd = try offset(\BarryPdf417Info.macro_optional_count)
        let optional = base.advanced(by: optionalEnd - 928 * MemoryLayout<UInt16>.stride)
            .assumingMemoryBound(to: UInt16.self)
        let optionalFields = Array(UnsafeBufferPointer(start: optional, count: Int(p.pointee.macro_optional_count)))
        return ["has_text": p.pointee.has_text != 0,
            "variant": p.pointee.variant, "variant_name": variant,
            "subtype": p.pointee.variant == 3 ? "MICROPDF417" : "STANDARD",
            "rows": p.pointee.rows, "columns": p.pointee.columns,
            "error_correction_level": p.pointee.error_correction_level,
            "error_correction_codewords": p.pointee.error_correction_codewords,
            "corrected_codewords": p.pointee.corrected_codewords, "eci": p.pointee.eci,
            "reader_initialization": p.pointee.reader_initialization != 0,
            "payload": payload, "payload_length": p.pointee.payload_length,
            "eci_controls": eci, "eci_control_count": p.pointee.eci_control_count,
            "macro_segment_index": p.pointee.macro_segment_index,
            "macro_last_segment": p.pointee.macro_last_segment != 0,
            "macro_file_id_bytes": fileID, "macro_file_id_length": p.pointee.macro_file_id_length,
            "macro_optional_fields": optionalFields, "macro_optional_count": p.pointee.macro_optional_count]
    }

    private static func aztecDetails(_ a: UnsafePointer<BarryAztecInfo>) throws -> [String: Any] {
        let length = Int(a.pointee.payload_length), idLength = Int(a.pointee.sequence_id_length)
        guard length + idLength <= 8192, a.pointee.eci_count <= 1664 else {
            throw ExampleFailure("Invalid native Aztec counted metadata.")
        }
        let base = UnsafeRawPointer(a)
        let payload = Array(UnsafeRawBufferPointer(start: base, count: length))
        let sequenceID = Array(UnsafeRawBufferPointer(start: base.advanced(by: length), count: idLength))
        let controlsStart = try offset(\BarryAztecInfo.sequence_count) + MemoryLayout<UInt32>.size
        let controls = base.advanced(by: controlsStart).assumingMemoryBound(to: BarryAztecECI.self)
        let eci = (0..<Int(a.pointee.eci_count)).map { [controls[$0].offset, controls[$0].assignment] }
        return ["payload_bytes": payload, "has_text": a.pointee.has_text != 0,
            "compact": a.pointee.compact != 0, "layers": a.pointee.layers, "data_codewords": a.pointee.data_codewords,
            "corrected_codewords": a.pointee.corrected_codewords,
            "mode_corrected_codewords": a.pointee.mode_corrected_codewords, "eci_controls": eci,
            "gs1": a.pointee.gs1 != 0, "reader_initialization": a.pointee.reader_initialization != 0,
            "sequence_index": a.pointee.sequence_index, "sequence_count": a.pointee.sequence_count,
            "sequence_id_bytes": sequenceID]
    }

    private static func maxicodeDetails(_ m: UnsafePointer<BarryMaxiCodeInfo>) throws -> [String: Any] {
        // barry_barcode_maxicode validates the tag and counts before this copy.
        let base = UnsafeRawPointer(m)
        let payload = Array(UnsafeRawBufferPointer(start: base, count: Int(m.pointee.payload_length)))
        let controlsStart = try offset(\BarryMaxiCodeInfo.eci_count) + MemoryLayout<UInt32>.size
        let controls = base.advanced(by: controlsStart).assumingMemoryBound(to: BarryMaxiCodeECI.self)
        let assignments = (0..<Int(m.pointee.eci_count)).map { [controls[$0].offset, controls[$0].assignment] }
        func carrier<T>(_ key: KeyPath<BarryMaxiCodeInfo, T>, _ size: Int) throws -> Any {
            guard m.pointee.mode <= 3 else { return NSNull() }
            let start = base.advanced(by: try offset(key))
            return String(decoding: UnsafeRawBufferPointer(start: start, count: size), as: UTF8.self)
        }
        let mode = m.pointee.mode
        var result: [String: Any] = ["payload_bytes": payload, "has_text": m.pointee.has_text != 0,
            "mode": mode, "mode_label": mode == 6 ? "Scanner-programming data" : "Message",
            "postal_code": try carrier(\BarryMaxiCodeInfo.postal_code, Int(m.pointee.postal_code_length)),
            "country_code": try carrier(\BarryMaxiCodeInfo.country_code, 3),
            "service_class": try carrier(\BarryMaxiCodeInfo.service_class, 3),
            "primary_corrected_codewords": m.pointee.primary_corrected_codewords,
            "secondary_corrected_codewords": m.pointee.secondary_corrected_codewords,
            "eci_controls": assignments, "sequence_index": m.pointee.sequence_index,
            "sequence_count": m.pointee.sequence_count]
        if m.pointee.has_text == 0 {
            result["presentation"] = "hex:" + payload.map { String(format: "%02x", $0) }.joined()
        }
        return result
    }

    private static func dataBarDetails(_ info: UnsafePointer<BarryDataBarInfo>) throws -> [String: Any] {
        let layouts = ["OMNIDIRECTIONAL_OR_TRUNCATED", "STACKED", "STACKED_OMNIDIRECTIONAL",
                       "LIMITED", "EXPANDED", "EXPANDED_STACKED", "STACKED_UNSPECIFIED"]
        let linkages = ["STANDALONE", "LINKED_UNREAD", "CC_A", "CC_B"]
        let labels = ["Standalone", "Linked component unread — primary only", "CC-A", "CC-B"]
        let layout = Int(info.pointee.layout) - 1, linkage = Int(info.pointee.linkage)
        let count = Int(info.pointee.packet_count), bytesLength = Int(info.pointee.packet_bytes_length)
        guard layouts.indices.contains(layout), linkages.indices.contains(linkage),
              count <= Int(BARRY_DATABAR_MAX_PACKETS), bytesLength <= Int(BARRY_DATABAR_MAX_PACKET_BYTES) else {
            throw ExampleFailure("Invalid counted GS1 DataBar metadata.")
        }
        let base = UnsafeRawPointer(info)
        let spans = base.advanced(by: try offset(\BarryDataBarInfo.packets))
            .assumingMemoryBound(to: BarryDataBarPacketSpan.self)
        let bytes = base.advanced(by: try offset(\BarryDataBarInfo.packet_bytes))
        let packets: [[String: Any]] = try (0..<count).map { index in
            let span = spans[index]
            let start = Int(span.offset), length = Int(span.length)
            guard start <= bytesLength, length <= bytesLength - start, span.identifier == 1 || span.identifier == 2 else {
                throw ExampleFailure("Invalid native GS1 DataBar packet span.")
            }
            return ["identifier": "]e\(span.identifier)",
                    "bytes": Array(UnsafeRawBufferPointer(start: bytes.advanced(by: start), count: length))]
        }
        let secondary = info.pointee.secondary_offset
        return ["layout": layouts[layout], "data_rows": info.pointee.data_rows, "linkage": linkages[linkage],
                "status": labels[linkage], "primary_length": info.pointee.primary_length,
                "secondary_offset": secondary == 0 ? NSNull() : secondary as Any, "extra_packets": packets]
    }

    private static func dotCodeDetails(_ info: UnsafePointer<BarryDotCodeInfo>) throws -> [String: Any] {
        let base = UnsafeRawPointer(info)
        let macro = base.advanced(by: try offset(\BarryDotCodeInfo.macro_format)).assumingMemoryBound(to: UInt8.self)
        let controlsStart = try offset(\BarryDotCodeInfo.eci_count) + MemoryLayout<UInt32>.size
        let controls = base.advanced(by: controlsStart)
            .assumingMemoryBound(to: BarryDotCodeECI.self)
        let format = macro[0] == 0 ? nil : String(decoding: UnsafeBufferPointer(start: macro, count: 2), as: UTF8.self)
        let payload = Array(UnsafeRawBufferPointer(start: base, count: Int(info.pointee.payload_length)))
        var result: [String: Any] = ["payload_bytes": payload,
                "has_text": info.pointee.has_text == 1, "rows": info.pointee.rows, "columns": info.pointee.columns,
                "mask": info.pointee.mask, "corrected_codewords": info.pointee.corrected_codewords,
                "gs1": info.pointee.gs1 == 1, "reader_programming": info.pointee.reader_programming == 1,
                "macro_format": format.map { $0 as Any } ?? NSNull(),
                "eci_controls": UnsafeBufferPointer(start: controls, count: Int(info.pointee.eci_count))
                    .map { [$0.offset, $0.assignment] },
                "sequence_index": info.pointee.sequence_index == 0 ? NSNull() : info.pointee.sequence_index as Any,
                "sequence_count": info.pointee.sequence_count == 0 ? NSNull() : info.pointee.sequence_count as Any]
        if info.pointee.has_text == 0 {
            result["presentation"] = "hex:" + payload.map { String(format: "%02x", $0) }.joined()
        }
        return result
    }

    private static func hanXinDetails(_ info: UnsafePointer<BarryHanXinInfo>) throws -> [String: Any] {
        let base = UnsafeRawPointer(info)
        let controlsStart = try offset(\BarryHanXinInfo.eci_count) + MemoryLayout<UInt32>.size
        let controls = base.advanced(by: controlsStart).assumingMemoryBound(to: BarryHanXinECI.self)
        let payload = Array(UnsafeRawBufferPointer(start: base, count: Int(info.pointee.payload_length)))
        var result: [String: Any] = ["payload_bytes": payload, "has_text": info.pointee.has_text == 1,
            "version": info.pointee.version, "level": info.pointee.level, "mask": info.pointee.mask,
            "corrected_codewords": info.pointee.corrected_codewords, "gs1": info.pointee.gs1 == 1,
            "eci_controls": UnsafeBufferPointer(start: controls, count: Int(info.pointee.eci_count))
                .map { ["offset": UInt32($0.offset), "assignment": $0.assignment] }]
        if info.pointee.has_text == 0 {
            result["presentation"] = "hex:" + payload.map { String(format: "%02x", $0) }.joined()
        }
        return result
    }

    private static func present(_ record: UnsafePointer<BarryBarcode>, selection: BarrySymbologySelection) throws -> [String: Any] {
        let base = UnsafeRawPointer(record)
        let symbology = record.pointee.symbology
        guard let name = names[symbology] else { throw ExampleFailure("Unknown native symbology ID.") }
        guard selection.enabled & (1 << (symbology - 1)) != 0 else {
            throw ExampleFailure("Native result was outside the submitted families.")
        }
        let p = barry_barcode_pdf417(record)
        if symbology == UInt32(BARRY_PDF417) {
            guard let p,
                  p.pointee.variant == 3 ? p.pointee.error_correction_level == -1 : (0...8).contains(p.pointee.error_correction_level) else {
                throw ExampleFailure("Invalid native PDF417 variant or correction level.")
            }
            let subtype = p.pointee.variant == 3 ? BARRY_PDF417_MICROPDF417 : BARRY_PDF417_STANDARD
            guard selection.pdf417_subtypes & (1 << (subtype - 1)) != 0 else {
                throw ExampleFailure("Native PDF417 subtype was outside the submitted selection.")
            }
        }
        let a = barry_barcode_aztec(record)
        let m = barry_barcode_maxicode(record)
        guard symbology != UInt32(BARRY_MAXICODE) || m != nil else {
            throw ExampleFailure("Invalid native MaxiCode details.")
        }
        let dataBar = barry_barcode_data_bar(record)
        guard (symbology == UInt32(BARRY_GS1_DATABAR)) == (dataBar != nil) else {
            throw ExampleFailure("Invalid native GS1 DataBar details.")
        }
        if let dataBar {
            // The observed layout namespace is separate from the selectable print shapes.
            func bit(_ subtype: Int) -> UInt32 { 1 << (subtype - 1) }
            let compatible: UInt32
            switch Int(dataBar.pointee.layout) {
            case BARRY_DATABAR_OMNIDIRECTIONAL_OR_TRUNCATED:
                compatible = bit(BARRY_DATABAR_SUBTYPE_OMNIDIRECTIONAL) | bit(BARRY_DATABAR_SUBTYPE_TRUNCATED)
            case BARRY_DATABAR_STACKED:
                compatible = bit(BARRY_DATABAR_SUBTYPE_STACKED)
            case BARRY_DATABAR_STACKED_OMNIDIRECTIONAL:
                compatible = bit(BARRY_DATABAR_SUBTYPE_STACKED_OMNIDIRECTIONAL)
            case BARRY_DATABAR_LIMITED:
                compatible = bit(BARRY_DATABAR_SUBTYPE_LIMITED)
            case BARRY_DATABAR_EXPANDED:
                compatible = bit(BARRY_DATABAR_SUBTYPE_EXPANDED)
            case BARRY_DATABAR_EXPANDED_STACKED:
                compatible = bit(BARRY_DATABAR_SUBTYPE_EXPANDED_STACKED)
            case BARRY_DATABAR_STACKED_UNSPECIFIED:
                compatible = bit(BARRY_DATABAR_SUBTYPE_STACKED) | bit(BARRY_DATABAR_SUBTYPE_STACKED_OMNIDIRECTIONAL)
            default: throw ExampleFailure("Invalid native GS1 DataBar layout.")
            }
            guard selection.databar_subtypes & compatible != 0 else {
                throw ExampleFailure("Native GS1 DataBar layout was outside the submitted selection.")
            }
            let linkage = Int(dataBar.pointee.linkage)
            if selection.databar_read_linked_component == 0 &&
                (linkage == BARRY_DATABAR_CC_A || linkage == BARRY_DATABAR_CC_B) {
                throw ExampleFailure("Native GS1 DataBar returned a linked component that was not requested.")
            }
        }
        let dotCode = barry_barcode_dotcode(record)
        guard (symbology == UInt32(BARRY_DOTCODE)) == (dotCode != nil) else {
            throw ExampleFailure("Invalid native DotCode details.")
        }
        let hanXin = barry_barcode_han_xin(record)
        guard (symbology == UInt32(BARRY_HAN_XIN)) == (hanXin != nil) else {
            throw ExampleFailure("Invalid native Han Xin details.")
        }
        let hasText: Bool
        if symbology == UInt32(BARRY_DATA_MATRIX) {
            hasText = record.pointee.dm_info.has_text != 0
        } else if let p {
            hasText = p.pointee.has_text != 0
        } else if let a {
            hasText = a.pointee.has_text != 0
        } else if let m {
            hasText = m.pointee.has_text != 0
        } else if let dotCode {
            hasText = dotCode.pointee.has_text != 0
        } else if let hanXin {
            hasText = hanXin.pointee.has_text != 0
        } else {
            hasText = true
        }
        guard record.pointee.text_length <= (hanXin == nil ? 8192 : 13056) else {
            throw ExampleFailure("Invalid counted native text.")
        }
        let textData = Data(bytes: base, count: Int(record.pointee.text_length))
        guard let text = String(data: textData, encoding: .utf8) else { throw ExampleFailure("Native text is not UTF-8.") }
        let retail = barry_barcode_ean_upc(record)
        guard (symbology == UInt32(BARRY_EAN_UPC)) == (retail != nil) else {
            throw ExampleFailure("Invalid native EAN/UPC details.")
        }
        let retailInfo = try retail.map { pointer -> [String: Any] in
            let info = pointer.pointee
            guard let subtype = retailSubtypes[info.subtype] else {
                throw ExampleFailure("Unknown native EAN/UPC subtype.")
            }
            return ["subtype": subtype, "supplement": info.supplement_length == 0
                ? NSNull() : String(text.suffix(Int(info.supplement_length))) as Any]
        }
        let itf = barry_barcode_itf(record)
        guard (symbology == UInt32(BARRY_ITF)) == (itf != nil) else {
            throw ExampleFailure("Invalid native ITF details.")
        }
        let itfInfo = try itf.map { pointer -> [String: String] in
            guard let subtype = itfSubtypes[pointer.pointee.subtype] else {
                throw ExampleFailure("Unknown native ITF subtype.")
            }
            return ["subtype": subtype]
        }
        let q = record.pointee.qr_info
        let d = record.pointee.dm_info
        let dmBytes = try bytes(base, endingAt: offset(\BarryBarcode.dm_payload_length),
                               capacity: 4096, count: record.pointee.dm_payload_length)
        let c = record.pointee.corners
        // Sentinel values in these typed metadata objects are preserved verbatim:
        // -1/0 absence is not converted to a guessed value. Non-applicable objects are null.
        var qr: [String: Any]?
        if symbology == UInt32(BARRY_QR_CODE) {
            guard let subtype = qrSubtypes[Int(q.subtype)], (0...4).contains(q.level),
                  selection.qr_subtypes & (1 << (q.subtype - 1)) != 0 else {
                throw ExampleFailure("Invalid or unselected native QR subtype.")
            }
            let parity: [[Int32]] = [[-1,-1,-1,-1,0], [5,6,-1,-1,-1], [6,8,-1,-1,-1], [8,10,14,-1,-1]]
            let micro = Int(q.subtype) == BARRY_QR_MICRO_QR
            if micro {
                guard (1...4).contains(q.version), (0...3).contains(q.mask), q.fnc1 == 0,
                      q.application_indicator == -1, q.sequence_index == -1, q.sequence_count == 0, q.sequence_parity == -1,
                      q.corrected_codewords >= 0, q.corrected_codewords <= parity[Int(q.version - 1)][Int(q.level)] else {
                    throw ExampleFailure("Invalid native Micro QR evidence.")
                }
            } else {
                let maxVersion: Int32 = Int(q.subtype) == BARRY_QR_MODEL_1 ? 14 : 40
                guard (1...maxVersion).contains(q.version), (0...7).contains(q.mask), q.level < 4 else {
                    throw ExampleFailure("Invalid native QR model evidence.")
                }
            }
            qr = ["subtype": subtype, "version": q.version, "size_label": micro ? "M\(q.version)" : String(q.version),
                "level": q.level, "error_correction": qrLevels[Int(q.level)], "mask": q.mask,
                "corrected_codewords": q.corrected_codewords, "fnc1": q.fnc1,
                "application_indicator": q.application_indicator, "sequence_index": q.sequence_index,
                "sequence_count": q.sequence_count, "sequence_parity": q.sequence_parity]
        } else if q.subtype != 0 {
            throw ExampleFailure("Unexpected QR subtype on another native family.")
        }
        let dm: [String: Any] = ["has_text": d.has_text != 0, "payload": dmBytes,
            "payload_length": record.pointee.dm_payload_length, "rows": d.rows, "columns": d.columns,
            "eci": d.eci, "gs1": d.gs1 != 0, "corrected_codewords": d.corrected_codewords,
            "macro": d.macro, "sequence_index": d.sequence_index, "sequence_count": d.sequence_count,
            "sequence_file_id": d.sequence_file_id, "reader_programming": d.reader_programming != 0,
            "fnc1_position": d.fnc1_position, "application_indicator": d.application_indicator]
        let pdf = try p.map(pdfDetails)
        let aztec = try a.map(aztecDetails)
        let maxicode = try m.map(maxicodeDetails)
        let dataBarInfo = try dataBar.map(dataBarDetails)
        let dotCodeInfo = try dotCode.map(dotCodeDetails)
        let hanXinInfo = try hanXin.map(hanXinDetails)
        return ["symbology": symbology,
            "symbology_name": name,
            "symbology_label": hanXin != nil ? "Han Xin Code" : (retail != nil ? "EAN/UPC" : (dotCode != nil ? "DotCode" : name)),
            "has_text": hasText, "text": hasText ? text as Any : NSNull(),
            "display_text": hasText && (dataBarInfo != nil || dotCode?.pointee.gs1 == 1 || hanXin?.pointee.gs1 == 1)
                ? text.replacingOccurrences(of: "\u{1D}", with: "<GS>") as Any : NSNull(),
            "text_length": record.pointee.text_length,
            "bounds": ["left": record.pointee.left, "top": record.pointee.top,
                       "right": record.pointee.right, "bottom": record.pointee.bottom],
            "corners": [c.0, c.1, c.2, c.3, c.4, c.5, c.6, c.7],
            "fit_error": record.pointee.fit_error, "votes": record.pointee.votes,
            "scanlines": record.pointee.scanlines,
            "qr": qr.map { $0 as Any } ?? NSNull(),
            "data_matrix": symbology == 11 ? dm as Any : NSNull(),
            "pdf417": pdf.map { $0 as Any } ?? NSNull(),
            "aztec_info": aztec.map { $0 as Any } ?? NSNull(),
            "maxicode_info": maxicode.map { $0 as Any } ?? NSNull(),
            "data_bar_info": dataBarInfo.map { $0 as Any } ?? NSNull(),
            "dotcode_info": dotCodeInfo.map { $0 as Any } ?? NSNull(),
            "ean_upc_info": retailInfo.map { $0 as Any } ?? NSNull(),
            "itf_info": itfInfo.map { $0 as Any } ?? NSNull(),
            "han_xin_info": hanXinInfo.map { $0 as Any } ?? NSNull()]
    }
}
