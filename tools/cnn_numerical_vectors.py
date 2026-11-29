# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Independent scalar NumPy binary32 numerical vectors for Rust proofs.

Extracted without arithmetic changes from portable_cnn_kernel_fixture.py.
No compiler adapter, generated source, reader or runtime fallback is retained.
Only explicitly invoked developer diagnostics construct temporary numeric inputs.
"""
from __future__ import annotations
import struct

# Wire order shared with the Rust fixture: sixteen signed little-endian i32s.
# Offsets address float elements, not bytes. Mode determines whether area is a
# plane stride or output width and whether bias is an index, absent (-1), or bits.
FIELDS = ("mode", "source", "target", "incoming", "channels", "size", "stride",
          "kernel", "weights", "bias", "relu", "start", "end", "area", "expired", "length")

def cancellation(parameters):
    """Find a real adjacent pair whose second MAC distinguishes FMA rounding."""
    # Search existing coefficients rather than manufacturing replacement weights;
    # binary64 intermediates here distinguish fused from two binary32 roundings.
    import numpy as np
    for offset in range(min(256, len(parameters) - 1)):
        a, b = parameters[offset:offset + 2]
        if a == 0 or b == 0:
            continue
        for bits in range(0x3f800001, 0x3f801001):
            y = np.asarray([bits], dtype="<u4").view("<f4")[0]
            product = np.float32(y * b)
            x = np.float32(-float(product) / float(a))
            first = np.float32(x * a)
            separate = np.float32(first + product)
            fused = np.float32(float(first) + float(y) * float(b))
            if np.isfinite(x) and separate.view("u4") != fused.view("u4"):
                return offset, x, y, {"weights_offset": offset,
                    "coefficient_bits": [int(a.view("u4")), int(b.view("u4"))],
                    "input_bits": [int(x.view("u4")), int(y.view("u4"))],
                    "separate_bits": int(separate.view("u4")), "fused_bits": int(fused.view("u4"))}
    raise AssertionError("selected coefficients did not yield an FMA-sensitive cancellation")

def cases(parameters):
    """Build deterministic input arenas and kernel descriptors, not expectations.

    Parameters are the maintained coefficient array. Shared arena dictionaries
    in scalar A/B cases are input-only; expected() takes its own copy. Guards and
    overlapping layouts expose store order as well as final arithmetic values.
    """
    import numpy as np
    result = []

    def add(name, **options):
        """Allocate one dyadic arena with common descriptor defaults."""
        case = dict(zip(FIELDS, (2, 19, 4096, 3, 4, 13, 1, 3, 0, -1, 0, 1, 3, 169, 0, 8192)))
        case.update(options)
        case["name"] = name
        indices = np.arange(case["length"], dtype=np.int64)
        # Integer-defined dyadic samples; no RNG/libm/platform input ambiguity.
        case["arena"] = (((indices * 37 + indices // 11 * 13) % 257 - 128).astype(np.float32)
                         * np.float32(1.0 / 64))
        result.append(case)
        return case

    # Direct row consumers: full storage comparison includes padding/guards.
    # size=input width, area=output width, kernel=signed shift, bias=coefficient bits.
    for stride in (1, 2, 3):
        for width in (3, 4, 5, 7, 8, 9, 16):
            for shift in (-2, -1, 0, 1, 2):
                for layout in ("disjoint", "forward", "backward", "identity"):
                    source = 9
                    target = {"disjoint": 40, "forward": 10, "backward": 8, "identity": 9}[layout]
                    row = add(f"row-s{stride}-w{width}-shift{shift}-{layout}",
                              mode=7, source=source, target=target, size=width,
                              area=width, stride=stride, kernel=shift,
                              bias=0x3f800001, length=64)
                    # Separately rounded (1+ulp)*(1-ulp) cancels to zero;
                    # fused MAC retains a nonzero residual. Include signed zero,
                    # infinities and quiet NaNs in real kernel operands.
                    row["arena"][source:source+width] = np.resize(
                        np.asarray([0x3f7ffffe, 0x80000000, 1, 0x80000001,
                                    0x7f800000, 0xff800000, 0x7fc12345], dtype="<u4").view("<f4"), width)
                    if layout == "disjoint":
                        row["arena"][target:target+width] = np.float32(-1)
                    scalar = dict(row)
                    scalar.update(name=row["name"]+"-scalar", mode=8)
                    result.append(scalar)
    # Seven-needed/eight-loaded stride-two boundary ends exactly at arena end.
    add("row-stride2-seven-float-arena-end", mode=7, source=57, target=9,
        size=7, area=4, stride=2, kernel=0, bias=0x3f800001, length=64)

    # Full fixed stem shape, selected output channel only: both guards remain.
    for alias in (False, True):
        add("stem-" + ("overlap-tap-major" if alias else "disjoint-interior-padding"),
            mode=0, size=320, stride=2, channels=3, start=1, end=2,
            source=19, target=37 if alias else 102448, length=179265)
    for kernel in (3, 5):
        for stride in (1, 2):
            for alias in (False, True):
                for relu in (False, True):
                    add(f"depthwise-k{kernel}-s{stride}-{'alias' if alias else 'disjoint'}-relu{int(relu)}",
                        mode=1, kernel=kernel, stride=stride, size=15 if stride == 2 else 13,
                        target=23 if alias else 4096, relu=int(relu))
    for size in (3, 4, 7, 8, 12, 13):
        for bias in (-1, 108):
            add(f"pointwise-size{size}-{'bias' if bias >= 0 else 'no-bias'}", size=size, bias=bias)
    # Traversal ownership includes x8/x4 blocks followed by the scalar tail.
    add("pointwise-overlap-block-order", target=23, bias=108)
    special_weights = np.flatnonzero((np.abs(parameters) >= np.float32(.125))
                                    & (np.abs(parameters) < np.float32(.5)))
    if not len(special_weights):
        raise AssertionError("selected parameters lack a subnormal-preserving coefficient")
    for mode, name in ((0, "stem"), (1, "depthwise")):
        size = 320 if mode == 0 else 13
        special = add(f"{name}-signed-zero-subnormal", mode=mode, size=size,
                      channels=3, start=0, end=1, weights=int(special_weights[0]),
                      target=102448 if mode == 0 else 4096,
                      length=179265 if mode == 0 else 8192)
        source = special["source"]
        special["arena"][source:source + size * size] = np.resize(
            np.asarray([0, 0x80000000], dtype="<u4").view("<f4"), size * size)
        special["arena"][source] = -np.finfo(np.float32).tiny
        special["arena"][source + (size // 2 + 1) * (size + 1)] = np.finfo(np.float32).tiny
    for mode, width in ((3, 8), (4, 4)):
        for layout in ("disjoint", "alias-forward", "alias-backward", "overlapping-planes", "reversed-planes"):
            source, target, area = 31, 97, 11
            if layout == "alias-forward": target = source + 1
            if layout == "alias-backward": target = source - 1
            if layout == "overlapping-planes": area, target = 2, source + 2
            if layout == "reversed-planes": area, source, target = -11, 53, 54
            add(f"x{width}-{layout}", mode=mode, source=source, target=target,
                area=area, length=149, start=0, end=1, bias=108)
        add(f"x{width}-zero-incoming-unused-negative-indices", mode=mode,
            incoming=0, source=-37, weights=-19, area=-11, target=17, length=67)
        special = add(f"x{width}-signed-zero-subnormal", mode=mode, incoming=1,
                      source=17, target=67, area=width, length=101,
                      weights=int(special_weights[0]))
        special["arena"][17:17 + width] = np.resize(np.asarray(
            [0, 0x80000000, 0x00800000, 0x80800000, 1, 0x80000001, 0x01000000, 0x81000000],
            dtype="<u4").view("<f4"), width)
    offset, x, y, witness = cancellation(parameters)
    for mode, width in ((2, 13), (3, 8), (4, 4)):
        case = add(f"{'pointwise' if mode == 2 else 'x' + str(width)}-fma-cancellation",
                   mode=mode, incoming=2, channels=1, start=0, end=1,
                   source=19, target=4096, size=width, area=width * width,
                   weights=offset)
        area = case["area"]
        count = area if mode == 2 else width
        case["arena"][19:19 + count] = x
        case["arena"][19 + area:19 + area + count] = y
        case["fma_witness"] = witness
    for mode, name in ((0, "stem"), (1, "depthwise")):
        size = 320 if mode == 0 else 13
        case = add(f"{name}-fma-cancellation-interior", mode=mode, size=size,
                   channels=1, start=0, end=1, weights=offset,
                   target=102448 if mode == 0 else 4096,
                   length=179265 if mode == 0 else 8192)
        source = case["source"]
        case["arena"][source:source + size * size] = np.float32(0)
        row, column = (81, 81) if mode == 0 else (7, 6)
        stride = 2 if mode == 0 else 1
        tap = source + (row * stride - 1) * size + column * stride - 1
        case["arena"][tap:tap + 2] = (x, y)
        output = size // stride
        case["fma_witness_index"] = case["target"] + row * output + column
        case["fma_witness"] = witness
    # A pre-expired row boundary must not clear or publish even the first row.
    for mode in (0, 1, 2):
        add(f"mode{mode}-expired-untouched", mode=mode, expired=1,
            size=320 if mode == 0 else 13, channels=3, start=1, end=2,
            target=102448 if mode == 0 else 4096,
            length=179265 if mode == 0 else 8192)
    for mode in (0, 1, 2):
        add(f"mode{mode}-empty-span-untouched", mode=mode, start=2, end=2)
    # Four-lane normalization: lane samples stay CHW-ordered across both
    # compensated passes, including tails and multiple deadline check blocks.
    for channels, size in ((4, 1), (4, 3), (8, 7), (12, 13), (24, 17), (32, 33)):
        for pattern in ("mixed", "cancellation", "constant", "signed-zero"):
            case = add(f"groupnorm-c{channels}-s{size}-{pattern}", mode=5,
                       channels=channels, size=size, source=19, weights=0,
                       bias=108, start=0, end=4, length=37 + channels * size * size)
            count = channels * size * size
            if pattern == "cancellation":
                case["arena"][19:19 + count] = np.resize(
                    np.asarray([2**20, 1/8, -2**20, -1/16, 3/32, -5/32], dtype="<f4"), count)
            elif pattern == "constant":
                for group in range(4):
                    first = 19 + group * (count // 4)
                    case["arena"][first:first + count // 4] = np.float32(group - 2)
            elif pattern == "signed-zero":
                case["arena"][19:19 + count] = np.resize(
                    np.asarray([0, 0x80000000], dtype="<u4").view("<f4"), count)
    # Partial/empty spans and non-four-divisible channels must retain scalar
    # behavior, including its distinct reduction and affine region sizes.
    for channels, start, end in ((8, 1, 3), (12, 2, 2), (7, 0, 4)):
        add(f"groupnorm-scalar-c{channels}-span{start}-{end}", mode=5,
            channels=channels, size=7, source=19, weights=0, bias=108,
            start=start, end=end, length=37 + channels * 49)
    for start, end in ((0, 4), (1, 3), (2, 2)):
        add(f"groupnorm-expired-span{start}-{end}", mode=5, channels=8,
            size=17, source=19, weights=0, bias=108, start=start, end=end,
            expired=1, length=37 + 8 * 17 * 17)
    # Same payloads through the retained scalar span path provide actual native
    # A/B bit-equivalence, independently of the Python recurrence oracle.
    for case in tuple(result):
        if case["mode"] == 5:
            scalar = dict(case)
            scalar.update(mode=6, name=case["name"] + "-scalar-ab")
            result.append(scalar)
    return result

def expected(case, parameters):
    """Scalar per-MAC oracle; alias reads observe all earlier canonical stores.

    Spatial kernels clear one row then visit ky/kx/column (tap-major). Pointwise
    helpers read every channel for every lane before storing any lane, whereas
    successive blocks/rows/channels observe earlier stores. No Torch convolution,
    native function, canonical Python operator, dot, sum or vector MAC is reused.
    """
    import numpy as np
    arena = case["arena"].copy()
    written = np.zeros(len(arena), dtype=bool)
    mode, source, target = (case[key] for key in ("mode", "source", "target"))
    incoming, size, weights, bias = (case[key] for key in ("incoming", "size", "weights", "bias"))

    def mac(total, value, coefficient):
        """Round the multiply before adding; never contract into an FMA."""
        return np.float32(total + np.float32(value * coefficient))

    def block(src, dst, width, area, weight, bias_index):
        """Own all lane accumulators until all input-channel reads complete."""
        totals = [np.float32(0)] * width
        for ic in range(incoming):
            for lane in range(width):
                totals[lane] = mac(totals[lane], arena[src + ic * area + lane], parameters[weight + ic])
        for lane in range(width):
            if bias_index >= 0:
                totals[lane] = np.float32(totals[lane] + parameters[bias_index])
            arena[dst + lane] = totals[lane]
            written[dst + lane] = True

    if mode in (7, 8):
        coefficient = np.asarray([case["bias"]], dtype="<u4").view("<f4")[0]
        with np.errstate(invalid="ignore", over="ignore", under="ignore"):
            for column in range(case["area"]):
                sx = column * case["stride"] + case["kernel"]
                if 0 <= sx < size:
                    index = target + column
                    arena[index] = mac(arena[index], arena[source + sx], coefficient)
                    written[index] = True
        return arena, written, True
    if mode in (3, 4):
        block(source, target, 8 if mode == 3 else 4, case["area"], weights, bias)
        return arena, written, True
    if case["expired"]:
        return arena, written, False
    if mode in (5, 6):
        import math
        f = np.float32
        channels = case["channels"]
        area = size * size
        # Two compensated CHW reductions reproduce the scalar recurrence exactly;
        # do not replace them with NumPy reductions or reassociate the affine MACs.
        group_size = channels * area // 4
        for group in range(case["start"], case["end"]):
            first = source + group * group_size
            total, correction = f(0), f(0)
            for i in range(group_size):
                adjusted = f(arena[first + i] - correction)
                updated = f(total + adjusted)
                correction = f(f(updated - total) - adjusted)
                total = updated
            mean = f(float(total) / float(f(group_size)))
            total, correction = f(0), f(0)
            for i in range(group_size):
                delta = f(arena[first + i] - mean)
                adjusted = f(f(delta * delta) - correction)
                updated = f(total + adjusted)
                correction = f(f(updated - total) - adjusted)
                total = updated
            variance = f(float(total) / float(f(group_size)))
            inverse = f(1.0 / float(f(math.sqrt(float(f(variance + f(.00001)))))))
            for channel in range(group * (channels // 4), (group + 1) * (channels // 4)):
                scale, shift = parameters[weights + channel], parameters[bias + channel]
                for pixel in range(area):
                    index = source + channel * area + pixel
                    value = f(f(f(f(arena[index] - mean) * inverse) * scale) + shift)
                    arena[index] = f(0) if value < f(0) else value
                    written[index] = True
        return arena, written, True
    for channel in range(case["start"], case["end"]):
        if mode == 2:
            area = size * size
            for row in range(size):
                column = 0
                for width in (8, 4, 1):
                    while column + width <= size:
                        block(source + row * size + column,
                              target + channel * area + row * size + column,
                              width, area, weights + channel * incoming,
                              bias + channel if bias >= 0 else -1)
                        column += width
            continue
        # Padding skips taps, while row clearing is observable under aliasing.
        # Preserve channel/row/tap/column order when comparing whole arenas.
        extent, stride, kernel = (320, 2, 3) if mode == 0 else (size, case["stride"], case["kernel"])
        output = extent // stride
        input_base = source if mode == 0 else source + channel * extent * extent
        for row in range(output):
            dst = target + channel * output * output + row * output
            arena[dst:dst + output] = np.float32(0)
            written[dst:dst + output] = True
            for ky in range(kernel):
                sy = row * stride + ky - kernel // 2
                if not 0 <= sy < extent:
                    continue
                for kx in range(kernel):
                    coefficient = parameters[weights + channel * kernel * kernel + ky * kernel + kx]
                    for column in range(output):
                        sx = column * stride + kx - kernel // 2
                        if 0 <= sx < extent:
                            arena[dst + column] = mac(arena[dst + column],
                                arena[input_base + sy * extent + sx], coefficient)
            if mode == 1 and case["relu"]:
                for column in range(output):
                    if arena[dst + column] < np.float32(0):
                        arena[dst + column] = np.float32(0)
    return arena, written, True

def payload(case):
    """Encode only inputs: fixed descriptor then raw little-endian binary32 bits.

    The caller supplies outer record framing. No expected values, write mask or
    case name enters the kernel transport.
    """
    return (struct.pack("<16i", *(case[key] for key in FIELDS))
            + case["arena"].astype("<f4", copy=False).tobytes())
