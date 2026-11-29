// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:convert';
import 'dart:io';

import 'package:code_assets/code_assets.dart';
import 'package:hooks/hooks.dart';
import 'package:native_toolchain_c/native_toolchain_c.dart';

Future<void> main(List<String> args) => build(args, (input, output) async {
  if (!input.config.buildCodeAssets) return;
  final target = input.config.code;
  final os = target.targetOS;
  final arch = target.targetArchitecture;
  final sdk = os == OS.iOS ? target.iOS.targetSdk : null;
  final cpu = switch (arch) {
    Architecture.arm64 => 'arm64',
    Architecture.x64 => 'x86_64',
    _ => null,
  };
  final key = switch ((os, cpu, sdk)) {
    (OS.macOS, final String cpu, _) => 'macos-$cpu',
    (OS.linux, final String cpu, _) => 'linux-$cpu',
    (OS.windows, final String cpu, _) => 'windows-$cpu',
    (OS.android, 'arm64', _) => 'android-arm64',
    (OS.iOS, 'arm64', IOSSdk.iPhoneOS) => 'ios-device-arm64',
    (OS.iOS, 'arm64', IOSSdk.iPhoneSimulator) => 'ios-simulator-arm64',
    _ => throw UnsupportedError(
      'Barry code assets: OS=$os arch=$arch SDK=${sdk ?? "n/a"}; '
      'supported: macOS/Linux glibc/Windows x64+arm64, Android arm64 API24+, '
      'iOS arm64 iphoneos+iphonesimulator iOS15+',
    ),
  };
  if (os == OS.android && target.android.targetNdkApi < 24) {
    throw UnsupportedError(
      'Barry code assets: OS=$os arch=$arch SDK API${target.android.targetNdkApi}; use API24+',
    );
  }
  if (sdk != null && target.iOS.deploymentVersion.major < 15) {
    throw UnsupportedError(
      'Barry code assets: OS=$os arch=$arch SDK=$sdk; use iOS15+',
    );
  }
  final member = switch (os) {
    OS.windows => 'barry.dll',
    OS.macOS => 'libbarry.dylib',
    OS.iOS => 'libbarry.a',
    _ => 'libbarry.so',
  };
  final runtime = input.packageRoot.resolve('runtime/$key/$member');
  final header = input.packageRoot.resolve('native/barry.h');
  for (final dependency in [
    runtime,
    header,
    input.packageRoot.resolve('native/owner.h'),
  ]) {
    if (!File.fromUri(dependency).existsSync()) {
      throw StateError(
        'Required Barry code asset missing for OS=$os arch=$arch SDK=$sdk: $dependency',
      );
    }
    output.dependencies.add(dependency);
  }
  final core = sdk == null
      ? runtime
      : await _linkIos(input, output, runtime, header, key, sdk);
  output.assets.code.add(
    CodeAsset(
      package: input.packageName,
      name: 'barry_core',
      linkMode: DynamicLoadingBundled(),
      file: core,
    ),
  );

  await CBuilder.library(
    name: 'barry_owner',
    assetName: 'barry_owner',
    sources: const ['native/owner.c'],
    includes: const ['native'],
    frameworks: const [],
    std: 'c11',
    linkModePreference: LinkModePreference.dynamic,
    flags: switch (os) {
      OS.android => const [
        '--target=aarch64-linux-android24',
        '-Wl,-z,max-page-size=16384',
        '-Wl,-z,common-page-size=16384',
      ],
      OS.linux => const ['-pthread'],
      // Flutter 3.50.0 sends 13 to native hooks while its engine and app
      // template target macOS 12. Barry's bridge does not require 13 APIs.
      OS.macOS => const ['-mmacosx-version-min=12.0', '-Wl,-headerpad,0x100'],
      OS.iOS => const ['-Wl,-headerpad,0x100'],
      _ => const [],
    },
  ).run(input: input, output: output);
});

Future<Uri> _linkIos(
  BuildInput input,
  BuildOutputBuilder output,
  Uri archive,
  Uri header,
  String key,
  IOSSdk sdk,
) async {
  final settings = input.packageRoot.resolve('runtime/$key/link-settings.json');
  output.dependencies.add(settings);
  final metadata = jsonDecode(
    await File.fromUri(settings).readAsString(),
  ) as Map<String, Object?>;
  final simulator = sdk == IOSSdk.iPhoneSimulator;
  if (metadata['target'] != key ||
      metadata['triple'] !=
          (simulator ? 'aarch64-apple-ios-sim' : 'aarch64-apple-ios')) {
    throw StateError(
      'Mismatched linkage metadata for OS=ios arch=arm64 SDK=$sdk',
    );
  }
  final linkerFlags = (metadata['native_static_libs'] as String).trim().split(
    RegExp(r'\s+'),
  );
  if (linkerFlags.isEmpty ||
      linkerFlags.any(
        (flag) => !RegExp(r'^-l[A-Za-z0-9_+.-]+$').hasMatch(flag),
      )) {
    throw StateError('Invalid recorded iOS static link libraries for $sdk');
  }
  final sdkRoot = await _xcrun(sdk, ['--show-sdk-path']);
  final version = input.config.code.iOS.deploymentVersion;
  final minimum = '${version.major}.${version.minor}.${version.patch}';
  final out = input.outputDirectory;
  await Directory.fromUri(out).create(recursive: true);
  final dylib = out.resolve('libbarry.dylib');
  final exports = out.resolve('barry.exports');
  final text = await File.fromUri(header).readAsString();
  final names = RegExp(
    r'^[A-Za-z_][^\n;{}]*?\b(barry_[A-Za-z0-9_]+)\s*\([^;{}]*\);',
    multiLine: true,
  ).allMatches(text).map((match) => '_${match.group(1)}').toList()..sort();
  if (names.isEmpty) throw StateError('Barry C ABI export list is empty');
  await File.fromUri(exports).writeAsString('${names.join('\n')}\n');
  await _xcrun(sdk, [
    'clang',
    '-dynamiclib',
    '-target',
    'arm64-apple-ios$minimum${simulator ? "-simulator" : ""}',
    '-isysroot',
    sdkRoot,
    '-Xlinker',
    '-force_load',
    '-Xlinker',
    archive.toFilePath(),
    '-Xlinker',
    '-exported_symbols_list',
    '-Xlinker',
    exports.toFilePath(),
    '-Wl,-install_name,@rpath/libbarry.dylib',
    '-Wl,-headerpad,0x100',
    ...linkerFlags,
    '-o',
    dylib.toFilePath(),
  ]);
  return dylib;
}

Future<String> _xcrun(IOSSdk sdk, List<String> arguments) async {
  final command = ['--sdk', sdk.type, ...arguments];
  final result = await Process.run('xcrun', command);
  if (result.exitCode != 0) {
    throw StateError(
      'xcrun ${command.join(" ")} failed (${result.exitCode}): ${result.stdout}${result.stderr}',
    );
  }
  return (result.stdout as String).trim();
}
