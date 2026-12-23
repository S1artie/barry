// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
package example;

import android.app.Activity;
import android.content.ClipData;
import android.content.Intent;
import android.graphics.Bitmap;
import android.net.Uri;
import android.util.Log;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import java.io.IOException;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Serializes one known-answer check or one bounded document selection, never live preview. */
final class Picker {
    private static final int PICK = 1;
    private static final int MAX_FILES = 8;
    private final Activity host;
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final CheckBox code39;
    private final Button choose;
    private final ImageView preview;
    private final TextView report;
    private volatile long generation;

    Picker(final Activity host) {
        this.host = host;
        final LinearLayout page = new LinearLayout(host);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setFitsSystemWindows(true);
        code39 = new CheckBox(host);
        code39.setText("Code 39 only (unchecked: all families)");
        page.addView(code39);
        choose = new Button(host);
        choose.setText("Choose PNG or JPEG files");
        choose.setOnClickListener(v -> host.startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT)
                .addCategory(Intent.CATEGORY_OPENABLE).setType("image/*")
                .putExtra(Intent.EXTRA_MIME_TYPES, new String[] {"image/png", "image/jpeg"})
                .putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true).putExtra(Intent.EXTRA_LOCAL_ONLY, true), PICK));
        page.addView(choose);
        preview = new ImageView(host);
        preview.setAdjustViewBounds(true);
        page.addView(preview, new LinearLayout.LayoutParams(-1, 0, 1));
        report = new TextView(host);
        report.setTextIsSelectable(true);
        final ScrollView scroll = new ScrollView(host);
        scroll.addView(report);
        page.addView(scroll, new LinearLayout.LayoutParams(-1, 0, 2));
        host.setContentView(page);
        submit(java.util.Collections.emptyList());
    }

    void selected(final int request, final int status, final Intent data) {
        if (request != PICK || status != Activity.RESULT_OK) return;
        final ClipData clip = data == null ? null : data.getClipData();
        final List<Uri> files = new ArrayList<>();
        if (clip != null && clip.getItemCount() <= MAX_FILES) {
            for (int i = 0; i < clip.getItemCount(); i++) files.add(clip.getItemAt(i).getUri());
        } else if (clip == null && data != null && data.getData() != null) {
            files.add(data.getData());
        }
        if (files.isEmpty() || files.contains(null)) {
            ++generation;
            present("Select 1 to " + MAX_FILES + " local image documents.", null);
            return;
        }
        submit(files);
    }

    private void submit(final List<Uri> files) {
        final long ticket = ++generation;
        final boolean selected = code39.isChecked();
        choose.setEnabled(false);
        code39.setEnabled(false);
        preview.setImageBitmap(null);
        report.setText("Scanning...");
        worker.execute(() -> {
            try {
                Loader.open(host.getApplicationContext());
                if (files.isEmpty()) {
                    final String message = Scan.run(Pixels.read(host.getAssets()));
                    Log.i("BarryFirst", message);
                    deliver(ticket, message, null);
                } else {
                    scanFiles(ticket, files, selected);
                }
            } catch (final IOException | RuntimeException | UnsatisfiedLinkError error) {
                Log.e("BarryFirst", "Setup or scan failed", error);
                deliver(ticket, "Setup or scan failed: " + error, null);
            }
        });
    }

    private void scanFiles(final long ticket, final List<Uri> files, final boolean selected) {
        final StringBuilder output = new StringBuilder();
        Bitmap last = null;
        try (final Scan scanner = new Scan()) {
            for (int i = 0; i < files.size() && generation == ticket; i++) {
                output.append("Frame ").append(i + 1).append(": ");
                last = null;
                final ImageInput.Frame frame;
                try {
                    frame = ImageInput.load(host.getContentResolver(), files.get(i));
                } catch (final IOException | SecurityException | IllegalArgumentException error) {
                    output.append("Invalid or unreadable image: ").append(error).append('\n');
                    continue;
                }
                if (generation != ticket) return;
                output.append(frame.getWidth()).append('x').append(frame.getHeight()).append('\n');
                output.append(scanner.frame(frame.getPixels(), frame.getWidth(), frame.getHeight(),
                        2000, selected)).append('\n');
                last = frame.getPreview();
            }
        }
        deliver(ticket, output.toString(), last);
    }

    private void deliver(final long ticket, final String message, final Bitmap last) {
        host.runOnUiThread(() -> { if (generation == ticket) present(message, last); });
    }

    private void present(final String message, final Bitmap last) {
        preview.setImageBitmap(last);
        report.setText(message);
        choose.setEnabled(true);
        code39.setEnabled(true);
    }

    void destroy() {
        ++generation;
        worker.shutdown(); // The worker closes the owner after the admitted call returns.
    }
}
