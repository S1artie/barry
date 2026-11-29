// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.gui;

import de.firehead.barry.input.SymbologySelection;
import de.firehead.barry.output.Barcode;
import de.firehead.barry.output.DecodingResult;
import de.firehead.barry.output.ExecutionInfo;
import de.firehead.barry.output.LocalizationResult;
import de.firehead.barry.output.LocalizationStop;
import de.firehead.barry.output.QRDetails;
import de.firehead.barry.symbologies.QrSubtype;
import de.firehead.barry.symbologies.Symbology;
import java.awt.Component;
import java.awt.Container;
import java.awt.GraphicsEnvironment;
import java.awt.event.WindowEvent;
import java.awt.image.BufferedImage;
import java.io.File;
import java.util.Collections;
import java.util.Optional;
import java.util.OptionalLong;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import javax.imageio.ImageIO;
import javax.swing.JButton;
import javax.swing.JTabbedPane;
import javax.swing.JTextArea;
import javax.swing.SwingUtilities;
import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;
import static org.junit.Assert.*;
import static org.junit.Assume.assumeFalse;

/** Exercises real Swing navigation and worker delivery when a display is available. */
public final class BarryGuiTest {
    /** Isolated directory for the image loaded through the real ImageIO path. */
    @Rule public final TemporaryFolder files = new TemporaryFolder();

    /**
     * Drops a reply already queued when Results is selected and resumes only pending Detect.
     *
     * @throws Exception if the fixture or bounded thread coordination fails
     */
    @Test public void resultsRetiresQueuedReplyAndShowsOnlyAcceptedCurrentDetails() throws Exception {
        assumeFalse(GraphicsEnvironment.isHeadless());
        final File input = files.newFile("input.png");
        assertTrue(ImageIO.write(new BufferedImage(10, 10, BufferedImage.TYPE_INT_RGB), "png", input));
        final BlockingQueue<Runnable> replies = new LinkedBlockingQueue<>();
        final FutureTask<BarryGui> create = new FutureTask<>(() -> new BarryGui(
                (final AnalysisWorker.Listener listener) -> new AnalysisWorker(replies::add, listener,
                        DecodeControl::new)));
        SwingUtilities.invokeAndWait(create);
        final BarryGui gui = create.get();
        try {
            final CountDownLatch ready = new CountDownLatch(1);
            SwingUtilities.invokeAndWait(() -> {
                final JButton detect = find(gui, "detectBarcodes", JButton.class).get();
                detect.addPropertyChangeListener("enabled", (final java.beans.PropertyChangeEvent event) -> {
                    if (Boolean.TRUE.equals(event.getNewValue())) ready.countDown();
                });
                gui.openImage(input);
            });
            assertTrue("image normalized", ready.await(5, TimeUnit.SECONDS));
            SwingUtilities.invokeAndWait(() -> find(gui, "detectBarcodes", JButton.class).get().doClick(0));
            final Runnable stale = reply(replies);
            SwingUtilities.invokeAndWait(() -> {
                final JTabbedPane views = find(gui, "workbenchViews", JTabbedPane.class).get();
                final JTextArea results = find(views, "scanResults", JTextArea.class).get();
                views.setSelectedIndex(1);
                stale.run();
                assertFalse(results.getText().contains("old result"));
                assertFalse(find(views, "copyExactText", JButton.class).get().isEnabled());
                views.setSelectedIndex(0);
            });
            final Runnable current = reply(replies);
            SwingUtilities.invokeAndWait(() -> {
                current.run();
                final JTabbedPane views = find(gui, "workbenchViews", JTabbedPane.class).get();
                final JTextArea summary = find(views, "scanSummary", JTextArea.class).get();
                final JTextArea results = find(views, "scanResults", JTextArea.class).get();
                assertEquals("QR Code\n<html>current result", summary.getText());
                assertFalse(summary.isFocusable());
                assertTrue(SwingUtilities.isDescendingFrom(summary, views.getSelectedComponent()));
                assertFalse(SwingUtilities.isDescendingFrom(results, views.getSelectedComponent()));
                views.setSelectedIndex(1);
                assertFalse(SwingUtilities.isDescendingFrom(summary, views.getSelectedComponent()));
                assertTrue(SwingUtilities.isDescendingFrom(results, views.getSelectedComponent()));
                assertTrue(results.getText().contains("QR subtype: MODEL_2"));
                assertTrue(results.getText().contains("<html>current result"));
                assertTrue(find(views, "copyExactText", JButton.class).get().isEnabled());
                views.setSelectedIndex(0);
                assertEquals("QR Code\n<html>current result", summary.getText());
            });
        } finally {
            SwingUtilities.invokeAndWait(() -> gui.dispatchEvent(new WindowEvent(gui, WindowEvent.WINDOW_CLOSING)));
            SwingUtilities.invokeAndWait(reply(replies));
        }
    }

    private static Runnable reply(final BlockingQueue<Runnable> replies) throws InterruptedException {
        final Runnable next = replies.poll(5, TimeUnit.SECONDS);
        assertNotNull("worker posted a reply", next);
        return next;
    }

    private static <T extends Component> Optional<T> find(final Component root, final String name,
            final Class<T> type) {
        if (name.equals(root.getName())) return Optional.of(type.cast(root));
        if (root instanceof Container) {
            for (final Component child : ((Container) root).getComponents()) {
                final Optional<T> match = find(child, name, type);
                if (match.isPresent()) return match;
            }
        }
        return Optional.empty();
    }

    private static final class DecodeControl implements AnalysisWorker.Owner {
        private int calls;

        /** {@inheritDoc} */
        @Override public DecodingResult detect(final ImageNormalizer.Frame frame, final OptionalLong budget,
                final int cap, final Optional<SymbologySelection> selection) {
            final QRDetails details = QRDetails.builder(QrSubtype.MODEL_2, 1, "L", 0).build();
            final Barcode barcode = Barcode.builder(Symbology.QR_CODE, details)
                    .corners(new double[]{0, 0, 10, 0, 10, 10, 0, 10})
                    .text(Optional.of(++calls == 1 ? "old result" : "<html>current result")).build();
            return DecodingResult.builder(true, LocalizationStop.COMPLETE,
                    ExecutionInfo.builder(1, 1).poolHelpers(0).participantsUsed(1).peakParticipants(1).build())
                    .barcodes(Collections.singletonList(barcode)).build();
        }

        /** {@inheritDoc} */
        @Override public LocalizationResult localize(final ImageNormalizer.Frame frame,
                final OptionalLong budget, final int cap, final Optional<SymbologySelection> selection) {
            throw new AssertionError("Detect must not resume as Find Regions");
        }

        /** {@inheritDoc} */
        @Override public void close() { }
    }
}
