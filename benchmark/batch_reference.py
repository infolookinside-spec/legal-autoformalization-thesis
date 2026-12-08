#!/usr/bin/env python3
"""Parallel batch Drools reference evaluation, streaming, deterministic JSONL order.

Does NOT evaluate FEEL in Python. Uses org.example.graus.DmnBatchRunner with
one compiled Drools model per worker process, fresh DMN context per case.
"""
import argparse
import gzip
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile


def encode(x):
    return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'))


def inventory(zip_path, names, temp, normalize):
    with zipfile.ZipFile(zip_path) as z:
        paths={}
        for n in z.namelist():
            if '/source_models/' in n and n.lower().endswith(('.xml','.dmn')):
                base=Path(n).name
                if base in paths:raise ValueError('Duplicate XML basename '+base)
                paths[base]=n
        if names-set(paths):raise ValueError('Missing models: '+str(sorted(names-set(paths))))
        mods={}
        for model in sorted(names):
            original=z.read(paths[model])
            effective=original.replace(b'${oin}',b'graus-test') if normalize else original
            key=hashlib.sha256(model.encode()).hexdigest()[:18]
            path=temp/(key+'.xml');path.write_bytes(effective)
            mods[model]=(path,hashlib.sha256(original).hexdigest(),hashlib.sha256(effective).hexdigest(),key)
        return mods


def eval_one(model,mod,input_file,output_file,jar,xmx,timeout,java):
    model_path,src,execsha,key=mod
    cmd=[java,f'-Xmx{xmx}','-cp',str(jar),'org.example.graus.DmnBatchRunner',str(model_path),str(input_file),str(output_file)]
    start=time.monotonic()
    try:
        proc=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout)
        return {'model':model,'returncode':proc.returncode,'seconds':round(time.monotonic()-start,2),
                'stderr_tail':proc.stderr.decode('utf-8','replace')[-3000:],
                'stdout_tail':proc.stdout.decode('utf-8','replace')[-1000:]}
    except subprocess.TimeoutExpired as ex:
        return {'model':model,'returncode':-9,'seconds':round(time.monotonic()-start,2),
                'stderr_tail':'TIMEOUT '+str(ex),'stdout_tail':''}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--corpus-zip',type=Path,required=True)
    p.add_argument('--vectors',type=Path,required=True)
    p.add_argument('--jar',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--workers',type=int,default=16)
    p.add_argument('--java-xmx',default='1536m')
    p.add_argument('--java',default='java')
    p.add_argument('--limit',type=int,default=0)
    p.add_argument('--timeout-per-model',type=int,default=0,help='0 means unlimited')
    p.add_argument('--normalize-placeholder-namespace',action='store_true')
    p.add_argument('--keep-workdir',type=Path,default=None)
    args=p.parse_args()
    if args.workers<1 or args.limit<0:p.error('workers >= 1 and limit >= 0 required')
    if not args.jar.is_file():p.error('JAR not found: '+str(args.jar))
    if not args.vectors.is_file():p.error('Vectors not found: '+str(args.vectors))
    if not args.corpus_zip.is_file():p.error('Corpus not found: '+str(args.corpus_zip))
    args.out.parent.mkdir(parents=True,exist_ok=True)
    if args.keep_workdir:
        root=args.keep_workdir.resolve();root.mkdir(parents=True,exist_ok=True)
    else:root=Path(tempfile.mkdtemp(prefix='graus-batch-'))
    try:
        models=set();keys={}; n=0
        # First pass: record model names (no vector collection in RAM)
        with args.vectors.open(encoding='utf-8') as f:
            for line in f:
                if not line.strip():continue
                r=json.loads(line)
                models.add(r['model'])
                n+=1
                if args.limit and n>=args.limit:break
        if n==0:raise ValueError('Empty vectors file')
        mods=inventory(args.corpus_zip,models,root,args.normalize_placeholder_namespace)
        writers={}
        count=Counter()
        try:
            for model,(_,_,_,key) in mods.items():
                keys[model]=key
                writers[model]=(root/(key+'.requests.jsonl')).open('w',encoding='utf-8')
            with args.vectors.open(encoding='utf-8') as f:
                k=0
                for line in f:
                    if not line.strip():continue
                    r=json.loads(line);model=r['model'];_,sha,_,key=mods[model]
                    if r.get('sha256')!=sha:raise ValueError('Source hash mismatch for '+model)
                    writers[model].write(encode({'case_id':r['case_id'],'inputs':r['inputs']})+'\n')
                    count[model]+=1;k+=1
                    if args.limit and k>=args.limit:break
        finally:
            for writer in writers.values():writer.close()
        print(f'BATCH: {n} cases across {len(mods)} models; workers={args.workers}',file=sys.stderr,flush=True)
        jobs={}
        summaries={}
        with ThreadPoolExecutor(max_workers=min(args.workers,len(models))) as pool:
            for model,mod in mods.items():
                key=keys[model]
                jobs[pool.submit(eval_one,model,mod,root/(key+'.requests.jsonl'),root/(key+'.replies.jsonl'),
                                 args.jar.resolve(),args.java_xmx,args.timeout_per_model or None,args.java)]=model
            for fut in as_completed(jobs):
                res=fut.result();summaries[res['model']]=res
                print(f"{res['model']}: JVM rc={res['returncode']} seconds={res['seconds']}",file=sys.stderr,flush=True)
                if res['returncode']!=0:print(res['stderr_tail'],file=sys.stderr,flush=True)
        # Merge into exactly original vector order. Use append-only intermediate per model
        # outputs and streaming cursors: O(number_of_models) resident data.
        readers={}
        statuses=Counter();issues=[]
        try:
            for model,(_,_,_,key) in mods.items():
                f=root/(key+'.replies.jsonl')
                readers[model]=f.open(encoding='utf-8') if f.is_file() else None
            with (gzip.open(args.out,'wt',encoding='utf-8',compresslevel=1) if args.out.suffix == '.gz' else args.out.open('w',encoding='utf-8')) as out, args.vectors.open(encoding='utf-8') as original:
                processed=0
                for line in original:
                    if not line.strip():continue
                    r=json.loads(line);model=r['model'];reader=readers[model]
                    nextline=reader.readline() if reader is not None else ''
                    if nextline:
                        rep=json.loads(nextline)
                        if rep.get('case_id')!=r['case_id']:
                            raise RuntimeError('Batch response case_id mismatch for '+model)
                        result=rep['reference']
                    else:
                        result={'status':'PROCESS_ERROR','error':'Missing batch result','details':summaries[model]['stderr_tail'][-300:]}
                    _,src,execsha,_=mods[model]
                    record={**r,'executed_sha256':execsha,
                            'namespace_normalized':args.normalize_placeholder_namespace,'reference':result}
                    statuses[result.get('status','MISSING_STATUS')]+=1
                    out.write(encode(record)+'\n')
                    processed+=1
                    if args.limit and processed>=args.limit:break
            for model, reader in readers.items():
                if reader is not None and reader.readline():
                    issues.append('EXTRA_OUTPUT: '+model)
        finally:
            for reader in readers.values():
                if reader is not None:reader.close()
        summary={'rows':n,'models':len(mods),'workers':args.workers,'statuses':dict(statuses),
                 'jvm_failures':[r for r in summaries.values() if r['returncode']!=0],
                 'issues':issues,'gold':str(args.out)}
        print(json.dumps(summary,ensure_ascii=False,indent=2))
        if summary['jvm_failures'] or issues or statuses.get('PROCESS_ERROR'):
            sys.exit(2)
    finally:
        if not args.keep_workdir:shutil.rmtree(root,ignore_errors=True)

if __name__=='__main__':main()
