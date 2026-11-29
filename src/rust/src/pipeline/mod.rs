// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Reusable recognition pipeline: localization proposes image-space geometry,
//! decoding validates payloads, and scan coordinates both under one public
//! deadline. A region is evidence for a decoder, not a successful decode.
//!
//! Records live in constructor-populated pools. Coordinators retain stable IDs
//! and fixed scratch, while private family actors transport independent snapshots
//! across the execution pool and retire them in deterministic logical order.
pub(crate) mod decoding;
pub(crate) mod localization;
pub(crate) mod records;
pub(crate) mod pool;
pub(crate) mod scan;
