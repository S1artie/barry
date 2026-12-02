// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
#ifndef BARRY_FLUTTER_OWNER_H
#define BARRY_FLUTTER_OWNER_H

#include "barry.h"

#if defined(_WIN32)
#  define BARRY_OWNER_EXPORT __declspec(dllexport)
#else
#  define BARRY_OWNER_EXPORT __attribute__((visibility("default")))
#endif

typedef struct BarryOwner BarryOwner;

// The loaded core exports, resolved by Dart after checking the ABI probes.
// The bridge does not link against the core or load it a second time.
typedef BarryScanner *BarryOwnerCreate(uint32_t);
typedef void BarryOwnerFree(BarryScanner *);
typedef int32_t BarryOwnerScan(BarryScanner *, const uint8_t *, size_t, uint32_t,
    uint32_t, size_t, uint64_t, BarrySymbologySelection, double, uint32_t,
    BarryBarcode *, size_t, size_t *, uint8_t *, uint32_t *, double *, double *,
    BarryExecutionInfo *);
typedef int32_t BarryOwnerFind(BarryScanner *, const uint8_t *, size_t, uint32_t,
    uint32_t, size_t, uint64_t, BarrySymbologySelection, double, uint32_t,
    BarryRegion *, size_t, size_t *, uint8_t *, uint32_t *, double *, BarryExecutionInfo *);
typedef int32_t BarryOwnerDecode(BarryScanner *, const uint8_t *, size_t, uint32_t,
    uint32_t, size_t, const BarryRegion *, size_t, uint64_t, BarrySymbologySelection,
    double, BarryBarcode *, size_t, size_t *, uint8_t *, uint32_t *, double *,
    double *, BarryExecutionInfo *);

typedef struct BarryOwnerCore {
    BarryOwnerCreate *create;
    BarryOwnerFree *release;
    BarryOwnerScan *scan;
    BarryOwnerFind *find;
    BarryOwnerDecode *decode;
} BarryOwnerCore;

enum {
    BARRY_OWNER_SCAN = 0,
    BARRY_OWNER_FIND = 1,
    BARRY_OWNER_DECODE = 2
};

enum {
    BARRY_OWNER_READY = 5,
    BARRY_OWNER_START_FAILED = 6,
    BARRY_OWNER_STOPPED = 7,
    BARRY_OWNER_QUEUE_FULL = 8,
    BARRY_OWNER_CLOSED = 9
};

typedef struct BarryOwnerRequest {
    uint8_t *pixels;
    uint32_t kind, width, height;
    size_t stride;
    uint64_t budget_ms;
    double original_entry_seconds;
    BarrySymbologySelection selection;
    uint32_t max_regions;
    size_t region_count;
    BarryRegion regions[128];

    // Completion fields; only the used prefix of the selected array is valid.
    BarryBarcode *barcodes;
    BarryRegion *localized;
    size_t count;
    uint8_t complete;
    uint32_t stop_reason;
    double elapsed_ms, localization_ms;
    BarryExecutionInfo execution;
} BarryOwnerRequest;

typedef struct BarryOwnerAdmission {
    int32_t status;
    BarryOwnerRequest *request;
} BarryOwnerAdmission;

// A null request is a lifecycle event. A non-null request has a core status
// and remains owned by Dart until it releases it, even on failure.
typedef void BarryOwnerNotify(BarryOwnerRequest *request, int32_t status);

// Versioned because the bridge allocates and indexes core result records.
BARRY_OWNER_EXPORT BarryOwner *barry_owner_open_abi16(const BarryOwnerCore *core,
    uint32_t max_participants, BarryOwnerNotify *notify);
BARRY_OWNER_EXPORT BarryOwnerAdmission barry_owner_acquire(BarryOwner *owner, size_t pixel_bytes);
// On success, transfers ownership of the filled request to the worker.
BARRY_OWNER_EXPORT int32_t barry_owner_submit(BarryOwner *owner, BarryOwnerRequest *request);
// Releases a completed request or an unsubmitted reservation back to the pool.
BARRY_OWNER_EXPORT void barry_owner_release(BarryOwner *owner, BarryOwnerRequest *request);
// Stop admission and drain. A failed owner discards work it has not started.
BARRY_OWNER_EXPORT void barry_owner_stop(BarryOwner *owner, uint8_t failed);
// Only after the terminal START_FAILED or STOPPED notification. Joins the
// exiting thread before Dart may dispose of its callback. No scan can be live.
BARRY_OWNER_EXPORT uint8_t barry_owner_destroy(BarryOwner *owner);

#endif
