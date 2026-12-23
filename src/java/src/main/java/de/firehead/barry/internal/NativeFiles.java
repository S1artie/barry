// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.internal;

import java.io.File;
import java.io.FileDescriptor;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.lang.reflect.InvocationTargetException;
import java.util.Optional;

/**
 * Provides platform-specific private-file operations without linking Android APIs.
 *
 * <p>Backends fail closed when secure creation is unavailable. Returned streams belong to the
 * caller and must be closed before sealing or publication. Desktop cleanup belongs to the
 * caller; Android private extraction retains a process lease and collects abandoned copies.
 */
public abstract class NativeFiles {
    /**
     * Creates a platform file-operation backend; select implementations with {@link #forPlatform}.
     */
    public NativeFiles() { }

    /**
     * Returns a new secure file backend for the selected platform.
     *
     * <p>Android system calls and the desktop backend are resolved by name, keeping desktop
     * filesystem types outside Android verification paths.
     *
     * @param android whether to select reflected Android system calls
     * @return a new backend managed by the caller
     * @throws IOException if the selected backend is unavailable
     */
    public static NativeFiles forPlatform(final boolean android) throws IOException {
        if (android) return new AndroidFiles();
        // Do not put the desktop class in this class's type references: ART can
        // resolve types while verifying a branch even when that branch is unused.
        try {
            return Class.forName("de.firehead.barry.internal.NativeDesktopFiles")
                    .asSubclass(NativeFiles.class).getConstructor().newInstance();
        } catch (final ReflectiveOperationException e) {
            throw new IOException("Desktop native filesystem backend unavailable", e);
        }
    }
    /**
     * Validates a directory without accepting a symlink as its final component.
     *
     * @param parent extraction parent directory
     * @param applicationPrivate whether Android must enforce application ownership and mode 0700
     * @throws IOException if the parent is unsafe or unusable
     */
    public abstract void validateParent(final File parent, final boolean applicationPrivate) throws IOException;
    /**
     * Creates a fresh owner-private extraction directory beneath the parent.
     *
     * @param parent validated extraction parent
     * @return new directory; Android reclamation is managed by the backend
     * @throws IOException if secure creation fails
     */
    public abstract File createDirectory(final File parent) throws IOException;
    /**
     * Exclusively creates an owner-private file and returns its output stream for the caller
     * to close.
     *
     * @param file new file path; an existing file is refused
     * @return stream the caller must close before sealing or publication
     * @throws IOException if secure creation fails
     */
    public abstract OutputStream createFile(final File file) throws IOException;
    /**
     * Makes a completed native file read-only after all writers have closed.
     *
     * @param file completed file; POSIX mode becomes 0400
     * @throws IOException if protection cannot be applied
     */
    public abstract void seal(final File file) throws IOException;
    /**
     * Publishes a completed file at a destination that must not exist.
     *
     * <p>Desktop publication is atomic. Android checks absence before rename; the caller
     * protects the containing directory against competing writers.
     *
     * @param source completed source file
     * @param destination new published path
     * @throws IOException on collision or publication failure
     */
    public abstract void move(final File source, final File destination) throws IOException;
    /**
     * Validates an existing canonical, symlink-free regular native file.
     *
     * <p>Android also rejects group/world-writable files and immediate parent directories.
     *
     * @param file existing packaged native file
     * @throws IOException if the path or permissions are unsafe
     */
    public abstract void validatePackaged(final File file) throws IOException;

    /**
     * Requires an absolute path equal to its canonical form.
     *
     * @param file path without symlinks or noncanonical components
     * @throws IOException if canonical resolution fails or yields a different path
     */
    public static void canonical(final File file) throws IOException {
        if (!file.isAbsolute() || !file.equals(file.getCanonicalFile()))
            throw new IOException("Native path must be absolute, canonical, and free of symlinks: " + file);
    }

    private static final class AndroidFiles extends NativeFiles implements AndroidExtraction.Storage {
        private final Class<?> os;
        private final Class<?> constants;
        // Linux UAPI value on both supported 64-bit Android ABIs. The OsConstants field
        // was only made public at API 27; the kernel flag is required even on API 24.
        private static final int CLOSE_ON_EXEC = 02000000;
        private final AndroidExtraction extraction;
        AndroidFiles() throws IOException {
            try {
                os = Class.forName("android.system.Os");
                constants = Class.forName("android.system.OsConstants");
                extraction = new AndroidExtraction(this, ((Number) call("getuid", new Class<?>[0])).longValue(),
                        ((Number) call("getpid", new Class<?>[0])).longValue());
            } catch (final ReflectiveOperationException e) { throw new IOException("Android system filesystem API unavailable", e); }
        }
        private Object call(final String name, final Class<?>[] types, final Object... args) throws IOException {
            try { return os.getMethod(name, types).invoke(null, args); }
            catch (final ReflectiveOperationException e) {
                final Throwable cause = e instanceof InvocationTargetException ? ((InvocationTargetException) e).getCause() : e;
                throw new IOException("Android Os." + name + " failed", cause);
            }
        }
        private int constant(final String name) throws IOException {
            try { return constants.getField(name).getInt(null); }
            catch (final ReflectiveOperationException e) { throw new IOException("Missing Android flag " + name, e); }
        }
        private long field(final Object stat, final String name) throws IOException {
            try { return ((Number) stat.getClass().getField(name).get(stat)).longValue(); }
            catch (final ReflectiveOperationException e) { throw new IOException("Missing Android stat " + name, e); }
        }
        private Object stat(final File file, final int type) throws IOException {
            final Object stat = call("lstat", new Class<?>[]{String.class}, file.getPath());
            if ((field(stat, "st_mode") & constant("S_IFMT")) != type)
                throw new IOException("Unexpected native file type (symlinks forbidden): " + file);
            canonical(file);
            return stat;
        }
        /** {@inheritDoc} */
        @Override
        public void validateParent(final File parent, final boolean applicationPrivate) throws IOException {
            final Object stat = stat(parent, constant("S_IFDIR"));
            if (applicationPrivate && ((field(stat, "st_mode") & 07777) != 0700
                    || field(stat, "st_uid") != ((Number) call("getuid", new Class<?>[0])).longValue()))
                throw new IOException("Android extraction requires an application-owned mode0700 directory: " + parent);
        }
        /** {@inheritDoc} */
        @Override
        public File createDirectory(final File parent) throws IOException {
            return extraction.createDirectory(parent);
        }
        /** {@inheritDoc} */
        @Override
        public OutputStream createFile(final File file) throws IOException {
            return extraction.stage(file);
        }
        private AndroidExtraction.Stat identity(final Object stat) throws IOException {
            return new AndroidExtraction.Stat(field(stat, "st_dev"), field(stat, "st_ino"),
                    field(stat, "st_uid"), field(stat, "st_mode"), field(stat, "st_nlink"),
                    field(stat, "st_size"));
        }
        /** {@inheritDoc} */
        @Override
        public AndroidExtraction.Stat lstat(final File file) throws IOException {
            return identity(call("lstat", new Class<?>[]{String.class}, file.getPath()));
        }
        /** {@inheritDoc} */
        @Override
        public void mkdir(final File directory) throws IOException {
            call("mkdir", new Class<?>[]{String.class, int.class}, directory.getPath(), 0700);
        }
        /** {@inheritDoc} */
        @Override
        public FileOutputStream open(final File file, final Optional<AndroidExtraction.Stat> existing)
                throws IOException {
            final int flags = constant("O_WRONLY") | constant("O_NONBLOCK") | constant("O_NOFOLLOW")
                    | CLOSE_ON_EXEC | (existing.isPresent() ? 0 : constant("O_CREAT") | constant("O_EXCL"));
            final FileDescriptor fd = (FileDescriptor) call("open",
                    new Class<?>[]{String.class, int.class, int.class}, file.getPath(), flags, 0600);
            try {
                final AndroidExtraction.Stat opened = identity(call("fstat", new Class<?>[]{FileDescriptor.class}, fd));
                opened.requireSame(lstat(file));
                if (existing.isPresent()) existing.get().requireSame(opened);
                // Android's FileOutputStream(fd) borrows, rather than owns, fd.
                return new FileOutputStream(fd) {
                    private boolean closed;
                    /**
                     * Closes the stream and its borrowed Android descriptor exactly once.
                     *
                     * @throws IOException if stream or descriptor closure fails; a second failure
                     *     is attached as a suppressed exception
                     */
                    @Override public synchronized void close() throws IOException {
                        if (closed) return;
                        closed = true;
                        Optional<IOException> failure = Optional.empty();
                        try { super.close(); } catch (final IOException e) { failure = Optional.of(e); }
                        try { call("close", new Class<?>[]{FileDescriptor.class}, fd); }
                        catch (final IOException e) {
                            if (failure.isPresent()) failure.get().addSuppressed(e);
                            else failure = Optional.of(e);
                        }
                        if (failure.isPresent()) throw failure.get();
                    }
                };
            } catch (final IOException | RuntimeException | Error failure) {
                try { call("close", new Class<?>[]{FileDescriptor.class}, fd); }
                catch (final IOException cleanup) { failure.addSuppressed(cleanup); }
                throw failure;
            }
        }
        /** {@inheritDoc} */
        @Override
        public void seal(final File file) throws IOException {
            extraction.validatePayload(file, false);
            call("chmod", new Class<?>[]{String.class, int.class}, file.getPath(), 0400);
        }
        /** {@inheritDoc} */
        @Override
        public void move(final File source, final File destination) throws IOException {
            extraction.validatePayload(source, true);
            if (destination.exists()) throw new IOException("Refusing existing native destination: " + destination);
            call("rename", new Class<?>[]{String.class, String.class}, source.getPath(), destination.getPath());
            extraction.validatePayload(destination, true);
        }
        /** {@inheritDoc} */
        @Override
        public void validatePackaged(final File file) throws IOException {
            final Object stat = stat(file, constant("S_IFREG"));
            if ((field(stat, "st_mode") & 0022) != 0)
                throw new IOException("Packaged native library must not be group/world writable: " + file);
            final Object parent = stat(file.getParentFile(), constant("S_IFDIR"));
            if ((field(parent, "st_mode") & 0022) != 0)
                throw new IOException("Packaged native parent must not be group/world writable: " + file.getParent());
        }
    }
}
