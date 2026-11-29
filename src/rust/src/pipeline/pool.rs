// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Constructor-only record storage. Components retain indices, never record owners.
//!
//! Only constructors receive mutable access and may extend the typed vectors.
//! Scanning receives shared access: record contents may change through their
//! individual cells, but membership and indices remain fixed for the owner's life.
//! Copying an ID or range preserves logical sharing; it never copies a record.
//! Getters borrow only the pool, allowing a component to mutate its sequencing
//! state while a transient reference addresses a separately stored record.
use std::cell::RefCell;
use crate::algorithm::{ProposalRegion, PortableBarcode, DecodeRunInput, DecodeRunResult, MatrixJobResult};

/// Typed record arena whose membership is established during workspace construction.
///
/// IDs are meaningful only with their originating pool; they carry no owner or
/// generation tag. `RefCell` enforces transient borrow exclusivity within that
/// owner. Worker actors use separate pools rather than sharing these cells.
#[derive(Debug, Default)]
pub struct RecordPool {
    regions: Vec<RefCell<ProposalRegion>>,
    barcodes: Vec<RefCell<PortableBarcode>>,
    inputs: Vec<RefCell<DecodeRunInput>>,
    results: Vec<RefCell<DecodeRunResult>>,
    matrix_results: Vec<RefCell<MatrixJobResult>>,
}
/// Construction helpers; scanning borrows the finished pool without extending it.
impl RecordPool {
    /// Construct an empty arena; typed constructor helpers populate its banks
    /// before scanning begins.
    pub fn new() -> Self { Self::default() }
}

// Generate the same checked, pool-relative addressing contract for each record
// kind. Range access checks the signed local index before adding its base;
// copying an ID/range preserves identity, never clones the underlying record.
macro_rules! record_indices {
    ($id:ident, $range:ident, $record:ty, $field:ident, $alloc:ident, $alloc_range:ident) => {
        /// Copyable index into one record kind in the originating `RecordPool`.
        #[derive(Debug, Clone, Copy, PartialEq, Eq)]
        pub struct $id(usize);
        impl $id {
            /// Borrow the cell for this ID; the returned reference lives only as
            /// long as `records`. A foreign-pool ID is not a supported input.
            pub fn get(self, records: &RecordPool) -> &RefCell<$record> {
                &records.$field[self.0]
            }
        }
        /// Contiguous constructor-reserved slots in one originating record pool.
        #[derive(Debug, Clone, Copy, PartialEq, Eq)]
        pub struct $range { start: usize, len: usize }
        impl $range {
            /// Number of reserved records, independent of their logical contents.
            pub fn len(self) -> usize { self.len }
            /// Borrow a local slot; panics for negative or out-of-range indices.
            pub fn get(self, records: &RecordPool, index: i64) -> &RefCell<$record> {
                self.id(index).get(records)
            }
            /// Convert a zero-based local slot to a stable pool ID, with the same
            /// negative/out-of-range checks as `get`.
            pub fn id(self, index: i64) -> $id {
                let index = usize::try_from(index).expect("negative record index");
                assert!(index < self.len, "record index out of bounds");
                $id(self.start + index)
            }
        }
        impl RecordPool {
            /// Append one default record during construction and return its ID.
            pub fn $alloc(&mut self) -> $id {
                let id = $id(self.$field.len());
                self.$field.push(RefCell::new(<$record>::new()));
                id
            }
            /// Reserve and construct `count` contiguous records; a negative count
            /// panics. Capacity and membership remain fixed during scanning.
            pub fn $alloc_range(&mut self, count: i64) -> $range {
                let len = usize::try_from(count).expect("negative record capacity");
                let range = $range { start: self.$field.len(), len };
                self.$field.reserve(len);
                for _ in 0..len { self.$alloc(); }
                range
            }
        }
    };
}
record_indices!(RegionId, RegionSlots, ProposalRegion, regions, region, region_slots);
record_indices!(BarcodeId, BarcodeSlots, PortableBarcode, barcodes, barcode, barcode_slots);
record_indices!(RunInputId, RunInputSlots, DecodeRunInput, inputs, run_input, run_input_slots);
record_indices!(RunResultId, RunResultSlots, DecodeRunResult, results, run_result, run_result_slots);
record_indices!(MatrixResultId, MatrixResultSlots, MatrixJobResult, matrix_results, matrix_result, matrix_result_slots);
