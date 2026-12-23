// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
import Barry
import CoreImage
import CoreVideo
import Foundation

enum ScanFailure: Error {
    case unavailable, invalidFrame, transport(Int32), preview
}

/// Construct, use and release on one thread. Never pass this owner to a task
/// that can resume on a different thread after suspension.
final class ScanOwner {
    private static let capacity = 32
    private let scanner: OpaquePointer
    private let records: UnsafeMutablePointer<BarryBarcode>
    private var selection = barry_symbology_selection_default()

    init(qrOnly: Bool = false) throws {
        guard barry_abi_version() == 16, barry_options_contract_version() == 6,
              barry_supported_symbologies() == 0xfee70,
              MemoryLayout<BarrySymbologySelection>.stride == 40,
              MemoryLayout<BarrySymbologySelection>.offset(of: \.databar_read_linked_component) == 36,
              MemoryLayout<BarryBarcode>.stride == 42632,
              MemoryLayout<BarryBarcode>.alignment == 8,
              let scanner = barry_scanner_new(0) else { throw ScanFailure.unavailable }
        self.scanner = scanner
        records = .allocate(capacity: Self.capacity)
        records.initialize(repeating: BarryBarcode(), count: Self.capacity)
        if qrOnly { selection.enabled = 1 << (BARRY_QR_CODE - 1) }
    }

    deinit {
        barry_scanner_free(scanner)
        records.deinitialize(count: Self.capacity)
        records.deallocate()
    }

    func scan(_ pixels: UnsafePointer<UInt8>?, length: Int, width: UInt32, height: UInt32,
              stride: Int, budget: UInt64, submitted: Double) throws -> ScanReport {
        var count = 0
        var complete: UInt8 = 0
        var stop: UInt32 = 0
        var elapsed = 0.0, localization = 0.0
        var execution = BarryExecutionInfo()
        let status = barry_scan_gray(scanner, pixels, length, width, height, stride,
            budget, selection, submitted, UInt32(Self.capacity), records, Self.capacity,
            &count, &complete, &stop, &elapsed, &localization, &execution)
        guard status == Int32(BARRY_OK) else { throw ScanFailure.transport(status) }
        return ScanReport(complete: complete != 0, stop: stop,
                          records: (0..<count).map { copyRead(records.advanced(by: $0)) })
    }

    func scan(_ pixels: Data, width: UInt32, height: UInt32, budget: UInt64, submitted: Double) throws -> ScanReport {
        try pixels.withUnsafeBytes { bytes in
            try scan(bytes.bindMemory(to: UInt8.self).baseAddress, length: bytes.count,
                     width: width, height: height, stride: Int(width), budget: budget, submitted: submitted)
        }
    }
}

/// One running scan and one replaceable pending frame. Hand off a rendered
/// snapshot, never an overlay on an unrelated, newer camera preview.
final class NativeScan {
    private typealias Frame = (pixels: CVPixelBuffer, epoch: UInt64, submitted: Double)
    private let condition = NSCondition()
    private let deliver: (UInt64, CGImage?, String) -> Void
    private var activeEpoch: UInt64?
    private var pending: Frame?
    private var started = false
    private var closed = false

    init(deliver: @escaping (UInt64, CGImage?, String) -> Void) {
        self.deliver = deliver
    }

    func activate(_ epoch: UInt64?) {
        condition.lock()
        defer { condition.unlock() }
        guard !closed else { return }
        activeEpoch = epoch
        pending = nil
    }

    func isActive(_ epoch: UInt64) -> Bool {
        condition.lock()
        defer { condition.unlock() }
        return activeEpoch == epoch
    }

    func submit(_ pixels: CVPixelBuffer, epoch: UInt64) {
        let submitted = barry_clock_now()
        condition.lock()
        defer { condition.unlock() }
        guard activeEpoch == epoch else { return }
        pending = (pixels, epoch, submitted)
        if !started {
            started = true
            Thread { self.run() }.start()
        }
        condition.signal()
    }

    func close() {
        condition.lock()
        defer { condition.unlock() }
        closed = true
        activeEpoch = nil
        pending = nil
        condition.signal()
    }

    private func takeFrame() -> Frame? {
        condition.lock()
        defer { condition.unlock() }
        while !closed && pending == nil { condition.wait() }
        let frame = pending
        pending = nil
        return frame
    }

    private func run() {
        var owner: ScanOwner?
        let context = CIContext()
        while let frame = takeFrame() {
            guard isActive(frame.epoch) else { continue }
            autoreleasepool {
                do {
                    if owner == nil { owner = try ScanOwner() }
                    let report = try analyze(frame, owner: owner!)
                    guard isActive(frame.epoch) else { return }
                    let image = CIImage(cvPixelBuffer: frame.pixels)
                    guard let preview = context.createCGImage(image, from: image.extent) else {
                        throw ScanFailure.preview
                    }
                    let json = try report.json(frame: String(frame.submitted), width: UInt32(preview.width),
                                               height: UInt32(preview.height))
                    let detail = "250 ms · \(report.summary)\n" + String(decoding: json, as: UTF8.self)
                    // Back-pressure: at most one snapshot awaiting the UI. No
                    // condition lock is held, and close() never waits on the worker.
                    DispatchQueue.main.sync { deliver(frame.epoch, preview, detail) }
                } catch {
                    owner = nil
                    DispatchQueue.main.sync { deliver(frame.epoch, nil, "Scan failed: \(error)") }
                }
            }
        }
    }

    private func analyze(_ frame: Frame, owner: ScanOwner) throws -> ScanReport {
        let pixels = frame.pixels
        let format = CVPixelBufferGetPixelFormatType(pixels)
        guard format == kCVPixelFormatType_420YpCbCr8BiPlanarFullRange ||
              format == kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange,
              CVPixelBufferIsPlanar(pixels), CVPixelBufferGetPlaneCount(pixels) == 2 else {
            throw ScanFailure.invalidFrame
        }
        let width = CVPixelBufferGetWidth(pixels), height = CVPixelBufferGetHeight(pixels)
        let stride = CVPixelBufferGetBytesPerRowOfPlane(pixels, 0)
        guard (1...65535).contains(width), (1...65535).contains(height), stride >= width,
              width * height <= 100_000_000,
              CVPixelBufferGetWidthOfPlane(pixels, 0) == width,
              CVPixelBufferGetHeightOfPlane(pixels, 0) == height else { throw ScanFailure.invalidFrame }
        let (rows, rowsOverflow) = (height - 1).multipliedReportingOverflow(by: stride)
        let (length, lengthOverflow) = rows.addingReportingOverflow(width)
        guard !rowsOverflow, !lengthOverflow,
              CVPixelBufferLockBaseAddress(pixels, .readOnly) == kCVReturnSuccess else { throw ScanFailure.invalidFrame }
        defer { CVPixelBufferUnlockBaseAddress(pixels, .readOnly) }
        guard let base = CVPixelBufferGetBaseAddressOfPlane(pixels, 0) else { throw ScanFailure.invalidFrame }
        return try owner.scan(base.assumingMemoryBound(to: UInt8.self), length: length,
                              width: UInt32(width), height: UInt32(height), stride: stride,
                              budget: 250, submitted: frame.submitted)
    }
}
