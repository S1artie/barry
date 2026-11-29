// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT
package de.firehead.barry;

import de.firehead.barry.symbologies.Symbology;
import de.firehead.barry.internal.NativePlatform;
import java.io.BufferedReader;
import java.io.File;
import java.io.InputStreamReader;
import java.io.IOException;
import java.io.OutputStream;
import java.lang.reflect.Array;
import java.lang.reflect.InvocationTargetException;
import java.net.URL;
import java.net.URLClassLoader;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.nio.file.attribute.PosixFilePermission;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import java.util.Properties;
import java.util.Set;
import java.util.concurrent.Callable;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;
import static org.junit.Assert.*;

/** These tests load the staged, real JNI binary, not an injected native mock. */
public class NativeLibraryLoaderTest {
    private static final int EXPECTED_ABI = 16;

    /** Fresh per-test directories isolate runtime mutations and extraction side effects. */
    @Rule public final TemporaryFolder temporary = new TemporaryFolder();

    /** Multiple callers negotiate exactly one real ABI16/JNI12/options6 load in this classloader. */
    @Test public void actualLoadIsConcurrentAndIdempotent() throws Exception {
        final ExecutorService pool = Executors.newFixedThreadPool(8);
        try {
            final List<Future<Boolean>> futures = new ArrayList<Future<Boolean>>();
            for (int i = 0; i < 16; i++) futures.add(pool.submit(new Callable<Boolean>() {
                public Boolean call() {
                    NativeLibrary.load();
                    return de.firehead.barry.internal.NativeBridge.abiVersion() == EXPECTED_ABI
                            && de.firehead.barry.internal.NativeBridge.bridgeVersion() == 12
                            && de.firehead.barry.internal.NativeBridge.optionsContractVersion() == 6
                            && de.firehead.barry.internal.NativeBridge.supportedSymbologyMask() == 0xfee70;
                }
            }));
            for (final Future<Boolean> future : futures) assertTrue(future.get(60, TimeUnit.SECONDS));
        } finally { pool.shutdownNow(); }
    }

    /** Independent JVMs own disjoint private paths and never clean a foreign sibling. */
    @Test public void simultaneousProcessesUseIndependentPrivateFilesAndOwnedCleanup() throws Exception {
        final File root = temporary.newFolder("processes").getCanonicalFile();
        final File foreign = new File(root, "foreign.txt");
        Files.write(foreign.toPath(), new byte[]{7});
        try (final LoaderProcess first = new LoaderProcess(start(root, "single"));
                final LoaderProcess second = new LoaderProcess(start(root, "single"))) {
            first.awaitReady();
            second.awaitReady();
            final File[] directories = root.listFiles(File::isDirectory);
            assertNotNull(directories);
            assertEquals(2, directories.length);
            assertNotEquals(directories[0].getCanonicalPath(), directories[1].getCanonicalPath());
            for (final File directory : directories) {
                assertTrue(new File(directory, NativePlatform.current().fileName()).isFile());
                if (Files.getFileStore(directory.toPath()).supportsFileAttributeView("posix")) {
                    final Set<PosixFilePermission> permissions = Files.getPosixFilePermissions(directory.toPath());
                    assertEquals(java.nio.file.attribute.PosixFilePermissions.fromString("rwx------"), permissions);
                    assertEquals(java.nio.file.attribute.PosixFilePermissions.fromString("r--------"),
                            Files.getPosixFilePermissions(new File(directory, NativePlatform.current().fileName()).toPath()));
                }
            }
        }
        assertTrue("Cleanup touched an unowned file", foreign.isFile());
        if (!System.getProperty("os.name").startsWith("Windows")) assertEquals(1, root.list().length);
    }

    /** Independent defining classloaders map separate copies of the same authenticated code. */
    @Test public void concurrentIndependentClassloadersLoadRealNativeCode() throws Exception {
        final File root = temporary.newFolder("classloaders").getCanonicalFile();
        try (final LoaderProcess process = new LoaderProcess(start(root, "classloaders"))) {
            process.awaitReady();
            assertEquals(4, root.listFiles(File::isDirectory).length);
        }
    }

    /** Invalid metadata or bytes fail terminally before any alternate library can be tried. */
    @Test public void corruptBytesAndMalformedMetadataAreIntegrityErrors() throws Exception {
        for (final String mutation : new String[]{"digest", "size", "traversal", "abi", "jni", "options", "formats", "duplicate",
                "schema", "empty-scope", "duplicate-platform", "unknown-platform", "partial-scope", "extra-field",
                "missing-field", "reordered-scope", "missing-scope", "unselected-malformed"}) {
            final Path copy = copyRuntime(mutation);
            final Properties properties = new Properties();
            final Path manifest = copy.resolve("META-INF/barry/native.properties");
            try (final java.io.InputStream input = Files.newInputStream(manifest)) { properties.load(input); }
            final String key = NativePlatform.current().key();
            final Path nativeFile = copy.resolve("META-INF/barry/native/" + key + "/" + NativePlatform.current().fileName());
            if (mutation.equals("digest")) {
                final byte[] data = Files.readAllBytes(nativeFile);
                data[data.length / 2] ^= 1;
                Files.write(nativeFile, data);
            } else if (mutation.equals("size")) properties.setProperty(key + ".size", "1");
            else if (mutation.equals("traversal")) properties.setProperty(key + ".file", "../libbarry.so");
            else if (mutation.equals("abi")) properties.setProperty("abi", "13");
            else if (mutation.equals("jni")) properties.setProperty("jni", "9");
            else if (mutation.equals("options")) properties.setProperty("options_contract", "4");
            else if (mutation.equals("formats")) properties.setProperty("supported_symbologies", "523888");
            else if (mutation.equals("schema")) properties.setProperty("schema", "1");
            else if (mutation.equals("empty-scope")) properties.setProperty("platforms", "");
            else if (mutation.equals("duplicate-platform")) properties.setProperty("platforms", "android-arm64,android-arm64");
            else if (mutation.equals("unknown-platform")) properties.setProperty("platforms", "android-arm64,android-unknown");
            else if (mutation.equals("partial-scope")) properties.setProperty("platforms", key);
            else if (mutation.equals("extra-field")) properties.setProperty("android-x86_64.unexpected", "1");
            else if (mutation.equals("missing-field")) properties.remove("android-x86_64.sha256");
            else if (mutation.equals("unselected-malformed")) {
                projectScope(properties, "android-arm64,android-x86_64");
                properties.setProperty("android-arm64.unexpected", "bad");
            } else if (mutation.equals("reordered-scope")) {
                projectScope(properties, "android-x86_64,android-arm64");
            } else if (mutation.equals("missing-scope")) properties.remove("platforms");
            if (!mutation.equals("duplicate")) {
                try (final OutputStream output = Files.newOutputStream(manifest)) { properties.store(output, "mutation"); }
            } else Files.write(manifest, "\nabi=11\n".getBytes("US-ASCII"), java.nio.file.StandardOpenOption.APPEND);
            final Throwable failure = loadFailure(copy);
            assertTrue(mutation + ": " + failure, failure instanceof UnsatisfiedLinkError);
            assertFalse(mutation + ": " + failure, failure.getMessage().contains("Unsupported operating system or architecture"));
        }
    }

    /** Public value builders remain Java-only even when the runtime has no native manifest. */
    @Test public void valueBuildersNeedNoNativeResources() throws Exception {
        final Path copy = copyRuntime("java-only-values");
        Files.delete(copy.resolve("META-INF/barry/native.properties"));
        try (final URLClassLoader loader = new URLClassLoader(new URL[]{copy.toUri().toURL()}, null)) {
            final Class<?> dmType = loader.loadClass("de.firehead.barry.output.DataMatrixDetails");
            final byte[] payload = {0, (byte) 255, 17};
            final Object dmBuilder = dmType.getMethod("builder", byte[].class, int.class, int.class)
                    .invoke(null, payload, 10, 10);
            final Object details = dmBuilder.getClass().getMethod("build").invoke(dmBuilder);
            payload[1] = 0;
            assertFalse((Boolean) dmType.getMethod("isTextAvailable").invoke(details));
            assertEquals(10, dmType.getMethod("getRows").invoke(details));
            assertArrayEquals(new byte[]{0, (byte) 255, 17},
                    (byte[]) dmType.getMethod("getPayloadBytes").invoke(details));
            final byte[] exposed = (byte[]) dmType.getMethod("getPayloadBytes").invoke(details);
            exposed[0] = 9;
            assertArrayEquals(new byte[]{0, (byte) 255, 17},
                    (byte[]) dmType.getMethod("getPayloadBytes").invoke(details));
            final Class<?> symbology = loader.loadClass("de.firehead.barry.symbologies.Symbology");
            final Class<?> detailsType = loader.loadClass("de.firehead.barry.output.BarcodeDetails");
            final Class<?> barcodeType = loader.loadClass("de.firehead.barry.output.Barcode");
            final Object barcodeBuilder = barcodeType.getMethod("builder", symbology, detailsType)
                    .invoke(null, symbology.getField("DATA_MATRIX").get(null), details);
            barcodeBuilder.getClass().getMethod("corners", double[].class).invoke(barcodeBuilder,
                    new double[] {0, 0, 10, 0, 10, 10, 0, 10});
            final Object barcode = barcodeBuilder.getClass().getMethod("build").invoke(barcodeBuilder);
            assertEquals(Optional.empty(), barcodeType.getMethod("getText").invoke(barcode));
            final Class<?> executionType = loader.loadClass("de.firehead.barry.output.ExecutionInfo");
            final Object executionBuilder = executionType.getMethod("builder", int.class, int.class)
                    .invoke(null, 1, 1);
            final Object execution = executionBuilder.getClass().getMethod("build")
                    .invoke(executionBuilder);
            final Class<?> stopType = loader.loadClass("de.firehead.barry.output.LocalizationStop");
            final Class<?> resultType = loader.loadClass("de.firehead.barry.output.DecodingResult");
            final Optional<?> complete = Optional.of(stopType.getField("COMPLETE").get(null));
            final Object builder = resultType.getMethod("builder", boolean.class, Optional.class,
                    executionType).invoke(null, true, complete, execution);
            builder.getClass().getMethod("barcodes", List.class)
                    .invoke(builder, java.util.Collections.singletonList(barcode));
            final Object result = builder.getClass().getMethod("build").invoke(builder);
            assertSame(loader, result.getClass().getClassLoader());
            final List<?> records = (List<?>) resultType.getMethod("getBarcodes").invoke(result);
            assertEquals(1, records.size());
            assertSame(details, barcodeType.getMethod("getDetails").invoke(records.get(0)));
            assertTrue((Boolean) resultType.getMethod("isComplete").invoke(result));
            assertEquals(complete, resultType.getMethod("getStopReason").invoke(result));

            final Class<?> familyOptionsType = loader.loadClass(
                    "de.firehead.barry.input.symbologies.SymbologyOptions");
            final Class<?> retailType = loader.loadClass("de.firehead.barry.input.symbologies.EanUpcOptions");
            final Class<?> policyType = loader.loadClass(
                    "de.firehead.barry.input.symbologies.EanUpcOptions$SupplementPolicy");
            final Object policy = policyType.getField("REQUIRE_5").get(null);
            final Object retailBuilder = retailType.getMethod("builder").invoke(null);
            retailBuilder.getClass().getMethod("supplement", policyType).invoke(retailBuilder, policy);
            final Object retail = retailBuilder.getClass().getMethod("build").invoke(retailBuilder);
            assertSame(policy, retailType.getMethod("getSupplement").invoke(retail));
            assertEquals(3, policyType.getMethod("getId").invoke(policy));
            assertSame(symbology.getField("EAN_UPC").get(null),
                    familyOptionsType.getMethod("getSymbology").invoke(retail));

            final Class<?> scanOptionsType = loader.loadClass("de.firehead.barry.input.ScanOptions");
            final Object scanBuilder = scanOptionsType.getMethod("builder").invoke(null);
            final Object families = Array.newInstance(familyOptionsType, 1);
            Array.set(families, 0, retail);
            scanBuilder.getClass().getMethod("symbologies", families.getClass())
                    .invoke(scanBuilder, families);
            final Object scan = scanBuilder.getClass().getMethod("build").invoke(scanBuilder);
            final Optional<?> selected = (Optional<?>) scanOptionsType.getMethod("getSymbologies")
                    .invoke(scan);
            final Object selection = selected.get();
            assertSame(loader, selection.getClass().getClassLoader());
            assertEquals(java.util.Collections.singleton(retail),
                    selection.getClass().getMethod("getSymbologies").invoke(selection));
        }
    }

    /** Missing identity and unusable local storage produce actionable native-load failures. */
    @Test public void missingManifestAndUnsupportedExtractionLocationsFailActionably() throws Exception {
        final Path copy = copyRuntime("missing-manifest");
        Files.delete(copy.resolve("META-INF/barry/native.properties"));
        assertTrue(loadFailure(copy) instanceof UnsatisfiedLinkError);
        final File notDirectory = temporary.newFile("not-a-directory").getCanonicalFile();
        final Process process = start(notDirectory, "single");
        assertTrue(process.waitFor(60, TimeUnit.SECONDS));
        assertNotEquals(0, process.exitValue());
    }

    /** A symlink extraction parent is rejected without writing into its target directory. */
    @Test public void actualLoaderRejectsSymlinkExtractionRoot() throws Exception {
        final File root = temporary.newFolder("real-root").getCanonicalFile();
        org.junit.Assume.assumeTrue(Files.getFileStore(root.toPath()).supportsFileAttributeView("posix"));
        final Path link = root.toPath().getParent().resolve("linked-root");
        Files.createSymbolicLink(link, root.toPath());
        final Process process = start(link.toFile(), "single");
        try {
            assertTrue(process.waitFor(60, TimeUnit.SECONDS));
            assertNotEquals(0, process.exitValue());
            assertEquals(0, root.list().length);
        } finally { if (process.isAlive()) process.destroyForcibly(); }
    }

    /** Runtime ABI, bridge and options versions must match before results are accepted. */
    @Test public void abiAndBridgeMismatchCannotBecomeAResult() {
        NativeLibrary.checkVersions(EXPECTED_ABI, 12);
        NativeLibrary.checkOptionsVersion(6);
        for (final int[] versions : new int[][]{{15, 11}, {16, 11}, {15, 12}, {17, 13}}) {
            assertThrows(UnsatisfiedLinkError.class, () -> NativeLibrary.checkVersions(versions[0], versions[1]));
        }
        assertThrows(UnsatisfiedLinkError.class, () -> NativeLibrary.checkOptionsVersion(5));
        assertThrows(UnsatisfiedLinkError.class, () -> NativeLibrary.checkOptionsVersion(7));
        assertEquals(java.util.EnumSet.allOf(Symbology.class), FacadeSupport.supported(0xfee70));
        assertThrows(UnsatisfiedLinkError.class, () -> FacadeSupport.supported(0x7ee70));
        assertThrows(UnsatisfiedLinkError.class, () -> FacadeSupport.supported(0x3fff0));
        assertThrows(UnsatisfiedLinkError.class, () -> FacadeSupport.supported(0x7ffff));
    }

    /** Android-only deployment configuration cannot redirect a desktop process. */
    @Test public void desktopNeverAcceptsAndroidDeploymentOverrides() throws Exception {
        assertThrows(IllegalStateException.class, () -> NativeLibrary.initialize(temporary.getRoot()));
        assertThrows(IllegalStateException.class, () -> NativeLibrary.loadPackaged(new File("libbarry.so")));
    }

    /** All four paired manifests, including both Android keys, parse without mapping foreign code. */
    @Test public void eachExactPairedScopeIsValid() throws Exception {
        final Path copy = copyRuntime("paired-scopes");
        final Path path = copy.resolve("META-INF/barry/native.properties");
        final Properties full = new Properties();
        try (final java.io.InputStream input = Files.newInputStream(path)) { full.load(input); }
        try (final URLClassLoader loader = new URLClassLoader(new URL[]{copy.toUri().toURL()}, null)) {
            final Class<?> type = loader.loadClass("de.firehead.barry.NativeLibrary");
            final java.lang.reflect.Method parse = type.getDeclaredMethod("manifest");
            parse.setAccessible(true);
            for (final String pair : new String[]{"macos-x86_64,macos-arm64", "linux-x86_64,linux-arm64",
                    "windows-x86_64,windows-arm64", "android-arm64,android-x86_64"}) {
                final Properties scoped = new Properties();
                scoped.putAll(full);
                projectScope(scoped, pair);
                try (final OutputStream output = Files.newOutputStream(path)) { scoped.store(output, "scope"); }
                assertEquals(scoped, parse.invoke(null));
            }
        }
    }

    /** An unavailable process or resource leaves no extraction and caches one diagnostic. */
    @Test public void wrongVariantMissingLibraryAndUnknownProcessAreUnsupported() throws Exception {
        final NativePlatform platform = NativePlatform.current();
        final String pair = "android-arm64,android-x86_64";
        final Path wrong = copyRuntime("wrong-variant");
        final Path manifest = wrong.resolve("META-INF/barry/native.properties");
        final Properties scoped = new Properties();
        try (final java.io.InputStream input = Files.newInputStream(manifest)) { scoped.load(input); }
        projectScope(scoped, pair);
        try (final OutputStream output = Files.newOutputStream(manifest)) { scoped.store(output, "scope"); }
        checkUnsupported(loadFailure(wrong), platform.key(), pair);

        final String all = String.join(",", NativePlatform.keys());
        final Path missing = copyRuntime("missing-resource");
        Files.delete(missing.resolve("META-INF/barry/native/" + platform.key() + "/" + platform.fileName()));
        checkUnsupported(loadFailure(missing), platform.key(), all);

        final Path unknown = copyRuntime("unknown-process");
        final String current = System.setProperty("os.arch", "barry-test-unknown-arch");
        try { checkUnsupported(loadFailure(unknown), "os.arch=barry-test-unknown-arch", all); }
        finally { System.setProperty("os.arch", current); }
    }

    private static void checkUnsupported(final Throwable failure, final String process, final String scope) {
        assertTrue(failure instanceof UnsatisfiedLinkError);
        final String message = failure.getMessage();
        assertTrue(message, message.contains("Unsupported operating system or architecture for this Barry distribution"));
        assertTrue(message, message.contains(process));
        assertTrue(message, message.contains("available scope [" + scope + "]"));
    }

    /** The selected ABI's real staged digest rejects a different ABI and altered bytes. */
    @Test public void androidSelectedHashRejectsWrongAbiAndCorruptionBeforeMapping() throws Exception {
        final Properties metadata = new Properties();
        try (final java.io.InputStream input = NativeLibrary.class.getClassLoader().getResourceAsStream("META-INF/barry/native.properties")) {
            assertNotNull(input); metadata.load(input);
        }
        final Properties process = new Properties();
        process.setProperty("os.name", "Linux");
        process.setProperty("os.arch", "amd64");
        process.setProperty("java.vm.name", "Dalvik");
        final NativePlatform selected = NativePlatform.select(process, Optional.empty());
        final java.lang.reflect.Method verify = NativeLibrary.class.getDeclaredMethod("verify",
                java.io.InputStream.class, Optional.class, Properties.class, NativePlatform.class);
        verify.setAccessible(true);
        for (final String key : new String[]{"android-arm64", "android-x86_64"}) {
            final byte[] bytes;
            try (final java.io.InputStream input = NativeLibrary.class.getClassLoader().getResourceAsStream(
                    "META-INF/barry/native/" + key + "/libbarry.so")) {
                assertNotNull(input);
                final java.io.ByteArrayOutputStream buffer = new java.io.ByteArrayOutputStream();
                final byte[] block = new byte[65536];
                int count;
                while ((count = input.read(block)) != -1) buffer.write(block, 0, count);
                bytes = buffer.toByteArray();
            }
            if (key.equals("android-x86_64")) {
                verify.invoke(null, new java.io.ByteArrayInputStream(bytes), Optional.empty(),
                        metadata, selected);
                final java.io.ByteArrayOutputStream copied = new java.io.ByteArrayOutputStream();
                verify.invoke(null, new java.io.ByteArrayInputStream(bytes), Optional.of(copied),
                        metadata, selected);
                assertArrayEquals(bytes, copied.toByteArray());
                bytes[bytes.length / 2] ^= 1;
            }
            try {
                verify.invoke(null, new java.io.ByteArrayInputStream(bytes), Optional.empty(),
                        metadata, selected);
                fail("wrong Android ABI/hash accepted");
            } catch (final InvocationTargetException error) {
                assertTrue(error.getCause() instanceof IOException);
            }
        }
    }

    /** Project a full test manifest without retaining out-of-scope per-key fields. */
    private static void projectScope(final Properties properties, final String scope) {
        properties.setProperty("platforms", scope);
        for (final String key : NativePlatform.keys()) {
            if (!scope.contains(key)) {
                for (final String suffix : new String[]{"file", "sha256", "size", "minimum"})
                    properties.remove(key + "." + suffix);
            }
        }
    }

    private Path copyRuntime(final String name) throws Exception {
        final Path root = temporary.newFolder(name).toPath();
        final Path source = new File(NativeLibrary.class.getProtectionDomain().getCodeSource().getLocation().toURI()).toPath();
        if (Files.isRegularFile(source)) {
            try (final java.util.jar.JarFile archive = new java.util.jar.JarFile(source.toFile())) {
                final java.util.Enumeration<java.util.jar.JarEntry> entries = archive.entries();
                while (entries.hasMoreElements()) {
                    final java.util.jar.JarEntry entry = entries.nextElement();
                    final Path relative = java.nio.file.Paths.get(entry.getName());
                    if (relative.startsWith("META-INF/barry/notices")) continue;
                    if (relative.startsWith("META-INF/barry/native") && relative.getNameCount() > 3
                            && !relative.getName(3).toString().equals(NativePlatform.current().key())) continue;
                    final Path destination = root.resolve(relative).normalize();
                    if (!destination.startsWith(root)) throw new IOException("Unsafe test runtime entry");
                    if (entry.isDirectory()) Files.createDirectories(destination);
                    else {
                        Files.createDirectories(destination.getParent());
                        try (final java.io.InputStream input = archive.getInputStream(entry)) {
                            Files.copy(input, destination, StandardCopyOption.REPLACE_EXISTING);
                        }
                    }
                }
            }
            return root;
        }
        try (final java.util.stream.Stream<Path> files = Files.walk(source)) {
            final java.util.Iterator<Path> iterator = files.iterator();
            while (iterator.hasNext()) {
                final Path path = iterator.next();
                final Path relative = source.relativize(path);
                if (relative.startsWith("META-INF/barry/notices")) continue;
                if (relative.startsWith("META-INF/barry/native") && relative.getNameCount() > 3
                        && !relative.getName(3).toString().equals(NativePlatform.current().key())) continue;
                final Path destination = root.resolve(source.relativize(path));
                if (Files.isDirectory(path)) Files.createDirectories(destination);
                else Files.copy(path, destination, StandardCopyOption.REPLACE_EXISTING);
            }
        }
        return root;
    }
    private Throwable loadFailure(final Path classes) throws Exception {
        final File scratch = temporary.newFolder().getCanonicalFile();
        final String previous = System.setProperty("java.io.tmpdir", scratch.getPath());
        try (final URLClassLoader loader = new URLClassLoader(new URL[]{classes.toUri().toURL()}, null)) {
            final java.lang.reflect.Constructor<?> scanner =
                    loader.loadClass("de.firehead.barry.Scanner").getConstructor();
            final InvocationTargetException first = assertThrows(InvocationTargetException.class, scanner::newInstance);
            final InvocationTargetException again = assertThrows(InvocationTargetException.class, scanner::newInstance);
            assertSame(first.getCause(), again.getCause());
            final java.lang.reflect.Method bridge =
                    loader.loadClass("de.firehead.barry.internal.NativeBridge").getMethod("bridgeVersion");
            final InvocationTargetException unmapped = assertThrows(InvocationTargetException.class,
                    () -> bridge.invoke(null));
            assertTrue(unmapped.getCause() instanceof UnsatisfiedLinkError);
            assertArrayEquals(new String[0], scratch.list());
            return first.getCause();
        } finally { System.setProperty("java.io.tmpdir", previous); }
    }
    private Process start(final File root, final String mode) throws IOException {
        final List<String> args = new ArrayList<String>();
        args.add(new File(System.getProperty("java.home"), "bin/" + (System.getProperty("os.name").startsWith("Windows") ? "java.exe" : "java")).getPath());
        final String specification = System.getProperty("java.specification.version");
        final int version = Integer.parseInt(specification.startsWith("1.") ? specification.substring(2) : specification);
        if (version >= 24) args.add("--enable-native-access=ALL-UNNAMED");
        args.add("-Djava.io.tmpdir=" + root.getPath());
        args.add("-cp"); args.add(System.getProperty("java.class.path"));
        args.add(Probe.class.getName()); args.add(mode);
        return new ProcessBuilder(args).redirectErrorStream(true).start();
    }

    private static final class LoaderProcess implements AutoCloseable {
        private final Process process;

        private LoaderProcess(final Process process) {
            this.process = process;
        }

        private void awaitReady() throws Exception {
            final BufferedReader reader = new BufferedReader(
                    new InputStreamReader(process.getInputStream(), "UTF-8"));
            final ExecutorService waiter = Executors.newSingleThreadExecutor();
            try {
                final String output = waiter.submit(new Callable<String>() {
                    public String call() throws IOException {
                        final StringBuilder text = new StringBuilder();
                        String line;
                        while ((line = reader.readLine()) != null) {
                            if (line.equals("LOADED")) return "LOADED";
                            text.append(line).append('\n');
                        }
                        return text.toString();
                    }
                }).get(60, TimeUnit.SECONDS);
                assertTrue("Loader subprocess exited before readiness:\n" + output, "LOADED".equals(output));
            } finally { waiter.shutdownNow(); }
        }

        @Override public void close() throws InterruptedException {
            // EOF releases the probe; try-with-resources preserves any earlier readiness failure.
            try { process.getOutputStream().close(); }
            catch (final IOException ignored) { }
            if (!process.waitFor(60, TimeUnit.SECONDS)) {
                process.destroyForcibly();
                fail("loader subprocess did not stop");
            }
            assertEquals("Loader subprocess exit status", 0, process.exitValue());
        }
    }
    /** Separate actual JVM entrypoint, held alive until the test observes its extraction. */
    public static class Probe {
        private static Object scan(final ClassLoader loader, final Object scanner,
                final ImageBoundaryTest.Fixture fixture) throws Exception {
            final Class<?> optionsType = loader.loadClass("de.firehead.barry.input.ScanOptions");
            final Object builder = optionsType.getMethod("builder").invoke(null);
            builder.getClass().getMethod("budgetMs", long.class).invoke(builder, 5000L);
            final Object options = builder.getClass().getMethod("build").invoke(builder);
            final Object result = scanner.getClass().getMethod("scanGray", byte[].class,
                    int.class, int.class, int.class, optionsType)
                    .invoke(scanner, fixture.pixels, fixture.width, fixture.height,
                            fixture.width, options);
            assertSame(loader, result.getClass().getClassLoader());
            final List<?> records = (List<?>) result.getClass().getMethod("getBarcodes").invoke(result);
            assertEquals(1, records.size());
            final Object barcode = records.get(0);
            assertSame(loader, barcode.getClass().getClassLoader());
            assertEquals(Optional.of("4004282542797"),
                    barcode.getClass().getMethod("getText").invoke(barcode));
            assertSame(loader.loadClass("de.firehead.barry.symbologies.Symbology").getField("EAN_UPC").get(null),
                    barcode.getClass().getMethod("getSymbology").invoke(barcode));
            final Object details = barcode.getClass().getMethod("getDetails").invoke(barcode);
            assertEquals("de.firehead.barry.output.EanUpcDetails", details.getClass().getName());
            assertSame(loader, details.getClass().getClassLoader());
            assertSame(loader.loadClass("de.firehead.barry.symbologies.EanUpcSubtype").getField("EAN_13").get(null),
                    details.getClass().getMethod("getSubtype").invoke(details));
            assertEquals(Optional.empty(), details.getClass().getMethod("getSupplement").invoke(details));
            assertTrue((Integer) details.getClass().getMethod("getVotes").invoke(details) >= 2);
            final double[] before = corners(result);
            final double[] exposed = corners(result); exposed[0] = Double.NaN;
            assertArrayEquals(before, corners(result), 0.0);
            return result;
        }

        private static double[] corners(final Object result) throws Exception {
            final List<?> records = (List<?>) result.getClass().getMethod("getBarcodes").invoke(result);
            return (double[]) records.get(0).getClass().getMethod("getCorners").invoke(records.get(0));
        }

        private static void close(final Object[] pair) throws Exception {
            pair[1].getClass().getMethod("close").invoke(pair[1]);
            pair[2].getClass().getMethod("close").invoke(pair[2]);
        }

        /**
         * Load real native code and wait on stdin so the parent can inspect extracted private
         * files.
         * @param args single or classloaders mode
         * @throws Exception on loading, coordination or I/O failure
         */
        public static void main(final String[] args) throws Exception {
            if (args[0].equals("classloaders")) {
                final URL location = NativeLibrary.class.getProtectionDomain().getCodeSource().getLocation();
                final ExecutorService pool = Executors.newFixedThreadPool(4);
                final List<URLClassLoader> keepAlive = new ArrayList<URLClassLoader>();
                final List<Object[]> owners = new ArrayList<Object[]>();
                try {
                    final List<Future<Object[]>> futures = new ArrayList<Future<Object[]>>();
                    for (int i = 0; i < 4; i++) futures.add(pool.submit(new Callable<Object[]>() {
                        @Override public Object[] call() throws Exception {
                            final URLClassLoader loader = new URLClassLoader(new URL[]{location}, null);
                            synchronized (keepAlive) { keepAlive.add(loader); }
                            final Object scanner = loader.loadClass("de.firehead.barry.Scanner")
                                    .getConstructor().newInstance();
                            final Object decoder = loader.loadClass("de.firehead.barry.RegionDecoder")
                                    .getConstructor().newInstance();
                            return new Object[]{loader, scanner, decoder};
                        }
                    }));
                    for (final Future<Object[]> future : futures) {
                        owners.add(future.get(60, TimeUnit.SECONDS));
                    }
                    final ImageBoundaryTest.Fixture fixture = ImageBoundaryTest.fixture(0);
                    final List<Object> retained = new ArrayList<Object>();
                    final List<double[]> corners = new ArrayList<double[]>();
                    // Native image calls remain globally serial even across independent owners.
                    for (final Object[] pair : owners) {
                        final Object result = scan((ClassLoader) pair[0], pair[1], fixture);
                        retained.add(result);
                        corners.add(corners(result));
                    }
                    close(owners.get(0));
                    // Closing one defining loader's owners cannot invalidate another loader.
                    scan((ClassLoader) owners.get(1)[0], owners.get(1)[1], fixture);
                    for (int i = 0; i < owners.size(); i++) {
                        close(owners.get(i));
                        assertArrayEquals(corners.get(i), corners(retained.get(i)), 0.0);
                    }
                    System.out.println("LOADED"); System.out.flush(); System.in.read();
                } finally {
                    pool.shutdownNow();
                    for (final Object[] pair : owners) close(pair);
                    for (final URLClassLoader loader : keepAlive) loader.close();
                }
            } else {
                NativeLibrary.load();
                NativeLibrary.load();
                assertEquals("Native ABI after extraction", EXPECTED_ABI,
                        de.firehead.barry.internal.NativeBridge.abiVersion());
                System.out.println("LOADED"); System.out.flush(); System.in.read();
            }
        }
    }
}
