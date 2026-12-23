// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
import Barry
import Foundation

// Synchronous CLI: one owner thread from creation through cleanup. In an
// app, keep this work on a dedicated thread, not the UI or a hopping task.
func scan(_ pixels: Data) -> Int32 {
    let selection = barry_symbology_selection_default()
    guard barry_abi_version() == 16, barry_options_contract_version() == 6,
          barry_supported_symbologies() == selection.enabled,
          MemoryLayout<BarrySymbologySelection>.stride == 40,
          MemoryLayout<BarryBarcode>.stride == 42632,
          let scanner = barry_scanner_new(0) else {
        print("Incompatible Barry runtime or scanner unavailable")
        return 2
    }
    defer { barry_scanner_free(scanner) }
    let capacity = 32
    let records = UnsafeMutablePointer<BarryBarcode>.allocate(capacity: capacity)
    records.initialize(repeating: BarryBarcode(), count: capacity)
    defer {
        records.deinitialize(count: capacity)
        records.deallocate()
    }
    var count = 0
    var complete: UInt8 = 0
    var stop: UInt32 = 0
    var elapsed = 0.0, localization = 0.0
    var execution = BarryExecutionInfo()
    let status = pixels.withUnsafeBytes { (bytes: UnsafeRawBufferPointer) in
        barry_scan_gray(scanner, bytes.bindMemory(to: UInt8.self).baseAddress, bytes.count,
                        405, 100, 405, 0, selection, 0, UInt32(capacity), records, capacity,
                        &count, &complete, &stop, &elapsed, &localization, &execution)
    }
    guard status == Int32(BARRY_OK), (0...capacity).contains(count) else {
        print("Scan error: \(status)")
        return 2
    }
    if complete == 0 { print("Partial scan: stop=\(stop), committed=\(count)") }
    guard count > 0 else {
        print(complete == 0 ? "No committed records yet" : "Completed empty scan")
        return 1
    }
    for i in 0..<count {
        let record = records.advanced(by: i)
        guard record.pointee.symbology == UInt32(BARRY_CODE_39) else { continue }
        // text is the first field. Borrow exactly text_length bytes, not a C string.
        let length = Int(record.pointee.text_length)
        guard length <= 8192 else { return 2 }
        let payload = UnsafeRawBufferPointer(start: record, count: length)
        guard let text = String(bytes: payload, encoding: .utf8) else { return 2 }
        print("Code 39: \(text)")
        if payload.elementsEqual("BARRY".utf8) { return 0 }
    }
    print("Unexpected symbology or payload")
    return 1
}

guard CommandLine.arguments.count == 2,
      let pixels = try? Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[1])),
      pixels.count == 405 * 100 else {
    print("Pass a readable 405 × 100 Gray8 file (405-byte stride)")
    exit(2)
}
exit(scan(pixels))
