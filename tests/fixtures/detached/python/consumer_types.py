# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Compile against the installed wheel with mypy --strict --warn-unused-ignores."""
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, assert_type

from barry import (
    DataBarSubtype, DecodedBarcode, DecodingResult, EanUpcSubtype, ExecutionInfo, GrayFrame,
    ItfSubtype, LocalizationResult, Pdf417Subtype, QRSubtype, Region, StopReason, SupplementPolicy,
    SymbologyName, SymbologySelection,
)
from barry.errors import OwnerError, RequestError
from barry.native import BackendInfo, NativeScanner, inspect_backend
from barry.results import barcode_payload_display


class AppScanner(NativeScanner):
    """A subclass makes a return annotation of NativeScanner instead of Self detectable."""


def consume(library: Path, frames: Iterable[GrayFrame], enabled: Iterable[str]) -> None:
    selection = SymbologySelection(enabled)
    assert_type(selection.enabled, tuple[SymbologyName, ...])
    assert_type(selection.ean_upc.subtypes, tuple[EanUpcSubtype, ...])
    assert_type(selection.ean_upc.supplement, SupplementPolicy)
    assert_type(selection.itf.subtypes, tuple[ItfSubtype, ...])
    assert_type(selection.qr_subtypes, tuple[QRSubtype, ...])
    assert_type(selection.pdf417_subtypes, tuple[Pdf417Subtype, ...])
    assert_type(selection.databar_subtypes, tuple[DataBarSubtype, ...])
    assert_type(inspect_backend(library), BackendInfo)
    with AppScanner(library) as scanner:
        assert_type(scanner, AppScanner)
        assert_type(scanner.backend_info, BackendInfo)
        assert_type(scanner.backend_info.path, Path)
        assert_type(scanner.execution_info, ExecutionInfo)
        for frame in frames:
            args = assert_type(frame.gray_args, tuple[bytes, int, int, int])
            proposals = assert_type(scanner.find_regions_gray(*args, symbologies=selection), LocalizationResult)
            assert_type(proposals.regions, tuple[Region, ...])
            try:
                result = assert_type(scanner.decode_regions_gray(*args, proposals.regions), DecodingResult)
                assert_type(result.stop_reason, StopReason)
                for record in result.barcodes:
                    assert_type(record, DecodedBarcode)
                    assert_type(record.text_or_none, str | None)
                    assert_type(record.payload_bytes_or_none, bytes | None)
                    assert_type(barcode_payload_display(record), str)
            except (RequestError, OwnerError) as error:
                print(error.code, error.operation)
            if TYPE_CHECKING:
                # Neither an iterator of proposals nor text in place of bytes is a valid raw call.
                scanner.decode_regions_gray(*args, (r for r in proposals.regions))  # type: ignore[arg-type]
                scanner.scan_gray("not pixels", 1, 1, 1)  # type: ignore[arg-type]
