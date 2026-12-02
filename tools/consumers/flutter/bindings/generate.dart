// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import 'dart:io';

import 'package:ffigen/ffigen.dart';

const _coreExports = {
  'barry_abi_version',
  'barry_options_contract_version',
  'barry_supported_symbologies',
  'barry_clock_now',
  'barry_scanner_new',
  'barry_scanner_free',
  'barry_scanner_execution_info',
  'barry_scan_gray',
  'barry_find_regions_gray',
  'barry_decode_regions_gray',
  'barry_barcode_data_bar',
  'barry_barcode_dotcode',
  'barry_barcode_ean_upc',
  'barry_barcode_itf',
  'barry_barcode_han_xin',
};

const _license = '''// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
''';

Future<void> main(List<String> args) async {
  final [project, libclang, resourceDir, macSdk] = args;
  final root = Directory(project).absolute.uri;
  final coreHeader = root.resolve('bindings/c/barry.h');
  final ownerHeader = root.resolve('src/flutter/native/owner.h');
  final scratch = Directory.current.uri;
  final coreBindings = scratch.resolve('ffi.g.dart');
  final ownerBindings = scratch.resolve('owner.g.dart');
  final coreSymbols = scratch.resolve('core.symbols.yaml');

  Input input(Uri header) => Input(
    entryPoints: [header],
    include: (path) => path == header,
    compilerOptions: [
      '-x', 'c', '-std=c11',
      '-target', 'arm64-apple-macosx12.0',
      '-resource-dir', resourceDir,
      '-isysroot', macSdk,
      '-I', File.fromUri(coreHeader).parent.path,
    ],
  );

  final library = File(libclang).absolute.uri;
  await FfiGenerator(
    input: input(coreHeader),
    output: Output(
      dart: DartOutput(path: coreBindings),
      style: const NativeExternalBindings(assetId: 'package:barry/barry_core'),
      preamble: _license,
      symbolFile: SymbolFile(Uri.parse('package:barry/src/ffi.g.dart'), coreSymbols),
    ),
    // Both C char fields contain counted bytes, never signed numeric values.
    importType: (node) => node.originalName == 'char'
        ? ImportedType(const LibraryImport('ffi', 'dart:ffi'), 'Uint8', 'int', 'char')
        : null,
    visitors: [
      Visitor(
        func: (node) => node.isIncluded = _coreExports.contains(node.originalName),
        struct: (node) => node.isIncluded =
            node.originalName.startsWith('Barry') && node.originalName != 'BarryScanner',
        unnamedEnumConstant: (node) => node.isIncluded = node.originalName.startsWith('BARRY_'),
      ),
    ],
  ).generate(libclangDylib: library);
  await FfiGenerator(
    input: input(ownerHeader),
    output: Output(
      dart: DartOutput(path: ownerBindings),
      style: const NativeExternalBindings(assetId: 'package:barry/barry_owner'),
      preamble: _license,
    ),
    importType: importFromSymbolFile(coreSymbols),
    visitors: [
      Visitor(
        func: (node) => node.isIncluded = node.originalName.startsWith('barry_owner_'),
        struct: (node) => node.isIncluded =
            node.originalName.startsWith('BarryOwner') && node.originalName != 'BarryOwner',
        unnamedEnumConstant: (node) => node.isIncluded = node.originalName.startsWith('BARRY_OWNER_'),
      ),
    ],
  ).generate(libclangDylib: library);

  final outputDirectory = root.resolve('src/flutter/lib/src/');
  for (final bindings in [coreBindings, ownerBindings]) {
    final name = bindings.pathSegments.last;
    File.fromUri(bindings).copySync(outputDirectory.resolve(name).toFilePath());
  }
}
