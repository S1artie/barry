// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
import Barry
import Foundation

@main
struct Images {
    static func main() {
        var paths = CommandLine.arguments.dropFirst()
        var budget: UInt64 = 5000
        if paths.first == "--deadline-ms" {
            paths = paths.dropFirst()
            guard let argument = paths.first, argument.utf8.allSatisfy({ (48...57).contains($0) }),
                  let value = UInt64(argument), value > 0 else { usage() }
            budget = value
            paths = paths.dropFirst()
        }
        let qrOnly = paths.first == "--qr-only"
        if qrOnly { paths = paths.dropFirst() }
        guard let first = paths.first, !first.hasPrefix("--") else { usage() }
        do {
            let scanner = try ScanOwner(qrOnly: qrOnly)
            for path in paths {
                try autoreleasepool {
                    let submitted = barry_clock_now()
                    var width: UInt32 = 0, height: UInt32 = 0
                    guard let image = readGrayImage(path, &width, &height) else { throw ScanFailure.invalidFrame }
                    let report = try scanner.scan(image, width: width, height: height,
                                                  budget: budget, submitted: submitted)
                    let json = try report.json(frame: path, width: width, height: height)
                    print(String(decoding: json, as: UTF8.self))
                }
            }
        } catch {
            fputs("Image scan failed: \(error)\n", stderr)
            exit(2)
        }
    }

    static func usage() -> Never {
        fputs("ImagesSwift [--deadline-ms positive_integer] [--qr-only] image ...\n", stderr)
        exit(2)
    }
}
