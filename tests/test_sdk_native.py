# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Native SDK link metadata and detached execution against an explicit distribution."""
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import native_tools
import sdk_fixture
import sdk_native
from release_version import library_version


class NativeLinkSettingsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.dist = Path(temporary.name)
        for key in native_tools.DESKTOP_PLATFORMS:
            path = self.dist / 'native' / key / 'link-settings.json'
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({'target': key, 'triple': native_tools.targets()[key]['triple'],
                                        'native_static_libs': '-lm "-ldl" -lm'}), encoding='utf-8')

    def compile(self, source, *, cpp=False, reject=False, flags=()):
        """Compile against the canonical header, without a native runtime."""
        path = self.dist / ('consumer.cpp' if cpp else 'consumer.c')
        path.write_text(source, encoding='utf-8')
        program = path.with_suffix('.exe' if os.name == 'nt' else '')
        include = ROOT / 'bindings/c'
        if os.name == 'nt':
            command = ['cl', '/nologo', '/std:c++17' if cpp else '/std:c11', f'/I{include}',
                       *flags, path, f'/Fe{program}']
            if cpp:
                command.insert(1, '/EHsc')
        else:
            command = ['c++' if cpp else 'cc', '-std=c++17' if cpp else '-std=c11',
                       '-I', include, *flags, path, '-o', program]
        if not shutil.which(command[0]):
            self.skipTest(f'{command[0]} not available')
        built = subprocess.run(command, cwd=self.dist, capture_output=True, text=True, timeout=30)
        diagnostic = built.stdout + built.stderr
        if reject:
            self.assertNotEqual(built.returncode, 0, command)
            self.assertIn('Barry ABI16 layout', diagnostic)
        else:
            self.assertEqual(built.returncode, 0, diagnostic)
        return program

    def test_c_and_cpp_packing_state_and_borrowed_aztec_detail(self):
        for cpp in (False, True):
            with self.subTest(cpp=cpp):
                program = self.compile(r'''
#pragma pack(push, 1)
#pragma pack(push, 8)
#include <barry.h>
struct Inside { char c; double d; };
#pragma pack(pop)
struct Outside { char c; double d; };
#pragma pack(pop)

static BarryBarcode records[2];
int main(void) {
    if (offsetof(struct Inside, d) != 8 || offsetof(struct Outside, d) != 1) return 1;
    if (sizeof(records) != 2 * 42632 || sizeof(BarrySymbologySelection) != 40 ||
        offsetof(BarryBarcode, corners) != 13088 || offsetof(BarryBarcode, aztec_info) != 17360)
        return 2;
    records[0].symbology = BARRY_PDF417;
    records[0].pdf417_info.variant = 1;
    if (barry_barcode_aztec(NULL) || barry_barcode_aztec(&records[0])) return 3;
    records[1].symbology = BARRY_AZTEC;
    records[1].aztec_info.payload_length = 1;
    records[1].aztec_info.payload[0] = 0xff;
    const BarryAztecInfo *info = barry_barcode_aztec(&records[1]);
    return info != &records[1].aztec_info || info->payload_length != 1 || info->payload[0] != 0xff;
}
''', cpp=cpp)
                subprocess.run([program], cwd=self.dist, check=True, timeout=10)

    def test_c_and_cpp_reject_enclosing_and_command_line_pack_four(self):
        for cpp in (False, True):
            with self.subTest(cpp=cpp, packing='pragma'):
                self.compile('#pragma pack(push, 4)\n#include <barry.h>\n#pragma pack(pop)\n'
                             'int main(void) { return 0; }\n', cpp=cpp, reject=True)
            with self.subTest(cpp=cpp, packing='driver'):
                self.compile('#include <barry.h>\nint main(void) { return 0; }\n',
                             cpp=cpp, reject=True, flags=('/Zp4' if os.name == 'nt' else '-fpack-struct=4',))

    @unittest.skipUnless(shutil.which('clang'), 'requires Clang modules')
    def test_clang_module_retains_nullable_selector(self):
        from native_build import MODULEMAP

        (self.dist / 'module.modulemap').write_text(MODULEMAP, encoding='utf-8')
        shutil.copyfile(ROOT / 'bindings/c/barry.h', self.dist / 'barry.h')
        source = self.dist / 'client.m'
        source.write_text('@import Barry;\n'
                          'const BarryAztecInfo *test(void) { return barry_barcode_aztec(NULL); }\n')
        subprocess.run(['clang', '-fmodules', '-fimplicit-module-maps', '-fmodules-cache-path=cache',
                        '-I.', '-fsyntax-only', source], cwd=self.dist, check=True, timeout=30)
        if sys.platform == 'darwin' and shutil.which('swiftc'):
            swift = self.dist / 'client.swift'
            swift.write_text('import Barry\n'
                             'let detail: UnsafePointer<BarryAztecInfo>? = barry_barcode_aztec(nil)\n')
            subprocess.run(['swiftc', '-typecheck', '-I.', '-module-cache-path', 'swift-cache', swift],
                           cwd=self.dist, check=True, timeout=30)

    def test_image_readers_and_counted_output_without_scanner_or_codec(self):
        for name, data in sdk_native.files('7.4.12', self.dist).items():
            if name.endswith(('.h', '.hpp')):
                (self.dist / Path(name).name).write_bytes(data)
        source = r'''
#include "images.h"
#ifdef __cplusplus
#include "scanner.hpp"
#include <type_traits>
static_assert(!std::is_copy_constructible_v<Scanner> && !std::is_copy_assignable_v<Scanner>);
static_assert(!std::is_move_constructible_v<Scanner> && !std::is_move_assignable_v<Scanner>);
#endif
int main(int argc, char **argv) {
    if (argc == 1) {
        static Results out;
        out.count = 3;
        out.stop = BARRY_LOCALIZATION_DEADLINE;
        out.records[0].symbology = BARRY_DATA_MATRIX;
        out.records[0].dm_payload[1] = 255;
        out.records[0].dm_payload_length = 2;
        out.records[1].symbology = BARRY_DATA_MATRIX;
        out.records[1].dm_info.has_text = 1;
        out.records[2].symbology = BARRY_CODE_93;
        memcpy(out.records[2].text, "A\0\"\\", 4);
        out.records[2].text_length = 4;
        out.records[2].corners[0] = -1.5;
        Raster image = {12, 12, 12, 144};
        return write_frame(7, image, &out) ? 0 : 2;
    }
    Options options;
    int first = parse(argc, argv, &options);
    if (!first) return usage(argv[0]);
    Raster image;
    uint8_t *pixels;
    int status = load(argv[first], &options, &image, &pixels);
    if (status) return status;
    hex_json(pixels, (uint32_t)image.length);
    free(pixels);
    return 0;
}
'''
        path = self.dist / 'arbitrary image'
        for cpp in (False, True):
            with self.subTest(cpp=cpp):
                program = self.compile(source, cpp=cpp)
                frame = json.loads(subprocess.check_output([program], timeout=10))
                self.assertEqual((frame['frame'], frame['complete'], frame['stop']), (7, False, 'deadline'))
                self.assertEqual([(r['text'], r['bytes']) for r in frame['records']],
                                 [(None, '00ff'), ('', ''), ('A\0"\\', None)])
                self.assertEqual(frame['records'][2]['corners'][0], -1.5)
                for header in (b'P5\n# setup\n2 2\n255\n', b'P5\r\n2 # dimensions\r\n2\r\n255\r\n'):
                    path.write_bytes(header + b'\n#\x00\xff')
                    self.assertEqual(json.loads(subprocess.check_output([program, path], timeout=10)), '0a2300ff')
                for pad in (b'', b'x', b'xy'):
                    path.write_bytes(b'12xx34' + pad)
                    raw = [program, '--raw', '2', '2', '4', path]
                    self.assertEqual(json.loads(subprocess.check_output(raw, timeout=10)), '313278783334')
                for args, content in (
                        ([], b'P2\n2 2\n255\n1234'), ([], b'P5\n2 2\n256\n1234'),
                        ([], b'P5\n0 2\n255\n'), ([], b'P5\n65536 2\n255\n'),
                        ([], b'P5\n2 2\n255\n123'), ([], b'P5\n2 2\n255\n12345'),
                        ([], b'P5\n2 2\n255#1234'), ([], b'P5\n# truncated comment'),
                        (['--raw', '2', '2', '4'], b'12xx3'), (['--raw', '2', '2', '1'], b'123'),
                        (['--raw', '2', '2', '4'], b'12xx34xxx'), (['--raw', '-1', '1', '1'], b'1'),
                        (['--raw', '2', '3', str(1 << 63)], b'12'),
                        (['--raw', '2', '5', str(1 << 62)], b'12'),
                        (['--raw', '2', '2', str(1 << 64)], b'12'),
                        (['--raw', '65535', '65535', '65535'], b'1234')):
                    with self.subTest(cpp=cpp, args=args, content=content):
                        path.write_bytes(content)
                        failed = subprocess.run([program, *args, path], capture_output=True, timeout=10)
                        self.assertEqual((failed.returncode, failed.stdout), (1, b''), failed.stderr)

    def test_driver_response_keeps_repeated_libraries_in_archive_order(self):
        files = sdk_native.files('2.3.4', self.dist)
        self.assertEqual(files['native/linux-arm64/barry-static.rsp'].splitlines(), [b'-lm', b'-ldl', b'-lm'])

    def test_wrong_process_and_options_cannot_become_consumer_link_commands(self):
        path = self.dist / 'native/windows-arm64/link-settings.json'
        settings = json.loads(path.read_bytes())
        for field, value in (('target', 'windows-x86_64'), ('triple', 'aarch64-pc-windows-msvc'),
                             ('native_static_libs', ''), ('native_static_libs', '-lm @other.rsp'),
                             ('native_static_libs', '-lm,-rpath,elsewhere')):
            with self.subTest(field=field, value=value):
                path.write_text(json.dumps({**settings, field: value}), encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'link-settings.json'):
                    sdk_native.files('2.3.4', self.dist)


@unittest.skipUnless(os.environ.get('BARRY_SDK_NATIVE_DIST'), 'select a full dist with BARRY_SDK_NATIVE_DIST')
class NativeExecutableTests(unittest.TestCase):
    """Use actual native and rust products; never build Barry or search for a system installation."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='native consumer ')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.dist = Path(os.environ['BARRY_SDK_NATIVE_DIST']).resolve(strict=True)
        system = {'Linux': 'linux', 'Darwin': 'macos', 'Windows': 'windows'}[platform.system()]
        arch = {'amd64': 'x86_64', 'x86_64': 'x86_64', 'arm64': 'arm64', 'aarch64': 'arm64'}[platform.machine().lower()]
        self.target = f'{system}-{arch}'
        self.native = self.dist / 'native' / self.target
        self.shared = native_tools.targets()[self.target]['output']
        self.exe = '.exe' if system == 'windows' else ''

    def invoke(self, *args, expected=0):
        result = subprocess.run(args, cwd=self.root, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, expected, (args, result.stdout, result.stderr))
        return result

    def test_canonical_header_across_native_apple_android_prefab_and_flutter(self):
        canonical = (ROOT / 'bindings/c/barry.h').read_bytes()
        paths = [f'native/{key}/barry.h' for key in native_tools.JNI_PLATFORMS]
        paths.extend(f'android/native/{key}/barry.h' for key in native_tools.ANDROID_PLATFORMS)
        paths.extend(f'native/ios/slices/{key}/barry.h' for key in native_tools.IOS_SLICES)
        paths.extend(f'native/ios/Barry.xcframework/{key}/Headers/barry.h'
                     for key in ('ios-arm64', 'ios-arm64_x86_64-simulator'))
        for path in [*paths, 'flutter/native/barry.h']:
            with self.subTest(path=path):
                self.assertEqual((self.dist / path).read_bytes(), canonical)
        with ZipFile(self.dist / f'android/barry-{library_version(ROOT)}.aar') as aar:
            header = 'prefab/modules/barry/include/barry.h'
            self.assertEqual(aar.namelist().count(header), 1)
            self.assertEqual(aar.read(header), canonical)

    def test_direct_cpp_independent_heap_results_survive_reuse_and_exception_unwind(self):
        for name, data in sdk_native.files(library_version(ROOT), self.dist).items():
            if name.endswith(('.h', '.hpp')):
                (self.root / Path(name).name).write_bytes(data)
        (self.root / 'barry.gray').write_bytes(sdk_fixture.first_gray())
        (self.root / 'retain.cpp').write_text(r'''
#include "scanner.hpp"
#include <fstream>
int main() {
    uint8_t pixels[40500];
    if (!std::ifstream("barry.gray", std::ios::binary).read((char *)pixels, sizeof pixels)) return 1;
    auto selection = barry_symbology_selection_default();
    Raster image{405, 100, 405, sizeof pixels};
    std::unique_ptr<Results> retained(new Results);
    try {
        Scanner scanner;
        scanner.scan(pixels, image, 0, selection, barry_clock_now(), capacity, *retained);
        memset(pixels, 255, sizeof pixels);
        std::unique_ptr<Results> next(new Results);
        scanner.scan(pixels, image, 0, selection, barry_clock_now(), capacity, *next);
        if (!next->complete || next->count) return 2;
        image.stride = 404;
        scanner.scan(pixels, image, 0, selection, barry_clock_now(), capacity, *next);
        return 3;
    } catch (const std::runtime_error& error) {
        if (std::string(error.what()) != "scan failed: " + std::to_string(BARRY_INVALID_ARGUMENT)) return 4;
    }
    const auto& record = retained->records[0];
    return !retained->complete || retained->count != 1 || record.symbology != BARRY_CODE_39 ||
           record.text_length != 5 || memcmp(record.text, "BARRY", 5);
}
''', encoding='utf-8')
        shutil.copy2(self.native / self.shared, self.root)
        if self.exe:
            self.invoke('cl', '/std:c++17', '/EHsc', f'/I{self.native}', 'retain.cpp',
                        self.native / 'barry.lib', '/Feretain.exe')
        else:
            loader = '@loader_path' if sys.platform == 'darwin' else '$ORIGIN'
            self.invoke('c++', '-std=c++17', '-I', self.native, 'retain.cpp', self.native / self.shared,
                        f'-Wl,-rpath,{loader}', '-o', 'retain')
        self.invoke(self.root / ('retain' + self.exe))

    def test_relocated_loader_and_standalone_controls(self):
        controls = self.dist / 'rust' / self.target
        shared = shutil.copy2(self.native / self.shared, self.root)
        loader = shutil.copy2(controls / ('barry-c-shared' + self.exe), self.root)
        for command in ((loader, '--library', shared), (controls / ('barry-c-static' + self.exe),)):
            result = self.invoke(*command, '--self-test')
            self.assertEqual(json.loads(result.stdout), {'self_test': True})
        self.invoke(sys.executable, '-I', '-S', '-c', sdk_native.EAN_FIXTURE)
        result = self.invoke(controls / ('barry-cpp-smoke' + self.exe), '640', '480', '640', 'ean-independent.gray')
        smoke = json.loads(result.stdout)
        self.assertEqual(smoke['typed_payload'], 'EAN_UPC:4006381333931')
        self.assertEqual(smoke['ean_upc_info'], {'subtype': 'EAN_13', 'supplement': None})
        self.assertTrue(smoke['owned_after_close'])

    @unittest.skipUnless(shutil.which('cmake') and shutil.which('ninja'), 'requires CMake and Ninja')
    def test_detached_cmake_process_selection_and_both_runtime_forms(self):
        staging = self.root / 'staging'
        names = ['barry.h', self.shared, 'link-settings.json']
        if self.exe:
            names.extend(['barry-static.lib', 'barry.lib'])
            if (self.native / 'libbarry.dll.a').is_file():
                names.append('libbarry.dll.a')
        else:
            names.append('libbarry.a')
        for name, contents in {**sdk_native.files(library_version(ROOT), self.dist), **sdk_fixture.files()}.items():
            path = staging / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(contents)
        for name in names:
            shutil.copy2(self.native / name, staging / 'native' / self.target)
        kit = staging.rename(self.root / 'extracted SDK')
        source = (kit / 'examples').rename(self.root / 'separate project')
        configure = ['cmake', '-S', source, '-G', 'Ninja', f'-DBarry_DIR={kit / "cmake"}']
        if sys.platform == 'darwin':
            configure.append('-DCMAKE_OSX_ARCHITECTURES=' + self.target.split('-')[1])
        wrong_arch = 'arm64' if self.target.endswith('x86_64') else 'x86_64'
        wrong = self.target.split('-')[0] + '-' + wrong_arch
        error = self.invoke(*configure, '-B', 'bad', f'-DBarry_TARGET={wrong}', expected=1)
        self.assertIn('incompatible with ' + wrong, ' '.join(error.stderr.split()))
        outputs = []
        images = []
        for form in ('shared', 'static'):
            build = self.root / (form + ' build')
            toolchain = []
            if self.exe and form == 'static':
                cpu = 'aarch64' if self.target.endswith('arm64') else 'x86_64'
                driver = cpu + '-w64-mingw32-clang'
                toolchain = [f'-DCMAKE_C_COMPILER={driver}', f'-DCMAKE_CXX_COMPILER={driver}++']
            self.invoke(*configure, '-B', build, f'-DBarry_TARGET={self.target}',
                        '-DBARRY_STATIC=' + ('ON' if form == 'static' else 'OFF'), *toolchain)
            self.invoke('cmake', '--build', build)
            output = self.root / (form + ' application')
            output.mkdir()
            if form == 'shared':
                shutil.move(build / self.shared, output)
            for app in ('scan-c', 'scan-cpp'):
                outputs.append(shutil.move(build / (app + self.exe), output))
            for app in ('images-c', 'images-cpp'):
                images.append(shutil.move(build / (app + self.exe), output))
        kit.rename(self.root / 'unavailable during runtime')
        blank = self.root / 'blank.gray'
        blank.write_bytes(b'\xff' * 40500)
        for program in outputs:
            with self.subTest(program=program):
                frame = source / 'barry.gray'
                self.assertEqual(self.invoke(program, frame).stdout, 'CODE_39: BARRY\n')
                self.assertIn('partial: deadline', self.invoke(program, frame, '1', expected=3).stderr)
                self.assertIn('complete: no reads', self.invoke(program, blank, expected=4).stderr)
                self.assertIn('raw grayscale', self.invoke(program, source / 'barry.png', expected=1).stderr)

        cases = json.loads((source / 'cases.json').read_bytes())
        pgms = []
        for name in ('other', 'binary', 'blank', 'multiple'):
            case = cases[name]
            path = source / f'{name}.pgm'
            raw = (source / Path(case['file']).relative_to('examples')).read_bytes()
            path.write_bytes(f"P5\n{case['width']} {case['height']}\n255\n".encode() + raw)
            pgms.append(path)
        padded = self.root / 'padded final row.gray'
        raw = (source / 'barry.gray').read_bytes()
        padded.write_bytes(b'pad'.join(raw[i:i + 405] for i in range(0, len(raw), 405)))
        for program in images:
            with self.subTest(program=program):
                stream = self.invoke(program, '--ms', '0', *pgms)
                frames = [json.loads(line) for line in stream.stdout.splitlines()]
                self.assertEqual([frame['frame'] for frame in frames], [1, 2, 3, 4])
                for name, frame in zip(('other', 'binary', 'blank', 'multiple'), frames, strict=True):
                    self.assertTrue(frame['complete'])
                    self.assertEqual(frame['stop'], 'complete')
                    self.assertEqual((frame['width'], frame['height']), (cases[name]['width'], cases[name]['height']))
                    self.assertCountEqual([(r['family'], r['text'], r['bytes']) for r in frame['records']],
                                          [(r['family'], r['text'], r['hex']) for r in cases[name]['reads']])
                    for record in frame['records']:
                        self.assertEqual(len(record['corners']), 8)
                        left, top, right, bottom = record['bounds']
                        self.assertTrue(0 <= left < right <= frame['width'] and 0 <= top < bottom <= frame['height'])
                selected = self.invoke(program, '--family', 'CODE_39', '--raw', '405', '100', '408', padded)
                self.assertEqual(json.loads(selected.stdout)['records'][0]['text'], 'BARRY')
                excluded = self.invoke(program, '--family', 'DATA_MATRIX', source / 'barry.pgm')
                self.assertEqual(json.loads(excluded.stdout)['records'], [])
                expired = self.invoke(program, '--ms', '1', source / 'barry.pgm', expected=3)
                frame = json.loads(expired.stdout)
                self.assertEqual((frame['complete'], frame['stop'], frame['records']), (False, 'deadline', []))
                invalid = self.invoke(program, '--raw', '405', '100', '409', padded, expected=1)
                self.assertEqual(invalid.stdout, '')
