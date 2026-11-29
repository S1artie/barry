# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""ML-free convex polygon geometry for records, references and developer tools."""
from __future__ import annotations

import math


def _points(corners):
    """Copy interleaved finite x/y vertices (or a dict's corners) to point pairs.

    At least three vertices are required; this does not establish convexity.
    """
    if isinstance(corners, dict):
        corners = corners["corners"]
    if len(corners) < 6 or len(corners) % 2 or not all(math.isfinite(v) for v in corners):
        raise ValueError("finite polygon coordinates required")
    return list(zip(corners[::2], corners[1::2]))


def _signed_area(points):
    """Compute signed area about the first vertex to reduce translation error."""
    if len(points) < 3:
        return 0.0
    x, y = points[0]
    return sum((a[0]-x)*(b[1]-y)-(a[1]-y)*(b[0]-x)
               for a, b in zip(points[1:-1], points[2:])) / 2


def polygon_area(corners):
    """Return absolute polygon area in squared coordinate units.

    Accept interleaved finite coordinates or a dict containing ``corners``;
    malformed coordinate counts/nonfinite values raise ValueError.
    """
    return abs(_signed_area(_points(corners)))


def canonical_corners(corners):
    """Return a new flat list with deterministic convex polygon ordering.

    Require finite, strictly convex, nondegenerate vertices; invalid polygons
    raise ValueError. Positive signed winding is clockwise in image coordinates
    (x right, y down); the first vertex is minimum (y, x). No clipping occurs.
    """
    points = _points(corners)
    cross = []
    for a, b, c in zip(points, points[1:]+points[:1], points[2:]+points[:2]):
        cross.append((b[0]-a[0])*(c[1]-b[1])-(b[1]-a[1])*(c[0]-b[0]))
    area = _signed_area(points)
    if (not math.isfinite(area) or abs(area) <= 1e-9 or not all(math.isfinite(v) for v in cross)
            or not (all(v > 0 for v in cross) or all(v < 0 for v in cross))):
        raise ValueError("nondegenerate convex polygon required")
    if area < 0:
        points.reverse()
    first = min(range(len(points)), key=lambda i: (points[i][1], points[i][0]))
    points = points[first:]+points[:first]
    return [v for p in points for v in p]


def _intersection_areas(a, b):
    """Return convex intersection and source areas, computing each once."""
    subject = _points(a)
    clip = _points(b)
    signed_b = _signed_area(clip)
    area_a, area_b = abs(_signed_area(subject)), abs(signed_b)
    sign = 1 if signed_b >= 0 else -1
    for start, end in zip(clip, clip[1:]+clip[:1]):
        if not subject:
            return 0.0, area_a, area_b
        def distance(p):
            """Signed inside-half-plane distance, with clip winding normalized."""
            return sign*((end[0]-start[0])*(p[1]-start[1])-(end[1]-start[1])*(p[0]-start[0]))
        output = []
        previous = subject[-1]
        pd = distance(previous)
        for current in subject:
            cd = distance(current)
            if (pd < 0 < cd) or (cd < 0 < pd):
                t = pd/(pd-cd)
                output.append((previous[0]+t*(current[0]-previous[0]), previous[1]+t*(current[1]-previous[1])))
            if cd >= 0:
                output.append(current)
            previous, pd = current, cd
        subject = output
    return min(abs(_signed_area(subject)), area_a, area_b), area_a, area_b


def intersection_area(a, b):
    """Return convex intersection area in squared coordinate units.

    Sutherland-Hodgman clipping accepts either winding. Inputs use interleaved
    finite x/y vertices; callers must supply convex polygons.
    """
    return _intersection_areas(a, b)[0]


def polygon_overlap(a, b):
    """Return intersection/smaller-area in 0..1; zero for zero-area inputs."""
    intersection, area_a, area_b = _intersection_areas(a, b)
    smaller = min(area_a, area_b)
    return intersection / smaller if smaller > 0 else 0.0


def polygon_iou(a, b):
    """Return convex intersection/union in 0..1; zero for zero-area union."""
    intersection, area_a, area_b = _intersection_areas(a, b)
    union = area_a+area_b-intersection
    return intersection/union if union > 0 else 0.0


def _angle(corners):
    """Estimate bar-axis angle in radians from the polygon's longest edge."""
    p = _points(corners)
    edges = [(b[0]-a[0], b[1]-a[1]) for a, b in zip(p, p[1:]+p[:1])]
    dx, dy = max(edges, key=lambda e: e[0]*e[0]+e[1]*e[1])
    # The long edge crosses bars in these body rectangles; report bar axis.
    return math.atan2(dy, dx)+math.pi/2



def clip_rectangle(corners, rectangle):
    """Clip a polygon to (left, top, width, height) without geometry cleanup.

    Preserve the original calibration half-plane arithmetic and plane order,
    including strict crossings and exact on-plane endpoint retention. The
    caller owns canonicalization, duplicate removal and positive-area checks.
    Coordinates share the rectangle's units; return a new flat list, possibly
    empty. Rectangle width/height are extents, not right/bottom coordinates.
    """
    clipped = list(corners)
    left, top, width, height = rectangle
    planes = ((left, top, -1.0, 0.0, 0.0),
              (left, top, 0.0, -1.0, 0.0),
              (left + width, top, 1.0, 0.0, 0.0),
              (left, top + height, 0.0, 1.0, 0.0))
    for cx, cy, nx, ny, extent in planes:
        count = len(clipped) // 2
        if count == 0:
            return clipped
        output = []
        previous_x = clipped[(count - 1) * 2]
        previous_y = clipped[(count - 1) * 2 + 1]
        previous_distance = extent - ((previous_x - cx) * nx + (previous_y - cy) * ny)
        i = 0
        while i < count:
            current_x = clipped[i * 2]
            current_y = clipped[i * 2 + 1]
            current_distance = extent - ((current_x - cx) * nx + (current_y - cy) * ny)
            crossing = False
            if previous_distance < 0.0 and current_distance > 0.0:
                crossing = True
            if previous_distance > 0.0 and current_distance < 0.0:
                crossing = True
            if crossing:
                t = previous_distance / (previous_distance - current_distance)
                output.append(previous_x + (current_x - previous_x) * t)
                output.append(previous_y + (current_y - previous_y) * t)
            if current_distance >= 0.0:
                output.append(current_x)
                output.append(current_y)
            previous_x = current_x
            previous_y = current_y
            previous_distance = current_distance
            i += 1
        clipped = output
    return clipped
