# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors

"""Finite, source-authenticated synthetic camera profile policy (stdlib only)."""
from __future__ import annotations

import json
import math
from pathlib import Path

PHASE_SEED_VERSION = 1
CATEGORY_NAMES = (
    "packaging", "motion-blur", "defocus", "low-light", "overexposure",
    "jpeg-artifacts", "uneven-light", "combined",
)

# Rounded upward to .001 from the retained generator-4 practical 9,000-image
# calibration (outcomes SHA256 df265c0e19ba2f883dda73a7d7f0c3ff12a96e7b0e03dd731fa781ca2c3bd36a).
# Coverage includes the complete white label, quiet support and human-readable
# print, not the annotated bar body or the surrounding package.
_LABEL_FRAME_BASELINES = {
    "CODE_128": (.138, .265), "CODE_39": (.169, .257),
    "CODE_93": (.135, .257), "EAN_13": (.088, .202),
    "EAN_8": (.068, .154), "ITF": (.094, .198),
    "ITF_14": (.123, .272), "UPC_A": (.088, .204),
    "UPC_E": (.056, .141),
}

DEFAULT_PHYSICAL_DAMAGE = {
    "probability": .5, "max_body_fraction": .02,
    "size_modules": [.5, 2.0], "marks": [1, 3],
}

def frame_fractions(geometry, symbology):
    """Use the existing matrix framing for newer formats without changing frozen profile data."""
    if symbology in ("AZTEC", "MAXICODE", "GS1_DATABAR", "DOTCODE", "HAN_XIN"):
        symbology = "DATA_MATRIX"
    return geometry["label_frame_fraction"][symbology]



def _damage_policy(policy):
    """Validate finite bounded physical-damage ranges and return detached mutable range lists."""
    if type(policy) is not dict or set(policy) != set(DEFAULT_PHYSICAL_DAMAGE):
        raise ValueError("invalid profile: physical_damage keys")
    for name, maximum in (("probability", 1), ("max_body_fraction", .02)):
        value = policy[name]
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= maximum:
            raise ValueError(f"invalid profile: physical_damage.{name}")
    for name, low, high, integer in (("size_modules", .125, 2, False), ("marks", 1, 3, True)):
        pair = policy[name]
        if (type(pair) is not list or len(pair) != 2
                or any(type(v) not in ((int,) if integer else (int, float))
                       or not math.isfinite(v) or not low <= v <= high for v in pair)
                or pair[0] > pair[1]):
            raise ValueError(f"invalid profile: physical_damage.{name}")
    if policy["probability"] and not policy["max_body_fraction"]:
        raise ValueError("invalid profile: damage requires positive area")
    return {name: list(value) if isinstance(value, list) else value for name, value in policy.items()}


def _profile_json(path: str | Path) -> dict:
    """Read parameter data without accepting duplicate keys or nonfinite numbers."""
    def unique(pairs):
        """Reject ambiguous repeated profile fields instead of last-value wins."""
        value = {}
        for key, item in pairs:
            if key in value:
                raise ValueError(f"invalid profile: duplicate JSON key {key}")
            value[key] = item
        return value

    def nonfinite(value):
        """Reject JSON NaN/Infinity spellings rather than treating them as profile data."""
        raise ValueError(f"invalid profile: nonfinite JSON number {value}")

    def finite_float(value):
        """Reject finite-looking exponent literals that overflow Python float."""
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("invalid profile: nonfinite JSON number")
        return number

    try:
        return json.loads(Path(path).read_bytes(), object_pairs_hook=unique,
                          parse_constant=nonfinite, parse_float=finite_float)
    except (OSError, UnicodeError, ValueError, RecursionError) as error:
        raise ValueError(f"invalid profile JSON: {path}") from error


def _interpolate(start, end, level):
    """Interpolate the finite difficulty level while preserving exact endpoint values."""
    if level == 0:
        return start
    if level == 4:
        return end
    return start + (end - start) * (level / 4)


def _range(hard, easy, level, *, integer=False):
    # Integer upper/lower bounds round toward the initial, harder endpoint.
    """Interpolate both range endpoints, rounding integer bounds toward the harder endpoint."""
    result = []
    for start, end in zip(hard, easy):
        value = _interpolate(start, end, level)
        if integer:
            value = (math.floor(value) if end > start else math.ceil(value))
        result.append(value)
    return result


def resolve_profile(profile: dict | None) -> dict:
    """Validate an explicit input policy, or load the packaged numeric default.

    Return a fresh resolved tree. Resolved trees are evidence, not valid inputs;
    callers forward only ``result["input"]`` to rendering workers.
    """
    if profile is None:
        profile = _profile_json(Path(__file__).with_name("default-profile.json"))
    keys = {"profile_version", "geometry_level", "resolution_lift", "category_levels"}
    if type(profile) is dict and profile.get("profile_version") in (3, 4, 5):
        keys.add("physical_damage")
    if type(profile) is not dict or set(profile) != keys:
        raise ValueError("invalid profile: expected exact input keys")
    if type(profile["profile_version"]) is not int or profile["profile_version"] not in (1, 2, 3, 4, 5):
        raise ValueError("invalid profile: unsupported profile_version")
    for name in ("geometry_level", "resolution_lift"):
        if type(profile[name]) is not int or not 0 <= profile[name] <= 4:
            raise ValueError(f"invalid profile: {name} must be an integer in 0..4")
    levels = profile["category_levels"]
    if type(levels) is not dict or set(levels) != set(CATEGORY_NAMES):
        raise ValueError("invalid profile: expected all category_levels exactly once")
    for name, value in levels.items():
        if type(value) is not int or not 0 <= value <= 4:
            raise ValueError(f"invalid profile: category_levels.{name} must be an integer in 0..4")
    explicit = {"profile_version": profile["profile_version"], "geometry_level": profile["geometry_level"],
                "resolution_lift": profile["resolution_lift"],
                "category_levels": {name: levels[name] for name in CATEGORY_NAMES}}
    if explicit["profile_version"] >= 3:
        explicit["physical_damage"] = _damage_policy(profile["physical_damage"])
    geometry_level = explicit["geometry_level"]
    multiplier = 2 + geometry_level / 4
    geometry = {"label_frame_fraction": {
        symbology: {"camera": [camera * multiplier, .95],
                    "clean": [clean * multiplier, .95]}
        for symbology, (camera, clean) in _LABEL_FRAME_BASELINES.items()}}
    if explicit["profile_version"] >= 3:
        geometry["label_frame_fraction"]["QR_CODE"] = {
            "camera": [.25 * multiplier, .95], "clean": [.30 * multiplier, .95]}
    if explicit["profile_version"] >= 4:
        # Independent rectangular axes retain their source aspect ratio. The
        # full quiet-supported label, not the surrounding package, is framed.
        geometry["label_frame_fraction"]["DATA_MATRIX"] = {
            "camera": [.20 * multiplier, .95], "clean": [.25 * multiplier, .95]}
    if explicit["profile_version"] >= 5:
        for symbology in ("PDF417", "MICROPDF417"):
            geometry["label_frame_fraction"][symbology] = {
                "camera": [.20 * multiplier, .95], "clean": [.25 * multiplier, .95]}
    for name, start, end in (
            ("corner_jitter", .08, .02), ("package_padding", 70, 32),
            ("package_min_width", 500, 240), ("package_vertical_padding", 220, 140),
            ("package_height_ratio", .69, .40)):
        geometry[name] = _interpolate(start, end, geometry_level)
    categories = {}
    for name in CATEGORY_NAMES:
        level = levels[name]
        dark = name in ("low-light", "combined")
        grain = {"model": "signal-dependent-luma-v1",
                 "read_sigma": _range((4, 6) if dark else (3, 5),
                                      (3, 4) if dark else (2.5, 3.5), level),
                 "shot_sigma": _range((8, 11) if dark else (6, 9),
                                      (5, 7) if dark else (4.5, 6), level),
                 "correlation_pixels": 4, "weights": [.8, .6],
                 "seed_domain": "sensor-grain"}
        motion = (_range((3, 9 if name == "combined" else 15), (3, 3), level, integer=True)
                  if name in ("motion-blur", "combined") else [0, 0])
        if explicit["profile_version"] >= 2 and name in ("motion-blur", "combined"):
            motion[1] = max(motion[0], (motion[1] + 1) // 2)
        defocus = (_range((.35, 1.0 if name == "combined" else 1.8), (.35, .35), level)
                   if name in ("defocus", "combined") else [0.0, 0.0])
        quality = _range((20, 45) if name == "jpeg-artifacts" else
                         (35, 65) if name == "combined" else (75, 95),
                         (80, 85) if name == "jpeg-artifacts" else
                         (85, 90) if name == "combined" else (90, 95), level, integer=True)
        lighting = {"kind": "normal"}
        if name == "low-light":
            lighting = {"kind": "low-light", "gain": _range((.18, .55), (.60, .70), level),
                        "tint": _range((.8, 1.2), (.95, 1.05), level)}
            if explicit["profile_version"] >= 2:
                lighting["attenuation_scale"] = .5
        elif name == "overexposure":
            lighting = {"kind": "overexposure", "gain": _range((1.3, 2.2), (1.10, 1.25), level),
                        "offset": _range((10, 60), (3, 8), level),
                        "highlight_strength": _range((60, 140), (15, 30), level),
                        "highlight_center_fraction": [-.08, .08],
                        "highlight_radius_fraction": [.12, .28]}
        elif name in ("uneven-light", "combined"):
            lighting = {"kind": "uneven-light", "minimum_gain":
                        _interpolate(.5 if name == "combined" else .45, .80, level),
                        "maximum_gain": 1.1, "angle": [-180.0, 180.0],
                        "linear": _range((.2, .5), (.08, .15), level),
                        "quadratic": _range((.05, .25), (.02, .05), level),
                        "gain": _range((.75, 1.0), (.90, 1.0), level),
                        "vignette": _range((.10, .45), (.04, .10), level),
                        "shadow_strength": _range((.15, .35), (.04, .08), level),
                        "shadow_position": [-.3, .3], "shadow_width": [.08, .22]}
        categories[name] = {"grain": grain, "motion_length": motion,
                            "defocus_radius": defocus, "jpeg_quality": quality,
                            "lighting": lighting}
    resolved = {"input": explicit, "geometry": geometry, "categories": categories}
    if explicit["profile_version"] >= 3:
        resolved["physical_damage"] = _damage_policy(explicit["physical_damage"])
    return resolved
