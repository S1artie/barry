# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Independent producer16 ITF recipes. Production recognition never imports this module."""
from dataclasses import dataclass
import random

from . import _encoding, _zint

SYMBOLOGY = "ITF"
SUBTYPES = ("STANDARD", "IATA_2_OF_5", "ITF_14")
PRODUCER = 16
_WRITERS = dict(zip(SUBTYPES, (3, 4, 89)))


@dataclass(frozen=True, slots=True)
class MixedItfBarcode(_encoding.EncodedBarcode):
    """Retain the physical label style separately from the public family."""

    subtype: str
    writer_input: str
    option_2: int | None


def coverage(index: int) -> str:
    block, offset = divmod(index, 20)
    slot = (block + offset) % 20
    if slot in (2, 9, 16):
        return "IATA_2_OF_5"
    if slot in (5, 12, 19):
        return "ITF_14"
    return "STANDARD"


def encode(subtype: str, value: str, *, print_check_digit: bool = False) -> MixedItfBarcode:
    """Use exact digits; only the explicit IATA check-print control adds a digit."""
    if subtype not in SUBTYPES or type(value) is not str:
        raise ValueError("invalid ITF subtype or text")
    _encoding._digits(value)
    if subtype == "IATA_2_OF_5":
        if len(value) > 80:
            raise ValueError("IATA writer input exceeds 80 digits")
        text = value
        if print_check_digit:
            checksum = sum(int(c) * (3 if i % 2 == 0 else 1) for i, c in enumerate(reversed(value)))
            text += str((-checksum) % 10)
        option = int(print_check_digit)
        try:
            rows = _zint.encode(value.encode("ascii"), symbology=4, option_2=option,
                                input_mode=0, expected_text=text)
        except RuntimeError as error:
            raise ValueError(str(error)) from error
        if (len(rows) != 1 or not rows[0] or rows[0][0] != 1 or rows[0][-1] != 1):
            raise ValueError("IATA writer must return one row beginning and ending dark")
        runs = (10.0, *_encoding._bit_runs(rows[0]), 10.0)
        if len(runs) != 10 * len(text) + 9 or runs[1:5] != (1.0,) * 4 or runs[-4:-1] != (3., 1., 1.):
            raise ValueError("unexpected IATA writer framing")
        return MixedItfBarcode(SYMBOLOGY, text, runs, subtype, value, option)
    if print_check_digit:
        raise ValueError("explicit check digit control requires IATA")
    physical = "ITF_14" if subtype == "ITF_14" else SYMBOLOGY
    encoded = _encoding.encode(physical, value)
    return MixedItfBarcode(physical, value, encoded.runs, subtype,
                           value[:-1] if subtype == "ITF_14" else value,
                           None if subtype == "ITF_14" else 0)


def scheduled(index: int, content_seed: int) -> MixedItfBarcode:
    subtype = coverage(index)
    if subtype == "IATA_2_OF_5":
        rng = random.Random(content_seed)
        value = _encoding._random_digits(rng, rng.randint(7, 12))
    else:
        value = _encoding.make_payload("ITF_14" if subtype == "ITF_14" else SYMBOLOGY,
                                       index, content_seed)
    return encode(subtype, value)


def metadata(encoded: MixedItfBarcode) -> dict:
    return {"symbology": SYMBOLOGY, "subtype": encoded.subtype, "value": encoded.value,
            "writer_id": _WRITERS[encoded.subtype], "writer_input": encoded.writer_input,
            "option_2": encoded.option_2, "runs": list(encoded.runs)}
