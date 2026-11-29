// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Checked inputs for synchronous grayscale and supplied-polygon operations.

use crate::{canonical_corners, validate_image, ScanError};

/// A borrowed, one-byte-per-pixel grayscale plane with contiguous columns.
///
/// Copying the view does not copy the pixels. Coordinates in every result are
/// relative to the submitted view, even when its first byte is inside a larger
/// allocation. Map the pixel origin (and any display rotation) separately.
///
/// ```
/// use barry::{GrayFrame, ScanOptions, Scanner};
/// # fn example() -> Result<(), Box<dyn std::error::Error>> {
/// let plane = [255; 8 * 6]; // six rows, eight bytes between row starts
/// let (x, y) = (2, 1);
/// let roi = GrayFrame::strided(&plane[y * 8 + x..], 4, 5, 8)?;
/// let result = Scanner::new().scan_frame(roi, ScanOptions::default())?;
/// for barcode in result.barcodes {
///     let mut parent_corners = barcode.corners;
///     for point in parent_corners.chunks_exact_mut(2) {
///         point[0] += x as f64;
///         point[1] += y as f64;
///     }
///     // Draw parent_corners on the parent frame, not the cropped view.
/// }
/// # Ok(())
/// # }
/// ```
#[derive(Clone, Copy)]
pub struct GrayFrame<'a> {
    data: &'a [u8],
    width: u32,
    height: u32,
    stride: usize,
}

impl<'a> GrayFrame<'a> {
    /// Borrow packed rows; the row stride is exactly `width` bytes.
    pub fn packed(data: &'a [u8], width: u32, height: u32) -> Result<Self, ScanError> {
        Self::strided(data, width, height, width as usize)
    }

    /// Borrow visible pixels starting at `data[0]`, with `stride` bytes between
    /// row starts. Only `(height - 1) * stride + width` bytes are required:
    /// neither a copy nor padding after the final row is necessary. Construction
    /// rejects unsupported dimensions, row strides and insufficient storage.
    pub fn strided(data: &'a [u8], width: u32, height: u32, stride: usize) -> Result<Self, ScanError> {
        validate_image(data.len(), width, height, stride)?;
        Ok(Self { data, width, height, stride })
    }

    pub(crate) fn parts(self) -> (&'a [u8], u32, u32, usize) {
        (self.data, self.width, self.height, self.stride)
    }
}

/// A checked input quadrilateral in submitted-frame pixel coordinates. No
/// bounding rectangle or image clipping is implied. Supplied decoding reports
/// successful reads sorted by (top, left, text), not one record per proposal.
/// For strict proposal attribution submit each quad separately, with its own
/// budget; do not zip input quads with the result list.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Quad {
    corners: [f64; 8],
}

impl Quad {
    /// Accept four finite `(x, y)` perimeter pairs in either winding and from
    /// any corner. The polygon must be strictly convex with area above `1e-9`
    /// square pixels. Coordinates may be outside the submitted image.
    pub fn from_corners(corners: [f64; 8]) -> Result<Self, ScanError> {
        Ok(Self { corners: canonical_corners(&corners)? })
    }

    /// Borrow the unclipped perimeter, clockwise in image coordinates (y down),
    /// starting at the smallest `(y, x)` corner.
    pub fn corners(&self) -> &[f64; 8] {
        &self.corners
    }
}

#[cfg(all(test, not(target_arch = "wasm32")))]
mod tests {
    use super::*;
    use crate::pdf417::test_images::{body_iou, rectangle, Raster, VECTORS};
    use crate::{DecodeOptions, LocalizationOptions, LocalizationStop, RegionDecoder, ScanOptions,
        Scanner, Symbology, SymbologySet};

    #[test]
    fn packed_and_strided_borrow_only_need_the_last_pixel() {
        let parent = [7; 15];
        let bytes = &parent[3..];
        for frame in [GrayFrame::packed(bytes, 4, 3).unwrap(),
                      GrayFrame::strided(bytes, 2, 3, 5).unwrap()] {
            assert_eq!(frame.parts().0.as_ptr(), bytes.as_ptr());
        }
        assert_eq!(GrayFrame::packed(&bytes[..11], 4, 3).err(), Some(ScanError::BufferTooSmall));
    }

    #[test]
    fn invalid_frame_errors_agree_with_all_raw_entry_points() {
        let mut scanner = Scanner::new();
        let mut decoder = RegionDecoder::new();
        let bytes = [0; 11];
        for (width, height, stride, expected) in [
            (0, 1, 1, ScanError::InvalidDimensions),
            (1, 65536, 1, ScanError::InvalidDimensions),
            (10001, 10000, 10001, ScanError::InvalidDimensions),
            (3, 2, 2, ScanError::InvalidStride),
            (2, 3, 5, ScanError::BufferTooSmall),
            (1, 4, usize::MAX / 2, ScanError::BufferTooSmall),
        ] {
            assert_eq!(GrayFrame::strided(&bytes, width, height, stride).err(), Some(expected));
            assert_eq!(scanner.scan_gray(&bytes, width, height, stride, ScanOptions::default()).err(), Some(expected));
            assert_eq!(scanner.find_regions_gray(&bytes, width, height, stride, LocalizationOptions::default()).err(), Some(expected));
            assert_eq!(decoder.decode_regions_gray(&bytes, width, height, stride, &[], DecodeOptions::default()).err(), Some(expected));
        }
    }

    #[test]
    fn checked_quad_normalizes_without_clipping_and_rejects_invalid_perimeters() {
        let expected = [-2., -1., 3., 0., 4., 3., -1., 2.];
        let reversed = [4., 3., 3., 0., -2., -1., -1., 2.];
        for perimeter in [expected, reversed] {
            assert_eq!(Quad::from_corners(perimeter).unwrap().corners(), &expected);
        }
        for invalid in [[0., 0., 1., 1., 0., 1., 1., 0.], [0.; 8],
                        [0., 0., 1e-6, 0., 1e-6, 1e-6, 0., 1e-6],
                        [0., 0., 2., 0., 2., 1., f64::NAN, 1.]] {
            assert_eq!(Quad::from_corners(invalid), Err(ScanError::InvalidDecodingRegion));
        }
    }

    #[test]
    fn supplied_count_and_raw_geometry_validation_precede_deadline() {
        let frame = GrayFrame::packed(&[255], 1, 1).unwrap();
        let quad = Quad::from_corners([0., 0., 1., 0., 1., 1., 0., 1.]).unwrap();
        let options = DecodeOptions { budget_ms: 1, symbologies: Some(SymbologySet::EMPTY.into()) };
        let mut decoder = RegionDecoder::new();
        assert_eq!(decoder.decode_quads_frame(frame, &[quad; 129], options).err(),
            Some(ScanError::TooManyDecodingRegions));
        let mut bow_tie = rectangle(0, 0, 1, 1);
        bow_tie.corners = [0., 0., 1., 1., 0., 1., 1., 0.];
        assert_eq!(decoder.decode_regions_frame(frame, &[bow_tie], options).err(),
            Some(ScanError::InvalidDecodingRegion));
        let expired = decoder.decode_quads_frame(frame, &[quad; 128], options).unwrap();
        assert!(!expired.complete && expired.barcodes.is_empty());
        assert_eq!(expired.stop_reason, LocalizationStop::Deadline);
        let empty = decoder.decode_quads_frame(frame, &[], DecodeOptions::default()).unwrap();
        assert!(empty.complete && empty.barcodes.is_empty());
    }

    #[test]
    fn offset_crop_matches_packed_raw_calls_and_does_not_zip_partial_matches() {
        // Offset both axes in a padded parent. The last accessible byte is the
        // ROI's bottom-right pixel. The packed control has identical visible rows.
        let (x, y) = (11, 7);
        let (width, height) = (640, 480);
        let mut parent = Raster::new(width + x, height + y);
        let parent_body = parent.pdf(2, 96 + x as usize, 160 + y as usize);
        let slice = &parent.pixels[y as usize * parent.stride + x as usize..];
        assert_eq!(slice.len(), (height as usize - 1) * parent.stride + width as usize);
        let frame = GrayFrame::strided(slice, width, height, parent.stride).unwrap();
        let packed: Vec<u8> = slice.chunks(parent.stride)
            .flat_map(|row| row[..width as usize].iter().copied()).collect();

        let symbologies = Some(SymbologySet::EMPTY.with(Symbology::Pdf417).into());
        let scan = ScanOptions { symbologies, ..ScanOptions::default() };
        let find = LocalizationOptions { symbologies, ..LocalizationOptions::default() };
        let decode = DecodeOptions { symbologies, ..DecodeOptions::default() };
        let mut scanner = Scanner::new();
        let mut decoder = RegionDecoder::new();
        let raw = scanner.scan_gray(&packed, width, height, width as usize, scan).unwrap();
        let cropped = scanner.scan_frame(frame, scan).unwrap();
        assert_eq!(cropped.barcodes, raw.barcodes);
        assert_eq!(cropped.barcodes.len(), 1);
        assert_eq!(cropped.barcodes[0].pdf417_info.as_ref().unwrap().payload_bytes, VECTORS[2].payload);
        let mut mapped = cropped.barcodes[0].corners;
        for point in mapped.chunks_exact_mut(2) {
            point[0] += f64::from(x);
            point[1] += f64::from(y);
        }
        assert!(body_iou(&mapped, &parent_body) >= 0.8);

        let proposals = scanner.find_regions_frame(frame, find).unwrap();
        let raw_proposals = scanner.find_regions_gray(&packed, width, height, width as usize, find).unwrap();
        assert_eq!(proposals.regions, raw_proposals.regions);
        let found = decoder.decode_regions_frame(frame, &proposals.regions, decode).unwrap();
        assert_eq!(found.localization_ms, 0.0);
        assert_eq!(found.barcodes.len(), 1);
        assert_eq!(found.barcodes[0].pdf417_info.as_ref().unwrap().payload_bytes, VECTORS[2].payload);

        let body = rectangle((parent_body.left - x) as usize, (parent_body.top - y) as usize,
            (parent_body.right - x) as usize, (parent_body.bottom - y) as usize);
        let baseline = decoder.decode_regions_gray(&packed, width, height, width as usize,
            std::slice::from_ref(&body), decode).unwrap();
        let [a, b, c, d, e, f, g, h] = body.corners;
        let readable = Quad::from_corners([e, f, c, d, a, b, g, h]).unwrap();
        let unread = Quad::from_corners([-4., -1., 8., 0., 8., 10., 0., 10.]).unwrap();
        let supplied = decoder.decode_quads_frame(frame, &[unread, readable], decode).unwrap();
        assert!(supplied.complete);
        assert_eq!(supplied.localization_ms, 0.0);
        assert_eq!(supplied.barcodes, baseline.barcodes);
        assert_eq!(supplied.barcodes.len(), 1);
        assert!(body_iou(&supplied.barcodes[0].corners, &body) >= 0.8);
        assert_eq!(supplied.barcodes[0].pdf417_info.as_ref().unwrap().payload_bytes, VECTORS[2].payload);
    }
}
