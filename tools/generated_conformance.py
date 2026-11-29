# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Compare ordinary fixtures, then independently grade mandatory named regressions."""
from __future__ import annotations
import argparse
import importlib.util
import hashlib
import json
from pathlib import Path
from contextlib import ExitStack
import tempfile
import uuid

ROOT=Path(__file__).resolve().parents[1]


from barry.images import load_gray
from barry import _decoding_options
from consumer_receipts import deployment_receipts
from consumers import Session
from raw_protocol import manifest_entry
from generated_special_cases import execute_special_cases, prepare_special_cases, select_types



def fixtures():
    spec=importlib.util.spec_from_file_location('fixtures',ROOT/'tests/fixtures.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module


def compare(expected:dict,actual:dict,name:str,target:str):
    assert actual['complete']==expected['complete'],(name,target,'completion')
    assert actual['stop_reason']==expected['stop_reason'],(name,target,'stop_reason')
    left=expected['barcodes'];right=actual['barcodes']
    assert len(left)==len(right),(name,target,'count',left,right)
    for a,b in zip(left,right):
        for key in ('text','symbology','left','top','right','bottom','votes','scanlines'):
            assert a[key]==b[key],(name,target,key,a,b)
        assert len(a['corners'])==len(b['corners'])==8
        assert all(abs(x-y)<=.05 for x,y in zip(a['corners'],b['corners'])),(name,target,'corners',a,b)
        assert abs(a['fit_error']-b['fit_error'])<=1e-5+1e-4*abs(a['fit_error']),(name,target,'fit_error',a,b)
        for key in ('qr_info', 'data_matrix_info', 'pdf417_info', 'aztec_info', 'maxicode_info',
                    'data_bar_info', 'dotcode_info', 'ean_upc_info', 'itf_info'):
            assert a.get(key)==b.get(key),(name,target,key,a,b)


def generated_cases(selection="all"):
    f=fixtures()
    angles=range(360) if selection=='all' else (0,17,37,103,270)
    def scenes():
        for text in ('4006381333931','0036000291452','5901234123457'):
            for ppm in (1.5,2,3):
                for angle in angles:
                    yield f'{text}-{ppm}-{angle}',f.render(text,ppm,angle)[0]
        yield from f.negatives().items()
        for name,kwargs in (('multi',{}),('repeated',{'repeated':True}),('close',{'close':True})):
            yield name,f.multiple(**kwargs)[0]
        for angle in (17,103):
            for illumination in (False,True):
                yield f'difficult-{angle}-{illumination}',f.difficult('4006381333931',angle,illumination=illumination)[0]
    yield from scenes()


def run_cases(cases, receipts, *, settings, output, provenance, special_symbologies=None):
    path = Path(output)
    names = list(settings.get("targets", receipts))
    identities = {target: receipt["authentication"] for target, receipt in receipts.items()}
    source_files = provenance
    samples=[]
    inputs=[]
    mode='unlimited-correctness' if settings["budget_ms"]==0 else 'finite-progress-observation'
    report={'schema_version':2,'protocol':'rust-first-deployment-conformance-v1',
            'reference':'independent authenticated Rust session','mode':mode,
            'finite_progress':'Only mutually completed calls are compared; partial progress is descriptive, not cross-target scheduling equality.',
            'settings':settings,'identities':identities,'files':source_files,
            'inputs':inputs,'samples':samples,'status':'interrupted'}
    failure=None
    comparison_failure=None
    special_bundle=None
    path.parent.mkdir(parents=True,exist_ok=True)
    # Reserve before opening any owner. Every finished response survives a later
    # comparison, readiness, request or drain failure in this exclusive report.
    with path.open('x',encoding='utf-8') as stream:
        try:
            if special_symbologies is not None:
                special_bundle=prepare_special_cases(
                    Path(str(path)+'.inputs'), special_symbologies)
                report['special_cases_inputs']=special_bundle
            with ExitStack() as stack:
                staging=Path(stack.enter_context(tempfile.TemporaryDirectory(prefix='barry-conformance-')))
                def owner(target):
                    session=Session(target,receipts[target]['command'],initialization_timeout=60.0,
                                    request_timeout=None if settings["budget_ms"]==0 else 5.0)
                    stack.callback(session.close)
                    return session
                reference=owner('rust')
                sessions={target:owner(target) for target in names}
                for index,(name,image) in enumerate(cases):
                    raw=image.tobytes();width,height=image.size
                    stride=width+7
                    data=b''.join(raw[y*width:(y+1)*width]+bytes([0,17,42,128,255,9,1]) for y in range(height))
                    inputs.append({'fixture':name,'width':width,'height':height,'stride':stride,
                                   'sha256':hashlib.sha256(data).hexdigest()})
                    entry=manifest_entry('conformance-current',data,width,height,stride,staging)
                    caps=(1,settings["max_regions"]) if name=='multi' and settings["max_regions"]!=1 else (settings["max_regions"],)
                    for cap in caps:
                        budget=None if settings["budget_ms"]==0 else settings["budget_ms"]
                        expected=reference.scan(data,width,height,stride,entry,budget_ms=budget,max_regions=cap)
                        samples.append({'fixture':name,'budget_ms':settings["budget_ms"],'max_regions':cap,
                                       'target':'rust-reference','mode':mode,**expected})
                        for target,session in sessions.items():
                            actual=session.scan(data,width,height,stride,entry,budget_ms=budget,max_regions=cap)
                            row={'fixture':name,'budget_ms':settings["budget_ms"],'max_regions':cap,
                                 'target':target,'mode':mode,**actual}
                            samples.append(row)
                            if settings["budget_ms"]==0 or (expected['complete'] and actual['complete']):
                                row['comparison']='mismatch'
                                try:
                                    compare(expected,actual,name,target)
                                except AssertionError as exc:
                                    comparison_failure=exc
                                    raise
                                row['comparison']='matched'
                            else:
                                row['comparison']='independent partial progress; not compared'
                    print(f'{index+1} {name}: {mode}',flush=True)
            report['status']='complete'
        except Exception as exc:
            report.update(status='error',error=f'{type(exc).__name__}: {exc}')
            failure=exc
        finally:
            if special_bundle is not None:
                try:
                    deployments=[
                        {'target':'rust-reference','backend':'rust','command':receipts['rust']['command']},
                        *({'target':target,'backend':target,'command':receipts[target]['command']}
                          for target in names),
                    ]
                    report['special_cases']=execute_special_cases(
                        special_bundle, deployments, operations=('scan',),
                        blocked_reason=report.get('error')
                        if failure is not None and failure is not comparison_failure else None)
                    if not report['special_cases']['complete'] or not report['special_cases']['passed']:
                        raise AssertionError('predetermined special-case conformance failed')
                except Exception as exc:
                    if failure is None:
                        report.update(status='error',error=f'{type(exc).__name__}: {exc}')
                        failure=exc
                    else:
                        report['special_cases_error']=f'{type(exc).__name__}: {exc}'
            report['fingerprint']=hashlib.sha256(json.dumps(
                {'settings':settings,'identities':identities,'files':source_files,'inputs':inputs,
                 **({'special_cases_inputs':special_bundle} if special_bundle is not None else {})},
                sort_keys=True,separators=(',',':')).encode()).hexdigest()
            json.dump(report,stream,indent=2,allow_nan=False)
            stream.write('\n')
    if failure is not None:
        raise failure
    if settings["budget_ms"]==0:
        print(f'Unlimited cross-deployment conformance: PASS; report: {path}')
    else:
        print(f'Finite progress recorded; mutually completed calls conform, partial schedules are not equality-qualified; report: {path}')
    return report


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--targets',default='rust,java,c')
    parser.add_argument('--fixtures',choices=('all','quick'),default='all')
    parser.add_argument('--budget-ms',type=int,default=100,help='1..1000 ms finite-progress observations; 0 unlimited correctness')
    parser.add_argument('--max-regions',type=int,default=32)
    parser.add_argument('--build-proof',action='append',default=[],metavar='TARGET=PATH')
    parser.add_argument('--consumer-commands',action='append',default=[],metavar='TARGET=PATH')
    parser.add_argument('--output',type=Path)
    args=parser.parse_args();targets=args.targets.split(',')
    try:
        _decoding_options(None if args.budget_ms == 0 else args.budget_ms,args.max_regions)
        # Validate selections before adding the mandatory independent Rust owner.
        expanded=[name for target in targets for name in
                  (('c-static','c-shared') if target=='c' else (target,))]
        supported={'rust','java','wasm','wasm-threads','c-static','c-shared'}
        if not expanded or len(set(expanded))!=len(expanded) or any(t not in supported for t in expanded):
            raise ValueError('select distinct maintained deployment targets')
        receipts=deployment_receipts(
            targets if 'rust' in expanded else ['rust',*targets],
            args.build_proof,args.consumer_commands)
    except (ValueError,OSError) as exc:
        parser.error(str(exc))
    path=args.output or ROOT/'build'/f'conformance-rust-first-{uuid.uuid4().hex}.json'
    if path.exists():
        parser.error(f'output already exists: {path}')
    provenance={name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in
        ('tools/generated_conformance.py','tests/fixtures.py','tools/consumer_receipts.py',
         'tools/consumers.py','tools/generated_special_cases.py','tests/barry_testdata/special_cases.py')}
    return run_cases(generated_cases(args.fixtures), receipts,
        settings={'budget_ms':args.budget_ms,'max_regions':args.max_regions,'fixtures':args.fixtures,
                  'targets':expanded},
        output=path, provenance=provenance, special_symbologies=select_types())

if __name__=='__main__':main()
