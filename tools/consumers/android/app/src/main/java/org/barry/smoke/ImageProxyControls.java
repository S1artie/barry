// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

package org.barry.smoke;

import android.graphics.ImageFormat;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.media.Image;
import androidx.camera.core.ImageInfo;
import androidx.camera.core.ImageProxy;
import de.firehead.barry.AndroidPixelControls;
import de.firehead.barry.Scanner;
import de.firehead.barry.ScannerAndroid;
import de.firehead.barry.Region;
import de.firehead.barry.RegionDecoder;
import de.firehead.barry.RegionDecoderAndroid;
import de.firehead.barry.input.DecodeOptions;
import de.firehead.barry.input.LocalizationOptions;
import de.firehead.barry.output.LocalizationResult;
import de.firehead.barry.input.ExecutionOptions;
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.output.Barcode;
import de.firehead.barry.output.DataMatrixDetails;
import de.firehead.barry.output.DecodingResult;
import de.firehead.barry.output.ItfDetails;
import de.firehead.barry.output.LinearDetails;
import de.firehead.barry.output.LocalizationStop;
import de.firehead.barry.output.QRDetails;
import java.nio.ByteBuffer;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Optional;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

/** Bounded raw-frame controls using real CameraX interfaces and generated barcode pixels. */
final class ImageProxyControls {
    private static final int PREFIX = 7;
    private static final int SUFFIX = 11;
    private static final int[] GOLDENS = {76, 150, 29, 255, 165, 0};
    private static final int[][] COLORS = {
        {255, 0, 0, 255}, {0, 255, 0, 255}, {0, 0, 255, 255},
        {13, 57, 99, 0}, {255, 0, 0, 128}, {0, 0, 0, 255}
    };
    private static final ScanOptions NONE = ScanOptions.builder().symbologies().build();
    private static final ExecutionOptions ONE_PARTICIPANT = ExecutionOptions.builder().maxParticipants(1).build();
    private static final ScanOptions ONE_MILLISECOND = ScanOptions.builder().budgetMs(1).build();

    private ImageProxyControls() { }

    /**
     * Exercises raw Y/RGBA borrowing, fallback conversion, ownership, validation and original clocks.
     *
     * @param source generated grayscale control, including its declared row stride
     * @param width full raw width
     * @param height full raw height
     * @param sourceStride grayscale source row stride
     * @throws Exception if a bounded coordination or scanner control fails
     */
    static void run(final byte[] source, final int width, final int height, final int sourceStride)
            throws Exception {
        AndroidPixelControls.assertGoldens();
        final List<Frame> frames = new ArrayList<>();
        final byte[] packed = new byte[width * height];
        for (int y = 0; y < height; y++) {
            System.arraycopy(source, y * sourceStride, packed, y * width, width);
        }
        final List<DecodingResult> retained = new ArrayList<>();
        final List<String> retainedSnapshots = new ArrayList<>();
        try (final Scanner raw = new Scanner(ONE_PARTICIPANT);
                final RegionDecoder rawDecoder = new RegionDecoder(ONE_PARTICIPANT);
                final RegionDecoderAndroid decoder = new RegionDecoderAndroid(ONE_PARTICIPANT);
                final ScannerAndroid scanner = new ScannerAndroid(ONE_PARTICIPANT)) {
            final DecodingResult baseline = raw.scanGray(packed, width, height, width);
            require(baseline.getBarcodes().size() == 1, "adapter baseline multiplicity");
            final String expected = snapshot(baseline);
            final double[] c = baseline.getBarcodes().get(0).getCorners();
            final Region reversed = Region.fromCorners(new double[] {c[6],c[7], c[4],c[5], c[2],c[3], c[0],c[1]},
                    width, height);
            final List<Region> supplied = Arrays.asList(Region.fromCorners(
                    new double[] {-1,0, 3,0, 3,3, -1,3}, width, height), reversed);
            final LocalizationResult yRegions = raw.findRegionsGray(packed, width, height, width);
            final DecodingResult yDecoded = rawDecoder.decodeRegionsGray(packed, width, height, width, supplied);
            final int rowStride = width + 13;
            for (int kind = 0; kind < 4; kind++) {
                final Frame frame = yFrame(packed, width, height, rowStride, kind);
                frames.add(frame);
                final DecodingResult actual = scanner.scan(frame);
                require(expected.equals(snapshot(actual)), "Y payload/geometry/evidence parity " + kind);
                checkRegionOperations(scanner, decoder, frame, yRegions, supplied, yDecoded, retained, retainedSnapshots);
                frame.verify();
                retained.add(actual);
                retainedSnapshots.add(snapshot(actual));
            }
            // RGBA storage has row padding, a nonzero position and no final-row padding.
            final int rgbaStride = 4 * width + 19;
            final ByteBuffer rgba = storage(false, (height - 1) * rgbaStride + 4 * width, false);
            final byte[] rgbaGray = new byte[packed.length];
            final int start = rgba.position();
            for (int y = 0; y < height; y++) {
                for (int x = 0; x < width; x++) {
                    final int value = packed[y * width + x] & 255;
                    final int pixel = start + y * rgbaStride + 4 * x;
                    rgba.put(pixel, (byte) value);
                    rgba.put(pixel + 1, (byte) value);
                    rgba.put(pixel + 2, (byte) value);
                    rgba.put(pixel + 3, (byte) 255);
                }
            }
            // Six independent channel/alpha goldens occupy only six control pixels.
            require(width >= COLORS.length, "control width must accommodate color goldens");
            for (int x = 0; x < COLORS.length; x++) {
                final int pixel = start + (height - 1) * rgbaStride + 4 * x;
                for (int channel = 0; channel < 4; channel++) {
                    rgba.put(pixel + channel, (byte) COLORS[x][channel]);
                }
            }
            for (int y = 0; y < height; y++) {
                for (int x = 0; x < width; x++) {
                    final int pixel = start + y * rgbaStride + 4 * x;
                    rgbaGray[y * width + x] = (byte) referenceGray(rgba.get(pixel) & 255,
                            rgba.get(pixel + 1) & 255, rgba.get(pixel + 2) & 255,
                            rgba.get(pixel + 3) & 255);
                }
            }
            for (int x = 0; x < GOLDENS.length; x++) {
                require((rgbaGray[(height - 1) * width + x] & 255) == GOLDENS[x],
                        "independent RGBA golden " + x);
            }
            final String rgbaExpected = snapshot(raw.scanGray(rgbaGray, width, height, width));
            final LocalizationResult rgbaRegions = raw.findRegionsGray(rgbaGray, width, height, width);
            final DecodingResult rgbaDecoded = rawDecoder.decodeRegionsGray(rgbaGray, width, height, width, supplied);
            for (int kind = 0; kind < 3; kind++) {
                final ByteBuffer pixels;
                if (kind == 0) {
                    pixels = rgba;
                } else {
                    final ByteBuffer copy = storage(kind == 1, rgba.remaining(), false);
                    for (int i = 0; i < rgba.remaining(); i++) {
                        copy.put(copy.position() + i, rgba.get(rgba.position() + i));
                    }
                    pixels = copy.asReadOnlyBuffer();
                }
                final Frame frame = frame(width, height, PixelFormat.RGBA_8888,
                        new Plane(pixels, rgbaStride, 4));
                frames.add(frame);
                final DecodingResult actual = scanner.scan(frame);
                require(rgbaExpected.equals(snapshot(actual)), "RGBA native parity " + kind);
                checkRegionOperations(scanner, decoder, frame, rgbaRegions, supplied, rgbaDecoded, retained, retainedSnapshots);
                frame.verify();
                retained.add(actual);
                retainedSnapshots.add(snapshot(actual));
            }
            // Reuse the large conversion scratch for a tiny six-color frame, then a full barcode.
            final ByteBuffer small = storage(false, COLORS.length * 4, false);
            for (int x = 0; x < COLORS.length; x++) {
                for (int channel = 0; channel < 4; channel++) {
                    small.put(small.position() + x * 4 + channel, (byte) COLORS[x][channel]);
                }
            }
            final Frame smallFrame = frame(6, 1, PixelFormat.RGBA_8888, new Plane(small, 24, 4));
            frames.add(smallFrame);
            require(scanner.scan(smallFrame, NONE).getBarcodes().isEmpty(), "small scratch reuse");
            smallFrame.verify();
            final Frame reused = yFrame(packed, width, height, rowStride, 3);
            frames.add(reused);
            require(expected.equals(snapshot(scanner.scan(reused))), "large-to-small-to-large reuse");
            reused.verify();
            require(scanner.scan(reused, NONE).getBarcodes().isEmpty(), "empty format filter");
            require(!scanner.findRegionsGray(packed, width, height, width).getRegions().isEmpty(),
                    "inherited localization");
            require(scanner.findRegions(reused, LocalizationOptions.builder().symbologies().build())
                    .getRegions().isEmpty(), "explicit empty localization");
            require(decoder.decodeRegions(reused, supplied, DecodeOptions.builder().symbologies().build())
                    .getBarcodes().isEmpty(), "explicit empty supplied decode");
            final Region bowTie = new Region(0, 0, 1, 1, new double[] {0,0, 1,1, 0,1, 1,0});
            reject(() -> decoder.decodeRegions(reused, Arrays.asList(bowTie)), "invalid decoding region");
            reject(() -> decoder.decodeRegions(reused, supplied, null), "decoding options required");
            reject(() -> scanner.findRegions(reused, null), "invalid localization options");
            // The heap allocation has enough bytes, but its actual Y-plane window does not.
            final Frame shortWindow = frame(width, height, ImageFormat.YUV_420_888,
                    new Plane(storage(false, packed.length - 1, true), width, 1));
            frames.add(shortWindow);
            reject(() -> decoder.decodeRegions(shortWindow, supplied), "image buffer too small");
            reject(() -> scanner.findRegions(shortWindow), "image buffer too small");
            shortWindow.verify();
            checkRegionOperations(scanner, decoder, reused, yRegions, supplied, yDecoded, retained, retainedSnapshots);
            require(decoder.getExecutionInfo().getParticipantLimit() == 1
                    && decoder.getSupportedSymbologies().equals(scanner.getSupportedSymbologies()),
                    "platform decoder execution/capabilities");
            reject(() -> scanner.scan((ImageProxy) null), "image required");
            reject(() -> scanner.scan(reused, null), "invalid decoding options");
            malformed(scanner, packed, width, height, frames);
            require(expected.equals(snapshot(scanner.scan(reused))), "recovery after invalid inputs");
            monitorDeadline(scanner, () -> deadline(Optional.of(scanner.scan(reused, ONE_MILLISECOND)),
                    "scan monitor wait"));
            monitorDeadline(scanner, () -> {
                final LocalizationResult result = scanner.findRegions(reused,
                        LocalizationOptions.builder().budgetMs(1).build());
                require(result.getStopReason().equals(Optional.of(LocalizationStop.DEADLINE))
                        && result.getRegions().isEmpty() && result.getElapsedMs() >= 20, "find monitor wait");
            });
            monitorDeadline(decoder, () -> deadline(Optional.of(decoder.decodeRegions(reused, supplied,
                    DecodeOptions.builder().budgetMs(1).build())), "supplied monitor wait"));
            reused.verify();
            require(expected.equals(snapshot(scanner.scan(reused))), "recovery after finite deadline");
        } finally {
            for (final Frame frame : frames) frame.verify();
        }
        for (int i = 0; i < retained.size(); i++) {
            require(retainedSnapshots.get(i).equals(snapshot(retained.get(i))), "owned after close");
        }
        conversionAndClose(packed, width, height, frames);
        try (final ScannerAndroid closed = new ScannerAndroid(ONE_PARTICIPANT)) {
            closed.close();
            try {
                closed.scan((ImageProxy) null);
                throw new AssertionError("closed owner accepted image");
            } catch (final IllegalStateException expected) {
                require("scanner is closed".equals(expected.getMessage()), "closed-before-conversion");
            }
        }
        for (final Frame frame : frames) frame.verify();
    }

    private static String geometry(final LocalizationResult result) {
        final StringBuilder out = new StringBuilder();
        out.append(result.isComplete()).append('/').append(result.getStopReason());
        for (final Region r : result.getRegions()) {
            out.append('/').append(Arrays.toString(r.getCorners())).append(':').append(r.getLeft())
                    .append(',').append(r.getTop()).append(',').append(r.getRight()).append(',').append(r.getBottom());
        }
        return out.toString();
    }

    private static void checkRegionOperations(final ScannerAndroid scanner, final RegionDecoderAndroid decoder,
            final Frame frame, final LocalizationResult expected, final List<Region> proposals,
            final DecodingResult expectedDecode, final List<DecodingResult> retained, final List<String> snapshots) {
        final LocalizationResult locations = scanner.findRegions(frame);
        require(!expected.getRegions().isEmpty() && geometry(expected).equals(geometry(locations)),
                "raw-window localization parity");
        final DecodingResult actual = decoder.decodeRegions(frame, proposals);
        require(!actual.getBarcodes().isEmpty() && actual.getLocalizationMs() == 0.0
                && snapshot(actual).equals(snapshot(expectedDecode)), "raw-window supplied decode parity");
        retained.add(actual);
        snapshots.add(snapshot(actual));
        frame.verify();
    }

    /** Independent white-alpha and luminance arithmetic, never calling the adapter helper. */
    private static int referenceGray(final int red, final int green, final int blue, final int alpha) {
        final int r = (red * alpha + 255 * (255 - alpha) + 127) / 255;
        final int g = (green * alpha + 255 * (255 - alpha) + 127) / 255;
        final int b = (blue * alpha + 255 * (255 - alpha) + 127) / 255;
        return (299 * r + 587 * g + 114 * b + 500) / 1000;
    }

    private static Frame yFrame(final byte[] pixels, final int width, final int height,
            final int stride, final int kind) {
        final ByteBuffer writable = storage(kind < 2, (height - 1) * stride + width, kind == 2);
        for (int y = 0; y < height; y++) {
            for (int x = 0; x < width; x++) {
                writable.put(writable.position() + y * stride + x, pixels[y * width + x]);
            }
        }
        final ByteBuffer buffer = kind == 1 || kind == 3
                ? writable.asReadOnlyBuffer() : writable;
        if (kind == 2) require(buffer.arrayOffset() > 0, "heap array offset missing");
        return frame(width, height, ImageFormat.YUV_420_888, new Plane(buffer, stride, 1));
    }

    /** Allocates guarded storage with a visible, minimally sized window at a nonzero position. */
    private static ByteBuffer storage(final boolean direct, final int required, final boolean slice) {
        final int base = slice ? 17 : 0;
        final ByteBuffer backing = direct
                ? ByteBuffer.allocateDirect(base + PREFIX + required + SUFFIX)
                : ByteBuffer.allocate(base + PREFIX + required + SUFFIX);
        for (int i = 0; i < backing.capacity(); i++) backing.put(i, (byte) 0x6d);
        backing.position(base);
        final ByteBuffer window = slice ? backing.slice() : backing;
        window.position(PREFIX);
        window.limit(PREFIX + required);
        return window;
    }

    private static Frame frame(final int width, final int height, final int format,
            final Plane plane) {
        // Null chroma and a throwing chroma plane prove that only Y is consulted.
        return new Frame(width, height, format, format == ImageFormat.YUV_420_888
                ? new ImageProxy.PlaneProxy[] {plane, null, new UnreadablePlane()}
                : new ImageProxy.PlaneProxy[] {plane});
    }

    private static void malformed(final ScannerAndroid scanner, final byte[] pixels,
            final int width, final int height, final List<Frame> frames) {
        for (final int format : new int[] {ImageFormat.JPEG, ImageFormat.NV21, -7}) {
            invalid(scanner, new Frame(width, height, format, null), frames,
                    "unsupported image format: " + format);
        }
        invalid(scanner, new Frame(width, height, ImageFormat.YUV_420_888, null), frames,
                "invalid image plane");
        for (final int count : new int[] {0, 1, 2, 4}) {
            invalid(scanner, new Frame(width, height, ImageFormat.YUV_420_888,
                    new ImageProxy.PlaneProxy[count]), frames, "invalid image plane");
        }
        invalid(scanner, frame(width, height, ImageFormat.YUV_420_888, null), frames,
                "invalid image plane");
        invalid(scanner, frame(width, height, ImageFormat.YUV_420_888,
                new Plane(null, width, 1)), frames, "invalid image plane");
        for (final int pixelStride : new int[] {0, 2}) {
            invalid(scanner, frame(width, height, ImageFormat.YUV_420_888,
                    new Plane(ByteBuffer.wrap(pixels), width, pixelStride)), frames,
                    "invalid image plane");
        }
        for (final int rowStride : new int[] {-1, width - 1}) {
            invalid(scanner, frame(width, height, ImageFormat.YUV_420_888,
                    new Plane(ByteBuffer.wrap(pixels), rowStride, 1)), frames, "invalid image plane");
        }
        final ByteBuffer shortY = storage(true, width * height - 1, false);
        invalid(scanner, frame(width, height, ImageFormat.YUV_420_888,
                new Plane(shortY, width, 1)), frames, "image buffer too small");
        invalid(scanner, new Frame(width, height, PixelFormat.RGBA_8888,
                new ImageProxy.PlaneProxy[3]), frames, "invalid image plane");
        invalid(scanner, frame(width, height, PixelFormat.RGBA_8888, null), frames,
                "invalid image plane");
        invalid(scanner, frame(width, height, PixelFormat.RGBA_8888,
                new Plane(null, width * 4, 4)), frames, "invalid image plane");
        invalid(scanner, frame(width, height, PixelFormat.RGBA_8888,
                new Plane(ByteBuffer.wrap(pixels), width * 4, 1)), frames, "invalid image plane");
        invalid(scanner, frame(width, height, PixelFormat.RGBA_8888,
                new Plane(ByteBuffer.wrap(pixels), width * 4 - 1, 4)), frames, "invalid image plane");
        final ByteBuffer shortRgba = storage(false, width * height * 4 - 1, false);
        invalid(scanner, frame(width, height, PixelFormat.RGBA_8888,
                new Plane(shortRgba, width * 4, 4)), frames, "image buffer too small");
        // Large row stride arithmetic must remain widened and fail without allocating scratch.
        invalid(scanner, frame(1, 65535, PixelFormat.RGBA_8888,
                new Plane(ByteBuffer.allocate(4), Integer.MAX_VALUE, 4)), frames,
                "image buffer too small");
        for (final int[] dimensions : new int[][] {{0, height}, {-1, height}, {width, 0},
                {65536, 1}, {65535, 65535}}) {
            invalid(scanner, new Frame(dimensions[0], dimensions[1], ImageFormat.YUV_420_888,
                    null), frames, "invalid image dimensions");
        }
    }

    private static void invalid(final ScannerAndroid scanner, final Frame frame,
            final List<Frame> frames, final String message) {
        frames.add(frame);
        reject(() -> scanner.scan(frame), message);
        frame.verify();
    }

    private static void reject(final Runnable action, final String message) {
        try {
            action.run();
            throw new AssertionError("accepted invalid input: " + message);
        } catch (final IllegalArgumentException expected) {
            require(message.equals(expected.getMessage()), "wrong validation: " + expected);
        }
    }

    private static void monitorDeadline(final Object owner, final Runnable operation) throws Exception {
        final AtomicReference<Optional<Throwable>> failure = new AtomicReference<>(Optional.empty());
        final CountDownLatch entering = new CountDownLatch(1);
        final Thread worker = new Thread(() -> {
            entering.countDown();
            try {
                operation.run();
            } catch (final Throwable problem) {
                failure.set(Optional.of(problem));
            }
        }, "android-monitor-budget");
        synchronized (owner) {
            worker.start();
            await(entering, "monitor entry");
            blocked(worker);
            Thread.sleep(30);
        }
        join(worker);
        rethrow(failure.get());
    }

    private static void conversionAndClose(final byte[] pixels, final int width, final int height,
            final List<Frame> frames) throws Exception {
        final ScannerAndroid scanner = new ScannerAndroid(ONE_PARTICIPANT);
        final CountDownLatch converting = new CountDownLatch(1);
        final CountDownLatch release = new CountDownLatch(1);
        final Frame ordinary = yFrame(pixels, width, height, width + 3, 3);
        final Plane original = (Plane) ordinary.planes[0];
        final Plane delayed = new Plane(original.buffer, original.rowStride, 1, Optional.of(() -> {
            converting.countDown();
            try {
                require(release.await(5, TimeUnit.SECONDS), "conversion release timed out");
            } catch (final InterruptedException failure) {
                Thread.currentThread().interrupt();
                throw new AssertionError(failure);
            }
        }));
        final Frame frame = frame(width, height, ImageFormat.YUV_420_888, delayed);
        frames.add(frame);
        final AtomicReference<Optional<DecodingResult>> result = new AtomicReference<>(Optional.empty());
        final Optional<Throwable> noFailure = Optional.empty();
        final AtomicReference<Optional<Throwable>> failure = new AtomicReference<>(noFailure);
        final CountDownLatch closed = new CountDownLatch(1);
        final Thread scan = new Thread(() -> {
            try {
                result.set(Optional.of(scanner.scan(frame, ONE_MILLISECOND)));
            } catch (final Throwable problem) {
                failure.compareAndSet(noFailure, Optional.of(problem));
            }
        }, "android-conversion-budget");
        final Thread close = new Thread(() -> {
            try {
                scanner.close();
            } catch (final Throwable problem) {
                failure.compareAndSet(noFailure, Optional.of(problem));
            } finally {
                closed.countDown();
            }
        }, "android-draining-close");
        try {
            scan.start();
            await(converting, "conversion entry");
            close.start();
            blocked(close);
            require(closed.getCount() == 1, "close overtook conversion");
            Thread.sleep(30);
        } finally {
            release.countDown();
            join(scan);
            if (close.getState() != Thread.State.NEW) join(close);
            scanner.close();
        }
        rethrow(failure.get());
        final DecodingResult expired = deadline(result.get(), "conversion time");
        final String retained = snapshot(expired);
        require(retained.equals(snapshot(expired)), "result retained after draining close");
        frame.verify();
    }

    private static DecodingResult deadline(final Optional<DecodingResult> observed, final String label) {
        final String diagnostic = label + " missing original-entry deadline";
        final DecodingResult result = observed.orElseThrow(() -> new AssertionError(diagnostic));
        require(result.getStopReason().equals(Optional.of(LocalizationStop.DEADLINE))
                && result.getBarcodes().isEmpty() && result.getElapsedMs() >= 20, diagnostic);
        return result;
    }

    private static void await(final CountDownLatch latch, final String label) throws Exception {
        require(latch.await(5, TimeUnit.SECONDS), "timed out: " + label);
    }

    private static void blocked(final Thread thread) {
        final long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
        while (thread.getState() != Thread.State.BLOCKED && thread.isAlive()
                && System.nanoTime() < deadline) {
            Thread.yield();
        }
        require(thread.getState() == Thread.State.BLOCKED, "expected owner-monitor contention");
    }

    private static void join(final Thread thread) throws InterruptedException {
        thread.join(5000);
        require(!thread.isAlive(), "control thread did not drain: " + thread.getName());
    }

    private static void rethrow(final Optional<Throwable> failure) {
        if (failure.isPresent()) throw new AssertionError("adapter control thread failed", failure.get());
    }

    /** Captures complete payload, geometry and family evidence, deliberately excluding timings. */
    private static String snapshot(final DecodingResult result) {
        final StringBuilder out = new StringBuilder();
        for (final Barcode barcode : result.getBarcodes()) {
            out.append(barcode.getSymbology()).append('/').append(barcode.getText().orElse("")).append('/')
                    .append(Arrays.toString(MainActivity.payload(barcode))).append('/')
                    .append(barcode.getLeft()).append('/').append(barcode.getTop()).append('/')
                    .append(barcode.getRight()).append('/').append(barcode.getBottom()).append('/')
                    .append(Arrays.toString(barcode.getCorners())).append('/')
                    .append(barcode.getFitError()).append('/').append(barcode.getDetails()
                            .isTextAvailable());
            if (barcode.getDetails() instanceof ItfDetails) {
                final ItfDetails itf = (ItfDetails) barcode.getDetails();
                out.append('/').append(itf.getSubtype()).append('/')
                        .append(itf.getVotes()).append('/').append(itf.getScanlines());
            } else if (barcode.getDetails() instanceof LinearDetails) {
                final LinearDetails linear = (LinearDetails) barcode.getDetails();
                out.append('/').append(linear.getVotes()).append('/').append(linear.getScanlines());
            } else if (barcode.getDetails() instanceof QRDetails) {
                final QRDetails qr = (QRDetails) barcode.getDetails();
                out.append('/').append(qr.getVersion()).append('/').append(qr.getErrorCorrection())
                        .append('/').append(qr.getMask()).append('/').append(qr.getCorrectedCodewords())
                        .append('/').append(qr.getFnc1().orElse(0)).append('/')
                        .append(qr.getApplicationIndicator().orElse(-1))
                        .append('/').append(qr.getSequenceIndex().orElse(-1)).append('/')
                        .append(qr.getSequenceCount().orElse(0)).append('/')
                        .append(qr.getSequenceParity().orElse(-1));
            } else if (barcode.getDetails() instanceof DataMatrixDetails) {
                final DataMatrixDetails dm = (DataMatrixDetails) barcode.getDetails();
                out.append('/').append(dm.getRows()).append('/').append(dm.getColumns()).append('/')
                        .append(dm.getEci().orElse(-1)).append('/').append(dm.isGs1()).append('/')
                        .append(dm.getCorrectedCodewords()).append('/').append(dm.getMacro().orElse(0))
                        .append('/').append(dm.getSequenceIndex().orElse(-1)).append('/')
                        .append(dm.getSequenceCount().orElse(0)).append('/')
                        .append(dm.getSequenceFileId().orElse(-1))
                        .append('/').append(dm.isReaderProgramming()).append('/')
                        .append(dm.getFnc1Position().orElse(0)).append('/')
                        .append(dm.getApplicationIndicator().orElse(-1));
            } else {
                out.append('/').append(MainActivity.pdfSnapshot(barcode));
            }
            out.append('\n');
        }
        return out.toString();
    }

    private static void require(final boolean condition, final String message) {
        if (!condition) throw new AssertionError(message);
    }

    /** Fixture CameraX plane; delayed access coordinates real preprocessing with close. */
    private static final class Plane implements ImageProxy.PlaneProxy {
        private final ByteBuffer buffer;
        private final int rowStride;
        private final int pixelStride;
        private final Optional<Runnable> beforeRead;

        private Plane(final ByteBuffer buffer, final int rowStride, final int pixelStride) {
            this(buffer, rowStride, pixelStride, Optional.empty());
        }

        private Plane(final ByteBuffer buffer, final int rowStride, final int pixelStride,
                final Optional<Runnable> beforeRead) {
            this.buffer = buffer;
            this.rowStride = rowStride;
            this.pixelStride = pixelStride;
            this.beforeRead = beforeRead;
        }

        /** {@inheritDoc} */
        @Override public int getRowStride() { return rowStride; }
        /** {@inheritDoc} */
        @Override public int getPixelStride() { return pixelStride; }
        /** {@inheritDoc} */
        @Override public ByteBuffer getBuffer() {
            beforeRead.ifPresent(Runnable::run);
            return buffer;
        }
    }

    /** Any chroma access is an error, including its strides. */
    private static final class UnreadablePlane implements ImageProxy.PlaneProxy {
        /** {@inheritDoc} */
        @Override public int getRowStride() { throw new AssertionError("chroma stride consulted"); }
        /** {@inheritDoc} */
        @Override public int getPixelStride() { throw new AssertionError("chroma pixels consulted"); }
        /** {@inheritDoc} */
        @Override public ByteBuffer getBuffer() { throw new AssertionError("chroma buffer consulted"); }
    }

    /** Real CameraX contract backed by deterministic fixture storage, not decoder substitutes. */
    private static final class Frame implements ImageProxy {
        private final int width;
        private final int height;
        private final int format;
        private final ImageProxy.PlaneProxy[] planes;
        private final Optional<BufferState> state;
        private int closes;

        private Frame(final int width, final int height, final int format,
                final ImageProxy.PlaneProxy[] planes) {
            this.width = width;
            this.height = height;
            this.format = format;
            this.planes = planes;
            if (planes != null && planes.length != 0 && planes[0] instanceof Plane) {
                final ByteBuffer buffer = ((Plane) planes[0]).buffer;
                state = buffer == null ? Optional.empty() : Optional.of(new BufferState(buffer));
            } else {
                state = Optional.empty();
            }
        }

        private void verify() {
            require(closes == 0, "adapter closed caller proxy");
            state.ifPresent(BufferState::verify);
        }

        /** {@inheritDoc} */
        @Override public int getWidth() { return width; }
        /** {@inheritDoc} */
        @Override public int getHeight() { return height; }
        /** {@inheritDoc} */
        @Override public int getFormat() { return format; }
        /** {@inheritDoc} */
        @Override public ImageProxy.PlaneProxy[] getPlanes() { return planes; }
        /** {@inheritDoc} */
        @Override public void close() { closes++; }
        /** {@inheritDoc} */
        @Override public Rect getCropRect() { throw new AssertionError("crop consulted"); }
        /** {@inheritDoc} */
        @Override public void setCropRect(final Rect rect) { throw new AssertionError("crop changed"); }
        /** {@inheritDoc} */
        @Override public ImageInfo getImageInfo() { throw new AssertionError("image info consulted"); }
        /** {@inheritDoc} */
        @Override public Image getImage() { throw new AssertionError("underlying image consulted"); }
    }

    /** Captures all visible and guard bytes plus position, limit and a nontrivial buffer mark. */
    private static final class BufferState {
        private final ByteBuffer buffer;
        private final byte[] bytes;
        private final int position;
        private final int limit;
        private final int mark;

        private BufferState(final ByteBuffer buffer) {
            this.buffer = buffer;
            position = buffer.position();
            limit = buffer.limit();
            mark = Math.max(0, position - 2);
            buffer.position(mark);
            buffer.mark();
            buffer.position(position);
            if (buffer.hasArray()) {
                bytes = buffer.array().clone();
            } else {
                final ByteBuffer all = buffer.duplicate();
                all.clear();
                bytes = new byte[all.remaining()];
                all.get(bytes);
            }
        }

        private void verify() {
            require(buffer.position() == position && buffer.limit() == limit, "buffer state changed");
            buffer.reset();
            require(buffer.position() == mark, "buffer mark changed");
            buffer.position(position);
            if (buffer.hasArray()) {
                require(Arrays.equals(bytes, buffer.array()), "pixels or backing guards changed");
            } else {
                final ByteBuffer all = buffer.duplicate();
                all.clear();
                for (int i = 0; i < bytes.length; i++) {
                    require(all.get(i) == bytes[i], "pixels or guard bytes changed");
                }
            }
        }
    }
}
