// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
import Barry
import CoreVideo
import Foundation

/// One running scan and one replaceable pending frame. Only the worker thread
/// creates, uses and retires a Barry scanner; the capture queue only submits.
final class NativeScan {
    private typealias Frame = (pixels: CVPixelBuffer, epoch: UInt64)
    private let condition = NSCondition()
    private let unavailable: ((UInt64) -> Void)?
    private let deliver: (UInt64, String) -> Void
    private var activeEpoch: UInt64?
    private var pending: Frame?
    private var started = false
    private var closed = false

    init(unavailable: ((UInt64) -> Void)? = nil, deliver: @escaping (UInt64, String) -> Void) {
        self.unavailable = unavailable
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
        condition.lock()
        defer { condition.unlock() }
        guard activeEpoch == epoch else { return }
        pending = (pixels, epoch)
        if !started {
            started = true
            Thread { self.run() }.start()
        }
        condition.signal()
    }

    func close() {
        condition.lock()
        defer { condition.unlock() }
        guard !closed else { return }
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

    private enum Outcome {
        case empty, text(String), unavailable
    }

    private func run() {
        var owner: Owner?
        var failedEpoch: UInt64?
        var lastDelivery: (epoch: UInt64, text: String)?
        while let (epoch, outcome) = autoreleasepool(invoking: { () -> (UInt64, Outcome)? in
            guard let frame = takeFrame() else { return nil }
            guard frame.epoch != failedEpoch, isActive(frame.epoch) else { return (frame.epoch, .empty) }
            return (frame.epoch, Self.analyze(frame.pixels, owner: &owner))
        }) {
            // Neither the result nor its delivery retains the input buffer.
            switch outcome {
            case .unavailable:
                owner = nil
                failedEpoch = epoch
                if isActive(epoch) { unavailable?(epoch) }
            case .text(let text) where isActive(epoch):
                if let last = lastDelivery, last.epoch == epoch, last.text.utf8.elementsEqual(text.utf8) { continue }
                lastDelivery = (epoch, text)
                deliver(epoch, text)
            default:
                break
            }
        }
    }

    private static func analyze(_ pixels: CVPixelBuffer, owner: inout Owner?) -> Outcome {
        let format = CVPixelBufferGetPixelFormatType(pixels)
        guard format == kCVPixelFormatType_420YpCbCr8BiPlanarFullRange ||
              format == kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange,
              CVPixelBufferIsPlanar(pixels), CVPixelBufferGetPlaneCount(pixels) == 2 else { return .empty }
        let width = CVPixelBufferGetWidth(pixels), height = CVPixelBufferGetHeight(pixels)
        let stride = CVPixelBufferGetBytesPerRowOfPlane(pixels, 0)
        guard (1...65535).contains(width), (1...65535).contains(height), stride >= width,
              width * height <= 100_000_000,
              CVPixelBufferGetWidthOfPlane(pixels, 0) == width,
              CVPixelBufferGetHeightOfPlane(pixels, 0) == height else { return .empty }
        let (rows, rowsOverflow) = (height - 1).multipliedReportingOverflow(by: stride)
        let (length, lengthOverflow) = rows.addingReportingOverflow(width)
        guard !rowsOverflow, !lengthOverflow,
              CVPixelBufferLockBaseAddress(pixels, .readOnly) == kCVReturnSuccess else { return .empty }
        defer { CVPixelBufferUnlockBaseAddress(pixels, .readOnly) }
        guard let base = CVPixelBufferGetBaseAddressOfPlane(pixels, 0) else { return .empty }
        if owner == nil { owner = Owner() }
        guard let owner = owner else { return .unavailable }
        return owner.scan(base.assumingMemoryBound(to: UInt8.self), length: length,
                          width: UInt32(width), height: UInt32(height), stride: stride)
    }

    private final class Owner {
        private static let capacity = 32
        private let scanner: OpaquePointer
        private let selection: BarrySymbologySelection
        private let records: UnsafeMutablePointer<BarryBarcode>

        init?() {
            guard barry_abi_version() == 16, barry_options_contract_version() == 6,
                  barry_supported_symbologies() == 0xfee70,
                  MemoryLayout<BarrySymbologySelection>.stride == 40,
                  MemoryLayout<BarrySymbologySelection>.offset(of: \.databar_read_linked_component) == 36,
                  MemoryLayout<BarryBarcode>.stride == 42632,
                  MemoryLayout<BarryBarcode>.alignment == 8,
                  let scanner = barry_scanner_new(0) else { return nil }
            self.scanner = scanner
            selection = barry_symbology_selection_default()
            records = .allocate(capacity: Self.capacity)
            records.initialize(repeating: BarryBarcode(), count: Self.capacity)
        }

        deinit {
            barry_scanner_free(scanner)
            records.deinitialize(count: Self.capacity)
            records.deallocate()
        }

        func scan(_ pixels: UnsafePointer<UInt8>, length: Int, width: UInt32, height: UInt32, stride: Int) -> Outcome {
            var count = 0
            var complete: UInt8 = 0
            var stop: UInt32 = 0
            var elapsed = 0.0, localization = 0.0
            var execution = BarryExecutionInfo()
            let status = barry_scan_gray(scanner, pixels, length, width, height, stride,
                250, selection, 0, UInt32(Self.capacity), records, Self.capacity,
                &count, &complete, &stop, &elapsed, &localization, &execution)
            guard status == 0, (0...Self.capacity).contains(count) else { return .unavailable }
            for index in 0..<count {
                let record = records.advanced(by: index)
                let size = Int(record.pointee.text_length)
                let maximum = record.pointee.symbology == UInt32(BARRY_HAN_XIN) ? 13056 : 8192
                guard size > 0, size <= maximum else { continue }
                // The first field of BarryBarcode is counted UTF-8, not a C string.
                let bytes = UnsafeRawBufferPointer(start: record, count: size)
                if let text = String(bytes: bytes, encoding: .utf8) { return .text(text) }
            }
            return .empty
        }
    }
}
