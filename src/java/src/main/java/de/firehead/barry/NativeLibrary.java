// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT
package de.firehead.barry;

import de.firehead.barry.internal.NativeBridge;
import de.firehead.barry.internal.NativeFiles;
import de.firehead.barry.internal.NativePlatform;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HashSet;
import java.util.Optional;
import java.util.Properties;
import java.util.Set;

/**
 * Loads only this distribution's authenticated process-compatible native library.
 *
 * <p>Schema2 metadata describes either the complete eight-platform JAR or both ABIs of
 * one operating system. Selection must belong to that scope before any file is extracted
 * or mapped. Size/hash checks bind bytes to the selected ABI; metadata is consistency
 * evidence, not a publisher signature or an arbitrary-code sandbox.
 *
 * <p>Initialization is synchronized per defining classloader; a failed native load
 * is terminal and never triggers a path search, download or alternate decoder.
 */
public final class NativeLibrary {
    private static final String MANIFEST = "META-INF/barry/native.properties";
    private static boolean loaded;
    private static Optional<UnsatisfiedLinkError> failure = Optional.empty();
    private static Optional<File> androidDirectory = Optional.empty();
    private NativeLibrary() {}

    /**
     * Supplies an existing application-private mode 0700 Android extraction directory.
     *
     * <p>Pass a canonical {@code Context.getCodeCacheDir()} subdirectory, not shared or external
     * storage. Prefer {@link #loadPackaged(File)} where available. Private loading uses a
     * fresh verified copy per defining loader and holds its lease until process exit.
     * Later private loads can remove identifiable abandoned copies. Never modify the
     * directory while any app process is running. Stop all processes before manually
     * clearing legacy, unmarked cache entries.
     *
     * <p>Desktop JVMs automatically use a private temporary extraction directory.
     *
     * @param privateDirectory existing canonical executable directory private to the application
     * @throws NullPointerException if {@code privateDirectory} is null
     * @throws IllegalStateException on desktop or after native loading has begun
     * @throws UnsatisfiedLinkError if private-file validation fails
     */
    public static synchronized void initialize(final File privateDirectory) {
        if (privateDirectory == null) throw new NullPointerException("privateDirectory");
        final NativePlatform platform = NativePlatform.current();
        if (!platform.isAndroid()) throw new IllegalStateException("NativeLibrary.initialize is Android-only");
        if (loaded || failure.isPresent()) throw new IllegalStateException("Initialize Barry before constructing a native owner");
        try {
            final NativeFiles files = NativeFiles.forPlatform(true);
            files.validateParent(privateDirectory, true);
            if (androidDirectory.isPresent() && !androidDirectory.get().equals(privateDirectory))
                throw new IllegalStateException("Barry already has a different Android extraction directory");
            androidDirectory = Optional.of(privateDirectory);
        } catch (final IOException | SecurityException e) {
            throw error(Optional.of(platform), "invalid Android private directory", e);
        }
    }

    /**
     * Loads an extracted Android APK library instead of extracting a bundled resource.
     *
     * <p>The AAR's native bytes must remain unchanged. The canonical absolute path normally
     * comes from {@code ApplicationInfo.nativeLibraryDir}. Enable extracted JNI packaging;
     * {@code classes.jar} intentionally contains no native copies. Both supported Android ABIs
     * use selected-scope membership and exact size/SHA-256 checks before loading.
     *
     * <p>This method never searches {@code java.library.path} or falls back to extraction.
     *
     * @param library canonical absolute libbarry.so in the extracted native directory
     * @throws NullPointerException if {@code library} is null
     * @throws IllegalStateException when invoked by a non-Android process
     * @throws UnsatisfiedLinkError on invalid metadata, bytes, permissions or ABI/JNI identity
     */
    public static synchronized void loadPackaged(final File library) {
        if (library == null) throw new NullPointerException("library");
        final NativePlatform platform = NativePlatform.current();
        if (!platform.isAndroid()) throw new IllegalStateException("NativeLibrary.loadPackaged is Android-only");
        if (failure.isPresent()) throw failure.get();
        if (loaded) return;
        try {
            final Properties manifest = manifest();
            requirePlatform(platform, manifest.getProperty("platforms"));
            final NativeFiles files = NativeFiles.forPlatform(true);
            files.validatePackaged(library);
            if (!library.getName().equals(platform.fileName())) throw new IOException("Expected " + platform.fileName());
            try (final InputStream input = new FileInputStream(library)) {
                verify(input, Optional.empty(), manifest, platform);
            }
            loadAbsolute(library);
        } catch (final IOException | RuntimeException | LinkageError e) {
            final UnsatisfiedLinkError loadFailure = error(
                    Optional.of(platform), "packaged Android native load failed", e);
            failure = Optional.of(loadFailure);
            throw loadFailure;
        }
    }

    /**
     * Loads once per defining classloader, extracting only its selected resource.
     *
     * <p>Desktop uses a fresh private temporary directory. Android requires
     * {@link #initialize(File)} or {@link #loadPackaged(File)} first. Close owners independently:
     * neither owner closure nor bundle stop unloads native code or clears cached failures.
     * A complete native upgrade requires a process restart.
     *
     * @throws UnsatisfiedLinkError on unsupported platforms, invalid scope/resources,
     * permissions, OS dependencies or incompatible ABI16/JNI12/options6
     */
    public static synchronized void load() {
        if (failure.isPresent()) throw failure.get();
        if (loaded) return;
        Optional<File> directory = Optional.empty();
        Optional<File> partial = Optional.empty();
        Optional<File> library = Optional.empty();
        boolean mapped = false;
        Optional<NativePlatform> selectedPlatform = Optional.empty();
        try {
            final Properties manifest = manifest();
            final String scope = manifest.getProperty("platforms");
            final NativePlatform platform;
            try { platform = NativePlatform.current(); }
            catch (final UnsatisfiedLinkError e) { throw unsupported(e.getMessage(), scope, Optional.of(e)); }
            selectedPlatform = Optional.of(platform);
            requirePlatform(platform, scope);
            final String resource = "META-INF/barry/native/" + platform.key() + "/" + platform.fileName();
            final NativeFiles files;
            final File stagedLibrary;
            final File publishedLibrary;
            try (final InputStream input = NativeLibrary.class.getClassLoader().getResourceAsStream(resource)) {
                if (input == null) throw unsupported(platform.key() + " (missing " + resource + ")", scope, Optional.empty());
                files = NativeFiles.forPlatform(platform.isAndroid());
                final File parent;
                if (platform.isAndroid()) {
                    parent = androidDirectory.orElseThrow(() -> new IOException(
                            "Call NativeLibrary.initialize with an application-private executable directory, or loadPackaged with the APK native-library path, before constructing an owner"));
                } else {
                    parent = new File(System.getProperty("java.io.tmpdir")).getAbsoluteFile();
                }
                files.validateParent(parent, platform.isAndroid());
                final File extractionDirectory = files.createDirectory(
                        platform.isAndroid() ? parent : parent.getCanonicalFile());
                stagedLibrary = new File(extractionDirectory, platform.fileName() + ".part");
                publishedLibrary = new File(extractionDirectory, platform.fileName());
                // Private Android copies, even failed stages, are only collected under lease.
                if (!platform.isAndroid()) {
                    directory = Optional.of(extractionDirectory);
                    partial = Optional.of(stagedLibrary);
                    library = Optional.of(publishedLibrary);
                }
                try (final OutputStream output = files.createFile(stagedLibrary)) {
                    verify(input, Optional.of(output), manifest, platform);
                }
            }
            files.seal(stagedLibrary);
            files.move(stagedLibrary, publishedLibrary);
            if (platform.isAndroid()) {
                loadAbsolute(publishedLibrary);
                return;
            }
            final Optional<File> ownedDirectory = directory;
            final Optional<File> ownedPartial = partial;
            final Optional<File> ownedLibrary = library;
            // Only three exact paths created here, never a recursive tree or shared cache.
            final Thread cleanup = new Thread(new Runnable() {
                /** {@inheritDoc} */
                @Override public void run() { cleanup(ownedDirectory, ownedPartial, ownedLibrary); }
            }, "barry-native-cleanup");
            System.load(publishedLibrary.getAbsolutePath());
            mapped = true;
            Runtime.getRuntime().addShutdownHook(cleanup);
            checkVersions(NativeBridge.abiVersion(), NativeBridge.bridgeVersion());
            checkOptionsVersion(NativeBridge.optionsContractVersion());
            FacadeSupport.supported(NativeBridge.supportedSymbologyMask());
            loaded = true;
        } catch (final IOException | RuntimeException | LinkageError e) {
            // A version failure must never remove a library already mapped into this VM.
            if (!mapped) cleanup(directory, partial, library);
            final UnsatisfiedLinkError loadFailure = error(selectedPlatform, "bundled native extraction/load failed", e);
            failure = Optional.of(loadFailure);
            throw loadFailure;
        }
    }

    /**
     * Maps authenticated canonical bytes and negotiates native contracts.
     *
     * @param library already validated absolute library path
     * @throws UnsatisfiedLinkError if loading or version negotiation fails
     */
    private static void loadAbsolute(final File library) {
        System.load(library.getAbsolutePath());
        checkVersions(NativeBridge.abiVersion(), NativeBridge.bridgeVersion());
        checkOptionsVersion(NativeBridge.optionsContractVersion());
        FacadeSupport.supported(NativeBridge.supportedSymbologyMask());
        loaded = true;
    }

    static void checkVersions(final int abi, final int jni) {
        if (abi != 16 || jni != 12)
            throw new UnsatisfiedLinkError("Barry native identity mismatch: expected ABI16/JNI12, got ABI"
                    + abi + "/JNI" + jni + "; replace the complete JAR, not individual libraries");
    }

    static void checkOptionsVersion(final int options) {
        if (options != 6)
            throw new UnsatisfiedLinkError("Barry native options mismatch: expected options6, got options"
                    + options + "; replace the complete JAR, not individual libraries");
    }

    /**
     * Parses bounded metadata, rejecting partial, duplicate or extra inventories before mapping.
     *
     * @return validated metadata for the exact distribution scope
     * @throws IOException if metadata is missing, malformed or incompatible
     */
    private static Properties manifest() throws IOException {
        final Properties properties = new Properties() {
            /** {@inheritDoc} */
            @Override public synchronized Object put(final Object key, final Object value) {
                if (containsKey(key)) throw new IllegalArgumentException("Duplicate native manifest property: " + key);
                return super.put(key, value);
            }
        };
        try (final InputStream input = NativeLibrary.class.getClassLoader().getResourceAsStream(MANIFEST)) {
            if (input == null) throw new IOException("Missing " + MANIFEST + "; use the complete Barry runtime JAR");
            final ByteArrayOutputStream bytes = new ByteArrayOutputStream();
            final byte[] buffer = new byte[4096];
            int count;
            while ((count = input.read(buffer)) != -1) {
                if (bytes.size() + count > 65536) throw new IOException("Native manifest exceeds 64KiB");
                bytes.write(buffer, 0, count);
            }
            properties.load(new ByteArrayInputStream(bytes.toByteArray()));
        }
        if (!"2".equals(properties.getProperty("schema")) || !"16".equals(properties.getProperty("abi"))
                || !"12".equals(properties.getProperty("jni"))
                || !"6".equals(properties.getProperty("options_contract"))
                || !"1044080".equals(properties.getProperty("supported_symbologies")))
            throw new IOException("Native manifest must declare schema2/ABI16/JNI12/options6/capability1044080");
        if (!hex(properties.getProperty("source_identity"))) throw new IOException("Invalid native source identity");
        final Set<String> allowed = new HashSet<String>();
        java.util.Collections.addAll(allowed, "schema", "abi", "jni", "options_contract",
                "supported_symbologies", "source_identity", "platforms");
        final String declared = properties.getProperty("platforms");
        if (!NativePlatform.isDistributionScope(declared))
            throw new IOException("Native platforms must be the ordered full eight, desktop six or one OS pair");
        final String[] keys = declared.split(",");
        for (final String key : keys) {
            final String expected = key.startsWith("macos-") ? "libbarry.dylib" : key.startsWith("windows-") ? "barry.dll" : "libbarry.so";
            if (!expected.equals(properties.getProperty(key + ".file"))) throw new IOException("Invalid native filename for " + key);
            if (!hex(properties.getProperty(key + ".sha256"))) throw new IOException("Invalid native digest for " + key);
            size(properties, key);
            if (properties.getProperty(key + ".minimum") == null
                    || properties.getProperty(key + ".minimum").trim().isEmpty())
                throw new IOException("Missing native compatibility floor for " + key);
            for (final String suffix : new String[]{"file", "sha256", "size", "minimum"}) allowed.add(key + "." + suffix);
        }
        if (!allowed.equals(properties.stringPropertyNames())) throw new IOException("Unexpected native manifest properties");
        return properties;
    }

    private static void requirePlatform(final NativePlatform platform, final String scope) {
        // A validated scope consists only of complete fixed keys, none a substring of another.
        if (!scope.contains(platform.key())) throw unsupported(platform.key(), scope, Optional.empty());
    }

    private static UnsatisfiedLinkError unsupported(final String process, final String scope,
            final Optional<Throwable> cause) {
        final UnsatisfiedLinkError error = new UnsatisfiedLinkError(
                "Unsupported operating system or architecture for this Barry distribution: selected process "
                + process + "; available scope [" + scope + "]");
        if (cause.isPresent()) error.initCause(cause.get());
        return error;
    }

    private static long size(final Properties properties, final String key) throws IOException {
        final String value = properties.getProperty(key + ".size");
        try {
            if (value == null || !value.matches("[1-9][0-9]*")) throw new NumberFormatException();
            final long size = Long.parseLong(value);
            return size;
        } catch (final NumberFormatException e) { throw new IOException("Invalid native size for " + key, e); }
    }
    private static boolean hex(final String value) { return value != null && value.matches("[0-9a-f]{64}"); }

    /**
     * Streams into an optional exclusive destination without retaining the library in Java heap.
     *
     * <p>The expected size bounds writes. The selected ABI's digest rejects substitution of
     * another release member, including the other Android ABI.
     *
     * @param input source stream, closed by the caller
     * @param output destination stream, empty for verification only; closed by the caller
     * @param properties validated native metadata
     * @param platform selected process ABI
     * @throws IOException if reading, writing, size or digest validation fails
     */
    private static void verify(final InputStream input, final Optional<OutputStream> output,
            final Properties properties, final NativePlatform platform) throws IOException {
        final long expected = size(properties, platform.key());
        long count = 0;
        final MessageDigest digest;
        try { digest = MessageDigest.getInstance("SHA-256"); }
        catch (final NoSuchAlgorithmException e) { throw new AssertionError("Java runtime lacks required SHA-256", e); }
        final byte[] buffer = new byte[65536];
        int n;
        while ((n = input.read(buffer)) != -1) {
            if (n > expected - count) throw new IOException("Native resource exceeds manifest size for " + platform.key());
            count += n;
            digest.update(buffer, 0, n);
            if (output.isPresent()) output.get().write(buffer, 0, n);
        }
        if (count != expected) throw new IOException("Native resource size mismatch for " + platform.key());
        final StringBuilder hex = new StringBuilder(64);
        for (final byte b : digest.digest()) {
            hex.append(Character.forDigit((b >>> 4) & 15, 16));
            hex.append(Character.forDigit(b & 15, 16));
        }
        if (!hex.toString().equals(properties.getProperty(platform.key() + ".sha256")))
            throw new IOException("Native resource SHA-256 mismatch for " + platform.key());
    }

    private static void cleanup(final Optional<File> directory, final Optional<File> partial,
            final Optional<File> library) {
        // Windows may retain mapped files until process exit; deletion is best effort only.
        try { partial.ifPresent(File::delete); } catch (final SecurityException ignored) { }
        try { library.ifPresent(File::delete); } catch (final SecurityException ignored) { }
        try { directory.ifPresent(File::delete); } catch (final SecurityException ignored) { }
    }
    private static UnsatisfiedLinkError error(final Optional<NativePlatform> platform,
            final String operation, final Throwable cause) {
        final UnsatisfiedLinkError error = new UnsatisfiedLinkError("Barry"
                + (platform.isPresent() ? " " + platform.get().key() : "") + ": " + operation
                + ": " + cause.getMessage() + ". Use the complete matching release JAR and a private executable local directory; check OS/CPU/libc compatibility, system dependencies and JVM native-access policy. No alternate native or decoder is attempted.");
        error.initCause(cause);
        return error;
    }
}
