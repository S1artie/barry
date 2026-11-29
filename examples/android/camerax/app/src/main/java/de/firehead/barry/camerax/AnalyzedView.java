// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

package de.firehead.barry.camerax;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Matrix;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.RectF;
import android.view.View;
import de.firehead.barry.output.Barcode;

/** Draw a detached still and only its own fitted quadrilaterals, never ink on newer live pixels. */
final class AnalyzedView extends View {
    private final Paint ink = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint imagePaint = new Paint(Paint.FILTER_BITMAP_FLAG);
    private final Path outline = new Path();
    private final Matrix placement = new Matrix();
    private Bitmap still;

    AnalyzedView(final Context context) {
        super(context);
        ink.setColor(Color.GREEN);
        ink.setStrokeWidth(4);
        ink.setStyle(Paint.Style.STROKE);
    }

    void clear() {
        still = null;
        outline.reset();
        invalidate();
    }

    void show(final CameraRun.Frame frame) {
        still = frame.pixels;
        outline.reset();
        if (frame.bufferToView != null) {
            placement.set(frame.bufferToView);
            final float[] xy = new float[8];
            for (final Barcode barcode : frame.result.getBarcodes()) {
                final double[] corners = barcode.getCorners();
                for (int i = 0; i < 8; i++) xy[i] = (float) corners[i];
                placement.mapPoints(xy);
                outline.moveTo(xy[0], xy[1]);
                for (int i = 2; i < 8; i += 2) outline.lineTo(xy[i], xy[i + 1]);
                outline.close();
            }
        } else {
            // No valid camera transform: show raw analyzed pixels and suppress geometry.
            placement.setRectToRect(new RectF(0, 0, still.getWidth(), still.getHeight()),
                    new RectF(0, 0, getWidth(), getHeight()), Matrix.ScaleToFit.CENTER);
        }
        invalidate();
    }

    @Override protected void onDraw(final Canvas canvas) {
        super.onDraw(canvas);
        if (still != null) {
            canvas.drawColor(Color.BLACK);
            canvas.drawBitmap(still, placement, imagePaint);
            canvas.drawPath(outline, ink);
        }
    }
}
