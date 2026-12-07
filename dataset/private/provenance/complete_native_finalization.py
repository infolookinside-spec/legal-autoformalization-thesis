import concurrent.futures as cf, json, pathlib as p, subprocess, sys, hashlib, collections
W=p.Path(__file__).resolve().parent
read=lambda path:json.loads(path.read_text(encoding='utf-8'))
sha=lambda path:hashlib.sha256(path.read_bytes()).hexdigest()
q=read(W/'source_verification_v512/model_dependencies.json'); att=W/'source_verification_v512/human_attestations.json'
iso=W/'isolated_finalization';iso.mkdir(exist_ok=True)
def run(m):
 mid=m['model_id'];old=m['run']=='v511_full.zip';r=W/('rgsa_v511' if old else 'rgsa_v512');base=W/('v511_full' if old else 'v512_non_normative_patch');folder=base/'audit'/mid;s=read(folder/'status.json')
 if s['status']=='CANDIDATE_READY_FOR_HUMAN_APPROVAL':
  receipt=read(folder/'source_verification_receipt.private.json'); assert sha(folder/'source_verification_receipt.private.json')==s['source_verification_receipt_sha256'];return (mid,'ALREADY_FINALIZED')
 assert s['status']=='PROVISIONAL_CANDIDATE_SOURCE_VERIFICATION_REQUIRED' and s['approval_sha256']==m['provisional_sha256']
 for name,d in s['artifact_sha256'].items():assert sha(folder/name)==d,(mid,name)
 box=iso/mid;(box/'audit').mkdir(parents=True,exist_ok=True);target=box/'audit'/mid
 if not target.exists():target.symlink_to(folder,target_is_directory=True)
 cmd=[sys.executable,str(r/'rgsa.py'),'finalize-sources','--prepared',str(r/'prepared'),'--audit',str(box),'--select',mid,'--verification-file',str(att),'--provisional-sha',m['provisional_sha256']]
 with (box/'native.log').open('w') as f:subprocess.run(cmd,cwd=r,stdout=f,stderr=subprocess.STDOUT,check=True)
 s=read(folder/'status.json');assert s['status']=='CANDIDATE_READY_FOR_HUMAN_APPROVAL';assert sha(folder/'source_verification_receipt.private.json')==s['source_verification_receipt_sha256'];return (mid,'FINALIZED')
errors=[]
with cf.ThreadPoolExecutor(max_workers=4) as pool:
 fs={pool.submit(run,m):m for m in q}
 for f in cf.as_completed(fs):
  try:print(*f.result(),flush=True)
  except Exception as e:errors.append((fs[f]['model_id'],repr(e)));print('ERROR',errors[-1],flush=True)
print('errors:',errors,flush=True)
if errors:sys.exit(1)
for ver,dirname in [('511','v511_full'),('512','v512_non_normative_patch')]:
 root=W/('rgsa_v'+ver);run_dir=W/dirname
 code='''import sys,json,pathlib;import source_verification as sv,rgsa;out=pathlib.Path(sys.argv[1]);s=rgsa.read(out/'run_summary.json');rgsa.dump(out/'run_summary.json',[rgsa.read(out/'audit'/x['model_id']/'status.json') for x in s]);rgsa.dump(out/'source_verification_queue.json',sv.aggregate(sv.pending_queues(out,rgsa.read)))'''
 subprocess.run([sys.executable,'-c',code,str(run_dir)],cwd=root,check=True)
print('All 24 native source finalizations complete.',flush=True)
