# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Incomplete display references; source descriptions never confer SDK trust."""
from dataclasses import dataclass, replace
import hashlib
from io import BytesIO
import json
from pathlib import Path

import barry
from barry import reference
from barry.geometry import canonical_corners


@dataclass(frozen=True, slots=True)
class ReferenceSet:
    """Incomplete annotation snapshots: ``origin`` path, ``barcodes`` and aligned JSON metadata.

    Geometry is normalized grayscale pixels; absence never asserts barcode absence.
    Metadata defaults to an empty tuple and is informational, not SDK authority.
    """
    origin: Path
    barcodes: tuple
    metadata: tuple[str, ...] = ()


def _source(record):
    """Validate optional descriptive source text without trusting it as provenance."""
    value = record.get("source")
    if "source" in record and not isinstance(value, str):
        raise ValueError("reference source must be an informative string")
    return value


def _image_geometry(path, identity):
    """Bind original coordinates to the exact file already normalized by the UI."""
    if path is None:
        raise ValueError("original or hashless annotations require the current image file")
    from PIL import Image
    encoded = Path(path).read_bytes()
    if hashlib.sha512(encoded).hexdigest() != identity.source_sha512:
        raise ValueError("Image changed since loading; reopen it before importing references")
    with Image.open(BytesIO(encoded)) as image:
        width, height = image.size
        orientation = image.getexif().get(274, 1)
    if type(orientation) is not int or orientation not in range(1, 9):
        raise ValueError("unsupported reference image EXIF orientation")
    normalized_size = (height, width) if orientation >= 5 else (width, height)
    if normalized_size != (identity.width, identity.height):
        raise ValueError("reference image metadata does not match the normalized frame")
    return width, height, orientation


def _annotation_region(annotation, provenance, identity, image_path, image_geometry):
    """Validate visual annotations independently of provider names or SDK claims."""
    if not isinstance(annotation, dict):
        raise ValueError("reference geometry must be an object")
    _source(annotation)
    status = annotation.get("geometry_status")
    if "geometry_status" in annotation and not isinstance(status, str):
        raise ValueError("reference geometry status must be a string")
    hashes_present = False
    for metadata in (provenance, annotation):
        for name, length, expected in (
                ("source_sha512", 128, identity.source_sha512),
                ("normalized_sha256", 64, identity.normalized_sha256)):
            if name in metadata:
                hashes_present = True
                if reference._hash(metadata[name], length, name) != expected:
                    raise ValueError("reference hashes do not match this image")
    if not hashes_present:
        name = provenance.get("source_image")
        if (not isinstance(name, str) or image_path is None
                or Path(name).name != Path(image_path).name):
            raise ValueError("hashless reference must name the current image")
        image_geometry()
    system = annotation.get("coordinate_system", provenance.get("coordinate_system"))
    units = annotation.get("coordinate_units", provenance.get("coordinate_units"))
    if units != "pixels" or system not in (
            "original-image-pixels", "exif-normalized-grayscale-pixels"):
        raise ValueError("reference annotations require declared original or normalized pixel coordinates")
    for field, expected in (("origin", "top-left"), ("x_axis", "right"), ("y_axis", "down")):
        if annotation.get(field, provenance.get(field, expected)) != expected:
            raise ValueError("unsupported reference coordinate axes")
    if system == "original-image-pixels":
        width, height, orientation = image_geometry()
    else:
        width, height, orientation = identity.width, identity.height, 1
    declared_width = annotation.get("width", provenance.get("width"))
    declared_height = annotation.get("height", provenance.get("height"))
    reference._dimensions(declared_width, declared_height)
    if (declared_width, declared_height) != (width, height):
        raise ValueError("reference dimensions do not match the declared image coordinates")
    corners = annotation.get("corners")
    bounds = reference._clipped_bounds(corners, width, height)
    rect = annotation.get("rect")
    keys = ("left", "top", "right", "bottom")
    if (not isinstance(rect, dict) or set(rect) != set(keys)
            or any(type(rect[key]) is not int for key in keys)
            or tuple(rect[key] for key in keys) != bounds):
        raise ValueError("reference rect does not match clipped exclusive corner bounds")
    if orientation != 1:
        points = []
        for x, y in zip(corners[::2], corners[1::2]):
            points.extend({
                2: (width - x, y), 3: (width - x, height - y),
                4: (x, height - y), 5: (y, x), 6: (height - y, x),
                7: (height - y, width - x), 8: (y, width - x),
            }[orientation])
        corners = canonical_corners(points)
        bounds = reference._clipped_bounds(corners, identity.width, identity.height)
    return barry.Region(*bounds, tuple(corners))


def _display_annotation(record, identity, image_path, image_geometry, validation):
    """Parse payload/provenance and optionally replace geometry with validated annotations."""
    provenance = record.get("provenance")
    if not isinstance(provenance, dict):
        raise ValueError("missing reference annotation provenance")
    _source(record)
    _source(provenance)
    if "sdk_type" not in record and "sdk_library_sha256" in provenance:
        library_hash = reference._hash(provenance["sdk_library_sha256"], 64, "sdk_library_sha256")
        if validation is not None:
            validation.validate_library(library_hash)
    if "sdk_type" in record:
        item, = reference._parse_records([record], validation=validation, **identity.kwargs())
        if "reference_geometry" not in record:
            return item
    else:
        symbology, value = record.get("symbology"), record.get("value")
        if symbology is not None and not isinstance(symbology, str):
            raise ValueError("reference symbology must be a string or null")
        if value is not None and not isinstance(value, str):
            raise ValueError("reference value must be text or null")
        item = None
    annotation = record.get("reference_geometry", record)
    region = _annotation_region(annotation, provenance, identity, image_path, image_geometry)
    source = (_source(annotation) if "source" in annotation else
              _source(record) if "source" in record else provenance.get("source"))
    status = annotation.get("geometry_status", record.get("geometry_status"))
    if status is not None and not isinstance(status, str):
        raise ValueError("reference geometry status must be a string")
    if item is None:
        return reference.ReferenceBarcode(symbology, value, region, source=source, geometry_status=status)
    return replace(item, region=region, source=source, geometry_status=status)


def _sidecar(path, document, identity, image_path, validation):
    """Validate an array against exact image identity, lazily reading original EXIF axes."""
    reference._parse_records([], **identity.kwargs())
    if not isinstance(document, list):
        raise ValueError("reference sidecar must be a top-level array")
    original_geometry = None
    def image_geometry():
        """Cache original geometry only when hashless/original-coordinate rows require it."""
        nonlocal original_geometry
        if original_geometry is None:
            original_geometry = _image_geometry(image_path, identity)
        return original_geometry
    records = []
    for row in document:
        if not isinstance(row, dict):
            raise ValueError("reference barcode must be an object")
        records.append(_display_annotation(row, identity, image_path, image_geometry, validation))
    return ReferenceSet(path, tuple(records), tuple(json.dumps(row, ensure_ascii=False, indent=2)
                                                   for row in document))


def load_adjacent(path, identity, *, validation=None):
    """Load the same-stem JSON display sidecar, or None only when absent.

    I/O/validation errors propagate; no SDK or scanner is invoked.
    """
    sidecar = Path(path).with_suffix(".json")
    try:
        document = reference._read_json(sidecar)
    except FileNotFoundError:
        return None
    return _sidecar(sidecar, document, identity, path, validation)


def load_manual(path, identity, image_path=None, *, validation=None):
    """Load sidecar arrays or calibrated positive-only EAN-13 export for this image.

    Hashes and dimensions must select exactly one export row; filenames alone
    never identify it. Return independent normalized pixel geometry and display metadata.
    Invalid provenance/geometry or no accepted canonical objects raises ValueError;
    file/JSON failures propagate. This reads annotations and never performs inference.
    """
    path = Path(path)
    document = reference._read_json(path)
    if isinstance(document, list):
        return _sidecar(path, document, identity, image_path, validation)
    if (not isinstance(document, dict) or type(document.get("schema_version")) is not int
            or document["schema_version"] != 1 or document.get("coverage") != "positive-only"):
        raise ValueError("Expected schema-v1 positive-only annotation export or sidecar array")
    metadata = reference.reference_metadata_for_row(document.get("metadata"), validation=validation)
    rows = document.get("images")
    if not isinstance(rows, list):
        raise ValueError("Reference export images must be a list")
    matches = []
    for row in rows:
        selected = reference.reference_metadata_for_row(metadata, row, validation=validation)
        if all(row.get(k) == v for k, v in identity.kwargs().items()):
            matches.append((row, selected))
    if len(matches) != 1:
        raise ValueError("Reference hashes and dimensions must match exactly once; filenames are insufficient")
    row, selected = matches[0]
    policy = selected.get("coordinate_policy", {})
    if (policy.get("units") not in ("pixels", "percentage")
            or policy.get("geometry_policy") not in ("full-body", "support-only")
            or row.get("coverage") != "positive-only" or row.get("status") != "accepted"):
        raise ValueError("Reference requires accepted, calibrated positive geometry")
    objects = row.get("objects")
    if not isinstance(objects, list):
        raise ValueError("Reference objects must be a list")
    result = []
    presentation = []
    for obj in objects:
        if not isinstance(obj, dict):
            raise ValueError("Reference object must be an object")
        if obj.get("type") != 7 or obj.get("success") is not True or obj.get("geometry_status") != "valid":
            continue
        if obj.get("provenance") != "sdk" or not isinstance(obj.get("text"), str):
            raise ValueError("Canonical reference requires SDK provenance and verbatim text")
        corners = tuple(canonical_corners(obj.get("corners")))
        bounds = reference._clipped_bounds(corners, identity.width, identity.height)
        result.append(reference.ReferenceBarcode("EAN-13", obj["text"], barry.Region(*bounds, corners),
                                                sdk_type=7, sdk_subtype=obj.get("subtype")))
        presentation.append(json.dumps({"object": obj, "reference_metadata": selected,
                                        "image_identity": identity.kwargs()}, ensure_ascii=False, indent=2))
    if not result:
        raise ValueError("This image has no canonical successful EAN-13 SDK geometry")
    return ReferenceSet(path, tuple(result), tuple(presentation))
