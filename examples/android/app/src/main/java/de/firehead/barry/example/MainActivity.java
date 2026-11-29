// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
package de.firehead.barry.example;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.graphics.Typeface;
import android.text.Editable;
import android.text.InputType;
import android.text.TextWatcher;
import android.view.ViewGroup;
import android.widget.AdapterView;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Spinner;
import android.widget.Switch;
import de.firehead.barry.NativeLibrary;
import de.firehead.barry.Scanner;
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.input.symbologies.DataBarOptions;
import de.firehead.barry.input.symbologies.EanUpcOptions;
import de.firehead.barry.input.symbologies.EanUpcOptions.SupplementPolicy;
import de.firehead.barry.input.symbologies.ItfOptions;
import de.firehead.barry.input.symbologies.Pdf417Options;
import de.firehead.barry.input.symbologies.QrOptions;
import de.firehead.barry.input.symbologies.SubtypeSelection;
import de.firehead.barry.input.symbologies.SymbologyOptions;
import de.firehead.barry.output.DecodingResult;
import de.firehead.barry.symbologies.DataBarSubtype;
import de.firehead.barry.symbologies.EanUpcSubtype;
import de.firehead.barry.symbologies.ItfSubtype;
import de.firehead.barry.symbologies.Pdf417Subtype;
import de.firehead.barry.symbologies.QrSubtype;
import de.firehead.barry.symbologies.Symbology;
import java.io.File;
import java.io.IOException;
import java.util.EnumMap;
import java.util.EnumSet;
import java.util.Map;
import java.util.Optional;
import java.util.OptionalInt;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.Function;

/** A local document picker; all image and native work belongs to one draining worker. */
public final class MainActivity extends Activity {
    private static final int PICK_IMAGE = 1;
    private static final Symbology[] FORMATS = Symbology.values();
    private static final EanUpcSubtype[] SUBTYPES = EanUpcSubtype.values();
    private static final ItfSubtype[] ITF_SUBTYPES = ItfSubtype.values();
    private static final SupplementPolicy[] POLICIES = SupplementPolicy.values();
    private final ExecutorService owner = Executors.newSingleThreadExecutor(
        (final Runnable command) -> new Thread(command, "barry-image-owner"));
    private volatile long generation;
    private volatile long selectionRevision;
    private volatile boolean closed;
    private volatile Optional<String> deploymentFailure = Optional.empty();
    // Accessed only on the owner executor, including final draining close.
    private Optional<ImageInput.Frame> frame = Optional.empty();
    private Optional<Scanner> scanner = Optional.empty();
    // Accessed only on the Android UI thread.
    private ImageView preview;
    private Button scan;
    private Spinner formats;
    private final CheckBox[] subtypes = new CheckBox[SUBTYPES.length];
    private Spinner supplement;
    private final CheckBox[] itfSubtypes = new CheckBox[ITF_SUBTYPES.length];
    private final EnumMap<QrSubtype, Switch> qrSubtypes = new EnumMap<>(QrSubtype.class);
    private final EnumMap<Pdf417Subtype, Switch> pdf417Subtypes = new EnumMap<>(Pdf417Subtype.class);
    private final EnumMap<DataBarSubtype, Switch> dataBarSubtypes = new EnumMap<>(DataBarSubtype.class);
    private Switch dataBarReadLinkedComponent;
    private EditText minimumDigits;
    private EditText maximumDigits;
    private OptionalInt itfMinLength = OptionalInt.empty();
    private OptionalInt itfMaxLength = OptionalInt.empty();
    private boolean itfBoundsValid;
    private boolean imageReady;
    private TextView status;
    private TextView details;

    /** {@inheritDoc} */
    @Override
    public void onCreate(final Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        final LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setFitsSystemWindows(true);
        final int padding = (int) (12 * getResources().getDisplayMetrics().density);
        root.setPadding(padding, padding, padding, padding);
        // SDK35 edge-to-edge: leave the picker/Scan controls outside system bars.
        root.setOnApplyWindowInsetsListener((final android.view.View view,
                final android.view.WindowInsets insets) -> {
            view.setPadding(padding + insets.getSystemWindowInsetLeft(),
                padding + insets.getSystemWindowInsetTop(),
                padding + insets.getSystemWindowInsetRight(),
                padding + insets.getSystemWindowInsetBottom());
            return insets.consumeSystemWindowInsets();
        });
        final LinearLayout buttons = new LinearLayout(this);
        final Button choose = new Button(this);
        choose.setText("Choose image");
        choose.setOnClickListener((final android.view.View view) -> chooseImage());
        buttons.addView(choose, new LinearLayout.LayoutParams(0,
            ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        scan = new Button(this);
        scan.setText("Scan");
        scan.setEnabled(false);
        scan.setOnClickListener((final android.view.View view) -> scanImage());
        buttons.addView(scan, new LinearLayout.LayoutParams(0,
            ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        root.addView(buttons);
        final String[] formatLabels = new String[FORMATS.length + 1];
        formatLabels[0] = "All formats";
        for (int i = 0; i < FORMATS.length; i++) {
            final Symbology format = FORMATS[i];
            formatLabels[i + 1] = format == Symbology.MAXICODE ? "MaxiCode"
                    : format == Symbology.GS1_DATABAR ? "GS1 DataBar"
                    : format == Symbology.DOTCODE ? "DotCode"
                    : format == Symbology.QR_CODE ? "QR Code"
                    : format == Symbology.EAN_UPC ? "EAN/UPC" : format.name();
        }
        formats = new Spinner(this);
        formats.setContentDescription("Barcode format");
        final ArrayAdapter<String> choices = new ArrayAdapter<>(this,
            android.R.layout.simple_spinner_item, formatLabels);
        choices.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        formats.setAdapter(choices);
        root.addView(formats);
        final ScrollView settings = new ScrollView(this);
        settings.setContentDescription("Barcode subtype settings");
        final LinearLayout options = new LinearLayout(this);
        options.setOrientation(LinearLayout.VERTICAL);
        settings.addView(options);
        root.addView(settings, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 2));
        addSubtypes(options, "QR Code options", QrSubtype.values(), qrSubtypes, ResultPresentation::qrLabel);
        addSubtypes(options, "PDF417 options", Pdf417Subtype.values(), pdf417Subtypes, ResultPresentation::pdfLabel);
        addSubtypes(options, "GS1 DataBar options", DataBarSubtype.values(), dataBarSubtypes, ResultPresentation::dataBarLabel);
        dataBarReadLinkedComponent = new Switch(this);
        dataBarReadLinkedComponent.setText("Read linked component");
        dataBarReadLinkedComponent.setChecked(true);
        dataBarReadLinkedComponent.setOnCheckedChangeListener((final android.widget.CompoundButton button,
                final boolean checked) -> selectionChanged());
        options.addView(dataBarReadLinkedComponent);
        final TextView ambiguity = new TextView(this);
        ambiguity.setText("A single row can be Omnidirectional or Truncated; either subtype admits it. "
                + "If the two-row separator cannot be resolved, either Stacked subtype admits the result "
                + "and the layout stays unspecified.");
        options.addView(ambiguity);
        addHeading(options, "EAN/UPC options");
        final LinearLayout retail = new LinearLayout(this);
        for (int i = 0; i < SUBTYPES.length; i++) {
            final CheckBox subtype = new CheckBox(this);
            subtype.setText(SUBTYPES[i].name().replace('_', '-'));
            subtype.setChecked(true);
            subtype.setOnCheckedChangeListener((final android.widget.CompoundButton button,
                    final boolean checked) -> selectionChanged());
            subtypes[i] = subtype;
            retail.addView(subtype);
        }
        options.addView(retail);
        supplement = new Spinner(this);
        supplement.setContentDescription("EAN/UPC supplement policy (decode only)");
        final ArrayAdapter<String> policies = new ArrayAdapter<>(this, android.R.layout.simple_spinner_item,
                new String[]{"Ignore", "Read if found", "Require 2 digits", "Require 5 digits", "Require 2 or 5 digits"});
        policies.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        supplement.setAdapter(policies);
        options.addView(supplement);
        addHeading(options, "ITF options");
        final LinearLayout itf = new LinearLayout(this);
        for (int i = 0; i < ITF_SUBTYPES.length; i++) {
            final CheckBox subtype = new CheckBox(this);
            subtype.setText(ResultPresentation.itfLabel(ITF_SUBTYPES[i]));
            subtype.setChecked(true);
            subtype.setOnCheckedChangeListener((final android.widget.CompoundButton button,
                    final boolean checked) -> selectionChanged());
            itfSubtypes[i] = subtype;
            itf.addView(subtype);
        }
        options.addView(itf);
        final LinearLayout digitLimits = new LinearLayout(this);
        minimumDigits = newLengthField("Minimum digits", "0", digitLimits);
        maximumDigits = newLengthField("Maximum digits", "No limit", digitLimits);
        options.addView(digitLimits);
        status = new TextView(this);
        status.setText("Choose a local PNG or JPEG. Scanning starts only when you tap Scan.");
        root.addView(status);
        preview = new ImageView(this);
        preview.setContentDescription("Normalized grayscale image preview");
        preview.setScaleType(ImageView.ScaleType.FIT_CENTER);
        root.addView(preview, new LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, 0, 1));
        final ScrollView scrolling = new ScrollView(this);
        details = new TextView(this);
        details.setTypeface(Typeface.MONOSPACE);
        details.setTextIsSelectable(true);
        scrolling.addView(details);
        root.addView(scrolling, new LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, 0, 2));
        final AdapterView.OnItemSelectedListener onSelection = new AdapterView.OnItemSelectedListener() {
            @Override public void onItemSelected(final AdapterView<?> parent, final android.view.View view,
                    final int position, final long id) { selectionChanged(); }
            @Override public void onNothingSelected(final AdapterView<?> parent) { selectionChanged(); }
        };
        formats.setOnItemSelectedListener(onSelection);
        supplement.setOnItemSelectedListener(onSelection);
        final TextWatcher watcher = new TextWatcher() {
            @Override public void beforeTextChanged(final CharSequence value, final int start,
                    final int count, final int after) { }
            @Override public void onTextChanged(final CharSequence value, final int start,
                    final int before, final int count) { selectionChanged(); }
            @Override public void afterTextChanged(final Editable value) { }
        };
        minimumDigits.addTextChangedListener(watcher);
        maximumDigits.addTextChangedListener(watcher);
        setContentView(root);
        selectionChanged();
    }

    private void addHeading(final LinearLayout options, final String label) {
        final TextView heading = new TextView(this);
        heading.setTypeface(null, Typeface.BOLD);
        heading.setText(label);
        if (android.os.Build.VERSION.SDK_INT >= 28) heading.setAccessibilityHeading(true);
        options.addView(heading);
    }

    private <E extends Enum<E>> void addSubtypes(final LinearLayout options, final String title, final E[] values,
            final Map<E, Switch> toggles, final Function<E, String> label) {
        addHeading(options, title);
        for (final E value : values) {
            final Switch toggle = new Switch(this);
            toggle.setText(label.apply(value));
            toggle.setMinimumHeight((int) (48 * getResources().getDisplayMetrics().density));
            toggle.setChecked(true);
            toggle.setOnCheckedChangeListener((final android.widget.CompoundButton button,
                    final boolean checked) -> selectionChanged());
            toggles.put(value, toggle);
            options.addView(toggle);
        }
    }

    private static <E extends Enum<E>> SubtypeSelection<E> checkedSubtypes(
            final Class<E> type, final Map<E, Switch> toggles) {
        final EnumSet<E> selected = EnumSet.noneOf(type);
        for (final Map.Entry<E, Switch> toggle : toggles.entrySet()) {
            if (toggle.getValue().isChecked()) selected.add(toggle.getKey());
        }
        return SubtypeSelection.<E>builder().subtypes(selected).build();
    }

    private static <E extends Enum<E>> SubtypeSelection<E> checkedSubtypes(
            final Class<E> type, final E[] values, final CheckBox[] toggles) {
        final EnumSet<E> selected = EnumSet.noneOf(type);
        for (int i = 0; i < values.length; i++) {
            if (toggles[i].isChecked()) selected.add(values[i]);
        }
        return SubtypeSelection.<E>builder().subtypes(selected).build();
    }

    private EditText newLengthField(final String label, final String hint, final LinearLayout row) {
        final LinearLayout group = new LinearLayout(this);
        group.setOrientation(LinearLayout.VERTICAL);
        row.addView(group, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        final TextView title = new TextView(this);
        title.setText(label);
        group.addView(title);
        final EditText field = new EditText(this);
        field.setInputType(InputType.TYPE_CLASS_NUMBER);
        field.setHint(hint);
        field.setContentDescription(label + " (decode only)");
        group.addView(field);
        return field;
    }

    private static OptionalInt parseLength(final String value) {
        if (value.isEmpty()) return OptionalInt.empty();
        if (!value.matches("[0-9]+")) throw new IllegalArgumentException("Invalid length");
        return OptionalInt.of(Integer.parseInt(value));
    }

    private void updateScanAvailability() {
        scan.setEnabled(imageReady && itfBoundsValid && !deploymentFailure.isPresent());
        if (deploymentFailure.isPresent()) {
            status.setText(deploymentFailure.get());
        } else if (!itfBoundsValid) {
            status.setText("ITF digit limits must be whole numbers from 0 to 2147483647, with minimum no greater than maximum.");
        } else if (imageReady) {
            status.setText("Ready. Tap Scan with the selected settings.");
        }
    }

    private void selectionChanged() {
        ++selectionRevision;
        final int position = formats.getSelectedItemPosition();
        for (final Switch subtype : qrSubtypes.values()) {
            subtype.setEnabled(position <= 0 || FORMATS[position - 1] == Symbology.QR_CODE);
        }
        for (final Switch subtype : pdf417Subtypes.values()) {
            subtype.setEnabled(position <= 0 || FORMATS[position - 1] == Symbology.PDF417);
        }
        final boolean dataBar = position <= 0 || FORMATS[position - 1] == Symbology.GS1_DATABAR;
        for (final Switch subtype : dataBarSubtypes.values()) {
            subtype.setEnabled(dataBar);
        }
        dataBarReadLinkedComponent.setEnabled(dataBar);
        final boolean retail = position <= 0 || FORMATS[position - 1] == Symbology.EAN_UPC;
        for (final CheckBox subtype : subtypes) subtype.setEnabled(retail);
        supplement.setEnabled(retail);
        details.setText("");
        final boolean itf = position <= 0 || FORMATS[position - 1] == Symbology.ITF;
        for (final CheckBox subtype : itfSubtypes) subtype.setEnabled(itf);
        minimumDigits.setEnabled(itf);
        maximumDigits.setEnabled(itf);
        refreshItfBounds();
        updateScanAvailability();
    }

    private void refreshItfBounds() {
        // The fields remain validated even when the current family does not include ITF.
        try {
            final OptionalInt minimum = parseLength(minimumDigits.getText().toString());
            final OptionalInt maximum = parseLength(maximumDigits.getText().toString());
            itfMinLength = minimum;
            itfMaxLength = maximum;
            itfBoundsValid = minimum.orElse(0) <= maximum.orElse(Integer.MAX_VALUE);
        } catch (final IllegalArgumentException invalid) {
            itfBoundsValid = false;
        }
    }

    private void chooseImage() {
        ++generation;
        imageReady = false;
        scan.setEnabled(false);
        preview.setImageDrawable(null);
        details.setText("");
        status.setText("Choose a local PNG or JPEG.");
        owner.execute(() -> frame = Optional.empty());
        final Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType("image/*");
        intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        try {
            startActivityForResult(intent, PICK_IMAGE);
        } catch (final RuntimeException error) {
            status.setText("Cannot open the document picker: " + message(error));
        }
    }

    /** {@inheritDoc} */
    @Override
    protected void onActivityResult(final int requestCode, final int resultCode, final Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != PICK_IMAGE || resultCode != RESULT_OK || closed) return;
        final long selected = ++generation;
        imageReady = false;
        scan.setEnabled(false);
        preview.setImageDrawable(null);
        details.setText("");
        status.setText("Loading and normalizing image…");
        final Optional<Uri> uri = Optional.ofNullable(data).map(Intent::getData);
        owner.execute(() -> {
            if (!current(selected)) return;
            frame = Optional.empty();
            try {
                final Uri selectedUri = uri.orElseThrow(
                    () -> new IOException("The document picker returned no image URI."));
                final ImageInput.Frame loaded = ImageInput.load(getContentResolver(), selectedUri);
                if (!current(selected)) return;
                frame = Optional.of(loaded);
                post(selected, () -> {
                    imageReady = true;
                    preview.setImageBitmap(loaded.getPreview());
                    updateScanAvailability();
                });
            } catch (final IOException | RuntimeException | OutOfMemoryError error) {
                post(selected, () -> {
                    details.setText("");
                    status.setText("Cannot load image: " + message(error)
                        + " Choose a readable PNG/JPEG; try a smaller image if memory is exhausted.");
                });
            }
        });
    }

    private ScanOptions scanOptions() {
        final int position = formats.getSelectedItemPosition();
        if (position > 0) {
            return ScanOptions.builder().symbologies(familyOptions(FORMATS[position - 1])).build();
        }
        final SymbologyOptions[] options = new SymbologyOptions[FORMATS.length];
        for (int i = 0; i < FORMATS.length; i++) options[i] = familyOptions(FORMATS[i]);
        return ScanOptions.builder().symbologies(options).build();
    }

    private SymbologyOptions familyOptions(final Symbology family) {
        switch (family) {
            case EAN_UPC:
                return EanUpcOptions.builder().subtypes(checkedSubtypes(EanUpcSubtype.class, SUBTYPES, subtypes))
                        .supplement(POLICIES[Math.max(0, supplement.getSelectedItemPosition())]).build();
            case ITF:
                return ItfOptions.builder().subtypes(checkedSubtypes(ItfSubtype.class, ITF_SUBTYPES, itfSubtypes))
                        .minLength(itfMinLength).maxLength(itfMaxLength).build();
            case QR_CODE:
                return QrOptions.builder().subtypes(checkedSubtypes(QrSubtype.class, qrSubtypes)).build();
            case PDF417:
                return Pdf417Options.builder().subtypes(checkedSubtypes(Pdf417Subtype.class, pdf417Subtypes)).build();
            case GS1_DATABAR:
                return DataBarOptions.builder().subtypes(checkedSubtypes(DataBarSubtype.class, dataBarSubtypes))
                        .readLinkedComponent(dataBarReadLinkedComponent.isChecked()).build();
            default: return SymbologyOptions.defaultsFor(family);
        }
    }

    private void scanImage() {
        if (!imageReady || !itfBoundsValid || deploymentFailure.isPresent()) return;
        final long selected = generation;
        final long revision = selectionRevision;
        final ScanOptions options = scanOptions();
        scan.setEnabled(false);
        details.setText("");
        status.setText("Scanning… You can choose another image while this call finishes.");
        owner.execute(() -> {
            if (!current(selected) || revision != selectionRevision || !frame.isPresent()
                    || deploymentFailure.isPresent()) return;
            final ImageInput.Frame input = frame.get();
            try {
                if (!scanner.isPresent()) {
                    NativeLibrary.loadPackaged(new File(getApplicationInfo().nativeLibraryDir,
                        "libbarry.so").getCanonicalFile());
                    scanner = Optional.of(new Scanner());
                }
                final int width = input.getWidth();
                final int height = input.getHeight();
                final byte[] pixels = input.getPixels();
                final DecodingResult result = scanner.get().scanGray(pixels, width, height, width, options);
                final String output = ResultPresentation.render(result, width, height);
                post(selected, () -> {
                    if (revision != selectionRevision) return;
                    details.setText(output);
                    status.setText(result.isComplete() ? "Scan complete." : "Partial scan; see stop reason.");
                    scan.setEnabled(true);
                });
            } catch (final IllegalArgumentException error) {
                scanFailed(selected, revision, "Invalid scan request; correct the input or settings. ", error);
            } catch (final IllegalStateException error) {
                scanner.ifPresent(Scanner::close);
                scanner = Optional.empty();
                scanFailed(selected, revision, "Scanner retired; the next explicit scan opens a new owner. ", error);
            } catch (final IOException | UnsatisfiedLinkError error) {
                deploymentFailure = Optional.of("Cannot load Barry. Repair the packaged AAR and restart the app. "
                        + message(error));
                runOnUiThread(() -> {
                    if (!closed) updateScanAvailability();
                });
            }
        });
    }

    private void scanFailed(final long selected, final long revision, final String action, final Throwable error) {
        post(selected, () -> {
            if (revision != selectionRevision) return;
            details.setText("");
            status.setText(action + message(error));
            scan.setEnabled(true);
        });
    }

    private boolean current(final long selected) { return !closed && generation == selected; }

    private void post(final long selected, final Runnable update) {
        runOnUiThread(() -> { if (current(selected)) update.run(); });
    }

    private static String message(final Throwable error) {
        return error.getClass().getSimpleName() + ": "
            + (error.getMessage() == null ? "no diagnostic supplied" : error.getMessage());
    }

    /** {@inheritDoc} */
    @Override
    protected void onDestroy() {
        closed = true;
        ++generation;
        // No interrupt or UI-thread close: active native work returns before owner-thread free.
        owner.execute(() -> {
            try {
                scanner.ifPresent(Scanner::close);
            } finally {
                scanner = Optional.empty();
                frame = Optional.empty();
            }
        });
        owner.shutdown();
        super.onDestroy();
    }
}
