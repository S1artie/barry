// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry;

/** Immutable barcode-body geometry, not a decoded or validated barcode. */
public final class Region {
    private final int left;
    private final int top;
    private final int right;
    private final int bottom;
    private final double[] corners;
    private final boolean canonical;

    /**
     * Copies eight finite interleaved x/y coordinates in input-image pixels.
     *
     * <p>Localized bounds are clipped floor/ceiling outer pixel edges, with right/bottom
     * exclusive. Supplied-region decoding uses only the unclipped corners: bounds are
     * descriptive and never inference hints. Localized corners are clockwise, starting at
     * the topmost then leftmost vertex; supplied corners may use either winding.
     *
     * <p>Construction checks finite coordinates, not shape. Strict convexity and absolute
     * area greater than {@code 1e-9} square pixels are checked separately when supplied to
     * {@link RegionDecoder}.
     *
     * @param left descriptive left outer pixel edge
     * @param top descriptive top outer pixel edge
     * @param right descriptive exclusive right outer pixel edge
     * @param bottom descriptive exclusive bottom outer pixel edge
     * @param corners eight finite interleaved x/y coordinates, defensively copied
     * @throws IllegalArgumentException if corners are null, nonfinite or not eight elements
     */
    public Region(final int left, final int top, final int right, final int bottom,
            final double[] corners) {
        this.corners = copyCorners(corners);
        this.left = left;
        this.top = top;
        this.right = right;
        this.bottom = bottom;
        canonical = false;
    }

    /**
     * Creates a region from four vertices in perimeter order in the submitted frame.
     *
     * <p>Either winding and any starting vertex are accepted. The copied vertices are
     * ordered clockwise from the topmost, then leftmost point. Only the descriptive
     * bounds are clipped to the frame: the minimum edges are rounded down and the
     * exclusive maximum edges up. A wholly outside region can have empty bounds.
     *
     * @param corners eight finite interleaved x/y coordinates in image pixels
     * @param width submitted frame width in pixels, 1..65535
     * @param height submitted frame height in pixels, 1..65535
     * @return an independent region retaining the unclipped vertices
     * @throws IllegalArgumentException if the dimensions are invalid or exceed 100 million
     *     pixels, or the corners do not form a finite, strictly convex quadrilateral with
     *     absolute area greater than {@code 1e-9} square pixels
     */
    public static Region fromCorners(final double[] corners, final int width, final int height) {
        FacadeSupport.validateImage(Long.MAX_VALUE, width, height, width);
        return new Region(corners, width, height);
    }

    private Region(final double[] supplied, final int width, final int height) {
        corners = copyCorners(supplied);
        canonicalize(corners, 0);
        canonical = true;
        double minX = corners[0];
        double maxX = corners[0];
        double minY = corners[1];
        double maxY = corners[1];
        for (int i = 2; i < 8; i += 2) {
            minX = Math.min(minX, corners[i]);
            maxX = Math.max(maxX, corners[i]);
            minY = Math.min(minY, corners[i + 1]);
            maxY = Math.max(maxY, corners[i + 1]);
        }
        left = clippedEdge(Math.floor(minX), width);
        top = clippedEdge(Math.floor(minY), height);
        right = clippedEdge(Math.ceil(maxX), width);
        bottom = clippedEdge(Math.ceil(maxY), height);
    }

    private static int clippedEdge(final double edge, final int limit) {
        return (int) Math.max(0, Math.min(edge, limit));
    }

    private static double[] copyCorners(final double[] corners) {
        if (corners == null || corners.length != 8) {
            throw new IllegalArgumentException("invalid region geometry");
        }
        final double[] snapshot = corners.clone();
        for (final double coordinate : snapshot) {
            if (!Double.isFinite(coordinate)) {
                throw new IllegalArgumentException("invalid region geometry");
            }
        }
        return snapshot;
    }

    /**
     * Returns a defensive copy of the eight fitted corner coordinates.
     *
     * @return a new eight-element array of interleaved x/y image-pixel coordinates
     */
    public double[] getCorners() {
        return corners.clone();
    }

    /**
     * Returns the descriptive left outer pixel edge.
     * @return left image-pixel edge
     */
    public int getLeft() { return left; }

    /**
     * Returns the descriptive top outer pixel edge.
     * @return top image-pixel edge
     */
    public int getTop() { return top; }

    /**
     * Returns the descriptive exclusive right outer pixel edge.
     * @return exclusive right image-pixel edge
     */
    public int getRight() { return right; }

    /**
     * Returns the descriptive exclusive bottom outer pixel edge.
     * @return exclusive bottom image-pixel edge
     */
    public int getBottom() { return bottom; }

    /**
     * Canonicalizes into persistent decoder storage without a getter copy.
     * Strictly consistent edge-cross-product signs reject concave, crossing and
     * collinear quadrilaterals before the native decoder sees them. Signed area
     * determines winding in image coordinates; choosing the topmost then
     * leftmost vertex makes equivalent caller windings use the same transport.
     *
     * @param target decoder-provided array with room for eight coordinates
     * @param offset starting coordinate index in the target
     * @throws IllegalArgumentException if the quadrilateral is not strictly convex or has
     *     absolute area no greater than {@code 1e-9} square pixels
     */
    void copyCanonicalCornersTo(final double[] target, final int offset) {
        System.arraycopy(corners, 0, target, offset, 8);
        if (!canonical) canonicalize(target, offset);
    }

    private static void canonicalize(final double[] corners, final int offset) {
        double area = 0.0;
        final double x = corners[offset];
        final double y = corners[offset + 1];
        for (int i = 1; i < 3; i++) {
            final int a = offset + i * 2;
            final int b = a + 2;
            area += (corners[a] - x) * (corners[b + 1] - y)
                    - (corners[a + 1] - y) * (corners[b] - x);
        }
        area /= 2.0;
        boolean positive = true;
        boolean negative = true;
        for (int i = 0; i < 4; i++) {
            final int a = offset + i * 2;
            final int b = offset + ((i + 1) % 4) * 2;
            final int c = offset + ((i + 2) % 4) * 2;
            final double cross = (corners[b] - corners[a]) * (corners[c + 1] - corners[b + 1])
                    - (corners[b + 1] - corners[a + 1]) * (corners[c] - corners[b]);
            if (!Double.isFinite(cross)) throw new IllegalArgumentException("invalid decoding region");
            positive &= cross > 0.0;
            negative &= cross < 0.0;
        }
        if (!Double.isFinite(area) || Math.abs(area) <= 1e-9 || !(positive || negative)) {
            throw new IllegalArgumentException("invalid decoding region");
        }
        int first = offset;
        for (int i = offset + 2; i < offset + 8; i += 2) {
            if (corners[i + 1] < corners[first + 1]
                    || (corners[i + 1] == corners[first + 1] && corners[i] < corners[first])) {
                first = i;
            }
        }
        // Rotate the perimeter in place to start at first, then correct its winding.
        if (first != offset) {
            reverseVertices(corners, offset, first - 2);
            reverseVertices(corners, first, offset + 6);
            reverseVertices(corners, offset, offset + 6);
        }
        if (area < 0.0) reverseVertices(corners, offset + 2, offset + 6);
    }

    private static void reverseVertices(final double[] corners, int left, int right) {
        while (left < right) {
            final double x = corners[left];
            final double y = corners[left + 1];
            corners[left] = corners[right];
            corners[left + 1] = corners[right + 1];
            corners[right] = x;
            corners[right + 1] = y;
            left += 2;
            right -= 2;
        }
    }
}
