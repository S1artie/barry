// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:async';
import 'dart:ffi';

import 'package:ffi/ffi.dart';

import 'backend.dart';
import 'ffi.g.dart';
import 'model.dart';
import 'native_result.dart';
import 'owner.g.dart';

const _supportedFamilies = 0x7ee70;

typedef _OwnerNotify = Void Function(Pointer<BarryOwnerRequest>, Int32);

Future<ScannerBackend> openBackend({
  required int maxParticipants,
  required bool threadedWeb,
}) async {
  final abi = barry_abi_version();
  final options = barry_options_contract_version();
  final families = barry_supported_symbologies();
  if (abi != 15 || options != 6 || families != _supportedFamilies) {
    throw BarryException(
      BarryErrorCode.initializationFailed,
      'Incompatible Barry core (ABI $abi, options $options, families 0x${families.toRadixString(16)})',
    );
  }
  final backend = _NativeBackend();
  backend._start(maxParticipants);
  await backend._ready.future;
  return backend;
}

final class _NativeBackend implements ScannerBackend {
  final _ready = Completer<void>();
  final _finished = Completer<void>();
  final _pending = <int, Completer<ScanResult>>{};
  late final NativeCallable<_OwnerNotify> _notify;
  Pointer<BarryOwner> _owner = nullptr;
  bool _closing = false;
  BarryException? _failure;

  void _start(int maxParticipants) {
    final core = BarryOwnerCore.$allocate(
      calloc,
      create: Native.addressOf(barry_scanner_new),
      release: Native.addressOf(barry_scanner_free),
      scan: Native.addressOf(barry_scan_gray),
      find: Native.addressOf(barry_find_regions_gray),
      decode: Native.addressOf(barry_decode_regions_gray),
    );
    try {
      _notify = NativeCallable<_OwnerNotify>.listener(_onEvent);
      try {
        _owner = barry_owner_open_abi15(
          core,
          maxParticipants,
          _notify.nativeFunction,
        );
        if (_owner == nullptr) {
          throw const BarryException(
            BarryErrorCode.initializationFailed,
            'Could not start the native Barry owner thread',
          );
        }
      } catch (_) {
        _notify.close();
        rethrow;
      }
    } finally {
      // The bridge copies the table before starting the thread.
      calloc.free(core);
    }
  }

  @override
  double now() => barry_clock_now();

  @override
  Future<ScanResult> submit(
    Operation operation,
    GrayFrame frame,
    ScanControls options,
    List<RegionInput>? regions,
    double entry,
  ) {
    if (_closing) {
      throw const BarryException(
        BarryErrorCode.closed,
        'Scanner is closing or closed',
      );
    }
    final regionCount = regions?.length ?? 0;
    if (regionCount > 128) {
      invalidArgument('At most 128 supplied regions are supported');
    }
    final pixelBytes = frame.requiredBytes;
    final admission = barry_owner_acquire(_owner, pixelBytes);
    if (admission.status != BARRY_OK) throw _statusError(admission.status);
    final pointer = admission.request;
    var queued = false;
    try {
      final request = pointer.ref;
      request.kind = switch (operation) {
        Operation.scanGray => BARRY_OWNER_SCAN,
        Operation.findRegionsGray => BARRY_OWNER_FIND,
        Operation.decodeRegionsGray => BARRY_OWNER_DECODE,
      };
      request.width = frame.width;
      request.height = frame.height;
      request.stride = frame.stride;
      request.budget_ms = options.budgetMs;
      request.original_entry_seconds = entry;
      request.max_regions = options is ScanOptions ? options.maxRegions : 0;
      request.region_count = regionCount;
      _writeSelection(request.selection, options.symbologies);
      if (regions != null) {
        final nativeRegions = request.regions;
        for (var i = 0; i < regionCount; ++i) {
          final corners = regions[i].corners;
          if (corners.length != 8) {
            invalidArgument('A region requires four finite perimeter pairs');
          }
          final nativeCorners = nativeRegions[i].corners;
          for (var j = 0; j < 8; ++j) {
            nativeCorners[j] = corners[j];
          }
        }
      }
      // setRange reads from the borrowed view, including its offset, and copies
      // exactly the pitched window without creating an intermediate snapshot.
      request.pixels
          .asTypedList(pixelBytes)
          .setRange(0, pixelBytes, frame.bytes);
      final completion = Completer<ScanResult>();
      _pending[pointer.address] = completion;
      final status = barry_owner_submit(_owner, pointer);
      if (status != BARRY_OK) throw _statusError(status);
      queued = true;
      return completion.future;
    } finally {
      if (!queued) {
        _pending.remove(pointer.address);
        barry_owner_release(_owner, pointer);
      }
    }
  }

  BarryException _statusError(int status) => switch (status) {
    BARRY_OWNER_QUEUE_FULL => const BarryException(
      BarryErrorCode.queueFull,
      'Scanner allows one running and one pending request',
    ),
    BARRY_OWNER_CLOSED => const BarryException(
      BarryErrorCode.closed,
      'Scanner is closing or closed',
    ),
    BARRY_INVALID_ARGUMENT ||
    BARRY_UNSUPPORTED_SYMBOLOGY => const BarryException(
      BarryErrorCode.invalidArgument,
      'Barry rejected the supplied native request',
    ),
    _ => _fail('Native Barry request failed (status $status)'),
  };

  BarryException _fail(String message) {
    final existing = _failure;
    if (existing != null) return existing;
    final error = _failure = BarryException(
      BarryErrorCode.ownerFailed,
      message,
    );
    _closing = true;
    barry_owner_stop(_owner, 1);
    return error;
  }

  void _onEvent(Pointer<BarryOwnerRequest> request, int status) {
    if (request != nullptr) {
      _completeRequest(request, status);
    } else if (status == BARRY_OWNER_READY) {
      _ready.complete();
    } else if (status == BARRY_OWNER_STOPPED ||
        status == BARRY_OWNER_START_FAILED) {
      _finishOwner();
    } else {
      _fail('Unexpected native Barry lifecycle status $status');
    }
  }

  void _completeRequest(Pointer<BarryOwnerRequest> request, int status) {
    final completion = _pending.remove(request.address);
    if (completion == null) {
      barry_owner_release(_owner, request);
      _fail('Unexpected native Barry completion');
      return;
    }
    try {
      final failure = _failure;
      if (failure != null || status != BARRY_OK) {
        completion.completeError(failure ?? _statusError(status));
      } else {
        completion.complete(_readResult(request.ref));
      }
    } catch (error, stack) {
      final message = error is BarryException
          ? error.message
          : 'Invalid native Barry result: $error';
      completion.completeError(_fail(message), stack);
    } finally {
      barry_owner_release(_owner, request);
    }
  }

  ScanResult _readResult(BarryOwnerRequest request) {
    final stop = switch (request.stop_reason) {
      BARRY_LOCALIZATION_COMPLETE => LocalizationStop.complete,
      BARRY_LOCALIZATION_DEADLINE => LocalizationStop.deadline,
      BARRY_LOCALIZATION_REGION_LIMIT => LocalizationStop.regionLimit,
      BARRY_LOCALIZATION_WORK_LIMIT => LocalizationStop.workLimit,
      _ => throw FormatException('Unknown stop reason ${request.stop_reason}'),
    };
    final kind = request.kind;
    final capacity = kind == BARRY_OWNER_DECODE
        ? request.region_count
        : request.max_regions;
    final count = request.count;
    if (count < 0 ||
        count > capacity ||
        request.complete != (stop == LocalizationStop.complete ? 1 : 0)) {
      throw const FormatException('Inconsistent native Barry result header');
    }
    final execution = readExecution(request.execution);
    final entry = request.original_entry_seconds;
    final budget = request.budget_ms;
    double elapsed() => (now() - entry) * 1000;
    if (kind == BARRY_OWNER_FIND) {
      final records = request.localized;
      return finishLocalization(
        Iterable.generate(count, (index) => readRegion(records[index])),
        stop,
        execution,
        budget,
        elapsed,
      );
    }
    final records = request.barcodes;
    return finishDecoding(
      Iterable.generate(count, (index) => readBarcode(records + index)),
      stop,
      request.localization_ms,
      execution,
      budget,
      elapsed,
    );
  }

  void _finishOwner() {
    // The owner posts completions before its terminal notification, after
    // destroying its scanner on the owner thread. This join cannot wait for
    // recognition and ensures the listener is no longer in use before close.
    _closing = true;
    final joined = barry_owner_destroy(_owner) != 0;
    if (joined) {
      _owner = nullptr;
      _notify.close();
    }
    if (!_ready.isCompleted) {
      _ready.completeError(
        const BarryException(
          BarryErrorCode.initializationFailed,
          'Could not construct the native Barry scanner for the requested participant limit',
        ),
      );
    }
    if (_pending.isNotEmpty) {
      final error = _failure ??= const BarryException(
        BarryErrorCode.ownerFailed,
        'Native Barry owner stopped before completing accepted work',
      );
      for (final completion in _pending.values) {
        completion.completeError(error);
      }
      _pending.clear();
    }
    if (joined) {
      _finished.complete();
    } else {
      const error = BarryException(
        BarryErrorCode.ownerFailed,
        'Could not join the native Barry owner thread',
      );
      _finished.completeError(error);
    }
  }

  @override
  Future<void> close() {
    if (!_closing) {
      _closing = true;
      barry_owner_stop(_owner, 0);
    }
    return _finished.future;
  }
}

int _subtypeMask(Set<Enum>? subtypes, int defaultMask) {
  if (subtypes == null) return defaultMask;
  var mask = 0;
  for (final subtype in subtypes) {
    mask |= 1 << subtype.index;
  }
  return mask;
}

void _writeSelection(
  BarrySymbologySelection out,
  SymbologySelection? selection,
) {
  var enabled = _supportedFamilies;
  if (selection != null) {
    enabled = 0;
    for (final family in selection.enabled) {
      enabled |= 1 << (nativeSymbologyId(family) - 1);
    }
  }
  final eanUpc = selection?.eanUpc;
  final itf = selection?.itf;
  out.enabled = enabled;
  out.ean_upc_subtypes = _subtypeMask(eanUpc?.subtypes, 0xf);
  out.supplement_policy = eanUpc?.supplement.index ?? BARRY_EAN_UPC_IGNORE;
  out.itf_subtypes = _subtypeMask(itf?.subtypes, 0x7);
  out.itf_min_length = itf?.minLength ?? 0;
  out.itf_max_length = itf?.maxLength ?? -1;
  out.qr_subtypes = _subtypeMask(selection?.qrSubtypes, 0x7);
  out.pdf417_subtypes = _subtypeMask(selection?.pdf417Subtypes, 0x3);
  out.databar_subtypes = _subtypeMask(selection?.dataBarSubtypes, 0x7f);
  out.databar_read_linked_component =
      (selection?.dataBarReadLinkedComponent ?? true) ? 1 : 0;
}
