// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

package org.barry.smoke;

import android.app.Activity;
import android.os.Build;
import android.os.Bundle;
import android.widget.TextView;
import de.firehead.barry.symbologies.DataBarSubtype;
import de.firehead.barry.symbologies.EanUpcSubtype;
import de.firehead.barry.symbologies.ItfSubtype;
import de.firehead.barry.NativeLibrary;
import de.firehead.barry.symbologies.Pdf417Subtype;
import de.firehead.barry.symbologies.QrSubtype;
import de.firehead.barry.Region;
import de.firehead.barry.RegionDecoder;
import de.firehead.barry.Scanner;
import de.firehead.barry.symbologies.Symbology;
import de.firehead.barry.input.DecodeOptions;
import de.firehead.barry.input.LocalizationOptions;
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.input.SymbologySelection;
import de.firehead.barry.input.symbologies.DataBarOptions;
import de.firehead.barry.input.symbologies.DotCodeOptions;
import de.firehead.barry.input.symbologies.EanUpcOptions;
import de.firehead.barry.input.symbologies.EanUpcOptions.SupplementPolicy;
import de.firehead.barry.input.symbologies.HanXinOptions;
import de.firehead.barry.input.symbologies.ItfOptions;
import de.firehead.barry.input.symbologies.Pdf417Options;
import de.firehead.barry.input.symbologies.QrOptions;
import de.firehead.barry.input.symbologies.SymbologyOptions;
import de.firehead.barry.output.Barcode;
import de.firehead.barry.output.DataBarDetails;
import de.firehead.barry.output.ExactPayloadDetails;
import de.firehead.barry.output.DecodingResult;
import de.firehead.barry.output.DotCodeDetails;
import de.firehead.barry.output.EanUpcDetails;
import de.firehead.barry.output.HanXinDetails;
import de.firehead.barry.output.ItfDetails;
import de.firehead.barry.output.LocalizationResult;
import de.firehead.barry.output.Pdf417Details;
import de.firehead.barry.output.QRDetails;
import de.firehead.barry.output.AztecDetails;
import de.firehead.barry.output.MaxiCodeDetails;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.EnumMap;
import java.util.EnumSet;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Optional;
import java.util.OptionalInt;
import java.util.Set;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** Explicit generated-control consumer writing private {@code result.json} for adb run-as. */
public final class MainActivity extends Activity {
    private static final byte[] EMPTY_BYTES = new byte[0];
    private static final int ALL_FORMATS = 0xfee70;
    private static final int ITF_ONLY = 0x40000;
    private static final String[] QR_FIELDS = {"qr_subtype", "qr_version", "qr_error", "qr_mask"};
    private static final String[] PDF_FIELDS = {"pdf417_subtype", "variant", "rows", "columns"};

    private static native long create();
    private static native void destroy(final long handle);
    private static native String nativeProcess(final long handle, final ByteBuffer image,
            final int width, final int height, final int stride, final int mask,
            final int policy, final int itfSubtypes, final int itfMinimum, final int itfMaximum,
            final int qrSubtypes, final int pdfSubtypes, final int dataBarSubtypes,
            final boolean locate, final double[] supplied);

    private static String nativeScan(final long handle, final ByteBuffer image,
            final int width, final int height, final int stride, final int mask,
            final int policy, final int itfSubtypes, final int itfMinimum, final int itfMaximum,
            final boolean locate) {
        return nativeProcess(handle, image, width, height, stride, mask, policy, itfSubtypes,
                itfMinimum, itfMaximum, 7, 3, 127, locate, null);
    }

    /** {@inheritDoc} */
    @Override
    public void onCreate(final Bundle state) {
        super.onCreate(state);
        final TextView view = new TextView(this);
        view.setText("Running Barry controls");
        setContentView(view);
        new Thread(() -> {
            final JSONObject report = new JSONObject();
            try {
                final String mode = Optional.ofNullable(getIntent().getStringExtra("mode"))
                        .orElse("valid");
                report.put("mode", mode).put("abi", Build.SUPPORTED_ABIS[0]);
                if (!mode.equals("valid")) reject(mode, report);
                else runControls(report);
                report.put("ok", true);
            } catch (final Throwable failure) {
                try {
                    report.put("ok", false).put("error", android.util.Log.getStackTraceString(failure));
                } catch (final JSONException impossible) {
                    throw new AssertionError(impossible);
                }
            }
            try (final FileOutputStream output = openFileOutput("result.json", MODE_PRIVATE)) {
                output.write(report.toString().getBytes(StandardCharsets.UTF_8));
            } catch (final IOException failure) {
                android.util.Log.e("BarrySmoke", "Cannot write result", failure);
            }
            final String text = report.toString();
            android.util.Log.i("BarrySmoke", text);
            runOnUiThread(() -> view.setText(text));
        }, "generated-controls").start();
    }

    // A rejected load poisons its loader; the driver starts each case in a fresh process.
    private void reject(final String mode, final JSONObject report) throws Exception {
        if (!mode.equals("hash") && !mode.equals("abi")) {
            throw new IllegalArgumentException("unknown mode");
        }
        final byte[] bytes;
        if (mode.equals("abi")) {
            final String other = Build.SUPPORTED_ABIS[0].equals("arm64-v8a")
                    ? "x86_64" : "arm64-v8a";
            bytes = asset("negative/" + other + ".so");
        } else {
            bytes = read(new FileInputStream(
                    new File(getApplicationInfo().nativeLibraryDir, "libbarry.so")));
            bytes[bytes.length - 1] ^= 1;
        }
        final File dir = new File(getFilesDir(), "negative-" + mode);
        if (!dir.isDirectory() && !dir.mkdir()) {
            throw new IOException("Cannot create private negative directory");
        }
        final File bad = new File(dir, "libbarry.so");
        if (bad.exists() && !bad.delete()) throw new IOException("Cannot replace negative fixture");
        try (final FileOutputStream output = new FileOutputStream(bad)) {
            output.write(bytes);
        }
        if (!bad.setReadable(true, true) || !bad.setWritable(false, false)) {
            throw new IOException("Cannot seal negative fixture");
        }
        try {
            NativeLibrary.loadPackaged(bad.getCanonicalFile());
        } catch (final UnsatisfiedLinkError expected) {
            final String chain = android.util.Log.getStackTraceString(expected);
            if (!chain.contains("SHA-256") && !chain.contains("size") && !chain.contains("hash")) {
                throw expected;
            }
            report.put("rejected", chain);
            return;
        }
        throw new AssertionError("tampered/wrong ABI library was accepted");
    }

    private void runControls(final JSONObject report) throws Exception {
        NativeLibrary.loadPackaged(new File(getApplicationInfo().nativeLibraryDir,
                "libbarry.so").getCanonicalFile());
        System.loadLibrary("barry_smoke"); // Prefab C probe follows authenticated Barry loading.
        final JSONArray controls = new JSONObject(new String(asset("controls.json"),
                StandardCharsets.UTF_8)).getJSONArray("controls");
        final JSONArray results = new JSONArray();
        final Set<Integer> covered = new HashSet<>();
        boolean binary = false;
        boolean shortAfterBinary = false;
        final Set<String> aztecRoles = new HashSet<>();
        final Set<Integer> maxicodeModes = new HashSet<>();
        int dataBarControls = 0;
        int dotCodeControls = 0;
        int eanUpcControls = 0;
        final Set<ItfSubtype> itfCoverage = EnumSet.noneOf(ItfSubtype.class);
        boolean iataBounds = false;
        int familySubtypeControls = 0;
        final List<DecodingResult> owned = new ArrayList<>();
        final List<String> snapshots = new ArrayList<>();
        final long handle = create();
        if (handle == 0) throw new AssertionError("null C owner");
        try (final Scanner scanner = new Scanner(); final RegionDecoder decoder = new RegionDecoder()) {
            final ScanOptions retailOptions = retailOptions(scanner.getSupportedSymbologies());
            final EnumSet<Symbology> enabled = EnumSet.noneOf(Symbology.class);
            int enabledMask = 0;
            for (final SymbologyOptions options : retailOptions.getSymbologies().get().getSymbologies()) {
                final Symbology family = options.getSymbology();
                enabled.add(family);
                enabledMask |= 1 << (family.getId() - 1);
            }
            if (enabledMask != ALL_FORMATS || !enabled.equals(EnumSet.allOf(Symbology.class))
                    || !scanner.getSupportedSymbologies().equals(enabled)
                    || !decoder.getSupportedSymbologies().equals(enabled)) {
                throw new AssertionError("JNI capability or all-family selection mismatch");
            }
            for (final JSONObject control : reuseOrder(controls)) {
                final int id = control.getInt("symbology");
                final int width = control.getInt("width");
                final int height = control.getInt("height");
                final int stride = control.getInt("stride");
                final byte[] gray = asset(control.getString("file"));
                // One borrowed direct image serves both C calls and Java JNI.
                final ByteBuffer direct = ByteBuffer.allocateDirect(gray.length);
                direct.put(gray).flip();
                // QR returns UTF-8 text, not its original Shift JIS or other segment bytes.
                final String expected = id == 10 ? hex(control.getString("text").getBytes(StandardCharsets.UTF_8))
                        : control.getString("payloadHex").toLowerCase(Locale.ROOT);
                final boolean retail = id == 18;
                final int policy = retail ? 1 : 0;
                final JSONObject nativeResult = new JSONObject(
                        nativeScan(handle, direct, width, height, stride, ALL_FORMATS, policy, 7, 0, -1, false));
                if (nativeResult.getInt("symbology") != id
                        || !nativeResult.getString("payloadHex").equals(expected)) {
                    throw new AssertionError("C payload/type mismatch: " + control.getString("file"));
                }
                final JSONObject localization = new JSONObject(
                        nativeScan(handle, direct, width, height, stride, ALL_FORMATS, policy, 7, 0, -1, true));
                if (localization.getInt("count") < 1) throw new AssertionError("C localization empty");
                final JSONObject row = new JSONObject().put("file", control.getString("file"))
                        .put("native", nativeResult).put("nativeLocalization", localization);
                final DecodingResult decoded = retail ? scanner.scanGray(direct, width, height, stride, retailOptions)
                        : scanner.scanGray(direct, width, height, stride);
                if (decoded.getBarcodes().size() != 1) throw new AssertionError("Java multiplicity");
                final Barcode barcode = decoded.getBarcodes().get(0);
                final String actual = hex(payload(barcode));
                if (barcode.getSymbology().getId() != id
                        || !actual.equals(expected)) {
                    throw new AssertionError("Java payload/type mismatch");
                }
                if (id != 19 && (!nativeResult.has("itf_info") || !nativeResult.isNull("itf_info")
                        || barcode.getDetails() instanceof ItfDetails || !control.isNull("itfSubtype"))) {
                    throw new AssertionError("ITF metadata attached to a different family");
                }
                if (id != 20 && (!nativeResult.has("han_xin_info") || !nativeResult.isNull("han_xin_info")
                        || barcode.getDetails() instanceof HanXinDetails)) {
                    throw new AssertionError("Han Xin metadata attached to a different family");
                }
                if (id == 10 || id == 12) {
                    final JSONObject metadata = checkQrOrPdf(control, barcode, nativeResult);
                    row.put(id == 10 ? "javaQrMetadata" : "javaPdfPhysical", metadata);
                } else if (id == 14) {
                    final AztecDetails aztec = (AztecDetails) barcode.getDetails();
                    final boolean compact = control.getBoolean("compact");
                    final int layers = control.getInt("layers");
                    final boolean hasText = !control.isNull("text");
                    if (nativeResult.getBoolean("compact") != compact || aztec.isCompact() != compact
                            || nativeResult.getInt("layers") != layers || aztec.getLayers() != layers
                            || nativeResult.getBoolean("hasText") != hasText
                            || aztec.isTextAvailable() != hasText
                            || !barcode.getText().equals(expectedText(control))) {
                        throw new AssertionError("C/Java Aztec layout or text mismatch");
                    }
                    checkAztecWitness(control, expected);
                    aztecRoles.add(control.getString("role"));
                    row.put("javaAztecMetadata", aztecSnapshot(barcode));
                } else if (id == 15) {
                    final JSONObject metadata = maxiCodeSnapshot((MaxiCodeDetails) barcode.getDetails());
                    checkMaxiCode(control, metadata, nativeResult.getJSONObject("maxicode_info"));
                    if (!barcode.getText().equals(expectedText(control))) {
                        throw new AssertionError("Java MaxiCode presentation mismatch");
                    }
                    maxicodeModes.add(metadata.getInt("mode"));
                    if (control.getString("file").equals("maxicode-carrier.gray")
                            && (!actual.equals("411d42") || !metadata.getString("postal_code").equals("001234567")
                                || !metadata.getString("country_code").equals("840")
                                || !metadata.getString("service_class").equals("007"))) {
                        throw new AssertionError("invalid independent MaxiCode carrier witness");
                    }
                    row.put("javaMaxiCodeMetadata", metadata);
                } else if (id == 16) {
                    final DataBarDetails data = (DataBarDetails) barcode.getDetails();
                    final JSONObject metadata = dataBarSnapshot(data);
                    final JSONObject truth = control.getJSONObject("data_bar_info");
                    final JSONObject nativeInfo = nativeResult.getJSONObject("data_bar_info");
                    checkDataBar(truth, metadata);
                    checkDataBar(truth, nativeInfo);
                    final int nativeVotes = nativeResult.getInt("votes");
                    final int nativeScanlines = nativeResult.getInt("scanlines");
                    if (!barcode.getText().equals(expectedText(control)) || data.getVotes() < 2
                            || data.getVotes() > data.getScanlines() || data.getScanlines() > 21
                            || nativeVotes < 2 || nativeVotes > nativeScanlines || nativeScanlines > 21) {
                        throw new AssertionError("C/Java GS1 DataBar presentation or physical evidence mismatch");
                    }
                    dataBarControls++;
                    row.put("javaDataBarMetadata", metadata);
                } else if (id == 17) {
                    final DotCodeDetails details = (DotCodeDetails) barcode.getDetails();
                    final JSONObject metadata = dotCodeSnapshot(details);
                    checkDotCode(control, metadata, nativeResult);
                    if (!barcode.getText().equals(expectedText(control))) {
                        throw new AssertionError("Java DotCode text/availability mismatch");
                    }
                    if (control.getString("file").equals("dotcode-binary-opaque.gray")) {
                        final JSONObject previous = new JSONObject(nativeScan(handle, direct, width, height, stride,
                                0x2ee70, 0, 7, 0, -1, false));
                        final JSONObject only = new JSONObject(nativeScan(handle, direct, width, height, stride,
                                0x10000, 0, 7, 0, -1, false));
                        final JSONObject unknown = new JSONObject(nativeScan(handle, direct, width, height, stride,
                                0x100000, 0, 7, 0, -1, false));
                        if (previous.optInt("symbology") == 17 || !unknown.getBoolean("invalidMask")
                                || only.getInt("symbology") != 17 || !only.getString("payloadHex").equals(expected)) {
                            throw new AssertionError("C DotCode mask isolation failed");
                        }
                        checkDotCode(control, metadata, only);
                        final ScanOptions select = ScanOptions.builder().maxRegions(32)
                                .symbologies(DotCodeOptions.defaults()).build();
                        final List<Barcode> isolated = scanner.scanGray(direct, width, height, stride, select).getBarcodes();
                        if (isolated.size() != 1 || isolated.get(0).getSymbology() != Symbology.DOTCODE
                                || !hex(payload(isolated.get(0))).equals(expected) || isolated.get(0).getText().isPresent()) {
                            throw new AssertionError("JNI DotCode mask isolation failed");
                        }
                    }
                    dotCodeControls++;
                    row.put("javaDotCodeMetadata", metadata);
                } else if (retail) {
                    final EanUpcDetails details = (EanUpcDetails) barcode.getDetails();
                    final EanUpcSubtype subtype = EanUpcSubtype.valueOf(control.getString("retailSubtype"));
                    final String suffix = control.isNull("retailSupplement") ? "" : control.getString("retailSupplement");
                    if (details.getSubtype() != subtype || !details.getSupplement().orElse("").equals(suffix)
                            || nativeResult.getInt("retailSubtype") != subtype.getId()
                            || nativeResult.getInt("retailSupplementLength") != suffix.length()) {
                        throw new AssertionError("C/JNI retail subtype or supplement mismatch");
                    }
                    eanUpcControls++;
                } else if (id == 19) {
                    final ItfSubtype subtype = ItfSubtype.valueOf(control.getString("itfSubtype"));
                    checkItf(barcode, subtype, control.getString("text"));
                    checkNativeItf(nativeResult, subtype, expected);
                    itfCoverage.add(subtype);
                    row.put("javaItfMetadata", new JSONObject().put("subtype", subtype.name()));
                    if (control.getString("file").equals("itf-iata-00123.gray")) {
                        checkIataBounds(scanner, handle, direct, width, height, stride, expected);
                        iataBounds = true;
                    }
                } else if (id == 20) {
                    final HanXinDetails details = (HanXinDetails) barcode.getDetails();
                    final JSONObject metadata = hanXinSnapshot(details);
                    final JSONObject truth = control.getJSONObject("han_xin_info");
                    final JSONObject nativeInfo = nativeResult.getJSONObject("han_xin_info");
                    for (final String key : new String[] {"version", "level", "mask", "gs1", "eci_controls"}) {
                        if (!sameJsonField(truth.get(key), metadata.get(key))
                                || !sameJsonField(truth.get(key), nativeInfo.get(key))) {
                            throw new AssertionError("C/Java Han Xin metadata mismatch: " + key);
                        }
                    }
                    final Optional<String> text = expectedText(control);
                    final int corrections = details.getCorrectedCodewords();
                    if (corrections != nativeInfo.getInt("corrected_codewords")
                            || truth.has("corrected_codewords") && corrections != truth.getInt("corrected_codewords")
                            || details.isTextAvailable() != text.isPresent()
                            || nativeInfo.getBoolean("has_text") != text.isPresent()
                            || !nativeResult.getString("textHex").equals(hex(text.orElse("").getBytes(StandardCharsets.UTF_8)))) {
                        throw new AssertionError("C/Java Han Xin exact text/count mismatch");
                    }
                    final List<Barcode> isolated = scanner.scanGray(direct, width, height, stride,
                            ScanOptions.builder().symbologies(HanXinOptions.defaults()).build()).getBarcodes();
                    if (!barcode.getText().equals(text) || isolated.size() != 1
                            || isolated.get(0).getSymbology() != Symbology.HAN_XIN
                            || !snapshot(barcode).equals(snapshot(isolated.get(0)))) {
                        throw new AssertionError("Java Han Xin text, payload or selection mismatch");
                    }
                    row.put("javaHanXinMetadata", metadata);
                }
                if (checkSubtypeControl(scanner, decoder, handle, direct, control, width, height, stride, expected)) {
                    familySubtypeControls++;
                    row.put("samePixelSubtypeControls", true);
                }
                final LocalizationResult located = scanner.findRegionsGray(
                        direct, width, height, stride);
                if (located.getRegions().isEmpty()) throw new AssertionError("Java localization empty");
                owned.add(decoded);
                snapshots.add(snapshot(barcode));
                row.put("javaPayloadHex", actual).put("javaLocalizationCount",
                        located.getRegions().size()).put("javaElapsedMs", decoded.getElapsedMs())
                        .put("javaPdfMetadata", pdfSnapshot(barcode));
                if (owned.size() == 1) {
                    ImageProxyControls.run(gray, width, height, stride);
                    report.put("adapterControls", true);
                }
                if (id == 11 && control.getString("role").equals("binary")) {
                    if (!expected.contains("00")) throw new AssertionError("DM binary role requires NUL");
                    binary = true;
                }
                if (id == 11 && binary && control.getString("role").equals("short")) {
                    if (expected.length() > 8) throw new AssertionError("short reuse must be <=4 bytes");
                    shortAfterBinary = true;
                }
                covered.add(id);
                results.put(row);
            }
        } finally {
            destroy(handle);
        }
        for (int i = 0; i < owned.size(); i++) {
            final Barcode barcode = owned.get(i).getBarcodes().get(0);
            final String actual = snapshot(barcode);
            if (!actual.equals(snapshots.get(i))) throw new AssertionError("owned result changed");
        }
        for (final Symbology format : Symbology.values()) {
            if (!covered.contains(format.getId())) throw new AssertionError("missing format " + format);
        }
        if (!shortAfterBinary) throw new AssertionError("missing binary-to-short reuse sequence");
        if (!aztecRoles.containsAll(Arrays.asList("compact", "full", "long-binary", "binary"))) {
            throw new AssertionError("missing explicit Aztec variant or binary witness");
        }
        if (!maxicodeModes.containsAll(Arrays.asList(2, 3, 4, 5, 6))) {
            throw new AssertionError("missing explicit MaxiCode mode witness");
        }
        if (!iataBounds || !itfCoverage.equals(EnumSet.allOf(ItfSubtype.class))) {
            throw new AssertionError("missing named IATA range control or ITF subtype");
        }
        if (familySubtypeControls != 3) throw new AssertionError("missing named QR, PDF417 or DataBar subtype control");
        report.put("results", results).put("javaFormats", covered.size()).put("nativeFormats", covered.size())
                .put("dataBarControls", dataBarControls)
                .put("dotCodeControls", dotCodeControls)
                .put("eanUpcControls", eanUpcControls)
                .put("itfSubtypes", itfCoverage.size()).put("iataBounds", iataBounds)
                .put("familySubtypeControls", familySubtypeControls)
                .put("ownedAfterClose", true);
    }

    private static ScanOptions retailOptions(final Set<Symbology> supported) {
        final EnumMap<Symbology, SymbologyOptions> selected = new EnumMap<>(Symbology.class);
        for (final Symbology family : supported) selected.put(family, SymbologyOptions.defaultsFor(family));
        final EanUpcOptions retail = (EanUpcOptions) selected.get(Symbology.EAN_UPC);
        final ItfOptions itf = (ItfOptions) selected.get(Symbology.ITF);
        final QrOptions qr = (QrOptions) selected.get(Symbology.QR_CODE);
        final Pdf417Options pdf = (Pdf417Options) selected.get(Symbology.PDF417);
        final DataBarOptions dataBar = (DataBarOptions) selected.get(Symbology.GS1_DATABAR);
        if (retail.getSubtypes().isPresent() || retail.getSupplement() != SupplementPolicy.IGNORE
                || itf.getSubtypes().isPresent() || itf.getMinLength().isPresent() || itf.getMaxLength().isPresent()
                || qr.getSubtypes().isPresent() || pdf.getSubtypes().isPresent() || dataBar.getSubtypes().isPresent()) {
            throw new AssertionError("Java default family settings mismatch");
        }
        selected.put(Symbology.EAN_UPC, EanUpcOptions.builder().supplement(SupplementPolicy.READ_IF_FOUND).build());
        return ScanOptions.builder().symbologies(selected.values().toArray(new SymbologyOptions[selected.size()])).build();
    }

    /** Retain a long result while shorter Aztec and linear records reuse the same owners. */
    private static List<JSONObject> reuseOrder(final JSONArray controls) throws JSONException {
        final List<JSONObject> result = new ArrayList<>(controls.length());
        final List<String> tailNames = Arrays.asList("aztec-full-binary.gray", "aztec-binary.gray", "ean-independent.gray");
        final List<Optional<JSONObject>> tail = new ArrayList<>(
                Collections.nCopies(tailNames.size(), Optional.empty()));
        for (int i = 0; i < controls.length(); i++) {
            final JSONObject control = controls.getJSONObject(i);
            final int position = tailNames.indexOf(control.getString("file"));
            if (position < 0) result.add(control);
            else tail.set(position, Optional.of(control));
        }
        for (final Optional<JSONObject> control : tail) {
            result.add(control.orElseThrow(() ->
                    new AssertionError("missing Aztec long/binary/other-family reuse sequence")));
        }
        return result;
    }

    private static Optional<String> expectedText(final JSONObject control) throws JSONException {
        return control.isNull("text") ? Optional.empty() : Optional.of(control.getString("text"));
    }

    private static void checkItf(final Barcode barcode, final ItfSubtype subtype, final String text) {
        final ItfDetails itf = (ItfDetails) barcode.getDetails();
        if (barcode.getSymbology() != Symbology.ITF || !barcode.getText().equals(Optional.of(text))
                || itf.getSubtype() != subtype || !physical(itf.getVotes(), itf.getScanlines())) {
            throw new AssertionError("JNI ITF subtype, digits or evidence mismatch");
        }
    }

    private static void checkNativeItf(final JSONObject result, final ItfSubtype subtype,
            final String hex) throws JSONException {
        if (result.getInt("count") != 1 || result.getInt("symbology") != 19
                || !result.getString("payloadHex").equals(hex)
                || !result.getJSONObject("itf_info").getString("subtype").equals(subtype.name())
                || !physical(result.getInt("votes"), result.getInt("scanlines"))) {
            throw new AssertionError("C ITF subtype, digits or evidence mismatch");
        }
    }

    private static boolean physical(final int votes, final int scanlines) {
        return votes >= 2 && votes <= scanlines && scanlines <= 21;
    }

    private static void checkIataBounds(final Scanner scanner, final long handle, final ByteBuffer pixels,
            final int width, final int height, final int stride, final String expected) throws JSONException {
        final ItfSubtype subtype = ItfSubtype.IATA_2_OF_5;
        for (final int maximum : new int[] {5, 4, 0, -1}) {
            final int minimum = maximum == 5 ? 5 : 0;
            final JSONObject c = new JSONObject(nativeScan(handle, pixels, width, height, stride,
                    ITF_ONLY, 0, 2, minimum, maximum, false));
            final ItfOptions.Builder itf = ItfOptions.builder().subtypes(subtype);
            if (minimum != 0) itf.minLength(minimum);
            if (maximum >= 0) itf.maxLength(maximum);
            final ScanOptions options = ScanOptions.builder().maxRegions(32).symbologies(itf.build()).build();
            final List<Barcode> java = scanner.scanGray(pixels, width, height, stride, options).getBarcodes();
            if (maximum == 5 || maximum == -1) {
                checkNativeItf(c, subtype, expected);
                if (java.size() != 1) throw new AssertionError("JNI IATA multiplicity");
                checkItf(java.get(0), subtype, "00123");
            } else if (c.getInt("count") != 0 || !java.isEmpty()) {
                throw new AssertionError("IATA outside requested range");
            }
        }
        final JSONObject geometry = new JSONObject(nativeScan(handle, pixels, width, height, stride,
                ITF_ONLY, 0, 2, 0, 0, true));
        if (geometry.getInt("count") == 0
                || !new JSONObject(nativeScan(handle, pixels, width, height, stride, 0, 0, 7, 5, 4, false))
                        .getBoolean("invalidSelection")
                || !new JSONObject(nativeScan(handle, pixels, width, height, stride, 0x180, 0, 7, 0, -1, false))
                        .getBoolean("invalidMask")) {
            throw new AssertionError("C ITF decode-only bounds, retired IDs or validation regressed");
        }
    }

    private static JSONObject qrSnapshot(final QRDetails qr) throws JSONException {
        return new JSONObject().put("qr_subtype", qr.getSubtype().name()).put("qr_version", qr.getVersion())
                .put("qr_error", qr.getErrorCorrection()).put("qr_mask", qr.getMask());
    }

    private static JSONObject checkQrOrPdf(final JSONObject control, final Barcode javaBarcode,
            final JSONObject nativeResult) throws JSONException {
        final JSONObject metadata;
        final String[] fields;
        if (control.getInt("symbology") == 10) {
            metadata = qrSnapshot((QRDetails) javaBarcode.getDetails());
            fields = QR_FIELDS;
        } else {
            final Pdf417Details pdf = (Pdf417Details) javaBarcode.getDetails();
            metadata = new JSONObject().put("pdf417_subtype", pdf.getSubtype().name())
                    .put("variant", pdf.getVariant().name().toLowerCase(Locale.ROOT))
                    .put("rows", pdf.getRows()).put("columns", pdf.getColumns());
            fields = PDF_FIELDS;
            final Optional<String> text = expectedText(control);
            if (pdf.isTextAvailable() != text.isPresent() || nativeResult.getBoolean("hasText") != text.isPresent()
                    || !nativeResult.getString("textHex").equals(hex(text.orElse("").getBytes(StandardCharsets.UTF_8)))) {
                throw new AssertionError("C/Java PDF417 text availability or bytes differ");
            }
        }
        if (!javaBarcode.getText().equals(expectedText(control))) {
            throw new AssertionError("Java QR/PDF417 presentation mismatch");
        }
        for (final String field : fields) {
            if (!control.get(field).equals(metadata.get(field)) || !control.get(field).equals(nativeResult.get(field))) {
                throw new AssertionError("C/Java physical metadata mismatch: " + control.getString("file") + " " + field);
            }
        }
        return metadata;
    }

    private static boolean checkSubtypeControl(final Scanner scanner, final RegionDecoder decoder,
            final long handle, final ByteBuffer pixels, final JSONObject control, final int width,
            final int height, final int stride, final String expected) throws JSONException {
        final Symbology family;
        switch (control.getString("file")) {
            case "qr-micro-m1-12345.gray":
                if (!control.getString("text").equals("12345") || !control.getString("qr_subtype").equals("MICRO_QR")
                        || control.getInt("qr_version") != 1 || control.getInt("qr_mask") != 0
                        || !control.getString("qr_error").equals("DETECTION_ONLY")) {
                    throw new AssertionError("wrong Micro QR M1 fixture truth");
                }
                family = Symbology.QR_CODE;
                break;
            case "pdf417-compact-barry-417.gray":
                if (!control.getString("text").equals("BARRY-417") || !control.getString("variant").equals("compact")
                        || !control.getString("pdf417_subtype").equals("STANDARD")
                        || control.getInt("rows") != 6 || control.getInt("columns") != 5) {
                    throw new AssertionError("wrong Compact PDF417 fixture truth");
                }
                family = Symbology.PDF417;
                break;
            case "databar-omnidirectional-standalone.gray":
                final JSONObject data = control.getJSONObject("data_bar_info");
                if (!control.getString("text").equals("0113112345678906")
                        || !data.getString("layout").equals("OMNIDIRECTIONAL_OR_TRUNCATED")
                        || !data.getString("linkage").equals("STANDALONE")) {
                    throw new AssertionError("wrong Omnidirectional DataBar fixture truth");
                }
                family = Symbology.GS1_DATABAR;
                break;
            default: return false;
        }
        if (control.getInt("symbology") != family.getId()) throw new AssertionError("wrong named subtype family");
        final JSONArray corners = control.getJSONArray("decode_corners").getJSONArray(0);
        if (corners.length() != 8) throw new AssertionError("wrong supplied subtype geometry");
        final double[] quad = new double[8];
        for (int i = 0; i < quad.length; i++) quad[i] = corners.getDouble(i);
        final Region readable = Region.fromCorners(quad, width, height);
        final List<Region> regions = Collections.singletonList(readable);
        for (int selectionCase = 0; selectionCase < 3; selectionCase++) {
            final boolean selected = selectionCase == 0;
            final boolean empty = selectionCase == 2;
            final SymbologyOptions options;
            switch (family) {
                case QR_CODE:
                    final QrOptions.Builder qr = QrOptions.builder();
                    options = (empty ? qr.subtypes() : qr.subtypes(selected ? QrSubtype.MICRO_QR : QrSubtype.MODEL_2))
                            .build();
                    break;
                case PDF417:
                    final Pdf417Options.Builder pdf = Pdf417Options.builder();
                    options = (empty ? pdf.subtypes()
                            : pdf.subtypes(selected ? Pdf417Subtype.STANDARD : Pdf417Subtype.MICROPDF417)).build();
                    break;
                case GS1_DATABAR:
                    final DataBarOptions.Builder dataBar = DataBarOptions.builder();
                    options = (empty ? dataBar.subtypes()
                            : dataBar.subtypes(selected ? DataBarSubtype.OMNIDIRECTIONAL : DataBarSubtype.LIMITED)).build();
                    break;
                default: throw new AssertionError("unexpected subtype family: " + family);
            }
            final SymbologySelection request = SymbologySelection.builder().symbologies(options).build();
            final DecodingResult scan = scanner.scanGray(pixels, width, height, stride,
                    ScanOptions.builder().maxRegions(32).symbologies(request).build());
            final LocalizationResult locate = scanner.findRegionsGray(pixels, width, height, stride,
                    LocalizationOptions.builder().maxRegions(32).symbologies(request).build());
            final DecodingResult decode = decoder.decodeRegionsGray(pixels, width, height, stride, regions,
                    DecodeOptions.builder().symbologies(request).build());
            final int count = selected ? 1 : 0;
            if (!scan.isComplete() || !locate.isComplete() || !decode.isComplete() || decode.getLocalizationMs() != 0
                    || scan.getBarcodes().size() != count || locate.getRegions().size() != count
                    || decode.getBarcodes().size() != count) {
                throw new AssertionError("Java same-pixel subtype selection mismatch: " + family + " case " + selectionCase);
            }
            if (selected && family == Symbology.PDF417) {
                final Region unread = Region.fromCorners(new double[] {-8, -8, -8, -4, -4, -4, -4, -8},
                        width, height);
                final DecodingResult mixed = decoder.decodeRegionsGray(pixels, width, height, stride,
                        Arrays.asList(unread, readable), DecodeOptions.builder().symbologies(request).build());
                if (!mixed.isComplete() || mixed.getLocalizationMs() != 0 || mixed.getBarcodes().size() != 1
                        || !hex(payload(mixed.getBarcodes().get(0))).equals(expected)) {
                    throw new AssertionError("Supplied PDF417 read lost after an unread proposal");
                }
            }
            // Keep C's wire controls independent of Java option compilation.
            final int familyMask = 1 << (family.getId() - 1);
            final int qrMask = family != Symbology.QR_CODE ? 7 : empty ? 0 : selected ? 4 : 2;
            final int pdfMask = family != Symbology.PDF417 ? 3 : empty ? 0 : selected ? 1 : 2;
            final int dataBarMask = family != Symbology.GS1_DATABAR ? 127 : empty ? 0 : selected ? 1 : 16;
            for (int operation = 0; operation < 3; operation++) {
                final JSONObject c = new JSONObject(nativeProcess(handle, pixels, width, height, stride,
                        familyMask, 0, 7, 0, -1, qrMask, pdfMask, dataBarMask,
                        operation == 1, operation == 2 ? quad : null));
                if (!c.getBoolean("complete") || c.getInt("count") != count || empty && c.getInt("participants") != 0) {
                    throw new AssertionError("C same-pixel subtype selection mismatch: " + family + " case " + selectionCase);
                }
                if (!selected || operation == 1) continue;
                final Barcode b = (operation == 0 ? scan : decode).getBarcodes().get(0);
                if (b.getSymbology() != family || c.getInt("symbology") != family.getId()
                        || !hex(payload(b)).equals(expected) || !c.getString("payloadHex").equals(expected)) {
                    throw new AssertionError("C/Java selected subtype payload or family mismatch");
                }
                if (family == Symbology.GS1_DATABAR) {
                    final JSONObject truth = control.getJSONObject("data_bar_info");
                    checkDataBar(truth, dataBarSnapshot((DataBarDetails) b.getDetails()));
                    checkDataBar(truth, c.getJSONObject("data_bar_info"));
                } else {
                    checkQrOrPdf(control, b, c);
                }
            }
        }
        for (int operation = 0; operation < 3; operation++) {
            final JSONObject retired = new JSONObject(nativeProcess(handle, pixels, width, height, stride,
                    0x1000, 0, 7, 0, -1, 7, 3, 127, operation == 1, operation == 2 ? quad : null));
            if (!retired.getBoolean("invalidMask")) throw new AssertionError("C accepted retired MicroPDF417 ID");
        }
        return true;
    }

    private static void checkAztecWitness(final JSONObject control, final String payload) throws JSONException {
        final String role = control.getString("role");
        final boolean compact = control.getBoolean("compact");
        if (role.equals("binary") && (!compact || !payload.equals("00ff4100") || !control.isNull("text"))
                || role.equals("long-binary") && (compact || payload.length() != 1536 || !control.isNull("text"))
                || (role.equals("compact") || role.equals("full"))
                    && (compact != role.equals("compact") || !control.getString("text").equals("BARRY42"))) {
            throw new AssertionError("invalid independent Aztec witness: " + role);
        }
    }

    private static String aztecSnapshot(final Barcode barcode) {
        if (!(barcode.getDetails() instanceof AztecDetails)) return "";
        final AztecDetails a = (AztecDetails) barcode.getDetails();
        final StringBuilder out = new StringBuilder().append(a.isTextAvailable()).append('/')
                .append(a.isCompact()).append('/').append(a.getLayers()).append('/')
                .append(a.getDataCodewords()).append('/').append(a.getCorrectedCodewords()).append('/')
                .append(a.getModeCorrectedCodewords()).append('/').append(a.isGs1()).append('/')
                .append(a.isReaderInitialization()).append('/').append(a.getSequenceIndex().orElse(-1))
                .append('/').append(a.getSequenceCount().orElse(0)).append('/')
                .append(hex(a.getSequenceIdBytes().orElse(EMPTY_BYTES)));
        for (final AztecDetails.EciControl eci : a.getEciControls()) {
            out.append('|').append(eci.getOffset()).append('/').append(eci.getAssignment());
        }
        return out.toString();
    }

    private static String snapshot(final Barcode barcode) throws JSONException {
        final String maxiCode = barcode.getDetails() instanceof MaxiCodeDetails
                ? maxiCodeSnapshot((MaxiCodeDetails) barcode.getDetails()).toString() : "null";
        final String dataBar;
        if (barcode.getDetails() instanceof DataBarDetails) {
            final DataBarDetails details = (DataBarDetails) barcode.getDetails();
            dataBar = dataBarSnapshot(details).toString() + "@" + details.getVotes() + "/" + details.getScanlines();
        } else dataBar = "null";
        final String dotCode = barcode.getDetails() instanceof DotCodeDetails
                ? dotCodeSnapshot((DotCodeDetails) barcode.getDetails()).toString() : "null";
        final String retail;
        if (barcode.getDetails() instanceof EanUpcDetails) {
            final EanUpcDetails info = (EanUpcDetails) barcode.getDetails();
            retail = info.getSubtype().name() + "/" + info.getSupplement().orElse("");
        } else retail = "null";
        final String itf;
        if (barcode.getDetails() instanceof ItfDetails) {
            final ItfDetails info = (ItfDetails) barcode.getDetails();
            itf = info.getSubtype().name() + "/" + info.getVotes() + "/" + info.getScanlines();
        } else itf = "null";
        final String qr = barcode.getDetails() instanceof QRDetails
                ? qrSnapshot((QRDetails) barcode.getDetails()).toString() : "null";
        final String hanXin = barcode.getDetails() instanceof HanXinDetails
                ? hanXinSnapshot((HanXinDetails) barcode.getDetails()).toString() : "null";
        return hex(payload(barcode)) + "|" + pdfSnapshot(barcode) + "|" + aztecSnapshot(barcode)
                + "|" + qr + "|" + maxiCode + "|" + dataBar + "|" + dotCode + "|" + hanXin
                + "|" + retail + "|" + itf + "|" + barcode.getText();
    }

    private static JSONObject hanXinSnapshot(final HanXinDetails details) throws JSONException {
        final JSONArray controls = new JSONArray();
        for (final HanXinDetails.EciControl control : details.getEciControls()) {
            controls.put(new JSONObject().put("offset", control.getByteOffset())
                    .put("assignment", control.getAssignment()));
        }
        return new JSONObject().put("version", details.getVersion()).put("level", details.getLevel())
                .put("mask", details.getMask()).put("corrected_codewords", details.getCorrectedCodewords())
                .put("gs1", details.isGs1()).put("eci_controls", controls)
                .put("has_text", details.isTextAvailable());
    }

    private static JSONObject dotCodeSnapshot(final DotCodeDetails dot) throws JSONException {
        final JSONArray controls = new JSONArray();
        for (final AztecDetails.EciControl control : dot.getEciControls()) {
            controls.put(new JSONArray().put(control.getOffset()).put(control.getAssignment()));
        }
        return new JSONObject().put("rows", dot.getRows()).put("columns", dot.getColumns())
                .put("mask", dot.getMask()).put("corrected_codewords", dot.getCorrectedCodewords())
                .put("gs1", dot.isGs1()).put("reader_programming", dot.isReaderProgramming())
                .put("macro_format", dot.getMacroFormat().map((final String value) -> (Object) value).orElse(JSONObject.NULL))
                .put("sequence_index", dot.getSequenceIndex().isPresent() ? dot.getSequenceIndex().getAsInt() : JSONObject.NULL)
                .put("sequence_count", dot.getSequenceCount().isPresent() ? dot.getSequenceCount().getAsInt() : JSONObject.NULL)
                .put("eci_controls", controls).put("has_text", dot.isTextAvailable());
    }

    private static void checkDotCode(final JSONObject control, final JSONObject javaInfo,
            final JSONObject nativeResult) throws JSONException {
        final JSONObject nativeInfo = nativeResult.getJSONObject("dotcode_info");
        final JSONObject expected = control.getJSONObject("dotcode_info");
        for (final String key : Arrays.asList("rows", "columns", "mask", "gs1", "reader_programming",
                "macro_format", "sequence_index", "sequence_count", "eci_controls")) {
            if (!sameJsonField(expected.get(key), javaInfo.get(key))
                    || !sameJsonField(expected.get(key), nativeInfo.get(key))) {
                throw new AssertionError("DotCode metadata mismatch: " + key);
            }
        }
        final Optional<String> text = expectedText(control);
        final int corrections = javaInfo.getInt("corrected_codewords");
        if (corrections != nativeInfo.getInt("corrected_codewords")
                || control.has("corrected_codewords") && corrections != control.getInt("corrected_codewords")
                || javaInfo.getBoolean("has_text") != text.isPresent()
                || nativeInfo.getBoolean("has_text") != text.isPresent()
                || nativeResult.getInt("votes") != 1 || nativeResult.getInt("scanlines") != 0
                || !nativeResult.getString("textHex").equals(hex(text.orElse("").getBytes(StandardCharsets.UTF_8)))) {
            throw new AssertionError("DotCode exact text/count mismatch: " + control.getString("file"));
        }
    }

    private static JSONObject dataBarSnapshot(final DataBarDetails data) throws JSONException {
        final JSONArray packets = new JSONArray();
        for (final DataBarDetails.Packet packet : data.getExtraPackets()) {
            packets.put(new JSONObject().put("identifier", packet.getIdentifier())
                    .put("bytes_hex", hex(packet.getBytes())));
        }
        final OptionalInt offset = data.getSecondaryOffset();
        return new JSONObject().put("layout", data.getLayout().name()).put("data_rows", data.getDataRows())
                .put("linkage", data.getLinkage().name()).put("primary_length", data.getPrimaryLength())
                .put("secondary_offset", offset.isPresent() ? offset.getAsInt() : JSONObject.NULL)
                .put("extra_packets", packets);
    }

    private static void checkDataBar(final JSONObject truth, final JSONObject actual) throws JSONException {
        for (final String key : Arrays.asList("layout", "data_rows", "linkage", "primary_length", "secondary_offset")) {
            if (!sameJsonField(truth.get(key), actual.get(key))) {
                throw new AssertionError("GS1 DataBar control mismatch: " + key);
            }
        }
        final JSONArray expected = truth.getJSONArray("extra_packets");
        final JSONArray packets = actual.getJSONArray("extra_packets");
        if (expected.length() != packets.length()) throw new AssertionError("GS1 DataBar packet count mismatch");
        for (int i = 0; i < expected.length(); i++) {
            for (final String key : Arrays.asList("identifier", "bytes_hex")) {
                if (!expected.getJSONObject(i).getString(key).equals(packets.getJSONObject(i).getString(key))) {
                    throw new AssertionError("GS1 DataBar packet mismatch at " + i + ": " + key);
                }
            }
        }
    }

    private static JSONObject maxiCodeSnapshot(final MaxiCodeDetails m) throws JSONException {
        final JSONArray eci = new JSONArray();
        for (final MaxiCodeDetails.EciControl control : m.getEciControls()) {
            eci.put(new JSONArray().put(control.getOffset()).put(control.getAssignment()));
        }
        return new JSONObject().put("mode", m.getMode()).put("has_text", m.isTextAvailable())
                .put("postal_code", jsonNullable(m.getPostalCode()))
                .put("country_code", jsonNullable(m.getCountryCode()))
                .put("service_class", jsonNullable(m.getServiceClass()))
                .put("primary_corrected_codewords", m.getPrimaryCorrectedCodewords())
                .put("secondary_corrected_codewords", m.getSecondaryCorrectedCodewords())
                .put("sequence_index", m.getSequenceIndex().orElse(-1))
                .put("sequence_count", m.getSequenceCount().orElse(0))
                .put("eci_controls", eci);
    }

    private static Object jsonNullable(final Optional<String> field) {
        return field.isPresent() ? field.get() : JSONObject.NULL;
    }

    private static void checkMaxiCode(final JSONObject control, final JSONObject javaInfo,
            final JSONObject nativeInfo) throws JSONException {
        for (final String key : Arrays.asList("mode", "postal_code", "country_code", "service_class",
                "sequence_index", "sequence_count", "eci_controls")) {
            if (!sameJsonField(javaInfo.get(key), control.get(key))) {
                throw new AssertionError("MaxiCode control mismatch: " + key);
            }
        }
        for (final String key : Arrays.asList("primary_corrected_codewords", "secondary_corrected_codewords")) {
            if (control.has(key) && !sameJsonField(javaInfo.get(key), control.get(key))) {
                throw new AssertionError("MaxiCode control mismatch: " + key);
            }
        }
        for (final java.util.Iterator<String> keys = javaInfo.keys(); keys.hasNext();) {
            final String key = keys.next();
            if (!sameJsonField(javaInfo.get(key), nativeInfo.get(key))) {
                throw new AssertionError("C/Java MaxiCode mismatch: " + key);
            }
        }
        if (javaInfo.getBoolean("has_text") != !control.isNull("text")) {
            throw new AssertionError("MaxiCode control text availability mismatch");
        }
    }

    private static boolean sameJsonField(final Object expected, final Object actual) {
        if (expected instanceof JSONArray)
            return actual instanceof JSONArray && expected.toString().equals(actual.toString());
        return expected.equals(actual);
    }

    /**
     * Returns exact typed bytes or the text encoding for families without an exact-byte API.
     *
     * @param barcode independent barcode snapshot
     * @return payload bytes, without claiming original QR segment reconstruction
     */
    static byte[] payload(final Barcode barcode) {
        if (barcode.getDetails() instanceof ExactPayloadDetails) {
            return ((ExactPayloadDetails) barcode.getDetails()).getPayloadBytes();
        }
        return barcode.getText().orElseThrow(() -> new AssertionError("missing text payload"))
                .getBytes(StandardCharsets.UTF_8);
    }

    /**
     * Serializes all PDF metadata for retained-snapshot comparisons.
     *
     * @param barcode independent barcode snapshot
     * @return metadata or an empty string for other families
     */
    static String pdfSnapshot(final Barcode barcode) {
        if (!(barcode.getDetails() instanceof Pdf417Details)) return "";
        final Pdf417Details pdf = (Pdf417Details) barcode.getDetails();
        final StringBuilder out = new StringBuilder().append(pdf.isTextAvailable()).append('/')
                .append(pdf.getSubtype()).append('/').append(pdf.getVariant()).append('/').append(pdf.getRows()).append('/')
                .append(pdf.getColumns()).append('/').append(pdf.getErrorCorrectionLevel().orElse(-1))
                .append('/').append(pdf.getErrorCorrectionCodewords()).append('/')
                .append(pdf.getCorrectedCodewords()).append('/').append(pdf.getEci().orElse(-1)).append('/')
                .append(pdf.isReaderInitialization());
        for (final Pdf417Details.EciControl eci : pdf.getEciControls()) {
            out.append('|').append(eci.getOffset()).append('/').append(eci.getControl()).append('/')
                    .append(eci.getAssignment());
        }
        final Optional<Pdf417Details.MacroDetails> macroDetails = pdf.getMacroDetails();
        if (macroDetails.isPresent()) {
            final Pdf417Details.MacroDetails macro = macroDetails.get();
            out.append('|').append(macro.getSegmentIndex()).append('/').append(macro.getFileId())
                    .append('/').append(macro.isLastSegment()).append('/')
                    .append(Arrays.toString(macro.getOptionalFields()));
        }
        return out.toString();
    }

    private byte[] asset(final String name) throws IOException {
        return read(getAssets().open(name));
    }

    private static byte[] read(final InputStream stream) throws IOException {
        try (final InputStream input = stream;
                final ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            final byte[] block = new byte[8192];
            int count;
            while ((count = input.read(block)) != -1) output.write(block, 0, count);
            return output.toByteArray();
        }
    }

    private static String hex(final byte[] data) {
        final char[] result = new char[data.length * 2];
        final String digits = "0123456789abcdef";
        for (int i = 0; i < data.length; i++) {
            final int value = data[i] & 255;
            result[2 * i] = digits.charAt(value >>> 4);
            result[2 * i + 1] = digits.charAt(value & 15);
        }
        return new String(result);
    }
}
