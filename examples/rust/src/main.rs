// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

use std::env;
use std::path::Path;
use std::process::ExitCode;

use barry::{GrayFrame, ScanOptions, Scanner};
use image::{DynamicImage, GenericImageView, GrayImage, ImageDecoder, ImageFormat, ImageReader, Limits};

mod exif;

const MAX_DIMENSION: u32 = 65_535;
const MAX_PIXELS: u64 = 100_000_000;

fn load_gray(path: &Path) -> Result<GrayImage, String> {
    let expected_orientation = exif::orientation(path)
        .map_err(|error| format!("invalid image metadata in {}: {error}", path.display()))?;
    let mut reader = ImageReader::open(path)
        .map_err(|error| format!("cannot open {}: {error}", path.display()))?
        .with_guessed_format()
        .map_err(|error| format!("cannot identify {}: {error}", path.display()))?;
    if !matches!(reader.format(), Some(ImageFormat::Png | ImageFormat::Jpeg)) {
        return Err(format!("{} is not a supported PNG or JPEG image", path.display()));
    }
    let mut limits = Limits::default();
    limits.max_image_width = Some(MAX_DIMENSION);
    limits.max_image_height = Some(MAX_DIMENSION);
    // Bound codec allocations even before the explicit pixel-count preflight.
    limits.max_alloc = Some(MAX_PIXELS * 16);
    reader.limits(limits);
    let mut decoder = reader.into_decoder()
        .map_err(|error| format!("cannot read image header in {}: {error}", path.display()))?;
    let (width, height) = decoder.dimensions();
    if width == 0 || height == 0 || width > MAX_DIMENSION || height > MAX_DIMENSION
        || u64::from(width) * u64::from(height) > MAX_PIXELS
    {
        return Err(format!(
            "{} has unsupported dimensions {width}x{height}; each dimension must be 1..={MAX_DIMENSION} and the image at most {MAX_PIXELS} pixels",
            path.display(),
        ));
    }
    let orientation = decoder.orientation()
        .map_err(|error| format!("cannot read image orientation in {}: {error}", path.display()))?;
    if orientation.to_exif() != expected_orientation {
        return Err(format!("codec orientation differs from validated metadata in {}", path.display()));
    }
    let decoded = DynamicImage::from_decoder(decoder)
        .map_err(|error| format!("cannot decode {}: {error}", path.display()))?;
    if decoded.dimensions() != (width, height) {
        return Err(format!("{} changed dimensions during decoding", path.display()));
    }
    let mut gray = GrayImage::new(width, height);
    for (x, y, pixel) in decoded.pixels() {
        let [red, green, blue, alpha] = pixel.0.map(u32::from);
        let composite = |channel| (channel * alpha + 255 * (255 - alpha) + 127) / 255;
        let luminance = (299 * composite(red) + 587 * composite(green)
            + 114 * composite(blue) + 500) / 1000;
        gray.put_pixel(x, y, image::Luma([luminance as u8]));
    }
    drop(decoded);
    // Orientation acts only on the final grayscale plane, never a second RGBA frame.
    let mut normalized = DynamicImage::ImageLuma8(gray);
    normalized.apply_orientation(orientation);
    Ok(normalized.into_luma8())
}

fn run(path: &Path) -> Result<(), String> {
    // Complete decoding and normalization before allocating the native scanner.
    let gray = load_gray(path)?;
    let (width, height) = gray.dimensions();
    let frame = GrayFrame::packed(gray.as_raw(), width, height)
        .map_err(|error| format!("invalid normalized frame: {error}"))?;
    let mut scanner = Scanner::try_new()
        .map_err(|error| format!("could not start Barry: {error}"))?;
    let result = scanner.scan_frame(frame, ScanOptions::default())
        .map_err(|error| format!("Barry could not scan {}: {error}", path.display()))?;
    println!("Dimensions: {width}x{height}");
    // A deadline does not revoke records already committed.
    for record in &result.barcodes {
        println!("Family: {:?}", record.family());
        match record.text_view() {
            Some(text) => println!("Text: {text:?}"), // "" is available; escape GS/NUL for display.
            None => println!("Text unavailable"),
        }
        if let Some(bytes) = record.exact_payload() {
            println!("Exact payload ({} bytes): {bytes:02x?}", bytes.len());
        }
        if let Some(info) = record.ean_upc_info {
            println!("{} (supplement: {})", info.subtype.as_str(),
                record.ean_upc_supplement().unwrap_or("none"));
        }
        if let Some(info) = &record.data_bar_info {
            let linkage = match info.linkage {
                barry::DataBarLinkage::Standalone => "Standalone",
                barry::DataBarLinkage::LinkedUnread => "Linked component unread — primary only",
                barry::DataBarLinkage::CcA => "CC-A",
                barry::DataBarLinkage::CcB => "CC-B",
            };
            println!("GS1 DataBar {:?} ({linkage})", info.layout);
            for packet in &info.extra_packets {
                println!("  transmission {}: {:02x?}", packet.identifier, packet.bytes);
            }
        }
        if let Some(info) = &record.maxicode_info {
            if info.mode == 6 { println!("MaxiCode mode 6: Scanner-programming data (not executed)"); }
        }
        if let Some(info) = &record.dotcode_info {
            if info.reader_programming { println!("DotCode scanner-programming data (not executed)"); }
        }
    }
    if !result.complete {
        println!("Incomplete ({:?}); an empty result is inconclusive.", result.stop_reason);
    } else if result.barcodes.is_empty() {
        println!("Configured passes completed without a read.");
    }
    // Keep every field available for inspection, including geometry and typed controls.
    println!("{result:#?}");
    Ok(())
}

fn main() -> ExitCode {
    let mut arguments = env::args_os();
    let executable = arguments.next().unwrap_or_else(|| "barry-image-example".into());
    let image = match (arguments.next(), arguments.next()) {
        (Some(image), None) => image,
        _ => {
            eprintln!("Usage: {} IMAGE", Path::new(&executable).display());
            return ExitCode::from(2);
        }
    };
    // Operational startup errors return through try_new. A panic ends this run;
    // unwind drops the owner and drains its workers. Never replay or reuse it.
    match std::panic::catch_unwind(|| run(Path::new(&image))) {
        Ok(Ok(())) => ExitCode::SUCCESS,
        Ok(Err(error)) => {
            eprintln!("barry-image-example: {error}");
            ExitCode::FAILURE
        }
        Err(payload) => {
            let message = payload.downcast_ref::<String>().map(String::as_str)
                .or_else(|| payload.downcast_ref::<&str>().copied())
                .unwrap_or("unknown internal failure");
            eprintln!("barry-image-example: image processing or Barry failed: {message}; check the image and available system resources");
            ExitCode::FAILURE
        }
    }
}
