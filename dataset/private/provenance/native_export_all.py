import concurrent.futures as cf, json, pathlib as p, subprocess, sys, hashlib, collections
W=p.Path(__file__).resolve().parent
read=lambda path:json.loads(path.read_text(encoding='utf-8'))
sha=lambda path:hashlib.sha256(path.read_bytes()).hexdigest()
manifest=read(W.parent/'rgsa_v5121_audit_manifest.json'); rows=manifest['models_manifest'];assert len(rows)==len({m['model_id'] for m in rows})==81
iso=W/'isolated_export';iso.mkdir(exist_ok=True);out=W/'native_approved_export';out.mkdir(exist_ok=True)
def run(m):
 mid=m['model_id'];old=m['run_version']=='5.0.11';r=W/('rgsa_v511' if old else 'rgsa_v512');base=W/('v511_full' if old else 'v512_non_normative_patch');folder=base/'audit'/mid;s=read(folder/'status.json')
 assert s['status']=='CANDIDATE_READY_FOR_HUMAN_APPROVAL' and not s['pending_source_count'] and not s['fixture_only']
 assert s['projection_sha256']==m['original_projection_sha256'];assert s['model_id']==mid
 for name,d in s['artifact_sha256'].items():assert sha(folder/name)==d,(mid,name)
 for name,d in s['projection_sha256'].items():assert sha(folder/'projection'/name)==d,(mid,name)
 box=iso/mid;(box/'audit').mkdir(parents=True,exist_ok=True);target=box/'audit'/mid
 if not target.exists():target.symlink_to(folder,target_is_directory=True)
 cmd=[sys.executable,str(r/'rgsa.py'),'export','--prepared',str(r/'prepared'),'--audit',str(box),'--select',mid,'--approve-sha',s['approval_sha256'],'--out',str(out)]
 with (box/'native.log').open('w') as f:subprocess.run(cmd,cwd=r,stdout=f,stderr=subprocess.STDOUT,check=True)
 assert set(x.name for x in (out/mid).iterdir())==set(s['projection_sha256'])
 for name,d in s['projection_sha256'].items():assert sha(out/mid/name)==d,(mid,name)
 return mid
errors=[]
with cf.ThreadPoolExecutor(max_workers=4) as pool:
 fs={pool.submit(run,m):m for m in rows}
 for f in cf.as_completed(fs):
  try:print('EXPORTED',f.result(),flush=True)
  except Exception as e:errors.append((fs[f]['model_id'],repr(e)));print('ERROR',errors[-1],flush=True)
print('errors:',errors,flush=True)
if errors:sys.exit(1)
print('All 81 native approved candidates exported.',flush=True)
