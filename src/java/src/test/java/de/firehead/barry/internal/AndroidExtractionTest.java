// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT
package de.firehead.barry.internal;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.lang.management.ManagementFactory;
import java.net.URL;
import java.net.URLClassLoader;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.attribute.PosixFilePermissions;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import org.junit.Assume;
import org.junit.Before;
import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;
import static org.junit.Assert.*;

/** Exercises the Android lease protocol on real Unix files, kernel locks and JVM mappings. */
public final class AndroidExtractionTest {
    private static final String LIBRARY = "libbarry.so";
    private static final String PART = LIBRARY + ".part";

    /** Each test uses its own private code cache. */
    @Rule public final TemporaryFolder temporary = new TemporaryFolder();
    private File root;

    /**
     * Require Unix inode, ownership and permission operations.
     * @throws IOException if the test directory cannot be secured
     */
    @Before public void prepare() throws IOException {
        root = temporary.newFolder("private cache").getCanonicalFile();
        Assume.assumeTrue(root.toPath().getFileSystem().supportedFileAttributeViews().contains("unix"));
        Files.setPosixFilePermissions(root.toPath(), PosixFilePermissions.fromString("rwx------"));
    }

    /**
     * A killed writer and a killed JNI user leave no reusable bytes, even after many launches.
     * @throws Exception on process or filesystem failure
     */
    @Test public void forcedDeathBeforeAndAfterMappingReclaimsOnlyPreviousCopies() throws Exception {
        Optional<File> previous = Optional.empty();
        for (final String mode : new String[]{"writing", "sealed", "mapped", "mapped"}) {
            final Path path;
            try (final Child child = new Child(root, mode)) {
                child.ready();
                final File[] entries = root.listFiles();
                assertNotNull(entries);
                assertEquals(1, entries.length);
                if (previous.isPresent()) assertFalse(previous.get().exists());
                previous = Optional.of(entries[0]);
                path = entries[0].toPath().resolve(mode.equals("mapped") ? LIBRARY : PART);
                assertTrue(Files.size(path) > 0);
            }
            // No hooks run. Corrupt the abandoned bytes in place, keeping the inode and mode.
            final int modeBits = (Integer) Files.getAttribute(path, "unix:mode");
            Files.setAttribute(path, "unix:mode", 0600);
            Files.write(path, new byte[]{9});
            Files.setAttribute(path, "unix:mode", modeBits);
        }
    }

    /**
     * Repeated collection must not drop a sibling loader's lock, even as other processes start.
     * @throws Exception on process or filesystem failure
     */
    @Test public void racingProcessesAndDefiningLoadersKeepEveryLiveMapping() throws Exception {
        try (final Child loaders = new Child(root, "loaders");
                final Child writer = new Child(root, "writing")) {
            loaders.ready();
            writer.ready();
            final File[] live = root.listFiles();
            assertNotNull(live);
            assertEquals(5, live.length);
            try (final Child next = new Child(root, "mapped")) {
                next.ready();
                assertEquals(6, root.list().length);
            }
            final File fresh = cache(root).createDirectory(root);
            assertTrue(fresh.delete());
            assertEquals(5, root.list().length);
            for (final File entry : live) assertEquals(2, entry.list().length);
        }
        final File fresh = cache(root).createDirectory(root);
        assertArrayEquals(new File[]{fresh}, root.listFiles());
    }

    /**
     * Neither a plausible name nor a stale marker authorizes deletion of an unexpected file.
     * @throws Exception on process or filesystem failure
     */
    @Test public void alteredOwnershipEvidenceAndAliasesAreLeftAlone() throws Exception {
        final File[] entries;
        try (final Child batch = new Child(root, "batch")) {
            batch.ready();
            entries = root.listFiles();
            assertNotNull(entries);
            assertEquals(10, entries.length);
        }
        final Path external = temporary.newFile("unrelated").toPath();
        Files.write(external, new byte[]{42});
        Files.createFile(entries[0].toPath().resolve("unknown"));
        Files.setAttribute(entries[1].toPath(), "unix:mode", 0750);
        Files.setAttribute(entries[2].toPath().resolve(PART), "unix:mode", 0644);
        Files.setAttribute(marker(entries[3]), "unix:mode", 0400);
        Files.write(marker(entries[4]), new byte[]{1});
        Files.createLink(temporary.getRoot().toPath().resolve("hard"), entries[5].toPath().resolve(PART));
        final Path partial = entries[6].toPath().resolve(PART);
        Files.delete(partial);
        Files.createSymbolicLink(partial, external);
        final Path owner = marker(entries[7]);
        Files.delete(owner);
        Files.createSymbolicLink(owner, external);
        final Path replacement = entries[8].toPath().resolve(PART);
        Files.move(replacement, temporary.getRoot().toPath().resolve("original"));
        Files.createFile(replacement, PosixFilePermissions.asFileAttribute(
                PosixFilePermissions.fromString("rw-------")));
        final Path relocated = temporary.getRoot().toPath().resolve("elsewhere");
        Files.move(entries[9].toPath(), relocated);
        Files.createSymbolicLink(entries[9].toPath(), relocated);
        final Path legacy = Files.createDirectory(root.toPath().resolve("barry-" + java.util.UUID.randomUUID()));
        Files.write(legacy.resolve(LIBRARY), new byte[]{23});
        final File fresh = cache(root).createDirectory(root);
        assertTrue(fresh.delete());
        for (final File entry : entries) assertTrue(entry.getName(), new File(entry, PART).exists());
        assertTrue(Files.isSymbolicLink(entries[9].toPath()));
        assertTrue(Files.isSymbolicLink(owner));
        assertTrue(Files.isSymbolicLink(partial));
        assertArrayEquals(new byte[]{42}, Files.readAllBytes(external));
        assertArrayEquals(new byte[]{23}, Files.readAllBytes(legacy.resolve(LIBRARY)));
    }

    /**
     * Wrong UID, unsafe modes, linked roots and staging collisions cannot select another path.
     * @throws Exception on filesystem failure
     */
    @Test public void unsafeStorageFailsWithoutFallback() throws Exception {
        final AndroidExtraction files = cache(root);
        final AndroidExtraction other = new AndroidExtraction(new Unix(), uid(root) + 1, pid());
        assertThrows(IOException.class, () -> other.createDirectory(root));
        final File alias = new File(temporary.getRoot(), "alias");
        Files.createSymbolicLink(alias.toPath(), root.toPath());
        assertThrows(IOException.class, () -> files.createDirectory(alias));
        for (final int mode : new int[]{0755, 0500, 01700}) {
            Files.setAttribute(root.toPath(), "unix:mode", mode);
            assertThrows(IOException.class, () -> files.createDirectory(root));
        }
        Files.setAttribute(root.toPath(), "unix:mode", 0700);
        assertEquals(0, root.list().length);
        final File entry = files.createDirectory(root);
        final File partial = new File(entry, PART);
        Files.write(partial.toPath(), new byte[]{99});
        assertThrows(IOException.class, () -> files.stage(partial));
        assertArrayEquals(new byte[]{99}, Files.readAllBytes(partial.toPath()));
        assertFalse(new File(entry, LIBRARY).exists());
    }

    private static Path marker(final File entry) {
        return entry.listFiles((final File file) -> !PART.equals(file.getName()))[0].toPath();
    }

    private static long pid() {
        return Long.parseLong(ManagementFactory.getRuntimeMXBean().getName().split("@")[0]);
    }

    private static long uid(final File root) throws IOException {
        return (Integer) Files.getAttribute(root.toPath(), "unix:uid");
    }

    private static AndroidExtraction cache(final File root) throws IOException {
        return new AndroidExtraction(new Unix(), uid(root), pid());
    }

    /** Unix host counterpart to Android Os for the same lease and reclamation code. */
    private static final class Unix implements AndroidExtraction.Storage {
        /** {@inheritDoc} */
        @Override public AndroidExtraction.Stat lstat(final File file) throws IOException {
            final Map<String, Object> stat = Files.readAttributes(file.toPath(),
                    "unix:dev,ino,uid,mode,nlink,size", LinkOption.NOFOLLOW_LINKS);
            return new AndroidExtraction.Stat((Long) stat.get("dev"), (Long) stat.get("ino"),
                    (Integer) stat.get("uid"), (Integer) stat.get("mode"),
                    (Integer) stat.get("nlink"), (Long) stat.get("size"));
        }

        /** {@inheritDoc} */
        @Override public void mkdir(final File directory) throws IOException {
            Files.createDirectory(directory.toPath(), PosixFilePermissions.asFileAttribute(
                    PosixFilePermissions.fromString("rwx------")));
        }

        /** {@inheritDoc} */
        @Override public FileOutputStream open(final File file, final Optional<AndroidExtraction.Stat> existing)
                throws IOException {
            if (existing.isPresent()) existing.get().requireSame(lstat(file));
            else Files.createFile(file.toPath(), PosixFilePermissions.asFileAttribute(
                    PosixFilePermissions.fromString("rw-------")));
            if (!Files.isRegularFile(file.toPath(), LinkOption.NOFOLLOW_LINKS)) throw new IOException();
            return new FileOutputStream(file, true);
        }
    }

    private static final class Child implements AutoCloseable {
        private final Process process;

        Child(final File root, final String mode) throws IOException {
            final List<String> command = new ArrayList<String>();
            command.add(new File(System.getProperty("java.home"), "bin/java").getPath());
            final String version = System.getProperty("java.specification.version");
            if (!version.startsWith("1.") && Integer.parseInt(version) >= 24)
                command.add("--enable-native-access=ALL-UNNAMED");
            command.add("-cp");
            command.add(System.getProperty("java.class.path"));
            command.add(Probe.class.getName());
            command.add(root.getPath());
            command.add(mode);
            process = new ProcessBuilder(command).redirectErrorStream(true).start();
        }

        void ready() throws Exception {
            final ExecutorService waiter = Executors.newSingleThreadExecutor();
            try {
                final Future<String> reply = waiter.submit(() -> {
                    final BufferedReader reader = new BufferedReader(
                            new InputStreamReader(process.getInputStream(), "UTF-8"));
                    final StringBuilder output = new StringBuilder();
                    String line;
                    while ((line = reader.readLine()) != null) {
                        if ("READY".equals(line)) return line;
                        output.append(line).append('\n');
                    }
                    return output.toString();
                });
                assertEquals("READY", reply.get(20, TimeUnit.SECONDS));
            } finally { waiter.shutdownNow(); }
        }

        /** {@inheritDoc} */
        @Override public void close() throws InterruptedException {
            process.destroyForcibly();
            assertTrue(process.waitFor(10, TimeUnit.SECONDS));
            assertNotEquals(0, process.exitValue());
        }
    }

    /** The child is always killed by the parent, never permitted a graceful shutdown. */
    public static final class Probe {
        /**
         * Stage the host's JNI binary under the Android protocol's names in this defining loader.
         * @param root isolated test cache
         * @param mode writing, sealed or mapped
         * @throws Exception if writing, locking or loading fails
         */
        public static void load(final File root, final String mode) throws Exception {
            final AndroidExtraction files = cache(root);
            final File entry = files.createDirectory(root);
            final File stage = new File(entry, PART);
            try (final FileOutputStream out = files.stage(stage)) {
                if (!"mapped".equals(mode)) out.write(7);
                else {
                    final NativePlatform host = NativePlatform.current();
                    try (final InputStream source = Probe.class.getClassLoader().getResourceAsStream(
                            "META-INF/barry/native/" + host.key() + "/" + host.fileName())) {
                        final byte[] block = new byte[65536];
                        int n;
                        while ((n = source.read(block)) != -1) out.write(block, 0, n);
                    }
                }
            }
            if ("writing".equals(mode)) return;
            files.validatePayload(stage, false);
            Files.setAttribute(stage.toPath(), "unix:mode", 0400);
            files.validatePayload(stage, true);
            if ("sealed".equals(mode)) return;
            final Path mapped = Files.move(stage.toPath(), entry.toPath().resolve(LIBRARY));
            files.validatePayload(mapped.toFile(), true);
            System.load(mapped.toString());
            if (NativeBridge.abiVersion() != 16) throw new AssertionError("JNI mapping failed");
        }

        /**
         * Hold the selected stage until forced process death.
         * @param args isolated cache and mode
         * @throws Exception if a loader fails before the requested stage
         */
        public static void main(final String[] args) throws Exception {
            final File root = new File(args[0]);
            if ("writing".equals(args[1])) {
                final AndroidExtraction files = cache(root);
                final File entry = files.createDirectory(root);
                try (final FileOutputStream out = files.stage(new File(entry, PART))) {
                    out.write(7);
                    awaitKill();
                }
                return;
            }
            if ("loaders".equals(args[1])) {
                final URL[] locations = {Probe.class.getProtectionDomain().getCodeSource().getLocation(),
                        NativePlatform.class.getProtectionDomain().getCodeSource().getLocation(),
                        Test.class.getProtectionDomain().getCodeSource().getLocation()};
                final ExecutorService pool = Executors.newFixedThreadPool(4);
                try {
                    final List<Future<?>> work = new ArrayList<Future<?>>();
                    for (int i = 0; i < 4; i++) work.add(pool.submit(() -> {
                        try (final URLClassLoader loader = new URLClassLoader(locations, null)) {
                            loader.loadClass(Probe.class.getName()).getMethod("load", File.class, String.class)
                                    .invoke(null, root, "mapped");
                        }
                        return null;
                    }));
                    for (final Future<?> future : work) future.get();
                    // A subsequent same-process collector must not open and close a live inode.
                    if (!cache(root).createDirectory(root).delete()) throw new IOException();
                } finally { pool.shutdownNow(); }
            } else if ("batch".equals(args[1])) {
                for (int i = 0; i < 10; i++) load(root, "writing");
            } else load(root, args[1]);
            awaitKill();
        }

        private static void awaitKill() throws IOException {
            System.out.println("READY");
            System.out.flush();
            System.in.read();
        }
    }
}
