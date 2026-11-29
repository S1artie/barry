// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
#include "owner.h"

#include <assert.h>
#include <stdlib.h>

#ifdef _WIN32
#  define WIN32_LEAN_AND_MEAN
#  include <windows.h>
#  include <process.h>
#else
#  include <pthread.h>
#endif

#if defined(__clang__) || defined(__GNUC__)
// Check the bridge's function pointer types without introducing a core link.
#  define CHECK_CORE(fn, type) \
    _Static_assert(__builtin_types_compatible_p(__typeof__(&(fn)), type *), #fn " pointer type")
CHECK_CORE(barry_scanner_new, BarryOwnerCreate);
CHECK_CORE(barry_scanner_free, BarryOwnerFree);
CHECK_CORE(barry_scan_gray, BarryOwnerScan);
CHECK_CORE(barry_find_regions_gray, BarryOwnerFind);
CHECK_CORE(barry_decode_regions_gray, BarryOwnerDecode);
_Static_assert(sizeof(BarrySymbologySelection) == 40 &&
    offsetof(BarrySymbologySelection, databar_read_linked_component) == 36,
    "Flutter owner requires the options6 selection layout");
_Static_assert(sizeof(BarryBarcode) == (_Alignof(double) == 8 ? 42632 : 42624),
    "Flutter owner requires the ABI16 barcode stride");
#  undef CHECK_CORE
#endif

enum { SLOT_COUNT = 2 };
typedef enum { SLOT_FREE, SLOT_WRITING, SLOT_PENDING, SLOT_RUNNING, SLOT_COMPLETE } SlotState;

typedef struct Slot {
    BarryOwnerRequest request; // First member: identity of the reservation.
    struct Slot *next;
    SlotState state;
    size_t pixel_bytes, pixel_capacity, barcode_capacity, region_capacity;
} Slot;

struct BarryOwner {
    BarryOwnerCore core;
    uint32_t max_participants;
    BarryOwnerNotify *notify;
#ifdef _WIN32
    SRWLOCK mutex;
    CONDITION_VARIABLE wake;
    HANDLE thread;
#else
    pthread_mutex_t mutex;
    pthread_cond_t wake;
    pthread_t thread;
#endif
    int closing, failed;
    Slot *head, *tail;
    Slot slots[SLOT_COUNT];
};

#ifdef _WIN32
#  define lock(owner) AcquireSRWLockExclusive(&(owner)->mutex)
#  define unlock(owner) ReleaseSRWLockExclusive(&(owner)->mutex)
#  define signal_work(owner) WakeConditionVariable(&(owner)->wake)
static void wait_for_work(BarryOwner *owner) {
    SleepConditionVariableSRW(&owner->wake, &owner->mutex, INFINITE, 0);
}
#else
#  define lock(owner) pthread_mutex_lock(&(owner)->mutex)
#  define unlock(owner) pthread_mutex_unlock(&(owner)->mutex)
#  define signal_work(owner) pthread_cond_signal(&(owner)->wake)
static void wait_for_work(BarryOwner *owner) {
    pthread_cond_wait(&owner->wake, &owner->mutex);
}
#endif

static int reusable_status(int32_t status) {
    return status == BARRY_OK || status == BARRY_INVALID_ARGUMENT || status == BARRY_UNSUPPORTED_SYMBOLOGY;
}

static int32_t process(BarryOwner *owner, BarryScanner *scanner, Slot *slot) {
    BarryOwnerRequest *r = &slot->request;
    if (r->kind != BARRY_OWNER_SCAN && r->kind != BARRY_OWNER_FIND && r->kind != BARRY_OWNER_DECODE) {
        return BARRY_INVALID_ARGUMENT;
    }
    // The ABI preflight capacity is known before recognition. Grow at most once,
    // without copying stale output or invoking recognition to discover the count.
    const size_t capacity = r->kind == BARRY_OWNER_DECODE ? r->region_count : r->max_regions;
    if (capacity > 128 || (capacity == 0 && r->kind != BARRY_OWNER_DECODE)) {
        return BARRY_INVALID_ARGUMENT;
    }
    r->localization_ms = 0;
    if (r->kind == BARRY_OWNER_FIND) {
        if (capacity > slot->region_capacity) {
            free(r->localized);
            r->localized = malloc(capacity * sizeof(*r->localized));
            if (!r->localized) return BARRY_INTERNAL_ERROR;
            slot->region_capacity = capacity;
        }
        return owner->core.find(scanner, r->pixels, slot->pixel_bytes, r->width, r->height,
            r->stride, r->budget_ms, r->selection, r->original_entry_seconds, r->max_regions,
            r->localized, capacity, &r->count, &r->complete, &r->stop_reason,
            &r->elapsed_ms, &r->execution);
    }
    if (capacity > slot->barcode_capacity) {
        free(r->barcodes);
        r->barcodes = malloc(capacity * sizeof(*r->barcodes));
        if (!r->barcodes) return BARRY_INTERNAL_ERROR;
        slot->barcode_capacity = capacity;
    }
    if (r->kind == BARRY_OWNER_SCAN) {
        return owner->core.scan(scanner, r->pixels, slot->pixel_bytes, r->width, r->height,
            r->stride, r->budget_ms, r->selection, r->original_entry_seconds, r->max_regions,
            r->barcodes, capacity, &r->count, &r->complete, &r->stop_reason,
            &r->elapsed_ms, &r->localization_ms, &r->execution);
    }
    return owner->core.decode(scanner, r->pixels, slot->pixel_bytes, r->width, r->height,
        r->stride, capacity == 0 ? NULL : r->regions, capacity,
        r->budget_ms, r->selection, r->original_entry_seconds, r->barcodes,
        capacity, &r->count, &r->complete, &r->stop_reason, &r->elapsed_ms,
        &r->localization_ms, &r->execution);
}

static void owner_main(BarryOwner *owner) {
    BarryScanner *scanner = owner->core.create(owner->max_participants);
    if (!scanner) {
        owner->notify(NULL, BARRY_OWNER_START_FAILED);
        return;
    }
    owner->notify(NULL, BARRY_OWNER_READY);
    for (;;) {
        lock(owner);
        while (!owner->head && !owner->closing) wait_for_work(owner);
        Slot *slot = owner->head;
        if (!slot) {
            unlock(owner);
            break;
        }
        owner->head = slot->next;
        if (!owner->head) owner->tail = NULL;
        slot->next = NULL;
        assert(slot->state == SLOT_PENDING);
        slot->state = SLOT_RUNNING;
        const int failed = owner->failed;
        unlock(owner);

        int32_t status = failed ? BARRY_INTERNAL_ERROR : process(owner, scanner, slot);
        lock(owner);
        if (owner->failed) status = BARRY_INTERNAL_ERROR;
        if (!reusable_status(status)) owner->failed = owner->closing = 1;
        assert(slot->state == SLOT_RUNNING);
        slot->state = SLOT_COMPLETE;
        unlock(owner);
        owner->notify(&slot->request, status);
    }
    owner->core.release(scanner);
    owner->notify(NULL, BARRY_OWNER_STOPPED);
}

#ifdef _WIN32
static unsigned __stdcall thread_main(void *argument) {
    owner_main(argument);
    return 0;
}
#else
static void *thread_main(void *argument) {
    owner_main(argument);
    return NULL;
}
#endif

BarryOwner *barry_owner_open_abi16(const BarryOwnerCore *core, uint32_t max_participants,
                                  BarryOwnerNotify *notify) {
    if (!core || !core->create || !core->release || !core->scan || !core->find || !core->decode || !notify) {
        return NULL;
    }
    BarryOwner *owner = calloc(1, sizeof(*owner));
    if (!owner) return NULL;
    owner->core = *core;
    owner->max_participants = max_participants;
    owner->notify = notify;
#ifdef _WIN32
    InitializeSRWLock(&owner->mutex);
    InitializeConditionVariable(&owner->wake);
    owner->thread = (HANDLE)_beginthreadex(NULL, 0, thread_main, owner, 0, NULL);
    if (owner->thread) return owner;
#else
    if (pthread_mutex_init(&owner->mutex, NULL) == 0) {
        if (pthread_cond_init(&owner->wake, NULL) == 0) {
            if (pthread_create(&owner->thread, NULL, thread_main, owner) == 0) return owner;
            pthread_cond_destroy(&owner->wake);
        }
        pthread_mutex_destroy(&owner->mutex);
    }
#endif
    free(owner);
    return NULL;
}

BarryOwnerAdmission barry_owner_acquire(BarryOwner *owner, size_t pixel_bytes) {
    if (pixel_bytes == 0) return (BarryOwnerAdmission){BARRY_INVALID_ARGUMENT, NULL};
    lock(owner);
    if (owner->closing) {
        const int32_t status = owner->failed ? BARRY_INTERNAL_ERROR : BARRY_OWNER_CLOSED;
        unlock(owner);
        return (BarryOwnerAdmission){status, NULL};
    }
    Slot *slot = NULL;
    for (size_t i = 0; i < SLOT_COUNT; ++i) {
        if (owner->slots[i].state == SLOT_FREE) {
            slot = &owner->slots[i];
            slot->state = SLOT_WRITING;
            break;
        }
    }
    unlock(owner);
    if (!slot) return (BarryOwnerAdmission){BARRY_OWNER_QUEUE_FULL, NULL};
    if (pixel_bytes > slot->pixel_capacity) {
        free(slot->request.pixels);
        slot->request.pixels = malloc(pixel_bytes);
        if (!slot->request.pixels) {
            lock(owner);
            slot->state = SLOT_FREE;
            owner->failed = owner->closing = 1;
            signal_work(owner);
            unlock(owner);
            return (BarryOwnerAdmission){BARRY_INTERNAL_ERROR, NULL};
        }
        slot->pixel_capacity = pixel_bytes;
    }
    slot->pixel_bytes = pixel_bytes;
    return (BarryOwnerAdmission){BARRY_OK, &slot->request};
}

int32_t barry_owner_submit(BarryOwner *owner, BarryOwnerRequest *request) {
    Slot *slot = (Slot *)request;
    lock(owner);
    if (owner->closing) {
        const int32_t status = owner->failed ? BARRY_INTERNAL_ERROR : BARRY_OWNER_CLOSED;
        unlock(owner);
        return status;
    }
    assert(slot->state == SLOT_WRITING);
    slot->state = SLOT_PENDING;
    if (owner->tail) owner->tail->next = slot;
    else owner->head = slot;
    owner->tail = slot;
    signal_work(owner);
    unlock(owner);
    return BARRY_OK;
}

void barry_owner_release(BarryOwner *owner, BarryOwnerRequest *request) {
    Slot *slot = (Slot *)request;
    lock(owner);
    assert(slot->state == SLOT_WRITING || slot->state == SLOT_COMPLETE);
    slot->state = SLOT_FREE;
    unlock(owner);
}

void barry_owner_stop(BarryOwner *owner, uint8_t failed) {
    lock(owner);
    owner->closing = 1;
    if (failed) owner->failed = 1;
    signal_work(owner);
    unlock(owner);
}

uint8_t barry_owner_destroy(BarryOwner *owner) {
#ifdef _WIN32
    if (WaitForSingleObject(owner->thread, INFINITE) != WAIT_OBJECT_0) return 0;
    CloseHandle(owner->thread);
#else
    if (pthread_join(owner->thread, NULL) != 0) return 0;
    pthread_cond_destroy(&owner->wake);
    pthread_mutex_destroy(&owner->mutex);
#endif
    for (size_t i = 0; i < SLOT_COUNT; ++i) {
        free(owner->slots[i].request.pixels);
        free(owner->slots[i].request.barcodes);
        free(owner->slots[i].request.localized);
    }
    free(owner);
    return 1;
}
