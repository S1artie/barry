// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
//! Recoverable failures while opening a native execution owner.

use std::{error::Error, fmt, io};

/// Failure to initialize a native scanner or supplied-region decoder.
///
/// This describes startup, not recognition outcomes or failures after admission.
#[derive(Debug)]
pub enum InitError {
    /// An explicit participant cap exceeds the available CPU capacity.
    InvalidExecutionOptions {
        /// Requested number of participants, including the caller.
        requested: usize,
        /// CPU capacity observed by the native backend.
        available: usize,
    },
    /// The operating system could not report available parallelism.
    CpuQuery(io::Error),
    /// A persistent execution thread could not be started.
    WorkerSpawn {
        /// Lane zero is the recognition owner; positive lanes are image helpers.
        lane: usize,
        /// Underlying thread creation failure.
        source: io::Error,
    },
    /// A new helper did not finish initializing its image-processing scratch.
    WorkerSetup,
    /// The existing process pool recorded a terminal failure.
    PoolFailed,
}

impl fmt::Display for InitError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InvalidExecutionOptions { requested, available } => write!(f,
                "requested {requested} native participants, but only {available} CPUs are available"),
            Self::CpuQuery(source) => write!(f, "native CPU availability query failed: {source}"),
            Self::WorkerSpawn { lane, source } => write!(f, "unable to start native helper lane {lane}: {source}"),
            Self::WorkerSetup => f.write_str("unable to initialize native helper scratch"),
            Self::PoolFailed => f.write_str("native shared pool has failed"),
        }
    }
}

impl Error for InitError {
    fn source(&self) -> Option<&(dyn Error + 'static)> {
        match self {
            Self::CpuQuery(source) | Self::WorkerSpawn { source, .. } => Some(source),
            _ => None,
        }
    }
}
