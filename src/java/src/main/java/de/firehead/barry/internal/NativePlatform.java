// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT
package de.firehead.barry.internal;

import java.io.BufferedReader;
import java.io.IOException;
import java.util.Locale;
import java.io.FileReader;
import java.util.Objects;
import java.util.Optional;
import java.util.Properties;

/**
 * Fixed process-ABI allowlist shared by resource validation and selection.
 *
 * <p>The VM architecture, rather than the physical CPU, determines the library;
 * Android detection precedes Linux libc inspection so bionic is never mistaken
 * for an unsupported desktop libc. No subprocess or native search is performed.
 */
public final class NativePlatform {
    private static final java.util.List<String> KEYS = java.util.Collections.unmodifiableList(
            java.util.Arrays.asList("macos-x86_64", "macos-arm64", "linux-x86_64", "linux-arm64",
                    "windows-x86_64", "windows-arm64", "android-arm64", "android-x86_64"));
    private static final java.util.List<String> SCOPES = java.util.Arrays.asList(
            scope(0, KEYS.size()), scope(0, 6), scope(0, 2), scope(2, 4), scope(4, 6), scope(6, 8));

    private static String scope(final int start, final int end) {
        // Avoid String.join: this code also runs on Android API24/25.
        final StringBuilder scope = new StringBuilder(KEYS.get(start));
        for (int i = start + 1; i < end; i++) scope.append(',').append(KEYS.get(i));
        return scope.toString();
    }

    /**
     * Validates an ordered schema2 distribution inventory.
     *
     * @param declared comma-delimited platform keys
     * @return whether this declares the full inventory or exactly one ordered OS pair
     */
    public static boolean isDistributionScope(final String declared) { return SCOPES.contains(declared); }

    /**
     * Returns the complete release inventory order.
     *
     * @return immutable eight-platform key list used in schema2 manifests
     */
    public static java.util.List<String> keys() { return KEYS; }
    private final String key;

    private NativePlatform(final String key) { this.key = key; }
    /**
     * Returns the stable resource identity for this process ABI.
     *
     * @return resource key, never a filesystem path
     */
    public String key() { return key; }
    /**
     * Identifies Android's explicit application-private loading routes.
     *
     * @return whether this is an Android process key
     */
    public boolean isAndroid() { return key.startsWith("android-"); }
    /**
     * Returns the only native filename allowed for this ABI.
     *
     * @return platform-specific basename without a directory component
     */
    public String fileName() {
        return key.startsWith("windows-") ? "barry.dll"
                : key.startsWith("macos-") ? "libbarry.dylib" : "libbarry.so";
    }

    /**
     * Selects the current VM ABI, inspecting {@code /proc/self/maps} only on desktop Linux.
     *
     * @return a supported process platform
     * @throws UnsatisfiedLinkError if architecture, bitness, OS or libc is unsupported
     */
    public static NativePlatform current() {
        final Properties properties = System.getProperties();
        final String os = normalized(properties.getProperty("os.name"));
        final Optional<String> libc = !android(properties) && os.equals("linux")
                ? processLibc() : Optional.empty();
        return select(properties, libc);
    }

    /**
     * Selects from explicit VM properties, making aliases and rejection deterministic.
     *
     * @param properties process os.name/os.arch and VM/runtime/bitness properties
     * @param libc observed desktop libc identity, empty if unobserved; Linux requires {@code glibc}
     * @return the corresponding fixed resource key; Android ignores desktop libc
     * @throws NullPointerException if {@code libc} is null
     * @throws UnsatisfiedLinkError for unsupported or unverifiable process ABIs
     */
    public static NativePlatform select(final Properties properties, final Optional<String> libc) {
        Objects.requireNonNull(libc, "libc");
        final String os = normalized(properties.getProperty("os.name"));
        final String arch = normalized(properties.getProperty("os.arch"));
        final String bits = properties.getProperty("sun.arch.data.model",
                properties.getProperty("com.ibm.vm.bitmode", "64"));
        final String cpu;
        if (arch.equals("amd64") || arch.equals("x86_64") || arch.equals("x64")) cpu = "x86_64";
        else if (arch.equals("arm64") || arch.equals("aarch64")) cpu = "arm64";
        else throw unsupported(properties, libc, "unsupported process architecture");
        if (!bits.equals("64")) throw unsupported(properties, libc, "only 64-bit processes are supported");
        if (android(properties)) {
            return new NativePlatform("android-" + cpu);
        }
        if (os.equals("mac os x") || os.equals("macos") || os.equals("darwin"))
            return new NativePlatform("macos-" + cpu);
        if (os.startsWith("windows ") || os.equals("windows")) return new NativePlatform("windows-" + cpu);
        if (os.equals("linux")) {
            if (!libc.isPresent() || !"glibc".equals(libc.get())) throw unsupported(properties, libc,
                    "Linux requires glibc 2.17+; musl or an unverifiable libc is unsupported");
            return new NativePlatform("linux-" + cpu);
        }
        throw unsupported(properties, libc, "unsupported operating system");
    }

    private static boolean android(final Properties properties) {
        final String vm = normalized(properties.getProperty("java.vm.name"));
        final String runtime = normalized(properties.getProperty("java.runtime.name"));
        return vm.contains("dalvik") || vm.equals("art") || runtime.contains("android");
    }
    private static String normalized(final String value) {
        return value == null ? "" : value.trim().toLowerCase(Locale.ROOT);
    }
    /**
     * Reads process mappings without inferring the host CPU or executing {@code ldd}.
     *
     * @return observed libc identity, or empty when unverifiable
     */
    private static Optional<String> processLibc() {
        boolean glibc = false;
        // Inspect this process's actual mappings; never launch ldd or trust a host-CPU probe.
        try (final BufferedReader reader = new BufferedReader(new FileReader("/proc/self/maps"))) {
            String line;
            while ((line = reader.readLine()) != null) {
                if (line.contains("ld-musl-") || line.contains("/libc.musl-")) return Optional.of("musl");
                if (line.contains("/libc.so.6") || line.contains("/libc-2.") || line.contains("/ld-linux-")) glibc = true;
            }
        } catch (final IOException | SecurityException ignored) {
            return Optional.empty();
        }
        return glibc ? Optional.of("glibc") : Optional.empty();
    }
    private static UnsatisfiedLinkError unsupported(final Properties properties,
            final Optional<String> libc, final String reason) {
        return new UnsatisfiedLinkError("Barry native platform: " + reason + "; os.name="
                + properties.getProperty("os.name") + ", os.arch=" + properties.getProperty("os.arch")
                + ", data.model=" + properties.getProperty("sun.arch.data.model") + ", libc=" + libc.orElse("unknown")
                + ". Supported: macOS 11+ x86_64/arm64, glibc Linux x86_64/arm64, Windows 10+ x86_64/arm64, Android API24+ arm64-v8a/x86_64.");
    }
}
