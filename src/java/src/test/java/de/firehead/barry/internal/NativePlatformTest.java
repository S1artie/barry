// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT
package de.firehead.barry.internal;

import java.util.Optional;
import java.util.Properties;
import org.junit.Test;
import static org.junit.Assert.*;

/** Deterministic process-property tests; no physical-host architecture assumptions. */
public class NativePlatformTest {
    private Properties process(final String os, final String cpu) {
        final Properties p = new Properties();
        p.setProperty("os.name", os);
        p.setProperty("os.arch", cpu);
        p.setProperty("sun.arch.data.model", "64");
        return p;
    }
    /** Common architecture aliases map to one fixed process key on every desktop OS. */
    @Test public void aliasesSelectProcessNotHostArchitecture() {
        for (final String cpu : new String[]{"amd64", "x86_64", "x64", " AMD64 "}) {
            assertEquals("macos-x86_64", NativePlatform.select(process("Mac OS X", cpu), Optional.empty()).key());
            assertEquals("windows-x86_64", NativePlatform.select(process("Windows 11", cpu), Optional.empty()).key());
            assertEquals("linux-x86_64", NativePlatform.select(process("Linux", cpu), Optional.of("glibc")).key());
        }
        for (final String cpu : new String[]{"arm64", "aarch64", " ARM64 "}) {
            assertEquals("macos-arm64", NativePlatform.select(process("Darwin", cpu), Optional.empty()).key());
            assertEquals("windows-arm64", NativePlatform.select(process("Windows 10", cpu), Optional.empty()).key());
            assertEquals("linux-arm64", NativePlatform.select(process("Linux", cpu), Optional.of("glibc")).key());
        }
    }
    /** ART/Dalvik identification selects both supported Android ABIs before desktop libc. */
    @Test public void androidIsDetectedBeforeLinuxAndLibc() {
        final Properties p = process("Linux", "aarch64");
        p.setProperty("java.vm.name", "Dalvik");
        assertEquals("android-arm64", NativePlatform.select(p, Optional.of("musl")).key());
        p.setProperty("java.vm.name", "ART");
        assertEquals("android-arm64", NativePlatform.select(p, Optional.empty()).key());
        p.setProperty("java.vm.name", "Other VM");
        p.setProperty("java.runtime.name", "Android Runtime");
        assertEquals("android-arm64", NativePlatform.select(p, Optional.empty()).key());
        assertEquals("libbarry.so", NativePlatform.select(p, Optional.empty()).fileName());
        assertTrue(NativePlatform.select(p, Optional.empty()).isAndroid());
        p.setProperty("os.arch", "amd64");
        assertEquals("android-x86_64", NativePlatform.select(p, Optional.of("musl")).key());
        assertTrue(NativePlatform.select(p, Optional.empty()).isAndroid());
    }
    private UnsatisfiedLinkError unsupported(final Properties p, final Optional<String> libc) {
        return assertThrows(UnsatisfiedLinkError.class, () -> NativePlatform.select(p, libc));
    }
    /** Unknown, 32-bit and non-glibc desktop configurations fail with setup context. */
    @Test public void unsupportedLibcCpuOsAndBitnessAreActionable() {
        assertTrue(unsupported(process("Linux", "aarch64"), Optional.of("musl"))
                .getMessage().contains("libc=musl"));
        assertTrue(unsupported(process("Linux", "amd64"), Optional.empty())
                .getMessage().contains("libc=unknown"));
        unsupported(process("Mac OS X", "x86"), Optional.empty());
        unsupported(process("Linux", "riscv64"), Optional.of("glibc"));
        unsupported(process("FreeBSD", "amd64"), Optional.of("glibc"));
        Properties p = process("Windows 11", "amd64");
        p.setProperty("sun.arch.data.model", "32");
        unsupported(p, Optional.empty());
        p = process("Linux", "x86");
        p.setProperty("java.vm.name", "Dalvik");
        unsupported(p, Optional.of("glibc"));
    }

    /** Exact ordered pairs, the desktop aggregate and the full staging scope are independently valid. */
    @Test public void exactOrderedDistributionScopes() {
        for (final String pair : new String[]{"macos-x86_64,macos-arm64", "linux-x86_64,linux-arm64",
                "windows-x86_64,windows-arm64", "android-arm64,android-x86_64"}) {
            assertTrue(pair, NativePlatform.isDistributionScope(pair));
            final String[] keys = pair.split(",");
            assertFalse(NativePlatform.isDistributionScope(keys[1] + "," + keys[0]));
            assertFalse(NativePlatform.isDistributionScope(keys[0]));
            assertFalse(NativePlatform.isDistributionScope(pair + ","));
        }
        assertTrue(NativePlatform.isDistributionScope(String.join(",", NativePlatform.keys())));
        assertTrue(NativePlatform.isDistributionScope(String.join(",", NativePlatform.keys().subList(0, 6))));
        assertFalse(NativePlatform.isDistributionScope(
                String.join(",", NativePlatform.keys().subList(2, 8))));
        assertFalse(NativePlatform.isDistributionScope("macos-x86_64,linux-arm64"));
        assertFalse(NativePlatform.isDistributionScope(null));
    }
    /** The actual test VM is supported and the release allowlist has exactly eight keys. */
    @Test public void actualRuntimeSelectsOneDeclaredVariant() {
        assertTrue(NativePlatform.keys().contains(NativePlatform.current().key()));
        assertEquals(java.util.Arrays.asList("macos-x86_64", "macos-arm64",
                "linux-x86_64", "linux-arm64", "windows-x86_64", "windows-arm64",
                "android-arm64", "android-x86_64"), NativePlatform.keys());
    }
}
