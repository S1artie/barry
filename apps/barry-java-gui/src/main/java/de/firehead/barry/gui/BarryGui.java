// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.gui;

import de.firehead.barry.Scanner;
import de.firehead.barry.input.SymbologySelection;
import de.firehead.barry.input.symbologies.DataBarOptions;
import de.firehead.barry.input.symbologies.EanUpcOptions;
import de.firehead.barry.input.symbologies.EanUpcOptions.SupplementPolicy;
import de.firehead.barry.input.symbologies.ItfOptions;
import de.firehead.barry.input.symbologies.Pdf417Options;
import de.firehead.barry.input.symbologies.QrOptions;
import de.firehead.barry.input.symbologies.SubtypeSelection;
import de.firehead.barry.input.symbologies.SymbologyOptions;
import de.firehead.barry.symbologies.DataBarSubtype;
import de.firehead.barry.symbologies.EanUpcSubtype;
import de.firehead.barry.symbologies.ItfSubtype;
import de.firehead.barry.symbologies.Pdf417Subtype;
import de.firehead.barry.symbologies.QrSubtype;
import de.firehead.barry.symbologies.Symbology;
import java.awt.BorderLayout;
import java.awt.Dimension;
import java.awt.FlowLayout;
import java.awt.Font;
import java.awt.GridLayout;
import java.awt.GraphicsEnvironment;
import java.awt.Rectangle;
import java.awt.Toolkit;
import java.awt.datatransfer.StringSelection;
import java.awt.event.ActionEvent;
import java.awt.event.FocusAdapter;
import java.awt.event.FocusEvent;
import java.awt.event.WindowAdapter;
import java.awt.event.WindowEvent;
import java.io.File;
import java.util.EnumMap;
import java.util.EnumSet;
import java.util.Optional;
import java.util.OptionalInt;
import java.util.OptionalLong;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.function.Function;
import javax.swing.BorderFactory;
import javax.swing.BoxLayout;
import javax.swing.JButton;
import javax.swing.JCheckBox;
import javax.swing.JComboBox;
import javax.swing.DefaultListCellRenderer;
import javax.swing.JFileChooser;
import javax.swing.JFrame;
import javax.swing.JLabel;
import javax.swing.JList;
import javax.swing.JPanel;
import javax.swing.JScrollPane;
import javax.swing.JSpinner;
import javax.swing.JSplitPane;
import javax.swing.JTabbedPane;
import javax.swing.JTextArea;
import javax.swing.JTextField;
import javax.swing.SpinnerNumberModel;
import javax.swing.SwingUtilities;
import javax.swing.UIManager;
import javax.swing.event.ChangeEvent;
import javax.swing.event.DocumentEvent;
import javax.swing.event.DocumentListener;

/**
 * Desktop consumer of the installed Java/JNI library, with explicit user-triggered
 * inference and no source-tree or native-path fallback.
 *
 * <p>Swing state belongs to the event-dispatch thread. Image decoding uses a
 * separate executor; one reusable worker owns all native calls and teardown.
 * Cancellation invalidates generations rather than interrupting JNI. A completed
 * call may still drain, but cannot repopulate cleared or superseded results.
 *
 * <p>In Scanner, open an image, select GS1 DataBar or All formats, and choose Detect.
 * The current Results view shows the DataBar layout and CC-A/CC-B status,
 * or “Linked component unread — primary only” if only the verified primary decoded.
 * Displayed {@code <GS>} marks an original
 * group separator. Choose a numbered DataBar result and use Copy exact text to keep
 * the original separator; other packet IDs and bytes are shown separately. Clear
 * Read linked component to decode only the DataBar primary. DotCode shows exact
 * payload bytes even when text is unavailable; available text can also be copied without display
 * escaping. EAN/UPC displays its subtype and exact supplemental digits, if verified.
 * ITF displays its physical subtype and exact digits, including leading zeros. QR and PDF417
 * display the observed subtype; PDF417 also displays its variant. Find Regions shows geometry
 * only. Changing the image or selection, or cancelling, clears decoded details.
 * Subtype controls retain their values when disabled; requests contain only enabled families.
 */
public final class BarryGui extends JFrame implements AnalysisWorker.Listener {
    private static final Symbology[] FORMATS = Symbology.values();
    private static final FocusAdapter REVEAL_SUBTYPE = new FocusAdapter() {
        /** {@inheritDoc} */
        @Override public void focusGained(final FocusEvent event) {
            final JCheckBox check = (JCheckBox) event.getComponent();
            check.scrollRectToVisible(new Rectangle(0, 0, check.getWidth(), check.getHeight()));
        }
    };
    private final ImageCanvas canvas = new ImageCanvas();
    private final JTextArea summary = new JTextArea(ResultPresentation.NO_DECODED_BARCODES, 0, 27);
    private final JTabbedPane views = new JTabbedPane();
    private final JTextArea results = new JTextArea();
    private final JLabel status = new JLabel("Open an image. No operation runs until explicitly selected.");
    private final JButton detect = new JButton("Detect");
    private final JButton regions = new JButton("Find Regions");
    private final JButton open = new JButton("Open image…");
    private final JButton cancel = new JButton("Cancel / clear");
    private final JComboBox<String> formats = new JComboBox<>();
    private final EnumMap<EanUpcSubtype, JCheckBox> subtypeChecks =
            new EnumMap<>(EanUpcSubtype.class);
    private final JComboBox<SupplementPolicy> supplement = new JComboBox<>(SupplementPolicy.values());
    private final JButton resetRetail = new JButton("Reset EAN/UPC");
    private final EnumMap<ItfSubtype, JCheckBox> itfSubtypeChecks = new EnumMap<>(ItfSubtype.class);
    private final JTextField itfMinimum = new JTextField(10);
    private final JTextField itfMaximum = new JTextField(10);
    private final JLabel itfError = new JLabel();
    private final EnumMap<QrSubtype, JCheckBox> qrSubtypeChecks = new EnumMap<>(QrSubtype.class);
    private final EnumMap<Pdf417Subtype, JCheckBox> pdf417SubtypeChecks =
            new EnumMap<>(Pdf417Subtype.class);
    private final EnumMap<DataBarSubtype, JCheckBox> dataBarSubtypeChecks =
            new EnumMap<>(DataBarSubtype.class);
    private final JCheckBox dataBarReadLinkedComponent = new JCheckBox("Read linked component", true);
    private final JComboBox<ResultPresentation.CopyableText> copyTextChoices = new JComboBox<>();
    private final JButton copyText = new JButton("Copy exact text");
    private final JComboBox<String> orientation = new JComboBox<>(new String[]{
        "EXIF (automatic)", "1 — normal", "2 — mirror horizontal", "3 — rotate 180°", "4 — mirror vertical",
        "5 — transpose", "6 — rotate 90° CW", "7 — transverse", "8 — rotate 90° CCW"});
    private final OperationControls detectOptions;
    private final OperationControls regionOptions;
    private final ExecutorService imageLoader = Executors.newSingleThreadExecutor(
        (final Runnable r) -> new Thread(r, "barry-image-reader"));
    private final AnalysisWorker worker;
    private Optional<Future<?>> loading = Optional.empty();
    private Optional<ImageNormalizer.Frame> frame = Optional.empty();
    private Optional<File> source = Optional.empty();
    private OptionalInt itfMinLength = OptionalInt.empty();
    private OptionalInt itfMaxLength = OptionalInt.empty();
    private boolean itfBoundsValid;
    private long sourceGeneration;
    private Optional<Runnable> outstanding = Optional.empty();
    private boolean resumeLoad;
    private boolean closing;

    private final class OperationControls extends JPanel {
        final JCheckBox unlimited = new JCheckBox("Unlimited", true);
        // This is a widget bound, not a limit imposed by the Java/native library.
        final JSpinner budget = new JSpinner(new SpinnerNumberModel(Long.valueOf(100), Long.valueOf(1), Long.valueOf(Long.MAX_VALUE), Long.valueOf(1)));
        final JSpinner cap = new JSpinner(new SpinnerNumberModel(32, 1, 128, 1));
        /**
         * Creates separate unlimited, budget and region-cap widgets for one operation.
         *
         * @param name operation label
         */
        OperationControls(final String name) {
            super(new FlowLayout(FlowLayout.LEFT));
            setBorder(BorderFactory.createTitledBorder(name));
            add(unlimited); add(budget); add(new JLabel("ms; cap")); add(cap);
            budget.setEnabled(false);
            unlimited.addActionListener((final ActionEvent e) -> { budget.setEnabled(!unlimited.isSelected()); settingsChanged(); });
            budget.addChangeListener((final ChangeEvent e) -> settingsChanged());
            cap.addChangeListener((final ChangeEvent e) -> settingsChanged());
        }
        /**
         * Returns the selected millisecond budget.
         *
         * @return selected millisecond budget, or empty for unlimited
         */
        OptionalLong budget() {
            return unlimited.isSelected()
                ? OptionalLong.empty() : OptionalLong.of(((Number) budget.getValue()).longValue());
        }
        /**
         * Returns the selected localization-region cap.
         *
         * @return region cap in {@code 1..128}
         */
        int cap() { return (Integer) cap.getValue(); }
    }

    /**
     * Builds the window and starts the idle native-owner thread without loading
     * a scanner or running inference. Construct on the Swing event-dispatch thread.
     *
     * @throws java.awt.HeadlessException if no graphical environment is available
     */
    public BarryGui() {
        this((final AnalysisWorker.Listener listener) ->
                new AnalysisWorker(SwingUtilities::invokeLater, listener));
    }

    /**
     * Builds the window with the supplied worker wiring on the event-dispatch thread.
     *
     * @param startWorker starts an idle worker with this window as its listener
     */
    BarryGui(final Function<AnalysisWorker.Listener, AnalysisWorker> startWorker) {
        super("Barry");
        worker = startWorker.apply(this);
        detectOptions = new OperationControls("Detect");
        regionOptions = new OperationControls("Find Regions");
        setDefaultCloseOperation(DO_NOTHING_ON_CLOSE);
        final JPanel buttons = new JPanel(new FlowLayout(FlowLayout.LEFT));
        final JButton fit = new JButton("Fit");
        final JButton actual = new JButton("100%");
        buttons.add(open); buttons.add(detect); buttons.add(regions); buttons.add(cancel); buttons.add(fit); buttons.add(actual);
        formats.addItem("All formats");
        for (final Symbology format : FORMATS) formats.addItem(ResultPresentation.formatLabel(format));
        formats.setName("scanFormat");
        detect.setName("detectBarcodes");
        regions.setName("findRegions");
        copyText.setName("copyExactText");
        final JPanel family = new JPanel(new FlowLayout(FlowLayout.LEFT));
        final JLabel formatLabel = new JLabel("Format:");
        formatLabel.setLabelFor(formats);
        family.add(formatLabel);
        family.add(formats);
        final JPanel qr = subtypePanel("QR Code subtypes", QrSubtype.class, qrSubtypeChecks,
                BarryGui::qrSubtypeLabel, 3);
        final JPanel pdf417 = subtypePanel("PDF417 subtypes", Pdf417Subtype.class,
                pdf417SubtypeChecks, BarryGui::pdf417SubtypeLabel, 2);
        final JPanel dataBar = subtypePanel("GS1 DataBar options", DataBarSubtype.class,
                dataBarSubtypeChecks, BarryGui::dataBarSubtypeLabel, 3);
        dataBarReadLinkedComponent.setName("dataBarReadLinkedComponent");
        dataBarReadLinkedComponent.setHorizontalAlignment(JCheckBox.LEFT);
        dataBarReadLinkedComponent.addFocusListener(REVEAL_SUBTYPE);
        dataBarReadLinkedComponent.addActionListener((final ActionEvent e) -> settingsChanged());
        dataBar.add(dataBarReadLinkedComponent, BorderLayout.NORTH);
        dataBar.add(new JLabel("<html>A single-row DataBar may be Omnidirectional or Truncated; "
                + "either switch allows it.<br>Stacked Unspecified is accepted with either "
                + "Stacked or Stacked Omnidirectional.</html>"), BorderLayout.SOUTH);
        final JPanel options = new JPanel(new FlowLayout(FlowLayout.LEFT));
        options.add(detectOptions); options.add(regionOptions);
        final JPanel retail = new JPanel(new FlowLayout(FlowLayout.LEFT));
        retail.setBorder(BorderFactory.createTitledBorder("EAN/UPC subtypes"));
        for (final EanUpcSubtype subtype : EanUpcSubtype.values()) {
            final JCheckBox check = new JCheckBox(subtype.name().replace('_', '-'), true);
            subtypeChecks.put(subtype, check);
            retail.add(check);
            check.addActionListener((final ActionEvent e) -> settingsChanged());
        }
        final DefaultListCellRenderer renderer = new DefaultListCellRenderer();
        supplement.setRenderer((final JList<? extends SupplementPolicy> list,
                final SupplementPolicy value, final int index, final boolean selected,
                final boolean focused) -> renderer.getListCellRendererComponent(list,
                        supplementLabel(value), index, selected, focused));
        retail.add(new JLabel("Supplement (decode only):"));
        retail.add(supplement);
        retail.add(resetRetail);
        final JPanel itf = new JPanel(new FlowLayout(FlowLayout.LEFT));
        final JPanel itfPanel = new JPanel(new BorderLayout());
        itfPanel.setBorder(BorderFactory.createTitledBorder("ITF subtypes and digit limits"));
        for (final ItfSubtype subtype : ItfSubtype.values()) {
            final JCheckBox check = new JCheckBox(ResultPresentation.itfLabel(subtype), true);
            itfSubtypeChecks.put(subtype, check);
            itf.add(check);
            check.addActionListener((final ActionEvent e) -> itfSettingsChanged());
        }
        final JLabel minLabel = new JLabel("Minimum digits (decode only):");
        final JLabel maxLabel = new JLabel("Maximum digits (decode only):");
        minLabel.setLabelFor(itfMinimum);
        maxLabel.setLabelFor(itfMaximum);
        itfMinimum.setToolTipText("Blank means no minimum");
        itfMaximum.setToolTipText("Blank means no maximum; zero excludes all ITF");
        itf.add(minLabel); itf.add(itfMinimum);
        itf.add(maxLabel); itf.add(itfMaximum);
        itfPanel.add(itf, BorderLayout.CENTER);
        itfPanel.add(itfError, BorderLayout.SOUTH);
        final DocumentListener lengthListener = new DocumentListener() {
            @Override public void insertUpdate(final DocumentEvent e) { itfSettingsChanged(); }
            @Override public void removeUpdate(final DocumentEvent e) { itfSettingsChanged(); }
            @Override public void changedUpdate(final DocumentEvent e) { itfSettingsChanged(); }
        };
        itfMinimum.getDocument().addDocumentListener(lengthListener);
        itfMaximum.getDocument().addDocumentListener(lengthListener);
        refreshItfBounds();
        final JPanel analysisOptions = new JPanel();
        analysisOptions.setLayout(new BoxLayout(analysisOptions, BoxLayout.Y_AXIS));
        analysisOptions.add(family);
        analysisOptions.add(qr);
        analysisOptions.add(pdf417);
        analysisOptions.add(dataBar);
        analysisOptions.add(retail);
        analysisOptions.add(itfPanel);
        analysisOptions.add(options);
        final JPanel normalization = new JPanel(new FlowLayout(FlowLayout.LEFT));
        normalization.add(new JLabel("Orientation:")); normalization.add(orientation);
        normalization.add(new JLabel("Alpha: white; luma: (299R + 587G + 114B + 500) / 1000; first frame"));
        analysisOptions.add(normalization);
        final JScrollPane settings = new JScrollPane(analysisOptions);
        settings.setName("scanSettings");
        settings.getAccessibleContext().setAccessibleName("Scan settings");
        settings.setMinimumSize(new Dimension(0, 0));
        settings.getVerticalScrollBar().setUnitIncrement(24);
        summary.setName("scanSummary");
        summary.setLineWrap(true);
        summary.setWrapStyleWord(true);
        summary.setEditable(false);
        summary.setFocusable(false);
        summary.setEnabled(false);
        summary.setHighlighter(null);
        summary.setTransferHandler(null);
        summary.setDisabledTextColor(summary.getForeground());
        summary.getAccessibleContext().setAccessibleName("Decoded symbology and text");
        final JScrollPane summaryPane = new JScrollPane(summary);
        summaryPane.setBorder(BorderFactory.createTitledBorder("Decoded text"));
        summaryPane.setMinimumSize(new Dimension(180, 0));
        results.setEditable(false); results.setLineWrap(true); results.setWrapStyleWord(true);
        results.setName("scanResults");
        results.getAccessibleContext().setAccessibleName("Scan results");
        results.setFont(new java.awt.Font(java.awt.Font.MONOSPACED, java.awt.Font.PLAIN, 12));
        final JPanel resultPanel = new JPanel(new BorderLayout());
        final JPanel copyPanel = new JPanel(new FlowLayout(FlowLayout.LEFT));
        final JLabel copyLabel = new JLabel("Result to copy:");
        copyLabel.setLabelFor(copyTextChoices);
        copyPanel.add(copyLabel); copyPanel.add(copyTextChoices); copyPanel.add(copyText);
        resultPanel.add(copyPanel, BorderLayout.NORTH);
        resultPanel.add(new JScrollPane(results), BorderLayout.CENTER);
        copyText.addActionListener((final ActionEvent e) -> copySelectedText());
        final JSplitPane split = new JSplitPane(JSplitPane.HORIZONTAL_SPLIT,
                new JScrollPane(canvas), summaryPane);
        split.setResizeWeight(.65);
        final JSplitPane workspace = new JSplitPane(JSplitPane.VERTICAL_SPLIT, settings, split);
        workspace.setDividerLocation(280);
        final JPanel scannerPanel = new JPanel(new BorderLayout());
        scannerPanel.add(buttons, BorderLayout.NORTH);
        scannerPanel.add(workspace, BorderLayout.CENTER);
        views.setName("workbenchViews");
        views.addTab("Scanner", scannerPanel);
        views.addTab("Results", resultPanel);
        views.addChangeListener((final ChangeEvent e) -> switchView());
        add(header(), BorderLayout.NORTH);
        add(views, BorderLayout.CENTER);
        add(status, BorderLayout.SOUTH);
        open.addActionListener((final ActionEvent e) -> {
            final JFileChooser chooser = new JFileChooser(source.map(File::getParentFile).orElse(null));
            chooser.setDialogTitle("Open first image frame (installed ImageIO readers)");
            if (chooser.showOpenDialog(this) == JFileChooser.APPROVE_OPTION) openImage(chooser.getSelectedFile());
        });
        orientation.addActionListener((final ActionEvent e) -> source.ifPresent(this::openImage));
        formats.addActionListener((final ActionEvent e) -> {
            updateActions();
            settingsChanged();
        });
        supplement.addActionListener((final ActionEvent e) -> settingsChanged());
        resetRetail.addActionListener((final ActionEvent e) -> {
            for (final JCheckBox check : subtypeChecks.values()) check.setSelected(true);
            supplement.setSelectedItem(SupplementPolicy.IGNORE);
            settingsChanged();
        });
        detect.addActionListener((final ActionEvent e) -> analyze(AnalysisWorker.Operation.DETECT));
        regions.addActionListener((final ActionEvent e) -> analyze(AnalysisWorker.Operation.FIND_REGIONS));
        cancel.addActionListener((final ActionEvent e) -> {
            sourceGeneration++;
            cancelLoad();
            clearAnalysis("Cancelled. Active native work drains in the background; no result will be delivered.");
        });
        fit.addActionListener((final ActionEvent e) -> canvas.setFit(true)); actual.addActionListener((final ActionEvent e) -> canvas.setFit(false));
        addWindowListener(new WindowAdapter() { /** {@inheritDoc} */
        @Override public void windowClosing(final WindowEvent e) { closeAsync(); } });
        updateCopyActions();
        updateActions();
        setSize(1250, 800); setLocationByPlatform(true);
    }

    /** Builds the common heading from the library's own published manifest. */
    private static JPanel header() {
        final JPanel header = new JPanel(new BorderLayout());
        header.setBorder(BorderFactory.createEmptyBorder(8, 10, 8, 10));
        final JLabel title = new JLabel("Barry");
        title.setFont(title.getFont().deriveFont(Font.BOLD, 20f));
        final String version = Scanner.class.getPackage().getImplementationVersion();
        header.add(title, BorderLayout.WEST);
        header.add(new JLabel(version == null ? "Library version unavailable" : "Barry v" + version),
                BorderLayout.EAST);
        return header;
    }

    /** Retires undelivered work on entry to Results without clearing accepted output. */
    private void switchView() {
        if (closing) return;
        if (!isScannerVisible()) {
            worker.invalidate();
            sourceGeneration++;
            resumeLoad = loading.isPresent();
            cancelLoad();
            if (resumeLoad || outstanding.isPresent()) {
                status.setText("Work paused. Return to Scanner to resume.");
            }
        } else if (resumeLoad) {
            resumeLoad = false;
            source.ifPresent(this::openImage);
        } else {
            outstanding.ifPresent(Runnable::run);
        }
    }

    /** Returns whether the image and operation controls are the selected view. */
    private boolean isScannerVisible() { return views.getSelectedIndex() == 0; }

    private <T extends Enum<T>> JPanel subtypePanel(final String title, final Class<T> type,
            final EnumMap<T, JCheckBox> checks, final Function<T, String> label, final int columns) {
        final JPanel panel = new JPanel(new BorderLayout());
        panel.setBorder(BorderFactory.createTitledBorder(title));
        final JPanel choices = new JPanel(new GridLayout(0, columns));
        for (final T subtype : type.getEnumConstants()) {
            final JCheckBox check = new JCheckBox(label.apply(subtype), true);
            check.setName(type.getSimpleName() + "." + subtype.name());
            check.addFocusListener(REVEAL_SUBTYPE);
            check.addActionListener((final ActionEvent event) -> settingsChanged());
            checks.put(subtype, check);
            choices.add(check);
        }
        panel.add(choices, BorderLayout.WEST);
        return panel;
    }

    private static String qrSubtypeLabel(final QrSubtype subtype) {
        switch (subtype) {
            case MODEL_1: return "Model 1";
            case MODEL_2: return "Model 2";
            case MICRO_QR: return "Micro QR";
            default: throw new AssertionError(subtype);
        }
    }

    private static String pdf417SubtypeLabel(final Pdf417Subtype subtype) {
        switch (subtype) {
            case STANDARD: return "Standard PDF417 (Full and Compact)";
            case MICROPDF417: return "MicroPDF417";
            default: throw new AssertionError(subtype);
        }
    }

    private static String dataBarSubtypeLabel(final DataBarSubtype subtype) {
        switch (subtype) {
            case OMNIDIRECTIONAL: return "Omnidirectional";
            case TRUNCATED: return "Truncated";
            case STACKED: return "Stacked";
            case STACKED_OMNIDIRECTIONAL: return "Stacked Omnidirectional";
            case LIMITED: return "Limited";
            case EXPANDED: return "Expanded";
            case EXPANDED_STACKED: return "Expanded Stacked";
            default: throw new AssertionError(subtype);
        }
    }

    private static <T extends Enum<T>> SubtypeSelection<T> selectedSubtypes(final Class<T> type,
            final EnumMap<T, JCheckBox> checks) {
        final EnumSet<T> subtypes = EnumSet.noneOf(type);
        checks.forEach((final T subtype, final JCheckBox check) -> {
            if (check.isSelected()) subtypes.add(subtype);
        });
        return SubtypeSelection.<T>builder().subtypes(subtypes).build();
    }

    private static String supplementLabel(final SupplementPolicy policy) {
        if (policy == null) return "";
        switch (policy) {
            case IGNORE: return "Ignore";
            case READ_IF_FOUND: return "Read if found";
            case REQUIRE_2: return "Require 2 digits";
            case REQUIRE_5: return "Require 5 digits";
            case REQUIRE_2_OR_5: return "Require 2 or 5 digits";
            default: throw new AssertionError(policy);
        }
    }

    private void itfSettingsChanged() {
        if (closing) return;
        refreshItfBounds();
        updateActions();
        settingsChanged();
    }

    private void refreshItfBounds() {
        // The fields remain validated even when the current family does not include ITF.
        try {
            final OptionalInt minimum = digitBound(itfMinimum.getText());
            final OptionalInt maximum = digitBound(itfMaximum.getText());
            validateDigitBounds(minimum, maximum);
            itfMinLength = minimum;
            itfMaxLength = maximum;
            itfBoundsValid = true;
            itfError.setText("");
        } catch (final IllegalArgumentException failure) {
            itfBoundsValid = false;
            itfError.setText(failure.getMessage());
        }
    }

    static void validateDigitBounds(final OptionalInt minimum, final OptionalInt maximum) {
        final int lower = minimum.orElse(0);
        final int upper = maximum.orElse(Integer.MAX_VALUE);
        if (lower < 0 || upper < lower)
            throw new IllegalArgumentException(
                    "ITF bounds must be nonnegative and maximum must not be less than minimum");
    }

    static OptionalInt digitBound(final String text) {
        if (text.isEmpty()) return OptionalInt.empty();
        for (int i = 0; i < text.length(); i++) {
            final char digit = text.charAt(i);
            if (digit < '0' || digit > '9')
                throw new IllegalArgumentException("Enter blank or digits from 0 to 2147483647.");
        }
        try {
            return OptionalInt.of(Integer.parseInt(text));
        } catch (final NumberFormatException failure) {
            throw new IllegalArgumentException("Enter blank or digits from 0 to 2147483647.", failure);
        }
    }

    /** Invalidates results after a control change without starting inference. */
    private void settingsChanged() {
        if (!closing) clearAnalysis("Settings changed. Select an explicit operation to analyze again.");
    }
    /**
     * Invalidates queued delivery and clears result text and overlays.
     *
     * @param message failure diagnostic
     */
    private void clearAnalysis(final String message) {
        worker.invalidate();
        outstanding = Optional.empty();
        canvas.clearResults();
        summary.setText(ResultPresentation.NO_DECODED_BARCODES);
        summary.setCaretPosition(0);
        results.setText("");
        copyTextChoices.removeAllItems(); updateCopyActions();
        status.setText(message);
    }
    /** Reflects image readiness and draining closure in enabled controls. */
    private void updateActions() {
        final boolean ready = frame.isPresent() && !closing && itfBoundsValid;
        detect.setEnabled(ready); regions.setEnabled(ready);
        open.setEnabled(!closing); cancel.setEnabled(!closing); orientation.setEnabled(!closing);
        formats.setEnabled(!closing);
        final boolean retailEnabled = familySettingsEnabled(Symbology.EAN_UPC);
        setSubtypeChecksEnabled(subtypeChecks, retailEnabled);
        supplement.setEnabled(retailEnabled);
        resetRetail.setEnabled(retailEnabled);
        final boolean itfEnabled = familySettingsEnabled(Symbology.ITF);
        setSubtypeChecksEnabled(itfSubtypeChecks, itfEnabled);
        itfMinimum.setEnabled(itfEnabled);
        itfMaximum.setEnabled(itfEnabled);
        setSubtypeChecksEnabled(qrSubtypeChecks, familySettingsEnabled(Symbology.QR_CODE));
        setSubtypeChecksEnabled(pdf417SubtypeChecks, familySettingsEnabled(Symbology.PDF417));
        final boolean dataBarEnabled = familySettingsEnabled(Symbology.GS1_DATABAR);
        setSubtypeChecksEnabled(dataBarSubtypeChecks, dataBarEnabled);
        dataBarReadLinkedComponent.setEnabled(dataBarEnabled);
    }

    private boolean familySettingsEnabled(final Symbology family) {
        final int selected = formats.getSelectedIndex();
        return !closing && (selected <= 0 || FORMATS[selected - 1] == family);
    }

    private static void setSubtypeChecksEnabled(final EnumMap<?, JCheckBox> checks,
            final boolean enabled) {
        for (final JCheckBox check : checks.values()) check.setEnabled(enabled);
    }

    /** Enables copy only while an exact decoded text option is available. */
    private void updateCopyActions() {
        final boolean available = copyTextChoices.getItemCount() != 0;
        copyTextChoices.setEnabled(available);
        copyText.setEnabled(available);
    }

    /** Copies the selected scanner text without substituting display markers. */
    private void copySelectedText() {
        final int selected = copyTextChoices.getSelectedIndex();
        if (selected < 0) return;
        final String text = copyTextChoices.getItemAt(selected).getText();
        try {
            final StringSelection selection = new StringSelection(text);
            Toolkit.getDefaultToolkit().getSystemClipboard().setContents(selection, selection);
            status.setText("Copied exact decoded text.");
        } catch (final IllegalStateException | SecurityException failure) {
            status.setText("Cannot copy decoded text: " + failure.getMessage());
        }
    }

    private void cancelLoad() {
        loading.ifPresent((final Future<?> job) -> job.cancel(false));
        loading = Optional.empty();
    }
    // Future cancellation need not stop ImageIO already in progress. The source
    // generation also guards callbacks already posted to the event queue.
    /**
     * Reads and normalizes an image asynchronously without starting inference.
     *
     * @param file source image file
     */
    void openImage(final File file) {
        if (closing || !isScannerVisible()) return;
        final long generation = ++sourceGeneration;
        cancelLoad();
        final File selected = file.getAbsoluteFile();
        source = Optional.of(selected);
        frame = Optional.empty(); canvas.showFrame(frame);
        clearAnalysis("Reading and normalizing " + selected + " (no inference)…");
        updateActions();
        final int selectedIndex = orientation.getSelectedIndex();
        final OptionalInt selectedOrientation = selectedIndex <= 0
            ? OptionalInt.empty() : OptionalInt.of(selectedIndex);
        loading = Optional.of(imageLoader.submit(() -> {
            try {
                final ImageNormalizer.Frame loaded = ImageNormalizer.load(selected, selectedOrientation);
                SwingUtilities.invokeLater(() -> {
                    if (closing || !isScannerVisible() || generation != sourceGeneration) return;
                    loading = Optional.empty();
                    frame = Optional.of(loaded); canvas.showFrame(frame); updateActions();
                    status.setText(loaded.source + " — " + loaded.width + " × " + loaded.height + ", orientation " + loaded.orientation + ". Ready; no inference performed.");
                });
            } catch (final Exception | LinkageError failure) {
                SwingUtilities.invokeLater(() -> {
                    if (closing || !isScannerVisible() || generation != sourceGeneration) return;
                    loading = Optional.empty();
                    status.setText("Image open failed: " + failure.getMessage());
                    results.setText(failure.toString() + "\nSupported files depend on the installed JRE ImageIO readers. Try a PNG or JPEG; no native operation was run.");
                });
            }
        }));
    }
    /**
     * Queues an explicit operation with a snapshot of the family, nested settings, budget and cap.
     *
     * @param operation explicit decoding or geometry-only operation
     */
    private void analyze(final AnalysisWorker.Operation operation) {
        if (!isScannerVisible() || !frame.isPresent() || !itfBoundsValid || closing) return;
        final OperationControls options = operation == AnalysisWorker.Operation.DETECT
                ? detectOptions : regionOptions;
        try { options.budget.commitEdit(); options.cap.commitEdit(); }
        catch (final java.text.ParseException failure) { status.setText("Enter a finite budget 1.." + Long.MAX_VALUE + " ms and cap 1..128."); return; }
        final String message = operation
                + " requested. Initialization/call runs on the reusable native-owner thread…";
        clearAnalysis(message);
        final ImageNormalizer.Frame analyzed = frame.get();
        final OptionalLong budget = options.budget();
        final int cap = options.cap();
        final Optional<SymbologySelection> selection = Optional.of(selection());
        final Runnable request = () -> {
            status.setText(message);
            worker.submit(analyzed, operation, budget, cap, selection);
        };
        outstanding = Optional.of(request);
        request.run();
    }

    private SymbologySelection selection() {
        final int selected = formats.getSelectedIndex();
        if (selected > 0) {
            return SymbologySelection.builder().symbologies(familyOptions(FORMATS[selected - 1])).build();
        }
        final SymbologyOptions[] options = new SymbologyOptions[FORMATS.length];
        for (int i = 0; i < FORMATS.length; i++) options[i] = familyOptions(FORMATS[i]);
        return SymbologySelection.builder().symbologies(options).build();
    }

    private SymbologyOptions familyOptions(final Symbology family) {
        switch (family) {
            case EAN_UPC:
                return EanUpcOptions.builder().subtypes(selectedSubtypes(EanUpcSubtype.class, subtypeChecks))
                        .supplement(supplement.getItemAt(supplement.getSelectedIndex())).build();
            case ITF:
                return ItfOptions.builder().subtypes(selectedSubtypes(ItfSubtype.class, itfSubtypeChecks))
                        .minLength(itfMinLength).maxLength(itfMaxLength).build();
            case QR_CODE:
                return QrOptions.builder().subtypes(selectedSubtypes(QrSubtype.class, qrSubtypeChecks)).build();
            case PDF417:
                return Pdf417Options.builder().subtypes(selectedSubtypes(Pdf417Subtype.class, pdf417SubtypeChecks)).build();
            case GS1_DATABAR:
                return DataBarOptions.builder().subtypes(selectedSubtypes(DataBarSubtype.class, dataBarSubtypeChecks))
                        .readLinkedComponent(dataBarReadLinkedComponent.isSelected()).build();
            default: return SymbologyOptions.defaultsFor(family);
        }
    }
    /**
     * {@inheritDoc}
     *
     * <p>Displays a generation-accepted result only if its normalized frame is still
     * current. Invoked on the event-dispatch thread by the worker delivery executor.
     *
     * @param request immutable operation inputs
     * @param outcome independent decoding or geometry-only result and call timing
     */
    @Override public void completed(final AnalysisWorker.Request request, final AnalysisWorker.Outcome outcome) {
        if (closing || !isScannerVisible() || !frame.isPresent() || frame.get() != request.frame) return;
        outstanding = Optional.empty();
        final ResultPresentation presentation = new ResultPresentation(outcome);
        canvas.showResults(request.frame, presentation.polygons);
        summary.setText(presentation.summary);
        summary.setCaretPosition(0);
        results.setText(presentation.text); results.setCaretPosition(0);
        copyTextChoices.removeAllItems();
        for (final ResultPresentation.CopyableText value : presentation.copyableTexts) {
            copyTextChoices.addItem(value);
        }
        updateCopyActions();
        status.setText(request.operation + " on " + request.frame.source + " — " + presentation.completion);
    }
    /**
     * {@inheritDoc}
     *
     * <p>Reports a current native failure without disabling image browsing or
     * substituting another implementation.
     *
     * @param request operation whose failure passed generation filtering
     * @param failure native initialization or execution failure
     */
    @Override public void failed(final AnalysisWorker.Request request, final Throwable failure) {
        if (closing || !isScannerVisible() || !frame.isPresent() || frame.get() != request.frame) return;
        outstanding = Optional.empty();
        canvas.clearResults();
        final String action;
        if (failure instanceof IllegalArgumentException) {
            action = "Input rejected. Correct the image or settings; the scanner can be reused.";
        } else if (failure instanceof LinkageError) {
            action = "Repair deployment and restart: use the matching runtime JAR for this process "
                    + "and enable native access when required by the JDK.";
        } else {
            action = "Scanner closed or failed. This operation was discarded; restart to open a new owner.";
        }
        status.setText(action);
        final StringBuilder detail = new StringBuilder(action).append('\n');
        for (Throwable cause = failure; cause != null; cause = cause.getCause()) detail.append(cause).append('\n');
        results.setText(detail.toString()); results.setCaretPosition(0);
    }
    // Disable new work immediately, then let the active native call finish.
    // Window disposal is deferred until the owner-thread close callback.
    /** Disables admission and requests asynchronous owner drain and release. */
    private void closeAsync() {
        if (closing) return;
        closing = true; sourceGeneration++;
        cancelLoad();
        imageLoader.shutdown();
        clearAnalysis("Closing: draining active native work asynchronously before releasing the scanner…");
        updateActions(); worker.closeAsync();
    }
    /**
     * {@inheritDoc}
     *
     * <p>Disposes the window after native work has drained and the scanner has been
     * released on its owner thread.
     *
     * @param failure close failure, or empty after successful release
     */
    @Override public void closed(final Optional<Throwable> failure) {
        failure.ifPresent((final Throwable cause) -> System.err.println("Barry scanner close failed: " + cause));
        dispose();
    }
    /**
     * Opens the desktop window and optionally normalizes an image, without
     * automatically analyzing it.
     *
     * @param args zero arguments or one image filename
     * @throws IllegalArgumentException if more than one argument is supplied
     * @throws IllegalStateException if no desktop display is available
     */
    public static void main(final String[] args) {
        if (args.length > 1) throw new IllegalArgumentException("usage: BarryGui [image]");
        if (GraphicsEnvironment.isHeadless()) throw new IllegalStateException("BarryGui requires a desktop display; use de.firehead.barry.tools.consumers.BarryConsumer for a headless consumer.");
        SwingUtilities.invokeLater(() -> {
            try { UIManager.setLookAndFeel(UIManager.getSystemLookAndFeelClassName()); }
            catch (final Exception ignored) { /* The standard Swing look and feel remains usable. */ }
            final BarryGui gui = new BarryGui(); gui.setVisible(true);
            if (args.length == 1) gui.openImage(new File(args[0]));
        });
    }
}
