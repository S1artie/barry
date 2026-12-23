// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

package de.firehead.barry.camerax;

import android.Manifest;
import android.content.pm.PackageManager;
import android.os.Bundle;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import androidx.activity.ComponentActivity;
import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.camera.core.Camera;
import androidx.camera.core.CameraSelector;
import androidx.camera.core.ImageAnalysis;
import androidx.camera.core.Preview;
import androidx.camera.core.UseCaseGroup;
import androidx.camera.core.ViewPort;
import androidx.camera.lifecycle.ProcessCameraProvider;
import androidx.camera.view.PreviewView;
import androidx.core.content.ContextCompat;
import com.google.common.util.concurrent.ListenableFuture;
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.input.symbologies.Code39Options;
import de.firehead.barry.output.Barcode;
import de.firehead.barry.output.ExactPayloadDetails;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Start only on explicit request. All binding, generation changes and UI delivery are on main. */
public final class CameraActivity extends ComponentActivity implements CameraRun.Display {
    final ExecutorService lane = Executors.newSingleThreadExecutor();
    private CheckBox code39;
    private final ActivityResultLauncher<String> permission = registerForActivityResult(
            new ActivityResultContracts.RequestPermission(), this::permissionResult);
    private FrameLayout stage;
    private AnalyzedView analyzed;
    private TextView status;
    private Button lens;
    private PreviewView preview;
    private CameraRun run;
    private ProcessCameraProvider provider;
    private Preview previewCase;
    private ImageAnalysis analysis;
    private Camera camera;
    private boolean front;
    private long generation;
    private long permissionRequest = -1;
    private int rotation;

    @Override protected void onCreate(final Bundle state) {
        super.onCreate(state);
        final LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setFitsSystemWindows(true);
        final LinearLayout controls = new LinearLayout(this);
        page.addView(controls);
        button(controls, "Start", this::startCamera);
        button(controls, "Stop", () -> stopCapture("Stopped"));
        lens = button(controls, "Lens: back", () -> {
            final boolean restart = run != null;
            stopCapture("Lens changed; press Start");
            front = !front;
            lens.setText(front ? "Lens: front" : "Lens: back");
            if (restart) startCamera();
        });
        code39 = new CheckBox(this);
        code39.setText("Code 39 only");
        code39.setOnCheckedChangeListener((box, checked) -> stopCapture("Selection changed; press Start"));
        page.addView(code39);
        status = new TextView(this);
        status.setText("Press Start for camera access");
        status.setTag("status");
        final ScrollView details = new ScrollView(this);
        details.addView(status);
        page.addView(details, new LinearLayout.LayoutParams(-1, status.getLineHeight() * 3));
        stage = new FrameLayout(this);
        page.addView(stage, new LinearLayout.LayoutParams(-1, 0, 1));
        analyzed = new AnalyzedView(this);
        analyzed.setTag("analyzed");
        stage.addView(analyzed, new FrameLayout.LayoutParams(-1, -1));
        stage.addOnLayoutChangeListener((v, l, t, r, b, ol, ot, or, ob) -> {
            if (preview != null && (r - l != or - ol || b - t != ob - ot)) restartViewport();
        });
        stage.getViewTreeObserver().addOnPreDrawListener(() -> {
            if (preview != null && run != null && preview.getDisplay() != null) {
                if (preview.getDisplay().getRotation() != rotation) restartViewport();
                else refreshTransform();
            }
            return true;
        });
        setContentView(page);
    }

    private Button button(final LinearLayout row, final String label, final Runnable click) {
        final Button button = new Button(this);
        button.setText(label);
        button.setOnClickListener(v -> click.run());
        row.addView(button);
        return button;
    }

    private void startCamera() {
        requestCamera(checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED,
                () -> permission.launch(Manifest.permission.CAMERA));
    }

    void requestCamera(final boolean granted, final Runnable requestPermission) {
        stopCapture("Starting camera…");
        if (permissionRequest != -1) {
            status.setText("Finish the pending permission request, then press Start");
        } else if (granted) {
            openCapture();
        } else {
            permissionRequest = generation;
            requestPermission.run();
        }
    }

    void permissionResult(final boolean granted) {
        final boolean current = permissionRequest == generation;
        permissionRequest = -1;
        if (!current) return; // a stop, resize or new request retired the decision
        if (!granted) {
            stopCapture("Camera permission not granted. Press Start to retry or use system settings.");
        } else {
            openCapture();
        }
    }

    private void restartViewport() {
        stopCapture("Viewport changed");
        final long next = generation;
        stage.post(() -> { if (generation == next) startCamera(); });
    }

    CameraRun openRun(final ScanOptions settings, final Runnable ready) {
        if (run != null) throw new IllegalStateException("Stop the previous camera generation first");
        run = new CameraRun(this, lane, settings, this);
        run.open(ready);
        return run;
    }

    private void openCapture() {
        final long ticket = generation;
        // A new PreviewView can't leak a matching-looking sensor matrix from a previous lens.
        preview = new PreviewView(this);
        preview.setImplementationMode(PreviewView.ImplementationMode.COMPATIBLE);
        preview.setScaleType(PreviewView.ScaleType.FILL_CENTER);
        stage.addView(preview, 0, new FrameLayout.LayoutParams(-1, -1));
        rotation = stage.getDisplay().getRotation();
        preview.getPreviewStreamState().observe(this, stream -> refreshTransform());
        final ScanOptions.Builder options = ScanOptions.builder().budgetMs(250);
        if (code39.isChecked()) options.symbologies(Code39Options.defaults());
        openRun(options.build(), () -> {
            final ListenableFuture<ProcessCameraProvider> future;
            try {
                future = ProcessCameraProvider.getInstance(this);
            } catch (final RuntimeException error) {
                stopCapture("Cannot initialize CameraX: " + error);
                return;
            }
            future.addListener(() -> {
                if (generation != ticket) return;
                try {
                    provider = future.get(); // listener runs only after completion
                    bindWhenLaidOut(ticket);
                } catch (final InterruptedException error) {
                    Thread.currentThread().interrupt();
                    stopCapture("Camera initialization interrupted");
                } catch (final ExecutionException | RuntimeException error) {
                    stopCapture("Camera unavailable: " + error);
                }
            }, ContextCompat.getMainExecutor(this));
        });
    }

    private void bindWhenLaidOut(final long ticket) {
        if (ticket != generation) return;
        if (!preview.isLaidOut() || preview.getWidth() == 0 || preview.getHeight() == 0) {
            final android.view.View.OnLayoutChangeListener once = new android.view.View.OnLayoutChangeListener() {
                @Override public void onLayoutChange(final android.view.View view, final int l,
                        final int t, final int r, final int b, final int ol, final int ot,
                        final int or, final int ob) {
                    if (r <= l || b <= t) return;
                    view.removeOnLayoutChangeListener(this);
                    bindWhenLaidOut(ticket);
                }
            };
            preview.addOnLayoutChangeListener(once);
            return;
        }
        try {
            final ViewPort port = preview.getViewPort();
            if (port == null) { stopCapture("No preview viewport. Press Start to retry."); return; }
            previewCase = new Preview.Builder().setTargetRotation(rotation).build();
            previewCase.setSurfaceProvider(preview.getSurfaceProvider());
            analysis = new ImageAnalysis.Builder().setTargetRotation(rotation)
                    .setOutputImageFormat(ImageAnalysis.OUTPUT_IMAGE_FORMAT_YUV_420_888)
                    .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST).build();
            analysis.setAnalyzer(lane, run);
            final CameraSelector selector = front ? CameraSelector.DEFAULT_FRONT_CAMERA
                    : CameraSelector.DEFAULT_BACK_CAMERA;
            camera = provider.bindToLifecycle(this, selector, new UseCaseGroup.Builder()
                    .setViewPort(port).addUseCase(previewCase).addUseCase(analysis).build());
            camera.getCameraInfo().getCameraState().observe(this, state -> {
                if (generation == ticket && state.getError() != null) {
                    stopCapture("Camera interrupted: " + state.getError().getCode() + ". Press Start to retry.");
                }
            });
        } catch (final RuntimeException error) {
            stopCapture("Cannot bind the selected camera: " + error);
        }
    }

    private void refreshTransform() {
        if (preview != null && run != null) {
            run.setPreviewSensorToView(preview.getPreviewStreamState().getValue() == PreviewView.StreamState.STREAMING
                    ? preview.getSensorToViewTransform() : null);
        }
    }

    @Override public void show(final CameraRun.Frame frame) {
        analyzed.show(frame);
        final StringBuilder text = new StringBuilder("Frame ").append(frame.timestamp)
                .append(frame.result.isComplete() ? " · complete" : " · partial")
                .append(" · ").append(frame.result.getBarcodes().size()).append(" read(s)");
        frame.result.getStopReason().ifPresent(reason -> text.append(" · ").append(reason));
        for (final Barcode barcode : frame.result.getBarcodes()) {
            text.append('\n').append(barcode.getSymbology()).append(": ")
                    .append(barcode.getText().map(org.json.JSONObject::quote).orElse("(text unavailable)"));
            if (barcode.getDetails() instanceof ExactPayloadDetails) {
                final byte[] bytes = ((ExactPayloadDetails) barcode.getDetails()).getPayloadBytes();
                text.append(" · ").append(bytes.length).append(" bytes:");
                for (final byte b : bytes) {
                    text.append(' ').append(Character.forDigit((b & 255) >>> 4, 16))
                            .append(Character.forDigit(b & 15, 16));
                }
            }
        }
        status.setText(text);
    }

    @Override public void clear() {
        analyzed.clear();
        status.setText("Waiting for current frame");
    }

    @Override public void error(final String message, final boolean terminal) {
        if (terminal) stopCapture(message);
        else { analyzed.clear(); status.setText(message); }
    }

    void stopCapture(final String reason) {
        ++generation;
        final CameraRun previous = run;
        if (previous != null) previous.invalidate();
        run = null;
        if (analysis != null) analysis.clearAnalyzer();
        if (camera != null) camera.getCameraInfo().getCameraState().removeObservers(this);
        if (provider != null && previewCase != null && analysis != null) provider.unbind(previewCase, analysis);
        provider = null;
        camera = null;
        previewCase = null;
        analysis = null;
        if (preview != null) {
            preview.getPreviewStreamState().removeObservers(this);
            stage.removeView(preview);
            preview = null;
        }
        if (previous != null) previous.drainAndClose();
        status.setText(reason);
    }

    @Override protected void onStop() {
        stopCapture("Stopped. Press Start to resume.");
        super.onStop();
    }

    @Override protected void onDestroy() {
        lane.shutdown(); // queued close runs after any already admitted frame
        super.onDestroy();
    }
}
