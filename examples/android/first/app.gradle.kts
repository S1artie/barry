// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
import com.android.build.gradle.internal.scope.InternalArtifactType
import java.util.zip.ZipEntry
import java.util.zip.ZipFile
import java.util.zip.ZipOutputStream
import org.gradle.api.artifacts.component.ProjectComponentIdentifier

buildscript {
    if (providers.gradleProperty("sample").orNull == "kotlin") {
        // Select the compiler for AGP's built-in Kotlin, not a second Android plugin.
        dependencies { classpath("org.jetbrains.kotlin:kotlin-gradle-plugin:2.3.20") }
    }
}

plugins { id("com.android.application") version "9.5.1" }

val product = rootProject.file(providers.gradleProperty("barryProduct").get())
val route = providers.gradleProperty("route").get()
val sample = providers.gradleProperty("sample").getOrElse("java")
val camera = sample == "camera"
val nativeScan = sample == "prefab"
require(product.isFile && when (product.extension) {
    "aar" -> route == "aar" && sample in setOf("java", "kotlin", "camera", "prefab")
    "jar" -> route in setOf("packaged", "private") && sample == "java"
    else -> false
}) { "Select one supported local product, sample and loading route" }

val prepared = layout.buildDirectory.dir("barry/$route").get().asFile
val fixture = rootProject.file("../barry.png")
val raw = rootProject.file("../barry.gray")
val checker = rootProject.file("check_android.py")
val cases = listOf("other", "multiple", "binary", "blank").map { rootProject.file("../cases/$it.png") }
val python = providers.gradleProperty("barryPython").orElse(providers.environmentVariable("BARRY_PYTHON"))
    .getOrElse(if (System.getProperty("os.name").startsWith("Windows")) "python.exe" else "python3")
val stageBarry = tasks.register<Exec>("stageBarry") {
    inputs.files(product, checker, fixture, raw, cases)
    inputs.property("route", route)
    outputs.dir(prepared)
    commandLine(python, checker, product, "--route", route, "stage", prepared)
    doLast {
        fixture.copyTo(prepared.resolve("assets/barry.png"), overwrite = true)
        raw.copyTo(prepared.resolve("assets/barry.gray"), overwrite = true)
        cases.forEach { it.copyTo(prepared.resolve("assets/cases/${it.name}"), overwrite = true) }
    }
}
tasks.named("preBuild") { dependsOn(stageBarry) }
if (nativeScan) {
    tasks.matching { it.name.startsWith("buildCMake") }.configureEach { dependsOn(stageBarry) }
}

android {
    namespace = if (camera) "de.firehead.barry.camerax" else "org.example.barry"
    compileSdk = 36
    buildToolsVersion = "36.0.0"
    defaultConfig {
        applicationId = if (camera) "de.firehead.barry.camerax" else "org.example.barry"
        minSdk = 24
        targetSdk = 36
        versionCode = 1
        versionName = "1.0"
        ndk { abiFilters += listOf("arm64-v8a", "x86_64") }
        manifestPlaceholders["launcher"] = if (sample == "kotlin") "example.FirstKotlin" else "example.FirstActivity"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        testInstrumentationRunnerArguments["route"] = route
        if (nativeScan) {
            externalNativeBuild.cmake.arguments += listOf("-DANDROID_STL=none", "-DCONTRACT_DIR=$prepared")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_1_8
        targetCompatibility = JavaVersion.VERSION_1_8
    }
    packaging {
        jniLibs {
            useLegacyPackaging = true
            keepDebugSymbols += "**/libbarry.so"
        }
        if (route == "packaged") resources.excludes += "META-INF/barry/native/**"
    }
    sourceSets.getByName("main") {
        if (sample == "kotlin") kotlin.srcDir("src/kotlin/kotlin")
        java.srcDir(if (route == "private") "src/private/java" else "src/packaged/java")
        if (sample != "kotlin") java.srcDir(if (nativeScan) "src/prefab/java" else "src/still/java")
        assets.srcDir(prepared.resolve("assets"))
        if (route == "packaged") jniLibs.srcDir(prepared.resolve("jniLibs"))
        if (camera) {
            java.srcDir("src/camera/java")
            manifest.srcFile("src/camera/AndroidManifest.xml")
        }
    }
    if (camera) sourceSets.getByName("androidTest").java.srcDir("src/cameraTest/java")
    if (nativeScan) {
        ndkVersion = "27.2.12479018"
        buildFeatures.prefab = true
        externalNativeBuild.cmake {
            path = file("src/prefab/cpp/CMakeLists.txt")
            version = "3.22.1"
        }
    }
    buildTypes.getByName("release") {
        isMinifyEnabled = true
        proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "app.pro")
    }
}

// AGP 9.5.1 filters every .so before merging Java resources. Only the private
// route needs the original classloader entries, before APK alignment/signing.
abstract class PrivateRuntimeResources : DefaultTask() {
    @get:InputFile abstract val merged: RegularFileProperty
    @get:InputFile abstract val runtime: RegularFileProperty
    @get:OutputFile abstract val output: RegularFileProperty

    @TaskAction fun merge() {
        ZipOutputStream(output.get().asFile.outputStream().buffered()).use { dest ->
            fun copy(source: ZipFile, entry: ZipEntry) {
                dest.putNextEntry(ZipEntry(entry.name).apply { time = 0 })
                source.getInputStream(entry).use { it.copyTo(dest) }
                dest.closeEntry()
            }
            ZipFile(merged.get().asFile).use { input ->
                input.entries().asSequence().forEach { copy(input, it) }
            }
            ZipFile(runtime.get().asFile).use { input ->
                for (target in listOf("arm64", "x86_64")) {
                    val path = "META-INF/barry/native/android-$target/libbarry.so"
                    copy(input, requireNotNull(input.getEntry(path)) { "Missing $path" })
                }
            }
        }
    }
}

androidComponents.onVariants { variant ->
    variant.packaging.jniLibs.useLegacyPackagingFromBundle.set(true)
    if (route == "private") {
        val merge = tasks.register<PrivateRuntimeResources>("${variant.name}PrivateRuntime") {
            dependsOn(stageBarry)
            runtime.set(product)
        }
        variant.artifacts.use(merge)
            .wiredWithFiles(PrivateRuntimeResources::merged, PrivateRuntimeResources::output)
            .toTransform(InternalArtifactType.MERGED_JAVA_RES)
    }
}

dependencies {
    implementation(files(product))
    if (camera) {
        listOf("core", "camera2", "lifecycle", "view").forEach {
            implementation("androidx.camera:camera-$it:1.6.2")
        }
        implementation("androidx.activity:activity:1.9.3")
    }
    androidTestImplementation("androidx.test:core:1.7.0")
    androidTestImplementation("androidx.test:runner:1.7.0")
    androidTestImplementation("androidx.test.ext:junit:1.3.0")
    // AGP locks instrumentation to the app's CameraX graph when it is present.
    if (!camera) constraints {
        androidTestImplementation("androidx.annotation:annotation:1.9.1")
        androidTestImplementation("androidx.lifecycle:lifecycle-common:2.7.0")
        androidTestImplementation("org.jetbrains.kotlinx:kotlinx-coroutines-core:1.9.0")
    }
}

// Assembly alone need not fetch the Android Test Platform used by connectedDebugAndroidTest.
// Resolve these host tools explicitly during connected preparation, not when Studio syncs.
tasks.register("prepareExampleDependencies") {
    val host = when (val os = System.getProperty("os.name")) {
        "Linux" -> "linux"
        "Mac OS X" -> "osx"
        else -> if (os.startsWith("Windows")) "windows" else error("Unsupported Android build host: $os")
    }
    val tools = configurations.detachedConfiguration(
        dependencies.create("com.android.tools.build:aapt2:9.5.1-16666295:$host@jar"),
        dependencies.create("com.android.tools.lint:lint-gradle:32.5.1"),
        dependencies.create("com.android.tools.utp:gradle-work-action:32.5.1")
    )
    val runner = configurations.filter {
        it.isCanBeResolved && it.name.startsWith("_internal-unified-test-platform-")
    }
    val artifacts = (runner + listOf(tools)).map { configuration ->
        configuration.incoming.artifactView {
            componentFilter { it !is ProjectComponentIdentifier }
        }.files
    }
    inputs.files(artifacts)
    doLast {
        inputs.files.forEach { check(it.isFile) { "Missing Android build or test tool: $it" } }
    }
}
