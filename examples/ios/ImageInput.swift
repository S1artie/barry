// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
import UIKit
import ImageIO

struct ExampleFailure: Error, LocalizedError {
    let message: String
    init(_ message: String) { self.message = message }
    var errorDescription: String? { message }
}

/// Independent, oriented grayscale pixels. Geometry and preview refer to this same frame.
struct ImageInput {
    let pixels: Data
    let width: Int
    let height: Int
    let preview: UIImage

    /// Reads frame zero only. Security-scoped access ends before this method returns.
    static func load(_ url: URL) throws -> ImageInput {
        let accessed = url.startAccessingSecurityScopedResource()
        defer { if accessed { url.stopAccessingSecurityScopedResource() } }
        guard let source = CGImageSourceCreateWithURL(url as CFURL,
            [kCGImageSourceShouldCache: false] as CFDictionary),
            let type = CGImageSourceGetType(source),
            ["public.png", "public.jpeg"].contains(type as String),
            let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
            let w = properties[kCGImagePropertyPixelWidth] as? NSNumber,
            let h = properties[kCGImagePropertyPixelHeight] as? NSNumber else {
            throw ExampleFailure("Cannot read PNG/JPEG frame 0. Choose a local readable PNG or JPEG.")
        }
        let width = w.intValue, height = h.intValue
        guard (1...65535).contains(width), (1...65535).contains(height),
            width * height <= 100_000_000 else {
            throw ExampleFailure("Image must be 1…65535 pixels per side and at most 100,000,000 pixels.")
        }
        // Inspect bounded source metadata rather than silently accepting ImageIO's
        // fallback when an encountered EXIF directory is malformed.
        let orientation = try EXIFOrientation.read(url)
        guard let image = CGImageSourceCreateImageAtIndex(source, 0,
            [kCGImageSourceShouldCacheImmediately: true] as CFDictionary),
            image.width == width, image.height == height else {
            throw ExampleFailure("PNG/JPEG decoding failed or decoded dimensions changed.")
        }
        // CoreGraphics composites straight alpha on opaque white before conversion.
        // No UIKit/display-sized redraw or thumbnail changes the original pixel grid.
        var rgba = [UInt8](repeating: 255, count: width * height * 4)
        try rgba.withUnsafeMutableBytes { storage in
            guard let context = CGContext(data: storage.baseAddress, width: width, height: height,
                bitsPerComponent: 8, bytesPerRow: width * 4,
                space: CGColorSpaceCreateDeviceRGB(),
                bitmapInfo: CGBitmapInfo.byteOrder32Big.rawValue | CGImageAlphaInfo.noneSkipLast.rawValue) else {
                throw ExampleFailure("Cannot allocate image conversion context.")
            }
            context.setFillColor(UIColor.white.cgColor)
            context.fill(CGRect(x: 0, y: 0, width: CGFloat(width), height: CGFloat(height)))
            context.interpolationQuality = .none
            // Bitmap storage row 0 is the source top row; no EXIF transform is applied here.
            context.draw(image, in: CGRect(x: 0, y: 0, width: CGFloat(width), height: CGFloat(height)))
        }
        let swapped = orientation >= 5
        let outWidth = swapped ? height : width, outHeight = swapped ? width : height
        var gray = Data(count: outWidth * outHeight)
        gray.withUnsafeMutableBytes { (destination: UnsafeMutableRawBufferPointer) in
            for y in 0..<height {
                for x in 0..<width {
                    let dx: Int, dy: Int
                    switch orientation {
                    case 2: dx = width - 1 - x; dy = y
                    case 3: dx = width - 1 - x; dy = height - 1 - y
                    case 4: dx = x; dy = height - 1 - y
                    case 5: dx = y; dy = x
                    case 6: dx = height - 1 - y; dy = x
                    case 7: dx = height - 1 - y; dy = width - 1 - x
                    case 8: dx = y; dy = width - 1 - x
                    default: dx = x; dy = y
                    }
                    let i = (y * width + x) * 4
                    destination[dy * outWidth + dx] = UInt8((299 * Int(rgba[i]) + 587 * Int(rgba[i + 1])
                        + 114 * Int(rgba[i + 2]) + 500) / 1000)
                }
            }
        }
        guard let provider = CGDataProvider(data: gray as CFData),
            let preview = CGImage(width: outWidth, height: outHeight, bitsPerComponent: 8,
                bitsPerPixel: 8, bytesPerRow: outWidth, space: CGColorSpaceCreateDeviceGray(),
                bitmapInfo: CGBitmapInfo(rawValue: 0), provider: provider,
                decode: nil, shouldInterpolate: false, intent: .defaultIntent) else {
            throw ExampleFailure("Cannot create normalized image preview.")
        }
        return ImageInput(pixels: gray, width: outWidth, height: outHeight,
                          preview: UIImage(cgImage: preview))
    }
}

/// Classic TIFF IFD0 only, bounded by the enclosing JPEG APP1/PNG eXIf segment.
/// No metadata offsets may wander into pixel data or allocate a metadata-sized buffer.
private enum EXIFOrientation {
    static func read(_ url: URL) throws -> Int {
        let file = try FileHandle(forReadingFrom: url)
        defer { try? file.close() }
        let size = try file.seekToEnd()
        func bytes(_ offset: UInt64, _ count: Int, end: UInt64? = nil) throws -> [UInt8] {
            let limit = min(end ?? size, size)
            guard offset <= limit, UInt64(count) <= limit - offset else {
                throw ExampleFailure("Truncated image orientation metadata.")
            }
            try file.seek(toOffset: offset)
            guard let data = try file.read(upToCount: count), data.count == count else {
                throw ExampleFailure("Cannot read image orientation metadata.")
            }
            return Array(data)
        }
        func u16(_ values: [UInt8], _ i: Int, little: Bool = false) -> UInt64 {
            little ? UInt64(values[i]) | UInt64(values[i + 1]) << 8
                : UInt64(values[i]) << 8 | UInt64(values[i + 1])
        }
        func u32(_ values: [UInt8], _ i: Int, little: Bool = false) -> UInt64 {
            little ? u16(values, i, little: true) | u16(values, i + 2, little: true) << 16
                : u16(values, i) << 16 | u16(values, i + 2)
        }
        func tiff(_ base: UInt64, _ end: UInt64) throws -> Int {
            let header = try bytes(base, 8, end: end)
            guard Array(header[0..<2]) == [0x49, 0x49] || Array(header[0..<2]) == [0x4d, 0x4d] else {
                throw ExampleFailure("Invalid EXIF byte order.")
            }
            let little = header[0] == 0x49
            guard u16(header, 2, little: little) == 42 else {
                throw ExampleFailure("Unsupported EXIF header (expected classic TIFF).")
            }
            let offset = u32(header, 4, little: little)
            guard offset >= 8, base <= end, offset <= end - base else {
                throw ExampleFailure("Invalid EXIF directory offset.")
            }
            let countBytes = try bytes(base + offset, 2, end: end)
            let count = u16(countBytes, 0, little: little)
            let directory = base + offset + 2
            guard directory <= end, count * 12 <= end - directory else {
                throw ExampleFailure("Truncated EXIF directory.")
            }
            for i in 0..<count {
                let entry = try bytes(directory + i * 12, 12, end: end)
                if u16(entry, 0, little: little) == 0x112 {
                    let orientation = u16(entry, 8, little: little)
                    guard u16(entry, 2, little: little) == 3,
                        u32(entry, 4, little: little) == 1, (1...8).contains(orientation) else {
                        throw ExampleFailure("Invalid EXIF orientation (expected inline SHORT 1…8).")
                    }
                    return Int(orientation)
                }
            }
            return 1
        }
        let first = try bytes(0, 2)
        if first == [0xff, 0xd8] {
            var cursor: UInt64 = 2
            while cursor < size {
                guard try bytes(cursor, 1)[0] == 0xff else {
                    throw ExampleFailure("Malformed JPEG marker before pixel data.")
                }
                cursor += 1
                var marker = try bytes(cursor, 1)[0]
                while marker == 0xff {
                    cursor += 1
                    marker = try bytes(cursor, 1)[0]
                }
                cursor += 1
                if marker == 0xda || marker == 0xd9 { return 1 }
                if marker == 1 || (0xd0...0xd7).contains(marker) { continue }
                let length = u16(try bytes(cursor, 2), 0)
                guard length >= 2, length <= size - cursor else {
                    throw ExampleFailure("Malformed/truncated JPEG metadata segment.")
                }
                let start = cursor + 2, end = cursor + length
                if marker == 0xe1, length >= 6,
                    try bytes(start, 4, end: end) == [0x45, 0x78, 0x69, 0x66] {
                    guard length >= 8, try bytes(start + 4, 2, end: end) == [0, 0] else {
                        throw ExampleFailure("Malformed JPEG EXIF header.")
                    }
                    return try tiff(start + 6, end)
                }
                cursor = end
            }
            return 1
        }
        if try bytes(0, 8) == [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a] {
            var cursor: UInt64 = 8
            while cursor < size {
                let header = try bytes(cursor, 8)
                let length = u32(header, 0), kind = u32(header, 4)
                let start = cursor + 8
                guard start <= size, size - start >= 4, length <= size - start - 4 else {
                    throw ExampleFailure("Malformed/truncated PNG metadata chunk.")
                }
                if kind == 0x65584966 { return try tiff(start, start + length) }
                if kind == 0x49444154 || kind == 0x49454e44 { return 1 }
                cursor = start + length + 4
            }
        }
        return 1
    }
}
