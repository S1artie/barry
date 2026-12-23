// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT
package de.firehead.barry.internal;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.channels.FileLock;
import java.nio.channels.OverlappingFileLockException;
import java.util.Optional;
import java.util.UUID;
import java.util.regex.Pattern;

/** Private Android JAR storage. No java.nio.file dependency on API 24/25. */
final class AndroidExtraction {
    private static final String LIBRARY = "libbarry.so";
    private static final String PARTIAL = LIBRARY + ".part";
    private static final String PREFIX = "barry-v1-";
    private static final Pattern ENTRY = Pattern.compile(PREFIX + "[1-9][0-9]*-"
            + "[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}");
    // All defining loaders share this monitor. POSIX record locks are process-wide: closing
    // even a second descriptor for a locked inode can drop the first descriptor's lock.
    private static final Object MONITOR = "de.firehead.barry.android.extraction.v1".intern();

    interface Storage {
        Stat lstat(final File file) throws IOException;
        void mkdir(final File directory) throws IOException;
        FileOutputStream open(final File file, final Optional<Stat> existing) throws IOException;
    }

    static final class Stat {
        private final long device;
        private final long inode;
        private final long uid;
        private final long mode;
        private final long links;
        private final long size;

        Stat(final long device, final long inode, final long uid, final long mode,
                final long links, final long size) {
            this.device = device;
            this.inode = inode;
            this.uid = uid;
            this.mode = mode;
            this.links = links;
            this.size = size;
        }

        void requireSame(final Stat other) throws IOException {
            if (device != other.device || inode != other.inode || uid != other.uid
                    || mode != other.mode)
                throw new IOException("Android extraction identity changed");
        }
    }

    private final Storage storage;
    private final long uid;
    private final String processPrefix;

    AndroidExtraction(final Storage storage, final long uid, final long pid) {
        this.storage = storage;
        this.uid = uid;
        processPrefix = PREFIX + pid + "-";
    }

    private Stat checked(final File file, final long mode) throws IOException {
        return checked(file, mode, storage.lstat(file));
    }

    private Stat checked(final File file, final long mode, final Stat stat) throws IOException {
        // Reject links before canonical resolution, listing, opening, or deletion.
        if (stat.uid != uid || stat.mode != mode || (mode != 0040700 && stat.links != 1))
            throw new IOException("Unsafe Android extraction owner, mode or link count: " + file);
        NativeFiles.canonical(file);
        return stat;
    }

    private static File otherMember(final File entry, final File payload) throws IOException {
        final String[] members = entry.list();
        if (members != null && members.length == 2) {
            if (members[0].equals(payload.getName())) return new File(entry, members[1]);
            if (members[1].equals(payload.getName())) return new File(entry, members[0]);
        }
        throw new IOException("Unexpected Android extraction contents: " + entry);
    }

    void validatePayload(final File payload, final boolean sealed) throws IOException {
        final File entry = payload.getParentFile();
        final Stat root = directory(entry.getParentFile());
        final Stat dir = directory(entry);
        final File owner = otherMember(entry, payload);
        if (!owner.equals(marker(entry, root, dir, checked(owner, 0100600),
                checked(payload, sealed ? 0100400 : 0100600))))
            throw new IOException("Android extraction ownership changed");
    }

    private Stat directory(final File file) throws IOException {
        return checked(file, 0040700);
    }

    File createDirectory(final File parent) throws IOException {
        synchronized (MONITOR) {
            final Stat root = directory(parent);
            reclaim(parent, root);
            root.requireSame(directory(parent));
            final File entry = new File(parent, processPrefix + UUID.randomUUID());
            storage.mkdir(entry);
            directory(entry);
            return entry;
        }
    }

    // The marker is an empty regular file. Its name binds it to this exact private tree,
    // including the payload inode (unchanged across sealing and rename), not just a PID.
    private static File marker(final File entry, final Stat root, final Stat dir,
            final Stat lease, final Stat payload) throws IOException {
        if (root.device != dir.device || root.device != lease.device || root.device != payload.device
                || lease.size != 0) throw new IOException("Invalid Android extraction marker");
        return new File(entry, ".owner-" + entry.getName() + "-" + root.device + "-" + root.inode
                + "-" + dir.inode + "-" + lease.inode + "-" + payload.inode);
    }

    FileOutputStream stage(final File partial) throws IOException {
        final File entry = partial.getParentFile();
        final File parent = entry.getParentFile();
        final Stat root = directory(parent);
        final Stat dir = directory(entry);
        final File pending = new File(entry, ".pending");
        final FileOutputStream owner = storage.open(pending, Optional.empty());
        try {
            final FileLock lease = owner.getChannel().tryLock();
            if (lease == null) throw new IOException("Cannot lease Android extraction");
            final FileOutputStream output = storage.open(partial, Optional.empty());
            try {
                final File published = marker(entry, root, dir, checked(pending, 0100600),
                        checked(partial, 0100600));
                if (!pending.equals(otherMember(entry, partial)))
                    throw new IOException("Unexpected Android extraction staging files");
                // Publication is the interprocess handoff: a collector can only see a complete
                // marker AFTER acquisition. No native byte may be staged before publication.
                if (!pending.renameTo(published)) throw new IOException("Cannot publish Android lease");
                // Keep the descriptor strongly reachable even after classloader retirement.
                // Orderly exit can collect dead peers too. Never unlock this mapping in a hook:
                // other threads may still be using it. Kernel teardown releases it even on kill.
                Runtime.getRuntime().addShutdownHook(new Thread(() -> {
                    synchronized (MONITOR) {
                        if (owner.getChannel().isOpen() && lease.isValid()) reclaim(parent, root);
                    }
                }, "barry-private-reclaim"));
                return output;
            } catch (final IOException | RuntimeException | Error failure) {
                try { output.close(); } catch (final IOException close) { failure.addSuppressed(close); }
                throw failure;
            }
        } catch (final IOException | RuntimeException | Error failure) {
            try { owner.close(); } catch (final IOException close) { failure.addSuppressed(close); }
            throw failure;
        }
    }

    private void reclaim(final File parent, final Stat root) {
        final String[] names;
        try {
            root.requireSame(directory(parent));
            names = parent.list();
        } catch (final IOException | SecurityException unavailable) {
            return;
        }
        if (names == null) return;
        for (final String name : names) {
            // PID is only a veto: never open another defining loader's lease. Recycled PIDs
            // defer cleanup until a different process, never confer permission to delete.
            if (name.startsWith(processPrefix) || !ENTRY.matcher(name).matches()) continue;
            try {
                root.requireSame(directory(parent));
                final File entry = new File(parent, name);
                final Stat dir = directory(entry);
                final String[] children = entry.list();
                if (children == null || children.length != 2) continue;
                final int index = children[0].startsWith(".owner-") ? 0 : 1;
                final File owner = new File(entry, children[index]);
                final File payload = new File(entry, children[1 - index]);
                if (!PARTIAL.equals(payload.getName()) && !LIBRARY.equals(payload.getName())) continue;
                final Stat file = storage.lstat(payload);
                final boolean writing = PARTIAL.equals(payload.getName()) && file.mode == 0100600;
                checked(payload, writing ? 0100600 : 0100400, file);
                final Stat lease = checked(owner, 0100600);
                if (!owner.equals(marker(entry, root, dir, lease, file))) continue;
                try (final FileOutputStream channel = storage.open(owner, Optional.of(lease));
                        final FileLock lock = channel.getChannel().tryLock()) {
                    if (lock == null) continue;
                    root.requireSame(directory(parent));
                    dir.requireSame(directory(entry));
                    if (!owner.equals(otherMember(entry, payload))) continue;
                    final Stat locked = checked(owner, 0100600);
                    lease.requireSame(locked);
                    file.requireSame(checked(payload, file.mode));
                    if (locked.size == 0 && payload.delete() && owner.delete()) entry.delete();
                }
            } catch (final IOException | SecurityException | OverlappingFileLockException uncertain) {
                // An unavailable, changing, foreign or inaccessible entry is never a cache hit.
            }
        }
    }
}
