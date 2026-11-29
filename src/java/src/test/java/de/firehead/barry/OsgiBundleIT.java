// MIT License - see LICENSE file in the project root for details.
// Copyright (c) 2026 Barry contributors
// SPDX-License-Identifier: MIT
package de.firehead.barry;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.HashMap;
import java.util.Map;
import java.util.Optional;
import java.util.jar.Attributes;
import java.util.jar.JarEntry;
import java.util.jar.JarOutputStream;
import java.util.jar.Manifest;
import org.apache.felix.framework.FrameworkFactory;
import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;
import org.osgi.framework.Bundle;
import org.osgi.framework.BundleException;
import org.osgi.framework.Constants;
import org.osgi.framework.FrameworkEvent;
import org.osgi.framework.FrameworkUtil;
import org.osgi.framework.launch.Framework;
import static org.junit.Assert.*;

/** Resolves and executes the actual packaged runtime, without launcher package exports. */
public final class OsgiBundleIT {
    /** Fresh framework storage prevents resolution against another test's bundle cache. */
    @Rule public final TemporaryFolder temporary = new TemporaryFolder();

    /**
     * Public packages share one bundle identity; private transport stays unresolvable.
     *
     * @throws Exception on framework, package, consumer or JNI failure
     */
    @Test public void packagedPublicApiRunsWithoutAndroidAndSurvivesBundleRestart() throws Exception {
        runBundle("barry.bundle.path", "all");
    }

    /** The host-specific desktop alternative resolves and runs in a separate framework. */
    @Test public void packagedHostVariantRunsWithoutAndroid() throws Exception {
        final String key = de.firehead.barry.internal.NativePlatform.current().key();
        runBundle("barry.bundle.host.path", key.substring(0, key.indexOf('-')));
    }

    private void runBundle(final String property, final String variant) throws Exception {
        final String bundlePath = System.getProperty(property);
        assertNotNull("post-package execution must supply " + property, bundlePath);
        final String version = System.getProperty("barry.bundle.version");
        assertNotNull("post-package execution must supply the producer's Maven version", version);
        final String exactRange = "[" + version + "," + version + "]";
        final Path jar = Paths.get(bundlePath).toAbsolutePath();
        assertTrue("packaged Barry JAR missing: " + jar, Files.isRegularFile(jar));
        final Map<String, String> configuration = new HashMap<String, String>();
        configuration.put(Constants.FRAMEWORK_STORAGE, temporary.newFolder("felix").getPath());
        configuration.put(Constants.FRAMEWORK_STORAGE_CLEAN, Constants.FRAMEWORK_STORAGE_CLEAN_ONFIRSTINIT);
        // No extra system packages, boot delegation, Android exporters or launcher Barry exports.
        final Framework framework = new FrameworkFactory().newFramework(configuration);
        try {
            framework.init();
            framework.start();
            final Bundle barry = framework.getBundleContext().installBundle(jar.toUri().toString());
            assertEquals("de.firehead.barry." + variant, barry.getSymbolicName());
            assertEquals("packaged bundle version", version, barry.getVersion().toString());
            barry.start();
            assertEquals(Bundle.ACTIVE, barry.getState());
            final Bundle consumer;
            try (final InputStream input = new ByteArrayInputStream(
                    consumer("barry.public.probe", publicImports(exactRange)))) {
                consumer = framework.getBundleContext().installBundle("memory:public-consumer", input);
            }
            consumer.start();
            final ImageBoundaryTest.Fixture fixture = ImageBoundaryTest.fixture(0);
            final Object retained = execute(consumer, barry, fixture);
            final double[] retainedCorners = corners(retained);
            assertUnresolvable(framework, "barry.internal.probe", "de.firehead.barry.internal");
            assertUnresolvable(framework, "barry.old.probe", publicImports("[0.2,0.3)"));
            consumer.stop();
            barry.stop();
            assertEquals(Bundle.RESOLVED, barry.getState());
            barry.start();
            consumer.start();
            execute(consumer, barry, fixture);
            assertEquals(Optional.of("4004282542797"),
                    retained.getClass().getMethod("getText").invoke(retained));
            assertArrayEquals(retainedCorners, corners(retained), 0.0);
            consumer.stop();
            barry.stop();
        } finally {
            framework.stop();
            final FrameworkEvent stopped = framework.waitForStop(30000L);
            assertNotEquals("Felix did not stop", FrameworkEvent.WAIT_TIMEDOUT, stopped.getType());
        }
    }

    private Object execute(final Bundle consumer, final Bundle barry,
            final ImageBoundaryTest.Fixture fixture) throws Exception {
        final Class<?> entry = consumer.loadClass("org.barry.osgiconsumer.BundleConsumer");
        assertSame(consumer, FrameworkUtil.getBundle(entry));
        final Object[] values = (Object[]) entry.getMethod("run", byte[].class, int.class, int.class)
                .invoke(null, fixture.pixels, fixture.width, fixture.height);
        final String[] names = {"de.firehead.barry.Scanner", "de.firehead.barry.input.ScanOptions",
            "de.firehead.barry.output.Barcode",
            "de.firehead.barry.input.symbologies.EanUpcOptions",
            "de.firehead.barry.symbologies.Symbology", "de.firehead.barry.RegionDecoderAWT",
            "de.firehead.barry.output.ExactPayloadDetails"};
        assertEquals(names.length + 1, values.length);
        for (int i = 0; i < names.length; i++) {
            final Class<?> type = (Class<?>) values[i];
            assertEquals(names[i], type.getName());
            assertSame(barry, FrameworkUtil.getBundle(type));
            assertNotSame("launcher satisfied Barry import", getClass().getClassLoader(),
                    type.getClassLoader());
            assertSame(barry.loadClass(names[i]), type);
            assertSame(((Class<?>) values[0]).getClassLoader(), type.getClassLoader());
        }
        assertSame(barry, FrameworkUtil.getBundle(values[names.length].getClass()));
        return values[names.length];
    }

    private static double[] corners(final Object barcode) throws Exception {
        return (double[]) barcode.getClass().getMethod("getCorners").invoke(barcode);
    }

    private static String publicImports(final String range) {
        final String[] packages = {"de.firehead.barry", "de.firehead.barry.input",
            "de.firehead.barry.input.symbologies", "de.firehead.barry.output",
            "de.firehead.barry.symbologies"};
        final StringBuilder imports = new StringBuilder();
        for (final String name : packages) {
            if (imports.length() != 0) imports.append(',');
            imports.append(name).append(";version=\"").append(range).append('"');
        }
        return imports.toString();
    }

    private static void assertUnresolvable(final Framework framework, final String name,
            final String imports) throws Exception {
        final Bundle rejected;
        try (final InputStream input = new ByteArrayInputStream(consumer(name, imports))) {
            rejected = framework.getBundleContext().installBundle("memory:" + name, input);
        }
        try {
            rejected.start();
            fail("unsupported import resolved: " + imports);
        } catch (final BundleException expected) {
            assertEquals(BundleException.RESOLVE_ERROR, expected.getType());
            assertEquals(Bundle.INSTALLED, rejected.getState());
        }
    }

    private static byte[] consumer(final String name, final String imports) throws Exception {
        final Manifest manifest = new Manifest();
        final Attributes headers = manifest.getMainAttributes();
        headers.putValue("Manifest-Version", "1.0");
        headers.putValue("Bundle-ManifestVersion", "2");
        headers.putValue("Bundle-SymbolicName", name);
        headers.putValue("Bundle-Version", "1.0.0");
        headers.putValue("Import-Package", imports);
        final ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        try (final JarOutputStream archive = new JarOutputStream(bytes, manifest)) {
            if ("barry.public.probe".equals(name)) {
                final String resource = "org/barry/osgiconsumer/BundleConsumer.class";
                archive.putNextEntry(new JarEntry(resource));
                try (final InputStream input = OsgiBundleIT.class.getClassLoader()
                        .getResourceAsStream(resource)) {
                    if (input == null) throw new IllegalStateException("consumer test class missing");
                    final byte[] block = new byte[8192];
                    int count;
                    while ((count = input.read(block)) != -1) archive.write(block, 0, count);
                }
                archive.closeEntry();
            }
        }
        return bytes.toByteArray();
    }
}
