#!/usr/bin/env python3
"""Finalize exact recorded RGSA candidates using explicit human source attestations.
Run outside RGSA roots: adding a Python file to a root changes its implementation hash.
No API requests, no changes to frozen public artifacts, no legal-expert certification.
"""
import argparse, json, pathlib, hashlib, subprocess, sys
HERE=pathlib.Path(__file__).resolve().parent
PENDING='PROVISIONAL_CANDIDATE_SOURCE_VERIFICATION_REQUIRED';READY='CANDIDATE_READY_FOR_HUMAN_APPROVAL'
def read(p):return json.loads(p.read_text(encoding='utf-8'))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def key(e):return e['source_id'],e['source_fingerprint']
def main():
 p=argparse.ArgumentParser(description=__doc__)
 for arg in ('root511','root512','audit511','audit512','attestations'):p.add_argument('--'+arg,required=True,type=pathlib.Path)
 p.add_argument('--apply',action='store_true',help='Actually finalize; otherwise only verify paths, receipts, hashes and print commands.')
 a=p.parse_args();rows=read(HERE/'model_dependencies.json');q=read(HERE/'merged_queue.json');att=read(a.attestations.resolve());assert isinstance(att,list),'Expected human attestation list';ad={key(e):e for e in att};assert len(ad)==len(att),'Duplicate attestations';expected={key(e):e for e in q['entries']};assert set(ad)==set(expected),'Attestation set must cover the exact merged queue.'
 for k,e in expected.items():
  t=ad[k];assert all(t.get(f) is True for f in ('text_verified','structure_verified','historical_alignment_verified')),f'Unapproved attestation: {k[0]}'
  assert all(t.get(f)==e[f] for f in ('text_sha256','structure_sha256')),f'Hash mismatch: {k[0]}'
  assert all(isinstance(t.get(f),str) and t[f].strip() for f in ('reviewer','evidence')),f'Human reviewer and evidence required: {k[0]}'
 jobs=[]
 for m in rows:
  old=m['run']=='v511_full.zip';root=(a.root511 if old else a.root512).resolve();audit=(a.audit511 if old else a.audit512).resolve();folder=audit/'audit'/m['model_id'];s=read(folder/'status.json');sq=read(folder/'source_verification_queue.private.json');assert sha(folder/'source_verification_queue.private.json')==s['artifact_sha256']['source_verification_queue.private.json'];assert set(e['source_id'] for e in sq['entries'])==set(m['sources']);assert (root/'rgsa.py').is_file();assert (root/'prepared').is_dir();
  for e in sq['entries']:assert key(e) in ad
  if s['status']==READY:
   receipt=read(folder/'source_verification_receipt.private.json');assert {key(e):e for e in receipt['attestations']}=={key(e):{f:ad[key(e)][f] for f in ('source_id','source_fingerprint','text_sha256','structure_sha256','text_verified','structure_verified','historical_alignment_verified','reviewer','evidence')} for e in sq['entries']};print('Already finalized:',m['model_id']);continue
  assert s['status']==PENDING and s['approval_sha256']==m['provisional_sha256'],f'Unexpected status or hash: {m["model_id"]}'
  for f,h in s['artifact_sha256'].items():assert sha(folder/f)==h,f'Artifact changed: {folder/f}'
  cmd=[sys.executable,str(root/'rgsa.py'),'finalize-sources','--prepared',str(root/'prepared'),'--audit',str(audit),'--select',m['model_id'],'--verification-file',str(a.attestations.resolve()),'--provisional-sha',m['provisional_sha256']];jobs.append((root,cmd))
 print(f'{len(jobs)} pending candidates passed prechecks; no new model calls.')
 for root,cmd in jobs:
  print(' '.join(repr(x) for x in cmd),flush=True)
  if a.apply:subprocess.run(cmd,cwd=root,check=True)
 if not a.apply:print('Dry run. To finalize, repeat with --apply after reviewing the evidence and completing the human attestation file.')
if __name__=='__main__':main()
