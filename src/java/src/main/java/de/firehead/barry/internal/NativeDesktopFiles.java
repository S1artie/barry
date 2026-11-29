// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT

package de.firehead.barry.internal;

import java.io.File;
import java.io.IOException;
import java.io.OutputStream;

/**
 * Implements secure desktop extraction, resolved by name to isolate NIO from Android.
 *
 * <p>Creation applies owner-private permissions atomically. Publication uses an atomic move
 * instead of exposing a partially written library. Android API24/25 never verifies this class.
 */
public final class NativeDesktopFiles extends NativeFiles {
    /**
     * Creates a desktop backend, checking secure-filesystem capabilities when files are created.
     */
    public NativeDesktopFiles() {}
    private final boolean posix = java.nio.file.FileSystems.getDefault().supportedFileAttributeViews().contains("posix");
    private java.nio.file.attribute.FileAttribute<?> permissions(final boolean directory) throws IOException {
        if (posix) return java.nio.file.attribute.PosixFilePermissions.asFileAttribute(
                java.nio.file.attribute.PosixFilePermissions.fromString(directory ? "rwx------" : "rw-------"));
        if (!java.nio.file.FileSystems.getDefault().supportedFileAttributeViews().contains("acl"))
            throw new IOException("Filesystem cannot create owner-private native files (POSIX or ACL required)");
        final java.nio.file.attribute.UserPrincipal user = java.nio.file.FileSystems.getDefault()
                .getUserPrincipalLookupService().lookupPrincipalByName(System.getProperty("user.name"));
        final java.util.List<java.nio.file.attribute.AclEntry> acl = java.util.Collections.singletonList(
                java.nio.file.attribute.AclEntry.newBuilder().setType(java.nio.file.attribute.AclEntryType.ALLOW)
                .setPrincipal(user).setPermissions(java.util.EnumSet.allOf(java.nio.file.attribute.AclEntryPermission.class)).build());
        return new java.nio.file.attribute.FileAttribute<java.util.List<java.nio.file.attribute.AclEntry>>() {
            /** {@inheritDoc} */
            @Override public String name() { return "acl:acl"; }
            /** {@inheritDoc} */
            @Override public java.util.List<java.nio.file.attribute.AclEntry> value() { return acl; }
        };
    }
    /** {@inheritDoc} */
    @Override
    public void validateParent(final File parent, final boolean applicationPrivate) throws IOException {
        if (!parent.isAbsolute() || java.nio.file.Files.isSymbolicLink(parent.toPath()))
            throw new IOException("Native extraction parent must be absolute and not a symlink: " + parent);
        if (!java.nio.file.Files.isDirectory(parent.toPath(), java.nio.file.LinkOption.NOFOLLOW_LINKS))
            throw new IOException("Native extraction parent is not a directory: " + parent);
    }
    /** {@inheritDoc} */
    @Override
    public File createDirectory(final File parent) throws IOException {
        return java.nio.file.Files.createTempDirectory(parent.toPath(), "barry-", permissions(true)).toFile();
    }
    /** {@inheritDoc} */
    @Override
    public OutputStream createFile(final File file) throws IOException {
        java.nio.file.Files.createFile(file.toPath(), permissions(false));
        return java.nio.file.Files.newOutputStream(file.toPath(), java.nio.file.StandardOpenOption.WRITE,
                java.nio.file.LinkOption.NOFOLLOW_LINKS);
    }
    /** {@inheritDoc} */
    @Override
    public void seal(final File file) throws IOException {
        if (posix) java.nio.file.Files.setPosixFilePermissions(file.toPath(),
                java.nio.file.attribute.PosixFilePermissions.fromString("r--------"));
        else java.nio.file.Files.setAttribute(file.toPath(), "dos:readonly", true, java.nio.file.LinkOption.NOFOLLOW_LINKS);
    }
    /** {@inheritDoc} */
    @Override
    public void move(final File source, final File destination) throws IOException {
        if (java.nio.file.Files.exists(destination.toPath(), java.nio.file.LinkOption.NOFOLLOW_LINKS))
            throw new IOException("Refusing existing native destination: " + destination);
        java.nio.file.Files.move(source.toPath(), destination.toPath(), java.nio.file.StandardCopyOption.ATOMIC_MOVE);
    }
    /** {@inheritDoc} */
    @Override
    public void validatePackaged(final File file) throws IOException {
        canonical(file);
        if (!java.nio.file.Files.isRegularFile(file.toPath(), java.nio.file.LinkOption.NOFOLLOW_LINKS))
            throw new IOException("Packaged native library is not a regular file: " + file);
    }
}
