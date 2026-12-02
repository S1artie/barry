# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Offline consumer build; explicitly supplied AAR, generated inputs and authorized tools only."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import android_host
from raw_protocol import (
    ALL_FAMILIES, ITF_SUBTYPES, SYMBOLOGY_IDS, request_options, validate_data_bar_info,
    validate_dotcode_info, validate_ean_upc_info, validate_itf_info, validate_maxicode_info,
)
from generated_special_cases import dotcode_reference_info


_MAXICODE_WITNESSES = {
    'carrier': 2, 'carrier-alphanumeric': 3, 'opaque-eci': 4, 'enhanced-ecc': 5,
    'programming-data': 6, 'append-first': 4, 'append-second': 4, 'single-secondary-error': 4,
}
_DOTCODE_WITNESSES = {'dotcode-' + role + '.gray' for role in (
    'barry42', 'binary-opaque', 'latin1', 'gs1-separator', 'ordered-eci', 'append',
    'reader-programming', 'macro-05', 'one-word', 'two-interleaves')}
_ITF_WITNESSES = {
    'itf-iata-00123.gray': ('IATA_2_OF_5', '00123'),
    'itf-standard-bad-check14.gray': ('STANDARD', '10012345000018'),
    'itf-valid-itf14.gray': ('ITF_14', '10012345000017'),
    'itf-iata-gtin-lookalike.gray': ('IATA_2_OF_5', '10012345000017'),
}
_SUBTYPE_WITNESSES = {
    'qr-micro-m1-12345.gray': (10, '12345', 'MICRO_QR', 1, 'DETECTION_ONLY', 0),
    'pdf417-compact-barry-417.gray': (12, 'BARRY-417', 'STANDARD', 'compact', 6, 5),
    'databar-omnidirectional-standalone.gray': (16, '0113112345678906', 'OMNIDIRECTIONAL_OR_TRUNCATED',
                                               'STANDALONE', 1, 16),
}
_QR_FIELDS = ('qr_subtype', 'qr_version', 'qr_error', 'qr_mask')
_PDF_FIELDS = ('pdf417_subtype', 'variant', 'rows', 'columns')
_MICRO_PDF_ROWS = (
    (11, 14, 17, 20, 24, 28), (8, 11, 14, 17, 20, 23, 26),
    (6, 8, 10, 12, 15, 20, 26, 32, 38, 44), (4, 6, 8, 10, 12, 15, 20, 26, 32, 38, 44),
)
_CONTROL_SELECTION = request_options(0, ALL_FAMILIES, 15, 1, 32)


def validate_maxicode_control(control):
    """Validate the manifest's typed truth before staging a current smoke input."""
    info = {key: control[key] for key in (
        'mode', 'postal_code', 'country_code', 'service_class',
        'eci_controls', 'sequence_index', 'sequence_count')}
    info.update(payload_bytes=list(bytes.fromhex(control['payloadHex'])),
                has_text=control['text'] is not None,
                primary_corrected_codewords=control.get('primary_corrected_codewords', 0),
                secondary_corrected_codewords=control.get('secondary_corrected_codewords', 0))
    validate_maxicode_info({'symbology': 'MAXICODE', 'text': control['text'] or '',
                            'votes': 1, 'scanlines': 0, 'maxicode_info': info})
    role = control['role']
    if role in _MAXICODE_WITNESSES and info['mode'] != _MAXICODE_WITNESSES[role]:
        raise ValueError(f'wrong mode for MaxiCode witness {role}')
    if role == 'single-secondary-error' and (
            control.get('primary_corrected_codewords'), control.get('secondary_corrected_codewords')) != (0, 1):
        raise ValueError('missing exact MaxiCode correction truth')


def validate_family_control(control, payload):
    """Validate QR/PDF physical truth and the three single-body selection witnesses."""
    family = control['symbology']
    if family == 10:
        subtype, version, level, mask = (control[k] for k in _QR_FIELDS)
        if type(version) is not int or type(mask) is not int:
            raise ValueError('QR version and mask must be integers')
        if subtype == 'MICRO_QR':
            levels = (('DETECTION_ONLY',), ('L', 'M'), ('L', 'M'), ('L', 'M', 'Q'))
            valid = 1 <= version <= 4 and 0 <= mask <= 3 and level in levels[version - 1]
        else:
            valid = (subtype in ('MODEL_1', 'MODEL_2') and 1 <= version <= (14 if subtype == 'MODEL_1' else 40)
                     and 0 <= mask <= 7 and level in ('L', 'M', 'Q', 'H'))
        encoding = control['encoding']
        if (not valid or encoding not in ('ascii', 'utf-8', 'iso8859-1', 'shift_jis')
                or control['text'].encode(encoding) != payload):
            raise ValueError('invalid QR header or authored bytes')
    elif any(control.get(k) is not None for k in _QR_FIELDS):
        raise ValueError('foreign QR metadata')
    if family == 12:
        subtype, variant, rows, columns = (control[k] for k in _PDF_FIELDS)
        if type(rows) is not int or type(columns) is not int:
            raise ValueError('PDF rows and columns must be integers')
        if variant == 'micro':
            valid = subtype == 'MICROPDF417' and 1 <= columns <= 4 and rows in _MICRO_PDF_ROWS[columns - 1]
        else:
            valid = (subtype == 'STANDARD' and variant in ('full', 'compact')
                     and 3 <= rows <= 90 and 1 <= columns <= 30 and rows * columns <= 928)
        if not valid or (control['text'] is not None and type(control['text']) is not str) or len(payload) > 4096:
            raise ValueError('invalid PDF417 layout, subtype, text or counted bytes')
    elif control.get('pdf417_subtype') is not None:
        raise ValueError('foreign PDF417 subtype')
    witness = _SUBTYPE_WITNESSES.get(control['file'])
    if witness is not None:
        if family != witness[0]:
            raise ValueError('wrong named subtype family')
        fields = _QR_FIELDS if family == 10 else _PDF_FIELDS if family == 12 else (
            'layout', 'linkage', 'data_rows', 'primary_length')
        typed = control['data_bar_info'] if family == 16 else control
        if (family, control['text'], *(typed[k] for k in fields)) != witness:
            raise ValueError('named subtype truth differs')
        quads = control['decode_corners']
        if (len(quads) != 1 or len(quads[0]) != 8
                or any(type(v) not in (int, float) or not math.isfinite(v) for v in quads[0])):
            raise ValueError('expected one independent supplied quadrilateral')


def main():
    """Preflight exact SDK/tool versions, stage bounded raw controls and build both ABIs."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--aar', required=True, type=Path)
    parser.add_argument('--controls', required=True, type=Path)
    parser.add_argument('--gradle', required=True, type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    sdk = Path(os.environ.get('ANDROID_HOME', os.environ.get('ANDROID_SDK_ROOT', '/missing-sdk')))
    java = Path(os.environ.get('JAVA_HOME', '/missing-jdk')) / 'bin/java'
    required = [java, args.gradle, args.aar, args.controls / 'controls.json',
                sdk / 'platforms/android-35/android.jar', sdk / 'build-tools/35.0.0/zipalign',
                sdk / 'ndk/27.2.12479018/source.properties', sdk / 'cmake/3.22.1/bin/cmake']
    for path in required:
        if not path.is_file():
            parser.error(f'Missing {path}. Explicitly provision authorized SDK35, Build-Tools35.0.0, NDK27.2.12479018, CMake3.22.1, JDK17 and Gradle8.9; no downloads are performed.')
    # The independent C probe includes the packaged header, not the source
    # tree's. Reject a mismatched Prefab generation before touching build tools.
    current_header = Path(__file__).resolve().parents[3] / 'bindings/c/barry.h'
    try:
        with zipfile.ZipFile(args.aar) as aar:
            if (aar.namelist().count('prefab/modules/barry/include/barry.h') != 1
                    or aar.read('prefab/modules/barry/include/barry.h') != current_header.read_bytes()):
                parser.error('AAR must carry the current ABI16 Prefab header')
    except (OSError, zipfile.BadZipFile) as error:
        parser.error(f'Cannot read the explicit Barry AAR: {error}')
    custody = android_host.inspect()
    android_host.probe_ndk(sdk / 'ndk/27.2.12479018', custody)
    if custody['producer_host'] == 'linux-arm64':
        android_host._elf(java.resolve(), 'arm64')
    android_host.preflight_app(sdk, Path(os.environ.get('GRADLE_USER_HOME', Path.home() / '.gradle')), custody)
    env = android_host.environment(custody)
    version = subprocess.run([str(java), '-version'], capture_output=True, text=True, check=True)
    if 'version "17.' not in version.stderr:
        parser.error('JAVA_HOME must select JDK17')
    version = subprocess.run([str(args.gradle.resolve()), '--offline', '--version'], capture_output=True, text=True, check=True)
    if 'Gradle 8.9\n' not in version.stdout:
        parser.error('Supply the checksum-authenticated Gradle8.9 executable')
    controls = args.controls.resolve()
    manifest = json.loads((controls / 'controls.json').read_text())
    ids = set()
    if manifest.get('schema_version') != 1:
        parser.error('Supply a schema1 controls manifest')
    aztec_roles = set()
    maxicode_roles = set()
    dotcode_files = set()
    itf_files = set()
    itf_subtypes = set()
    members = {}
    stage = root / 'build/smoke-assets'
    if stage.exists():
        parser.error(f'Refusing existing staged assets: {stage}; select a fresh checkout or remove this example build directory explicitly')
    for c in manifest['controls']:
        if c['file'] in members:
            parser.error('Duplicate raw control member')
        source = (controls / c['file']).resolve()
        if not source.is_relative_to(controls) or Path(c['file']).is_absolute() or c['file'].startswith('negative/'):
            parser.error('Control paths must be relative files inside the explicit controls directory')
        w, height, stride = c['width'], c['height'], c['stride']
        if not (1 <= w <= 65535 and 1 <= height <= 65535 and stride >= w and w * height <= 100000000):
            parser.error('Invalid grayscale dimensions')
        if source.stat().st_size != (height - 1) * stride + w:
            parser.error('Raw controls must omit final-row padding and contain exactly the accessible image bytes')
        if ('sha256' in c and hashlib.sha256(source.read_bytes()).hexdigest() != c['sha256']
                or 'generation' in manifest and 'sha256' not in c):
            parser.error('Generated raw controls require matching SHA-256 custody')
        payload = bytes.fromhex(c['payloadHex'])
        if (type(c['symbology']) is not int or c['symbology'] not in SYMBOLOGY_IDS or not c['role']
                or (c['symbology'] in (5, 6, 7, 11) and c['role'] not in ('clean', 'binary', 'short'))):
            parser.error('Invalid control format/role')
        try:
            validate_family_control(c, payload)
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            parser.error(f'Invalid subtype control {c["file"]}: {error}')
        if c['symbology'] == 14:
            if (type(c.get('compact')) is not bool or type(c.get('layers')) is not int
                    or not 1 <= c['layers'] <= (4 if c['compact'] else 32)):
                parser.error('Aztec controls require valid Compact/Full and layer truth')
            aztec_roles.add(c['role'])
        if c['symbology'] == 15:
            try:
                validate_maxicode_control(c)
            except (KeyError, TypeError, ValueError) as error:
                parser.error(f'Invalid MaxiCode control {c["file"]}: {error}')
            maxicode_roles.add(c['role'])
        if c['symbology'] == 16:
            try:
                text = c['text']
                if text.encode('ascii').hex() != c['payloadHex']:
                    raise ValueError('ordinary scan data and exact payload disagree')
                truth = c['data_bar_info']
                packets = [{'identifier': p['identifier'], 'bytes': list(bytes.fromhex(p['bytes_hex']))}
                           for p in truth['extra_packets']]
                validate_data_bar_info({'symbology': 'GS1_DATABAR', 'text': text, 'votes': 2, 'scanlines': 2,
                                        'data_bar_info': {**truth, 'extra_packets': packets}})
            except (AttributeError, KeyError, TypeError, ValueError) as error:
                parser.error(f'Invalid GS1 DataBar control {c["file"]}: {error}')
        if c['symbology'] == 17:
            try:
                if payload.hex() != c['payloadHex']:
                    raise ValueError('noncanonical payload hex')
                info = dotcode_reference_info(c['dotcode_info'], c['text'], payload)
                info['corrected_codewords'] = c.get('corrected_codewords', 0)
                validate_dotcode_info({'symbology': 'DOTCODE', 'text': c['text'] or '', 'votes': 1,
                                       'scanlines': 0, 'dotcode_info': info})
            except (KeyError, TypeError, ValueError) as error:
                parser.error(f'Invalid DotCode control {c["file"]}: {error}')
            dotcode_files.add(c['file'])
        elif c.get('dotcode_info') is not None:
            parser.error('A non-DotCode control carries DotCode truth')
        if c['symbology'] in (18, 19):
            try:
                text = c['text']
                if text.encode('ascii') != payload:
                    raise ValueError('digit text and counted payload disagree')
                if c['symbology'] == 18:
                    primary, supplement = c['retailPrimary'], c['retailSupplement']
                    if text != primary + (supplement or ''):
                        raise ValueError('retail components disagree with combined digits')
                    validate_ean_upc_info(dict(symbology='EAN_UPC', text=text, votes=2, scanlines=2,
                                              ean_upc_info=dict(subtype=c['retailSubtype'],
                                                              supplement=supplement)),
                                         _CONTROL_SELECTION)
                else:
                    subtype = c['itfSubtype']
                    validate_itf_info(dict(symbology='ITF', text=text, votes=2, scanlines=2,
                                           itf_info=dict(subtype=subtype)), _CONTROL_SELECTION)
                    if c['file'] in _ITF_WITNESSES and (subtype, text) != _ITF_WITNESSES[c['file']]:
                        raise ValueError('named ITF witness differs')
                    itf_files.add(c['file'])
                    itf_subtypes.add(subtype)
            except (AttributeError, KeyError, TypeError, ValueError) as error:
                parser.error(f'Invalid linear family control {c["file"]}: {error}')
        if c['symbology'] != 19 and c.get('itfSubtype') is not None:
            parser.error('A non-ITF control carries ITF truth')
        han = c.get('han_xin_info')
        if c['symbology'] == 20:
            try:
                version, level, mask = (han[key] for key in ('version', 'level', 'mask'))
                gs1, controls = han['gs1'], han['eci_controls']
                if (not all(type(v) is int and low <= v <= high for v, low, high in (
                        (version, 1, 84), (level, 1, 4), (mask, 0, 3)))
                        or type(gs1) is not bool or not isinstance(controls, list)
                        or len(payload) > 7827 or len(controls) > 2176 or (gs1 and controls)
                        or c['text'] is not None and len(c['text'].encode('utf-8')) > 13056):
                    raise ValueError('invalid Han Xin fields')
                previous = 0
                for entry in controls:
                    offset, assignment = entry['offset'], entry['assignment']
                    if (type(offset) is not int or type(assignment) is not int
                            or not previous <= offset <= len(payload) or not 0 <= assignment <= 999999):
                        raise ValueError('invalid Han Xin ECI control')
                    previous = offset
                correction = han.get('corrected_codewords')
                if correction is not None and (type(correction) is not int or not 0 <= correction <= 65535):
                    raise ValueError('invalid Han Xin correction count')
            except (AttributeError, KeyError, TypeError, ValueError) as error:
                parser.error(f'Invalid Han Xin control {c["file"]}: {error}')
        elif han is not None:
            parser.error('A non-Han Xin control carries Han Xin truth')
        ids.add(c['symbology'])
        members[c['file']] = source
    if ids != set(SYMBOLOGY_IDS):
        parser.error('Supply controls for all thirteen current family IDs')
    if 'hanxin-utf8-eci.gray' not in members:
        parser.error('Supply the named Han Xin UTF-8/ECI witness')
    if not {'clean', 'compact', 'full', 'long-binary', 'binary'} <= aztec_roles:
        parser.error('Supply both Aztec variants and the long/short binary controls')
    if not _MAXICODE_WITNESSES.keys() <= maxicode_roles:
        parser.error('Supply MaxiCode carriers, enhanced ECC, programming, opaque ECI, append and correction controls')
    if not _DOTCODE_WITNESSES <= dotcode_files:
        parser.error('Supply the named DotCode text, binary, GS1, append, programming, macro, ECI and correction witnesses')
    if not _ITF_WITNESSES.keys() <= itf_files or itf_subtypes != set(ITF_SUBTYPES):
        parser.error('Supply all three ITF subtypes and the named exact-digit witnesses')
    if not _SUBTYPE_WITNESSES.keys() <= members.keys():
        parser.error('Supply the named Micro QR M1, Compact PDF417 and Omnidirectional DataBar witnesses')
    stage.mkdir(parents=True)
    shutil.copyfile(controls / 'controls.json', stage / 'controls.json')
    for name, source in members.items():
        destination = stage / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
    with zipfile.ZipFile(args.aar) as aar:
        for abi in ('arm64-v8a', 'x86_64'):
            target = stage / 'negative' / (abi + '.so')
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(aar.read('jni/' + abi + '/libbarry.so'))
    subprocess.run([str(args.gradle.resolve()), '--offline', '--no-daemon',
                    '-PbarryAar=' + str(args.aar.resolve()), '-PbarryControls=' + str(stage),
                    ':app:assembleDebug'], cwd=root, env=env, check=True)
    apk = root / 'app/build/outputs/apk/debug/app-debug.apk'
    subprocess.run([str(sdk / 'build-tools/35.0.0/zipalign'), '-v', '-c', '-P', '16', '4', str(apk)], env=env, check=True)
    print(apk)


if __name__ == '__main__':
    main()
