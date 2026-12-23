// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
import Foundation
#if canImport(CoreGraphics)
import CoreGraphics
#endif

/// Text and geometry are snapshots, never references into a reusable record.
struct ScanReport {
    let complete: Bool
    let stop: UInt32
    let records: [[String: Any]]

    var summary: String {
        let reason: String
        switch stop {
        case 1: reason = "deadline"
        case 2: reason = "region limit"
        case 3: reason = "work limit"
        default: reason = "stop \(stop)"
        }
        let status = complete ? "Complete" : "Partial (\(reason))"
        return "\(status) · \(records.count) committed"
    }

    func json(frame: String, width: UInt32, height: UInt32) throws -> Data {
        try JSONSerialization.data(withJSONObject: ["frame": frame, "width": width, "height": height,
            "complete": complete, "stop": stop, "records": records] as [String: Any])
    }
}

/// One identity per activation and orientation. A resize changes only layout.
struct PreviewSession<Orientation: Equatable> {
    private var generation: UInt64 = 0
    private(set) var orientation: Orientation?
    var epoch: UInt64? { orientation == nil ? nil : generation }

    mutating func activate(_ value: Orientation) -> UInt64 {
        if orientation != value {
            generation += 1
            orientation = value
        }
        return generation
    }

    mutating func stop() { orientation = nil }

    func accepts(_ value: UInt64) -> Bool { epoch == value }
}

/// Fit the whole analyzed image above the results, including the edge pixels.
func previewRect(_ image: CGSize, in bounds: CGRect) -> CGRect {
    let scale = min(bounds.width / image.width, bounds.height / image.height)
    let width = image.width * scale, height = image.height * scale
    return CGRect(x: bounds.midX - width / 2, y: bounds.midY - height / 2, width: width, height: height)
}
