# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Deterministic payload selection and native Zint linear construction.

The developer-only writer is independent of Barry recognition. Payload policy
and scene rendering remain separate from native symbol construction.
"""
from __future__ import annotations

from dataclasses import dataclass
import random
from typing import Callable

from . import _zint


PAYLOAD_POLICY_VERSION = 2


@dataclass(frozen=True, slots=True)
class EncodedBarcode:
    """Immutable independent linear construction, before scene rasterization.

    Attributes:
        symbology: Canonical linear format name.
        value: Exact payload text, including control characters.
        runs: Alternating light/dark widths in modules, including quiet support."""
    symbology: str
    value: str
    runs: tuple[float, ...]


_BASIC = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ-. $/+%"


def _bit_runs(bits: tuple[int, ...]) -> tuple[float, ...]:
    """Convert adjacent equal native modules to run lengths without rasterization."""
    runs: list[float] = []
    previous = None
    for bit in bits:
        if bit == previous:
            runs[-1] += 1.0
        else:
            runs.append(1.0)
            previous = bit
    return tuple(runs)


def _digits(value: str, length: int | None = None) -> None:
    """Require nonempty ASCII decimal digits and the optional exact character count."""
    if not value or any(c not in "0123456789" for c in value) or (length is not None and len(value) != length):
        raise ValueError("value requires ASCII digits of the specified length")


_GTIN_LENGTHS = {"EAN_13": 13, "EAN_8": 8, "UPC_A": 12, "UPC_E": 8, "ITF_14": 14}

# Native symbology, optional checksum setting, and independent scene quiet runs.
_NATIVE = {
    "EAN_13": (14, None, (11.0, 7.0)),
    "EAN_8": (14, None, (7.0, 7.0)),
    "UPC_A": (35, None, (9.0, 9.0)),
    "UPC_E": (38, None, (9.0, 7.0)),
    "CODE_128": (20, None, (10.0, 10.0)),
    "CODE_39": (8, 0, (10.0, 10.0)),
    "CODE_93": (25, None, (10.0, 10.0)),
    "ITF": (3, 0, (10.0, 10.0)),
    "ITF_14": (89, None, (10.0, 10.0)),
}


def _validate_value(symbology: str, value: str) -> None:
    """Reject noncanonical inputs before Zint can normalize their spelling."""
    if symbology in _GTIN_LENGTHS:
        _digits(value, _GTIN_LENGTHS[symbology])
        if symbology == "EAN_13" and value[0] == "0":
            raise ValueError("value with leading zero is UPC_A, not EAN_13")
        if symbology == "UPC_E" and value[0] not in "01":
            raise ValueError("value requires UPC-E number system 0 or 1")
    elif symbology == "CODE_39":
        if not value or any(c not in _BASIC for c in value):
            raise ValueError("value requires literal basic uppercase Code39 characters")
    elif symbology == "CODE_93":
        if not value or not value.isascii():
            raise ValueError("value requires nonempty ASCII Code93 text")
    elif symbology == "CODE_128":
        if not value or len(value) > 256 or any(ord(c) > 255 for c in value):
            raise ValueError("value requires 1..256 Latin-1 bytes")
    else:  # Generic ITF; native encoding enforces its capacity.
        _digits(value)
        if len(value) % 2:
            raise ValueError("value requires an even number of ITF digits")
        if len(value) == 14 and _zint.complete_gtin(89, value[:-1]) == value:
            raise ValueError("value is ITF_14, not generic ITF")


def _random_digits(rng: random.Random, count: int) -> str:
    """Draw exactly count decimal characters from the caller-provided stream."""
    return "".join(rng.choice("0123456789") for _ in range(count))


def _numeric_payload(symbology: str, rng: random.Random) -> str:
    """Generate a valid numeric-family payload, including its required check digit."""
    if symbology == "UPC_E":
        last = rng.choice("0123456789")
        digits = _random_digits(rng, 5)
        # Use the canonical compression branch, not alternate encodings of a
        # UPC-A value which could be compressed through an earlier branch.
        if last == "3":
            digits = digits[:2] + rng.choice("3456789") + digits[3:]
        elif last == "4":
            digits = digits[:3] + rng.choice("123456789") + digits[4:]
        elif last in "56789":
            digits = digits[:4] + rng.choice("123456789")
        data = "0" + digits + last
        return _zint.complete_gtin(37, data)
    if symbology == "ITF":
        return _random_digits(rng, rng.choice((8, 10, 12, 16, 18, 20)))
    if symbology == "EAN_13":
        data = rng.choice(("400", "500", "590", "690", "750", "800", "840")) + _random_digits(rng, 9)
    elif symbology == "EAN_8":
        data = rng.choice("123456789") + _random_digits(rng, 6)
    elif symbology == "UPC_A":
        data = rng.choice("067") + _random_digits(rng, 10)
    else:  # ITF-14 packaging indicator plus synthetic item digits.
        data = rng.choice("12345678") + _random_digits(rng, 12)
    completion = {"EAN_13": 13, "EAN_8": 13, "UPC_A": 34, "ITF_14": 89}
    return _zint.complete_gtin(completion[symbology], data)


def _payload39(symbology: str, rng: random.Random) -> str:
    """Choose a supported Code39 content family using only the supplied stream."""
    family = rng.randrange(4)
    if family == 0:
        letters = "".join(rng.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ") for _ in range(2))
        return "PRT-" + letters + _random_digits(rng, rng.randint(4, 6))
    if family == 1:
        return "ASSET-" + _random_digits(rng, rng.randint(6, 9))
    if family == 2:
        letters = "".join(rng.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ") for _ in range(2))
        return "LOT " + letters + _random_digits(rng, rng.randint(4, 8))
    return _random_digits(rng, rng.randint(6, 12))


def _payload93(symbology: str, rng: random.Random) -> str:
    """Choose extended-ASCII Code93 content using only the supplied stream."""
    family = rng.randrange(4)
    if family == 0:
        return "TRK-" + _random_digits(rng, rng.randint(8, 14))
    if family == 1:
        letters = "".join(rng.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ") for _ in range(2))
        return "AST-" + letters + _random_digits(rng, rng.randint(5, 8))
    if family == 2:
        letters = "".join(rng.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ") for _ in range(3))
        return "STK-" + letters + _random_digits(rng, rng.randint(4, 7))
    return _random_digits(rng, rng.randint(8, 16))


def _payload128(symbology: str, rng: random.Random) -> str:
    """Choose a Code128 content family, including supported control characters."""
    family = rng.randrange(5)
    if family == 0:
        return "ORD-" + _random_digits(rng, rng.randint(6, 10))
    if family == 1:
        letters = "".join(rng.choice("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")
                          for _ in range(rng.randint(2, 4)))
        return "SN-" + letters + _random_digits(rng, rng.randint(6, 10))
    if family == 2:
        letters = "".join(rng.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ") for _ in range(2))
        return "LOT-" + letters + _random_digits(rng, rng.randint(6, 8))
    if family == 3:
        letters = "".join(rng.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ") for _ in range(3))
        return "SKU-" + letters + _random_digits(rng, rng.randint(4, 8))
    return _random_digits(rng, rng.choice((18, 20, 22, 24)))


# Payload draws are separate from native symbol configuration.
_PAYLOADS: dict[str, Callable[[str, random.Random], str]] = {
    "EAN_13": _numeric_payload,
    "EAN_8": _numeric_payload,
    "UPC_A": _numeric_payload,
    "UPC_E": _numeric_payload,
    "CODE_128": _payload128,
    "CODE_39": _payload39,
    "CODE_93": _payload93,
    "ITF": _numeric_payload,
    "ITF_14": _numeric_payload,
}
LINEAR_SYMBOLOGIES = tuple(_PAYLOADS)
SUPPORTED_SYMBOLOGIES = (*LINEAR_SYMBOLOGIES, "QR_CODE", "DATA_MATRIX", "PDF417", "MICROPDF417",
                        "AZTEC", "MAXICODE", "GS1_DATABAR", "DOTCODE")


def encode(symbology: str, value: str) -> EncodedBarcode:
    """Encode a canonical symbology and exact value independently of recognition.

Invalid names or family-specific payloads raise ValueError; matrix families delegate to their independent writer adapters."""
    if symbology == "QR_CODE":
        from ._qr import encode as encode_qr
        return encode_qr(value)
    if symbology == "DATA_MATRIX":
        raise ValueError("Data Matrix requires explicit rows/columns; use _datamatrix.encode")
    if symbology in ("PDF417", "MICROPDF417"):
        raise ValueError("PDF417 requires exact bytes and explicit layout; use _pdf417.encode")
    if symbology == "AZTEC":
        raise ValueError("Aztec requires exact bytes and explicit layers; use _aztec.encode")
    if symbology == "GS1_DATABAR":
        raise ValueError("GS1 DataBar requires physical shape and linkage; use _databar.encode")
    if symbology == "DOTCODE":
        raise ValueError("DotCode requires exact bytes and explicit width/mask; use _dotcode.encode")
    if not isinstance(symbology, str) or symbology not in _NATIVE:
        raise ValueError("symbology must be a supported canonical name")
    if not isinstance(value, str):
        raise ValueError("value must be a string")
    native_id, option_2, quiet = _NATIVE[symbology]
    try:
        _validate_value(symbology, value)
        rows = _zint.encode(
            (value[:-1] if symbology == "ITF_14" else value).encode("latin-1"),
            symbology=native_id, option_2=option_2, input_mode=0,
            expected_text=value if symbology in _GTIN_LENGTHS else None,
        )
    except RuntimeError as exc:
        raise ValueError(str(exc)) from exc
    if len(rows) != 1 or not rows[0] or rows[0][0] != 1 or rows[0][-1] != 1:
        raise ValueError("linear writer must return one nonempty row beginning and ending dark")
    runs = (quiet[0], *_bit_runs(rows[0]), quiet[1])
    return EncodedBarcode(symbology, value, runs)


def make_payload(symbology: str, index: int, content_seed: int) -> str | bytes:
    """Select deterministic content for a nonnegative scheduled index and content seed.

Returns text for linear/QR families and exact bytes for byte-oriented writers."""
    if symbology == "QR_CODE":
        from ._qr import make_payload as qr_payload
        return qr_payload(index, content_seed)
    if symbology == "DATA_MATRIX":
        from ._datamatrix import scheduled_input
        return scheduled_input(index, content_seed)[0]
    if symbology in ("PDF417", "MICROPDF417"):
        from ._pdf417 import scheduled_input
        return scheduled_input(index, content_seed, symbology)[0]
    if symbology == "AZTEC":
        from ._aztec import scheduled_input
        return scheduled_input(index, content_seed)[0]
    if symbology == "MAXICODE":
        from ._maxicode import scheduled_input
        return scheduled_input(index, content_seed)
    if symbology == "GS1_DATABAR":
        from ._databar import scheduled
        return scheduled(index, content_seed).value
    if symbology == "DOTCODE":
        from ._dotcode import scheduled_input
        return scheduled_input(index, content_seed)[0]
    if not isinstance(symbology, str) or symbology not in _PAYLOADS:
        raise ValueError("symbology must be a supported canonical name")
    if type(index) is not int or index < 0:
        raise ValueError("index must be a nonnegative integer")
    if type(content_seed) is not int:
        raise ValueError("content_seed must be an integer")
    return _PAYLOADS[symbology](symbology, random.Random(content_seed))
