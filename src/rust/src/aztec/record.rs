// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Counted Aztec staging for retained barcode slots. Text lives in the common record.

use super::{payload::Eci, Mode, Payload, MAX_BYTES, MAX_ECI};

#[derive(Debug)]
pub(crate) struct Record {
    pub(crate) mode: Option<Mode>,
    octets: Vec<u8>,
    payload_length: usize,
    pub(crate) eci: Vec<Eci>,
    pub(crate) has_text: bool,
    pub(crate) gs1: bool,
    pub(crate) corrections: u16,
    pub(crate) sequence_index: i32,
    pub(crate) sequence_count: u32,
}

impl Record {
    pub(crate) fn new() -> Self {
        Self { mode: None, octets: Vec::with_capacity(MAX_BYTES), payload_length: 0,
               eci: Vec::with_capacity(MAX_ECI), has_text: false, gs1: false,
               corrections: 0, sequence_index: -1, sequence_count: 0 }
    }

    pub(crate) fn clear(&mut self) {
        self.mode = None;
        self.octets.clear();
        self.payload_length = 0;
        self.eci.clear();
        self.has_text = false;
        self.gs1 = false;
        self.corrections = 0;
        self.sequence_index = -1;
        self.sequence_count = 0;
    }

    pub(crate) fn set(&mut self, mode: Mode, payload: &Payload, corrections: usize) {
        assert!(payload.bytes.len() + payload.sequence_id.len() <= MAX_BYTES && payload.eci.len() <= MAX_ECI);
        self.mode = Some(mode);
        self.octets.clear();
        self.octets.extend_from_slice(&payload.bytes);
        self.octets.extend_from_slice(&payload.sequence_id);
        self.payload_length = payload.bytes.len();
        self.eci.clear();
        self.eci.extend_from_slice(&payload.eci);
        self.has_text = payload.has_text;
        self.gs1 = payload.gs1;
        self.corrections = u16::try_from(corrections).expect("invalid Aztec correction count");
        self.sequence_index = payload.sequence_index;
        self.sequence_count = payload.sequence_count;
    }

    pub(crate) fn copy_from(&mut self, source: &Self) {
        self.mode = source.mode;
        self.octets.clear();
        self.octets.extend_from_slice(&source.octets);
        self.payload_length = source.payload_length;
        self.eci.clear();
        self.eci.extend_from_slice(&source.eci);
        self.has_text = source.has_text;
        self.gs1 = source.gs1;
        self.corrections = source.corrections;
        self.sequence_index = source.sequence_index;
        self.sequence_count = source.sequence_count;
    }

    pub(crate) fn payload_bytes(&self) -> &[u8] { &self.octets[..self.payload_length] }

    pub(crate) fn sequence_id_bytes(&self) -> &[u8] { &self.octets[self.payload_length..] }
}
