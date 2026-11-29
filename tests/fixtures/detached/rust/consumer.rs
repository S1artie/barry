// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Standalone native client. Pass the inflated public ean_13-000000.gray fixture.

use barry::{DecodeOptions, ExecutionOptions, GrayFrame, InitError, LocalizationOptions,
            LocalizationStop, Quad, RegionDecoder, ScanError, ScanOptions, Scanner, Symbology,
            SymbologySet, OPTIONS_CONTRACT_VERSION};
use std::{env, error::Error, fs};

fn main() -> Result<(), Box<dyn Error>> {
    let pixels = fs::read(env::args_os().nth(1).ok_or("expected raw EAN fixture path")?)?;
    const WIDTH: usize = 1024;
    const HEIGHT: usize = 768;
    const STRIDE: usize = WIDTH + 13;
    const OFFSET: usize = 7;
    assert_eq!(pixels.len(), WIDTH * HEIGHT);
    let frame = GrayFrame::packed(&pixels, WIDTH as u32, HEIGHT as u32)?;
    let mut parent = vec![0; OFFSET + (HEIGHT - 1) * STRIDE + WIDTH];
    for (dst, src) in parent[OFFSET..].chunks_mut(STRIDE).zip(pixels.chunks_exact(WIDTH)) {
        dst[..WIDTH].copy_from_slice(src);
    }
    let window_bytes = &parent[OFFSET..];
    let window = GrayFrame::strided(window_bytes, WIDTH as u32, HEIGHT as u32, STRIDE)?;
    assert!(matches!(GrayFrame::strided(&window_bytes[..window_bytes.len() - 1],
        WIDTH as u32, HEIGHT as u32, STRIDE), Err(ScanError::BufferTooSmall)));
    assert!(matches!(Scanner::try_with_execution_options(ExecutionOptions { max_participants: usize::MAX }),
        Err(InitError::InvalidExecutionOptions { requested: usize::MAX, .. })));

    let mut scanner = Scanner::try_new()?;
    let capability = scanner.supported_symbologies();
    assert_eq!(OPTIONS_CONTRACT_VERSION, 5);
    assert_eq!(capability.iter().collect::<SymbologySet>(), capability);
    let ean: SymbologySet = [Symbology::EanUpc].into_iter().collect();
    let options = ScanOptions { symbologies: Some(ean.into()), ..ScanOptions::default() };
    assert!(matches!(scanner.scan_gray(&[], 1, 1, 1, options), Err(ScanError::BufferTooSmall)));
    let empty = scanner.scan_frame(frame, ScanOptions {
        symbologies: Some(SymbologySet::EMPTY.into()), ..options
    })?;
    assert!(empty.complete && empty.barcodes.is_empty());
    let deadline = scanner.scan_frame(GrayFrame::packed(&[255], 1, 1)?, ScanOptions {
        budget_ms: 1, ..ScanOptions::default()
    })?;
    assert!(!deadline.complete && deadline.barcodes.is_empty());
    assert_eq!(deadline.stop_reason, LocalizationStop::Deadline);

    let packed = scanner.scan_frame(frame, options)?;
    let strided = scanner.scan_frame(window, options)?;
    assert_eq!(packed.barcodes, strided.barcodes);
    let found = scanner.find_regions_frame(window, LocalizationOptions {
        symbologies: options.symbologies, ..LocalizationOptions::default()
    })?;
    drop(scanner);
    let record = packed.barcodes.iter().find(|b| b.text_view() == Some("4004282542797"))
        .ok_or("missing known EAN in packed/windowed full scans")?;
    assert_eq!(record.family(), Some(Symbology::EanUpc));
    assert_eq!(record.exact_payload(), None);

    let mut decoder = RegionDecoder::try_new()?;
    let decode = DecodeOptions { symbologies: options.symbologies, ..DecodeOptions::default() };
    // Separate calls on the same immutable pixels; localization is not charged a second time.
    let supplied = decoder.decode_regions_frame(window, &found.regions, decode)?;
    assert_eq!(supplied.localization_ms, 0.0);
    assert!(supplied.barcodes.iter().any(|b| b.text_view() == record.text_view()));
    let [ax, ay, bx, by, cx, cy, dx, dy] = record.corners;
    assert!(matches!(Quad::from_corners([ax, ay, cx, cy, bx, by, dx, dy]),
        Err(ScanError::InvalidDecodingRegion)));
    let readable = Quad::from_corners([dx, dy, cx, cy, bx, by, ax, ay])?;
    assert_eq!(readable.corners(), &record.corners);
    let unread = Quad::from_corners([-3., -4., 8., -4., 8., 8., -3., 8.])?;
    let batch = decoder.decode_quads_frame(window, &[unread, readable], decode)?;
    drop(decoder);
    assert_eq!(batch.localization_ms, 0.0);
    assert_eq!(batch.barcodes.len(), 1);
    assert_eq!(batch.barcodes[0].text_view(), Some("4004282542797"));
    println!("EAN=4004282542797; offset/stride parity; supplied=1; stop={:?}; capabilities={:#x}",
             batch.stop_reason, capability.bits());
    Ok(())
}
