# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Detached thin-JAR launch and Android-only JAR examples."""
import json
from pathlib import Path

from artifact_readme import APPLE_HOLD, NATIVE_ACCESS, UNSIGNED
import sdk_android
import sdk_contract


FIRST = Path(__file__).resolve().parents[1] / "examples/java/first"
_IMAGE_INPUT = FIRST.parent / "src/main/java/de/firehead/barry/examples/ImageInput.java"
_DESKTOP = "examples/desktop/src/main/java/example"
_INSTALL = ("org.apache.maven.plugins:maven-install-plugin:3.1.3:install-file "
            "-Dfile=java/all/barry-all.jar -DpomFile=java/all/pom.xml "
            "-Dsources=java/common/barry-sources.jar -Djavadoc=java/common/barry-javadoc.jar")


def _runtime_guide(version: str) -> str:
    return f"""# Barry Java SDK

Library release: `{version}`.

Start with the [thin application](../examples/README.md) for a raw scan,
then try [your own images](../examples/README.md#scan-your-own-images).
The separate process protocol launcher and its matching runtime copy are now
only in standalone/raw builds. Use that complete selection for protocol checks;
neither file is an SDK prerequisite.

## Choose one runtime

Choose the **running JVM's** OS and CPU, including under translation.
All desktop JARs support x86_64 and arm64 processes, Java 8 bytecode and AWT.
Minimum native targets: {sdk_contract.desktop_floors()}.

| Runtime and install guide | Use on | Matching Maven descriptor |
| --- | --- | --- |
| [barry-all](all/README.md) | All three desktop systems | [POM](all/pom.xml) |
| [barry-linux](linux/README.md) | glibc Linux | [POM](linux/pom.xml) |
| [barry-macos](macos/README.md) | macOS | [POM](macos/pom.xml) |
| [barry-windows](windows/README.md) | Windows | [POM](windows/pom.xml) |
| [barry-android](android/README.md) | Android API {sdk_contract.ANDROID_API}+ arm64-v8a or x86_64; CameraX adapter | [POM](android/pom.xml) |

`de.firehead.barry:barry-all:{version}` is desktop only. For a smaller deployment,
change the artifact ID, directory, POM and JAR **together**. Never combine
variants on a classpath or in an OSGi runtime. Attach the [shared sources,
Javadoc and notices](common/README.md) for inspection, not as dependencies.
The Javadoc covers all adapters; extract `common/barry-javadoc.jar` and open
`index.html` offline. See [local Maven and Gradle setup](../examples/README.md#desktop-build-tools)
before using offline install commands.

For Android use the [packaged JAR route](../examples/README.md#android-only-jar-two-exclusive-alternatives)
or, preferably for new apps, the separate AAR kit **instead**. Don't mix these or
substitute an AAR's `classes.jar` for the local runtime JAR.
Prefer packaged JNI. Where policy permits private extraction, each load uses
a fresh, verified copy under a process-lifetime lease. Later private loads
can reclaim recognizable abandoned copies, not legacy or uncertain files.
Stop **all** app processes before manually clearing the dedicated legacy
Barry code cache; never sweep a shared cache or delete live libraries.

## Input and format selection

`Scanner.scanGray` borrows unsigned 8-bit luminance (black 0), each axis
1..65535, at most 100 million pixels. Stride is in bytes and at least the width.
From the byte offset supply at least `(height - 1) * stride + width` bytes
(check in widened arithmetic). Keep them unchanged until return.
For an already oriented `BufferedImage image`, use `ScannerAWT` directly.
It uses existing coordinates, borrows standard gray storage when possible,
and composites transparency over white. It neither reads files nor rotates EXIF.
Use the same owner across a sequence, off the UI thread:

```java
import de.firehead.barry.ScannerAWT;
import de.firehead.barry.input.ScanOptions;
import de.firehead.barry.input.symbologies.Code39Options;
import de.firehead.barry.input.symbologies.QrOptions;
import de.firehead.barry.output.DecodingResult;

// Inside a method with Iterable<BufferedImage> frames:
final ScanOptions options = ScanOptions.builder().budgetMs(500)
        .symbologies(Code39Options.defaults(), QrOptions.defaults()).build();
try (final ScannerAWT scanner = new ScannerAWT()) {{
    for (final java.awt.image.BufferedImage image : frames) {{
        final DecodingResult result = scanner.scan(image, options);
        System.out.println(ScanReport.describeFrame(result));
    }}
}}
```

Use [ScanReport](../examples/desktop/src/main/java/example/ScanReport.java)
in the same package. Omit `symbologies` to enable every supported family with
defaults. Calling `symbologies()` explicitly enables none. Configure subtypes
and policies with the builders under `input.symbologies`. Defaults ignore EAN/UPC
supplements and don't restrict ITF lengths. `getDetails()` yields:

| Family | Details class |
| --- | --- |
| `CODE_39`, `CODE_93`, `CODE_128` | `LinearDetails` |
| `EAN_UPC` | `EanUpcDetails` |
| `ITF` | `ItfDetails` |
| `GS1_DATABAR` | `DataBarDetails` |
| `QR_CODE` | `QRDetails` |
| `DATA_MATRIX` | `DataMatrixDetails` |
| `PDF417` (including MicroPDF417) | `Pdf417Details` |
| `AZTEC` | `AztecDetails` |
| `MAXICODE` | `MaxiCodeDetails` |
| `DOTCODE` | `DotCodeDetails` |
| `HAN_XIN` | `HanXinDetails` |

`findRegionsGray` proposes geometry, **not** reads. Decode supplied regions
with `RegionDecoder.decodeRegionsGray` on the same frame and orientation.
These are separate calls with separate budgets; use each read's own geometry,
not a positional pairing with proposals.

## Loading, troubleshooting and upgrades

{NATIVE_ACCESS} Keep one complete JAR; no native path overrides, model
downloads or other Barry packages are needed. The loader verifies and loads
the process-specific resource by absolute path. Provide a private writable,
executable local temporary filesystem (for example
`"-Djava.io.tmpdir=/absolute/private/tmp"` before `-cp`).

- `IOException`: check the path, codec, dimensions and EXIF metadata.
  `IllegalArgumentException`: fix input, family or budget before another request.
- `NoClassDefFoundError`: check both classpath entries, their separator and
  `java.desktop` for images. Maven installation doesn't change a launch classpath.
- `UnsatisfiedLinkError`: inspect its cause. For “Unsupported operating system
  or architecture for this Barry distribution” compare `os.name` and `os.arch`
  from `java -XshowSettings:properties -version` with the table. Otherwise check
  permissions, system libraries, integrity and native access. Fix deployment and
  **restart the process** after a cached failure. No automatic fallback.
- `IllegalStateException` on a failed or closed owner: retire it. Never replay
  a failed frame or treat an exception as an empty result.

This release uses {sdk_contract.native_label(jni=True)}. Drain pending work and
close owners before upgrading, including before OSGi bundle updates. Replace the
whole runtime and matching attachments, recompile, restart the process and rerun
the fixture. Do not mix generations or replace an embedded library separately.

## Redistribution

Keep `META-INF/LICENSE` (Barry MIT) and `META-INF/barry/notices/` accessible
with your application. Only `barry-all`, `barry-macos` and copies of those JARs
here contain Apple binaries.

{APPLE_HOLD}

{UNSIGNED}
"""


def _build_tools() -> str:
    maven = json.loads(Path(__file__).with_name("native-provision.json").read_bytes())["downloads"]["maven"]
    return f"""## Desktop build tools

These are alternatives to `javac`, not additional requirements. From the
**SDK root** use JDK 17 (`JAVA_HOME` and `PATH`), not the Android project or
its Gradle installation. Prepare the chosen tool on a connected workstation,
then keep the same verified installation and cache for disconnected use.

### Gradle

Install the [Gradle 8.9 binary distribution](https://services.gradle.org/distributions/gradle-8.9-bin.zip)
locally. Before extracting, compare SHA-256 with
`d725d707bfabd4dfdc958c624003b3c80accc03f7037b5122c4b1d0ef15cecab`
(`shasum -a 256`, `sha256sum` or PowerShell `Get-FileHash`).
Put its `bin` directory on `PATH`; verify `gradle --version` reports 8.9 and
JDK 17. The [build](desktop/build.gradle) uses the built-in Java plugin and
a file dependency, so **no cache warming, wrapper or repository** is needed.
Run offline even the first time:

```sh
gradle --offline -p examples/desktop jar
java -cp "examples/desktop/build/libs/first.jar:java/all/barry-all.jar" example.FirstScan examples/barry.gray
```

```powershell
gradle.bat --offline -p examples/desktop jar
java -cp "examples/desktop/build/libs/first.jar;java/all/barry-all.jar" example.FirstScan examples/barry.gray
```

### Maven

Install [Apache Maven {maven['version']}]({maven['url']}) locally (Windows:
extract the tar.gz with `tar.exe`). Before extracting, verify SHA-256
`{maven['sha256']}` as above. Put its `bin` on `PATH` and check `mvn -version`.
Use a **fresh** `.m2-desktop` inside this extraction, not a shared repository
with another same-version Barry. The [app POM](desktop/pom.xml) pins resources
3.3.1 and compiler 3.13.0. Online preparation fetches only Maven plugins and
their dependencies. Install the supplied JAR, POM and both attachments first;
never try to resolve Barry online. Stop if a command fails.

POSIX preparation (network enabled):

```sh
repo="-Dmaven.repo.local=$PWD/.m2-desktop"
mkdir .m2-desktop &&
mvn -B "$repo" {_INSTALL} &&
mvn -B "$repo" -f examples/desktop/pom.xml compile
```

PowerShell preparation (network enabled):

```powershell
New-Item -ItemType Directory .m2-desktop -ErrorAction Stop
$repo = "-Dmaven.repo.local=$PWD/.m2-desktop"
mvn.cmd -B $repo {_INSTALL}
if ($LASTEXITCODE) {{ throw 'Maven install-file failed' }}
mvn.cmd -B $repo -f examples/desktop/pom.xml compile
if ($LASTEXITCODE) {{ throw 'Maven compile failed' }}
```

For a disconnected machine transfer the complete prepared `.m2-desktop`
(including hidden files) beside `examples/` **after** verifying a fresh SDK.
From that SDK root reinstall this SDK's own bytes and compile offline:

```sh
repo="-Dmaven.repo.local=$PWD/.m2-desktop"
mvn -B -o "$repo" {_INSTALL} &&
mvn -B -o "$repo" -f examples/desktop/pom.xml compile &&
java -cp "examples/desktop/target/classes:java/all/barry-all.jar" example.FirstScan examples/barry.gray
```

```powershell
$repo = "-Dmaven.repo.local=$PWD/.m2-desktop"
mvn.cmd -B -o $repo {_INSTALL}
if ($LASTEXITCODE) {{ throw 'Offline install failed; check the prepared repository' }}
mvn.cmd -B -o $repo -f examples/desktop/pom.xml compile
if ($LASTEXITCODE) {{ throw 'Offline compile failed; check the prepared repository' }}
java -cp "examples/desktop/target/classes;java/all/barry-all.jar" example.FirstScan examples/barry.gray
```

An offline plugin-resolution error means the prepared repository or its
repository settings are missing or incomplete. Repeat **both** preparation
steps in a fresh cache on the connected machine with the same Maven settings;
do not drop `-o` offline. A missing Barry dependency means check the local
install step, repository path and exact release. Neither is a failed scan.
"""


def files(version: str) -> dict[str, bytes]:
    guide = f"""# Launch a thin application with Barry {version}

Use JDK 17+ or JDK 8 and **one** [runtime](../java/README.md) for your
64-bit JVM. Start with `java/all/barry-all.jar` on macOS, glibc Linux or
Windows. No network or build system is needed. Android instead uses the
[Android-only JAR](#android-only-jar-two-exclusive-alternatives).

## First scan

From the verified SDK root use a fresh classes directory. On JDK 8 omit
`--release 8` from `javac`. {NATIVE_ACCESS}

macOS or Linux:

```sh
runtime=java/all/barry-all.jar
mkdir classes
javac --release 8 -cp "$runtime" -d classes examples/desktop/src/main/java/example/*.java
jar cf first.jar -C classes .
java -cp "first.jar:$runtime" example.FirstScan examples/barry.gray
```

Windows PowerShell:

```powershell
$runtime = 'java/all/barry-all.jar'
New-Item -ItemType Directory classes -ErrorAction Stop
$src = 'examples/desktop/src/main/java/example'
javac --release 8 -cp $runtime -d classes "$src/FirstScan.java" "$src/ScanReport.java" "$src/ScanImages.java" "$src/ImageInput.java"
jar cf first.jar -C classes .
java -cp "first.jar;$runtime" example.FirstScan examples/barry.gray
```

Expect `CODE_39: BARRY`, then completion and stop information.
[FirstScan](desktop/src/main/java/example/FirstScan.java) submits all
405 × 100 bytes of [barry.gray](barry.gray), stride 405, without hints or a
time limit. An incorrect length or a missing or wrong read fails this check.
`first.jar` contains only the app. Launch with `-cp`, not `-jar` (which ignores
`-cp`). To substitute a smaller runtime set `runtime` **before** compiling:
Linux `java/linux/barry-linux.jar`, macOS `java/macos/barry-macos.jar`, or
Windows `java/windows/barry-windows.jar`. Keep the same choice at launch.

## Scan your own images

Use the same shell and `runtime` as above. Replace the paths with one or more
PNG/JPEG files in submission order. `ALL` uses default settings; use an exact
[family name](../java/README.md#input-and-format-selection) to narrow the search.
The second argument is a **positive millisecond budget per submission**.

```sh
java -cp "first.jar:$runtime" example.ScanImages ALL 5000 examples/cases/other.png examples/cases/blank.png
java -cp "first.jar:$runtime" example.ScanImages CODE_39 500 examples/barry.png
```

```powershell
java -cp "first.jar;$runtime" example.ScanImages ALL 5000 examples/cases/other.png examples/cases/blank.png
java -cp "first.jar;$runtime" example.ScanImages CODE_39 500 examples/barry.png
```

[ImageInput](desktop/src/main/java/example/ImageInput.java) uses ImageIO
(`java.desktop`, no display required), validates the first frame's dimensions,
applies EXIF orientation, composites alpha over white and converts to luminance.
[ScanImages](desktop/src/main/java/example/ScanImages.java) reuses one scanner
serially. File decoding precedes each new public-entry monotonic clock. The
budget covers validation, waiting, recognition and independent result creation;
it isn't a hard return-time guarantee. Pixels stay stable through synchronous
return. The result survives reuse and close. No automatic retry or budget reset.

[ScanReport](desktop/src/main/java/example/ScanReport.java) shows all committed
reads for the numbered frame, **including partials**. Bounds are clipped
`[left, top, right, bottom]` with exclusive right/bottom. Corner pairs are
clockwise from the topmost then leftmost vertex, **unclipped**, x right and y
down. Use only that same oriented frame for overlays, never the next preview.
Quoted text uses Unicode escapes for controls and non-ASCII. `""` is available
empty text, not `<unavailable>`. Exact payloads are independently counted hex
bytes; keep DataBar packets separate. Re-encoding QR text cannot recover its
original segments. Treat all decoded content as data, never commands.

`Complete` with no read means no read this run. `Partial` with no read means
none before the stop. Neither proves absence. Try a 1 ms budget for a deadline
without searching, or [multiple](cases/multiple.png) and [binary](cases/binary.png)
inputs with `ALL 5000`. These outcomes exit zero. An invalid argument or file,
setup failure or owner error stops the batch with a nonzero exit; see
[diagnostics and upgrades](../java/README.md#loading-troubleshooting-and-upgrades).

{_build_tools()}
{sdk_android.jar_guide()}
"""
    pom = f"""<project xmlns="http://maven.apache.org/POM/4.0.0">
  <modelVersion>4.0.0</modelVersion>
  <groupId>example</groupId><artifactId>first</artifactId><version>1</version>
  <dependencies>
    <dependency>
      <groupId>de.firehead.barry</groupId><artifactId>barry-all</artifactId><version>{version}</version>
    </dependency>
  </dependencies>
  <build><plugins>
    <plugin><artifactId>maven-resources-plugin</artifactId><version>3.3.1</version></plugin>
    <plugin><artifactId>maven-compiler-plugin</artifactId><version>3.13.0</version>
      <configuration><release>8</release></configuration>
    </plugin>
  </plugins></build>
</project>
"""
    return {
        "java/README.md": _runtime_guide(version).encode(),
        "examples/README.md": guide.encode(),
        **{f"{_DESKTOP}/{name}.java": (FIRST / f"{name}.java").read_bytes()
           for name in ("FirstScan", "ScanImages", "ScanReport")},
        # Share the standalone CLI's package-private normalizer in the thin app's package.
        f"{_DESKTOP}/ImageInput.java": _IMAGE_INPUT.read_bytes().replace(
            b"package de.firehead.barry.examples;", b"package example;", 1),
        "examples/desktop/pom.xml": pom.encode(),
        "examples/desktop/settings.gradle": b"rootProject.name = 'first'\n",
        "examples/desktop/build.gradle": b"""plugins { id 'java' }
dependencies { implementation files('../../java/all/barry-all.jar') }
tasks.withType(JavaCompile).configureEach { options.release = 8 }
""",
        **sdk_android.application("java/android/barry-android.jar", jar=True),
    }
