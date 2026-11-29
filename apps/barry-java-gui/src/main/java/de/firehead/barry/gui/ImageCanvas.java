// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.gui;

import java.awt.BasicStroke;
import java.awt.Color;
import java.awt.Dimension;
import java.awt.Graphics;
import java.awt.Graphics2D;
import java.awt.RenderingHints;
import java.awt.geom.Path2D;
import java.util.Collections;
import java.util.List;
import java.util.Optional;
import javax.swing.JPanel;

/** Pixels and polygons always share one frame and the same display transform. */
final class ImageCanvas extends JPanel {
    private Optional<ImageNormalizer.Frame> frame = Optional.empty();
    private List<double[]> polygons = Collections.emptyList();
    private boolean fit = true;
    /** Creates a dark canvas before any image or result exists. */
    ImageCanvas() { setBackground(new Color(45, 45, 45)); }
    /**
     * Displays the selected normalized frame and invalidates previous overlays.
     *
     * @param value normalized frame, or empty to clear the canvas
     */
    void showFrame(final Optional<ImageNormalizer.Frame> value) {
        frame = value;
        polygons = Collections.emptyList();
        revalidate(); repaint();
    }
    /** Clears fitted overlays without discarding the displayed image. */
    void clearResults() { polygons = Collections.emptyList(); repaint(); }
    /**
     * Rejects geometry from another normalized frame, even if dimensions match.
     *
     * @param analyzed frame whose coordinates define the overlays
     * @param values fitted polygons for that frame
     */
    void showResults(final ImageNormalizer.Frame analyzed, final List<double[]> values) {
        if (!frame.isPresent() || frame.get() != analyzed) return;
        polygons = values;
        repaint();
    }
    /**
     * Selects fit-to-viewport or native-pixel display without changing inference pixels.
     *
     * @param value whether to fit the image to the viewport
     */
    void setFit(final boolean value) { fit = value; revalidate(); repaint(); }
    /**
     * Returns the fit-mode viewport preference or native pixel dimensions for
     * scrollable 100% viewing.
     *
     * @return preferred canvas extent
     */
    @Override public Dimension getPreferredSize() {
        if (fit || !frame.isPresent()) return new Dimension(700, 550);
        final ImageNormalizer.Frame current = frame.get();
        return new Dimension(current.width, current.height);
    }
    // Apply one image-space transform to both pixels and fitted quadrilaterals;
    // inverse-scale the stroke to keep overlay thickness constant on screen.
    /** {@inheritDoc} */
    @Override protected void paintComponent(final Graphics graphics) {
        super.paintComponent(graphics);
        if (!frame.isPresent()) return;
        final ImageNormalizer.Frame current = frame.get();
        final Graphics2D g = (Graphics2D) graphics.create();
        try {
            final double scale = fit
                ? Math.min((double) getWidth() / current.width, (double) getHeight() / current.height) : 1;
            final double x = Math.max(0, (getWidth() - current.width * scale) / 2);
            final double y = Math.max(0, (getHeight() - current.height * scale) / 2);
            g.translate(x, y); g.scale(scale, scale);
            g.setRenderingHint(RenderingHints.KEY_INTERPOLATION, RenderingHints.VALUE_INTERPOLATION_NEAREST_NEIGHBOR);
            g.drawImage(current.display, 0, 0, null);
            g.setColor(new Color(0, 210, 80));
            g.setStroke(new BasicStroke((float) (2 / scale)));
            for (final double[] corners : polygons) {
                final Path2D polygon = new Path2D.Double();
                polygon.moveTo(corners[0], corners[1]);
                for (int i = 2; i < 8; i += 2) polygon.lineTo(corners[i], corners[i + 1]);
                polygon.closePath();
                g.draw(polygon);
            }
        } finally { g.dispose(); }
    }
}
