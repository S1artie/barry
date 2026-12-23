// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

use std::path::Path;

use image::{DynamicImage, GenericImageView, GrayImage, ImageDecoder, ImageFormat, ImageReader, Limits};

use crate::exif;

const MAX_DIMENSION: u32 = 65_535;
const MAX_PIXELS: u64 = 100_000_000;

pub(crate) fn load_gray(path: &Path) -> Result<GrayImage, String> {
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
