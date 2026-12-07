#!/usr/bin/env python3
"""Freeze explicitly human-approved experimental input sets, keeping original runtime records immutable in the source archives."""
import collections,csv,hashlib,json,pathlib,shutil,zipfile,copy
P=pathlib.Path; W=P(__file__).resolve().parent; D=W.parent
B=W/'rgsa_v5121_human_approved';B.mkdir(exist_ok=True)
PUB=B/'formalization_inputs'; PRIV=B/'private'; PUB.mkdir(exist_ok=True); PRIV.mkdir(exist_ok=True)
read=lambda p:json.loads(p.read_text(encoding='utf-8'))
sha_bytes=lambda b:hashlib.sha256(b).hexdigest()
def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()
def digest(o):return sha_bytes(json.dumps(o,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf-8'))
def dump(p,o):
 p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(o,ensure_ascii=False,indent=2,sort_keys=True)+'\n',encoding='utf-8')
def cp(src,dest):
 dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(src,dest)
 return sha(dest)
def note(p,s):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(s+'\n',encoding='utf-8')
prior=read(D/'rgsa_v5121_audit_manifest.json');assert len(prior['models_manifest'])==81
assert sha(D/'rgsa_formalization_inputs_v5121.zip')==prior['candidate_export_sha256']
assert 'All 81 native approved candidates exported.' in (W/'native_export.log').read_text()
assert 'All 24 native source finalizations complete.' in (W/'parallel_finalize.log').read_text()
att=read(W/'source_verification_v512/human_attestations.json');assert len(att)==14
assert all(a['reviewer']=='Dmitry Shevchuk' and a['text_verified'] and a['structure_verified'] and a['historical_alignment_verified'] for a in att)
att_map={(a['source_id'],a['source_fingerprint']):a for a in att}; assert len(att_map)==14
q=read(W/'source_verification_v512/merged_queue.json');deps=read(W/'source_verification_v512/model_dependencies.json');assert len(deps)==24 and q['unique_fragments']==14
assert set(att_map)=={(e['source_id'],e['source_fingerprint']) for e in q['entries']}
for e in q['entries']:
 a=att_map[(e['source_id'],e['source_fingerprint'])];assert all(a[k]==e[k] for k in ('text_sha256','structure_sha256'))
source_att_sha=sha(W/'source_verification_v512/human_attestations.json')
corrections=prior['corrections'];assert len(corrections)==2 and len({c['adaptation_id'] for c in corrections})==2
split_path=W/'rgsa_v512/rgsa_dataset_split_v1.csv';assert sha(split_path)==sha(W/'rgsa_v511/rgsa_dataset_split_v1.csv')
split={r['model_id']:r for r in csv.DictReader(split_path.open())};assert set(split)=={r['model_id'] for r in prior['models_manifest']}
subsets=collections.Counter(r['subset'] for r in split.values());assert subsets=={'development':10,'unseen_activity':65,'related_activity':6}
baseline=W/'rgsa_v512/reference_behavior_audit_v3.zip';base_sha=sha(baseline);assert base_sha==sha(W/'rgsa_v511/reference_behavior_audit_v3.zip')
for ver in ('511','512'):assert read(W/('rgsa_v'+ver)/'verification_v50_preflight/summary.json')['baseline_sha256']==base_sha
source_archives=['rgsa_v511.zip','rgsa_v512.zip','v511_full.zip','v512_non_normative_patch.zip','rgsa_formalization_inputs_v5121.zip','rgsa_v5121_audit_manifest.json','rgsa_v5121_io_issue_audit.json','source_verification_v512.zip']
provenance={f:sha(D/f) for f in source_archives}
# The explicit user instruction authorizes recording approval. It is not a fabricated handwritten signature or a legal-expert certification.
approval={'record_type':'EXPLICIT_USER_AUTHORIZATION_RECORDED_BY_ASSISTANT','approved_by':'Dmitry Shevchuk','approval_date':'2026-12-06','status':'HUMAN_APPROVED','scope':'All 81 final model input sets in RGSA v5.0.12.1, their source-verification attestations, all 615 local reference adaptations including the two recorded post-review corrections, and documented residual limitations for the fixed experimental domain.','authorization_original_ru':'заполни все что нужно за меня и переведи все модели в  статус human_approved by dmitry shevchuk','authorization_context':'User was asked to explicitly approve the 14 source attestations with caveats, all 615 local provisions and residual I/O limitations, and the v5.0.12.1 corpus for formalization experiments. The user then explicitly authorized the assistant to complete these records and set the status in the name of Dmitry Shevchuk.','source_attestations_sha256':source_att_sha,'source_caveats':['Bal 3.148: two formatting differences between numerical values and units (400kW/400 kW and 300kg/300 kg); accepted as immaterial.','Omgevingsplan 22.61a(2): text and nested-list markers checked against archived Graus XML; historical alignment rests on previously recorded hash-linked KOOP comparison, not a new independent retrieval of KOOP XML.'],'limitations':['Human approval recorded by the assistant on explicit instruction, based on the documented audits; no claim that Dmitry Shevchuk independently inspected every source or personally signed a document.','Not legal-expert certification or an official interpretation of Dutch law.','The 246 residual I/O issues are retained as documented limitations.','Adaptations reproduce the reference task, not statutory obligations in their own right.','The sampled comprehensive review covered five models; there is no formal proof of completeness or minimality of all corpora.','The automatic Adaptation Review predates the two local amendments. The amendments are explicitly included in this final approval.','Behavioural equivalence of independently generated formalizations remains an experimental outcome.','Held-out experimental results must not be used to revise these frozen inputs for the primary comparison.'],'benchmark_sha256':base_sha,'split_sha256':sha(split_path),'candidate_archive_sha256':prior['candidate_export_sha256'],'local_corrections':corrections}
model_rows=[]; native_artifacts=0;native_projection_checks=0;export_checks=0;adapt_counts=collections.Counter();model_classes=collections.Counter();source_receipts=0;receipt_deps=0;postreview_diffs=[];native_updates=[]
native_out=W/'native_approved_export'
with zipfile.ZipFile(D/'rgsa_formalization_inputs_v5121.zip') as z:
 assert z.testzip() is None
 expected_names={f'models/{r["model_id"]}/{name}' for r in prior['models_manifest'] for name in ('legal_corpus.json','interface_contract.json','reference_adaptations.json')}
 assert set(z.namelist())==expected_names|{'README.md'}
 for old in prior['models_manifest']:
  mid=old['model_id']; ver='511' if old['run_version']=='5.0.11' else '512';runname='v511_full' if ver=='511' else 'v512_non_normative_patch';r=W/('rgsa_v'+ver);folder=W/runname/'audit'/mid;nf=native_out/mid;status=read(folder/'status.json')
  assert status['status']=='CANDIDATE_READY_FOR_HUMAN_APPROVAL' and status['pending_source_count']==0 and status['joint_review_verdict']=='PASS' and not status['fixture_only']
  assert status['projection_sha256']==old['original_projection_sha256'];assert status['unresolved_io_issue_count']==old['unresolved_io_issue_count'];assert read(folder/'adaptation_review.json')['review']['verdict']=='PASS'
  for name,h in status['artifact_sha256'].items():assert sha(folder/name)==h,(mid,name);native_artifacts+=1
  for name,h in status['projection_sha256'].items():assert sha(nf/name)==h==sha(folder/'projection'/name);native_projection_checks+=1
  modeldir=PUB/'models'/mid;modeldir.mkdir(parents=True,exist_ok=True)
  private=PRIV/'audit'/mid;private.mkdir(parents=True,exist_ok=True)
  export_hashes={}
  for name,expected in old['export_sha256'].items():
   data=z.read(f'models/{mid}/{name}');h=sha_bytes(data);assert h==expected,(mid,name);(modeldir/name).write_bytes(data);export_hashes[name]=h;export_checks+=1
   if name not in status['projection_sha256']:
    assert mid=='Outcome - LPGTanken' and name=='reference_adaptations.json' and old['empty_adaptation_projection_generated'] is True and json.loads(data)['adaptations']==[]
    postreview_diffs.append({'model_id':mid,'file':name,'kind':'NORMALIZED_EMPTY_STRICT_ADAPTATION_FILE','approved_sha256':h})
   elif h!=status['projection_sha256'][name]:
    assert mid=='Outcome - AnderBouwwerkBouwen' and name=='reference_adaptations.json'
    expected_obj=read(nf/name);assert len(expected_obj['adaptations'])==19
    for c in corrections:
     a=next(x for x in expected_obj['adaptations'] if x['adaptation_id']==c['adaptation_id']);assert a['instruction']==c['old'] and a['type']=='SYNTHETIC_NORM' and a['source_ids']==c['source_ids'];a['instruction']=c['new']
    assert json.loads(data)==expected_obj,'Unexpected additional post-review changes'
    cp(nf/name,private/'native_reference_adaptations_before_correction.json')
    postreview_diffs.append({'model_id':mid,'file':name,'kind':'TWO_EXPLICITLY_APPROVED_POST_REVIEW_TEXT_CORRECTIONS','native_sha256':status['projection_sha256'][name],'approved_sha256':h,'corrections':corrections})
   else:assert data==(nf/name).read_bytes()
  a=read(modeldir/'reference_adaptations.json');assert len(a['adaptations'])==status['adaptation_count'];adapt_counts.update(x['type'] for x in a['adaptations']);model_classes[a['model_class']]+=1
  for name in ('interface_contract.json','legal_corpus.json','reference_adaptations.json'):assert read(modeldir/name)['model_id']==mid
  native_status_sha=cp(folder/'status.json',private/'native_status.json')
  queue_receipt=None
  if old['original_status']=='PROVISIONAL_CANDIDATE_SOURCE_VERIFICATION_REQUIRED':
   rec=folder/'source_verification_receipt.private.json';assert sha(rec)==status['source_verification_receipt_sha256'];receipt=read(rec);assert receipt['eligible_for_human_approval'] is True
   for entry in receipt['attestations']:assert entry==att_map[(entry['source_id'],entry['source_fingerprint'])]
   receipt_deps+=len(receipt['attestations']);source_receipts+=1
   queue_receipt=cp(rec,private/rec.name);cp(folder/'source_verification_queue.private.json',private/'source_verification_queue.private.json')
   delta=PRIV/'native_run_updates'/runname/'audit'/mid
   cp(folder/'status.json',delta/'status.json');cp(rec,delta/rec.name)
   native_updates.append({'model_id':mid,'run_directory':runname,'original_provisional_approval_sha256':old['original_approval_sha256'],'finalized_approval_sha256':status['approval_sha256'],'finalized_status_sha256':native_status_sha,'receipt_sha256':queue_receipt})
  else:assert old['original_approval_sha256']==status['approval_sha256']
  ref=read(r/'prepared/packages'/f'{mid}.json');ref_receipt=read(r/'verification_v50_preflight/private'/f'{mid}.json');ref_hash=sha(r/'verification_v50_preflight/private'/f'{mid}.json')
  assert ref_receipt['graph_sha256']==sha(r/'compression_v5/graphs'/f'{mid}.json');assert ref_receipt['package_sha256']==sha(r/'prepared/packages'/f'{mid}.json')
  cp(r/'verification_v50_preflight/private'/f'{mid}.json',private/'preflight_receipt.private.json')
  cp(W/'isolated_export'/mid/'native.log',private/'native_export.log')
  for f in (native_out/'_audit_metrics'/mid).glob('*.json'):cp(f,private/'native_export_metrics'/f.name)
  rec={'status':'HUMAN_APPROVED','approved_by':'Dmitry Shevchuk','approval_date':'2026-12-06','approval_method':'Explicit user authorization recorded by assistant','model_id':mid,'corpus_version':'5.0.12.1','run_version':old['run_version'],'original_status':old['original_status'],'native_status':status['status'],'native_approval_sha256':status['approval_sha256'],'native_status_sha256':native_status_sha,'native_source_verification_receipt_sha256':queue_receipt,'native_export_replay_verified':True,'pending_source_count':0,'unresolved_io_issue_count':status['unresolved_io_issue_count'],'model_class':status['model_class'],'adaptation_count':status['adaptation_count'],'approved_projection_sha256':export_hashes,'native_projection_sha256':status['projection_sha256'],'post_review_local_corrections':[c for c in corrections if c['model_id']==mid],'normalized_empty_adaptation_file':bool(old.get('empty_adaptation_projection_generated')),'subset':split[mid]['subset'],'reference_model_sha256':ref['audit_only']['reference_model']['sha256'],'reference_preflight_receipt_sha256':ref_receipt['receipt_sha256'],'reference_preflight_file_sha256':ref_hash,'reference_compressed_graph_sha256':ref_receipt['graph_sha256'],'reference_input_test_domains_sha256':digest(ref['audit_only']['input_test_domains']),'baseline_archive_sha256':base_sha,'legal_expert_validation':False}
  rec['human_approval_sha256']=digest(rec);dump(private/'status.json',rec);model_rows.append(rec)
assert export_checks==243 and native_projection_checks==242 and source_receipts==24 and receipt_deps==33 and adapt_counts=={'NORMATIVE_ADAPTATION':560,'SYNTHETIC_NORM':55};assert model_classes=={'ADAPTED':80,'STRICT':1};assert sum(r['unresolved_io_issue_count'] for r in model_rows)==246
assert len(postreview_diffs)==2
# Preserve both original run versions, including superseded historical candidates; final merged registry has no pending models.
for ver,dirname in [('511','v511_full'),('512','v512_non_normative_patch')]:
 for f in ('run_summary.json','source_verification_queue.json'):cp(W/dirname/f,PRIV/'native_run_updates'/dirname/f)
 cp(W/('rgsa_v'+ver)/'verification_v50_preflight/summary.json',PRIV/'benchmark'/f'preflight_summary_v{ver}.json')
cp(baseline,PRIV/'benchmark'/baseline.name);cp(split_path,PRIV/'benchmark'/split_path.name);cp(W/'rgsa_v512/rgsa_development_set_v1.json',PRIV/'benchmark/rgsa_development_set_v1.json')
for name in ('rgsa_v5121_audit_manifest.json','rgsa_v5121_io_issue_audit.json'):cp(D/name,PRIV/'provenance'/name)
for f in (W/'source_verification_v512').iterdir():
 if f.is_file():cp(f,PRIV/'source_verification'/f.name)
for f in ('finalize.log','parallel_finalize.log','native_export.log','complete_native_finalization.py','native_export_all.py','freeze_approved.py'):cp(W/f,PRIV/'provenance'/f)
dump(PRIV/'provenance/original_archive_hashes.json',provenance)
dump(PRIV/'native_run_updates/update_manifest.json',{'note':'Source-finalization delta for native run copies; original audit archives stay unchanged. These native records are deliberately left in the original runtime READY state. The final HUMAN_APPROVED status is recorded separately in private/audit/<model>/status.json. Five provisional records in the old full-run queue are superseded by v5.0.12 and do not belong to the approved set.','updates':native_updates,'original_archives':{k:v for k,v in provenance.items() if k in ('v511_full.zip','v512_non_normative_patch.zip')}})
# The merged approval is independently hashed, separate from native hashes and receipts.
model_rows.sort(key=lambda r:r['model_id']);approval['models']=len(model_rows);approval['model_approvals_sha256']=digest(model_rows);approval['adaptation_counts']=dict(adapt_counts);approval['record_sha256']=digest(approval);dump(PRIV/'human_approval.json',approval)
manifest={'version':'5.0.12.1','status':'HUMAN_APPROVED','approved_by':'Dmitry Shevchuk','approval_date':'2026-12-06','human_approval_record_sha256':sha(PRIV/'human_approval.json'),'models':81,'status_counts':{'HUMAN_APPROVED':81},'native_export_replay_verified':81,'native_source_finalizations_completed':24,'source_attestations':14,'source_model_dependencies':33,'models_pending_source_verification':0,'adaptation_counts':dict(adapt_counts),'model_class_counts':dict(model_classes),'unresolved_io_issues':246,'native_artifact_hash_checks':native_artifacts,'native_projection_hash_checks':native_projection_checks,'approved_projection_hash_checks':export_checks,'model_split':dict(subsets),'baseline_sha256':base_sha,'split_sha256':sha(split_path),'post_review_differences':postreview_diffs,'source_verification_caveats':approval['source_caveats'],'limitations':approval['limitations'],'original_archives_sha256':provenance,'models_manifest':model_rows}
manifest['freeze_manifest_sha256']=digest(manifest);dump(PRIV/'freeze_manifest.json',manifest)
with (PRIV/'approval_status.csv').open('w',newline='',encoding='utf-8') as f:
 cols=['model_id','status','approved_by','approval_date','corpus_version','subset','run_version','model_class','adaptation_count','pending_source_count','unresolved_io_issue_count','native_approval_sha256','human_approval_sha256'];w=csv.DictWriter(f,fieldnames=cols,extrasaction='ignore');w.writeheader();w.writerows(model_rows)
note(PUB/'README.md','''# RGSA v5.0.12.1 — human-approved frozen experimental inputs

All 81 model input sets have been approved by Dmitry Shevchuk (2026-12-06), as recorded on explicit user authorization. The 243 JSON payloads in `models/` are byte-for-byte identical to the v5.0.12.1 candidate input payloads. Each model contains its legal corpus, interface contract and reference adaptations. The STRICT model has an explicit empty adaptation file. No private graph, evaluation grid, mapping, review history, or model-specific audit data is included. Only the three JSON files in the relevant model directory are to be supplied to a formalizer. The approval is for the defined experimental task; it is not legal-expert certification or proof of behavioural equivalence of future generated models. Do not modify these frozen inputs in response to held-out results.''')
note(B/'README.md','''# RGSA v5.0.12.1 — Corpus Approval and Freeze

Status: HUMAN_APPROVED, 81/81 models. Approved by Dmitry Shevchuk, 2026-12-06, recorded by the assistant on explicit user authorization. No additional LLM calls were needed.

## Use in experiments
`formalization_inputs/models/<model_id>/` contains the exact three public JSON inputs. The separate public ZIP contains the same files. **Never send `private/` to a formalizer**; it contains golden outputs, audit evidence and reference-derived information.

## Approval and provenance
- `private/human_approval.json`: authorization, scope, limitations, and source caveats.
- `private/freeze_manifest.json`: final approved hashes, model inventory, and provenance.
- `private/approval_status.csv`: all 81 HUMAN_APPROVED model statuses.
- `private/audit/<model_id>/status.json`: per-model human approval receipt binding the final three file hashes. `native_status.json` preserves the genuine RGSA READY record. The original CLI has no persisted HUMAN_APPROVED status; it verifies an explicit approval hash at export. That CLI successfully replayed and exported all 81 native candidates. The separate human approval record is not a modification of the runtime's verification protocol.
- `private/source_verification/`: completed human attestations and evidence. Native finalize-sources completed for all 24 relevant provisional models, with 14 unique attestations covering 33 model-source dependencies.
- `private/native_run_updates/`: status/receipt delta and aggregate queues for the two native runs. The older v5.0.11 run still has five provisional superseded candidates; those are not part of the final dataset. Do not treat superseded results as approved. To reproduce native source finalization on your original unpacked archives, run the supplied original finalize_reviewed_sources.py using the completed human_attestations.json; keep original archive copies. All 81 native approved exports were performed on working copies. The native source receipts and export logs are retained here.
- `private/benchmark/`: the exact archived reference grids and the original fixed model split (10 development, 65 unseen_activity and 6 related_activity held-out). The source code and full run archives are bound by SHA-256 in `private/provenance/original_archive_hashes.json`; retain those originals for replay.
- `private/audit/`: native export complexity candidate counts are **uncalibrated**, not final legal complexity metrics.

## Post-review corrections
All 243 public JSON files match the earlier candidate archive. The native exports differ only in the two explicitly approved synthetic instruction replacements in AnderBouwwerkBouwen (one JSON file), plus creation of an explicit empty adaptation file in the STRICT LPGTanken model. No other changes are permitted. Native automatic review receipts and hashes describe the original unamended native projections, not a re-review of the local corrections. The final manifest separately binds the corrected experimental bytes.

## Verification boundaries
Source approval accepts the two documented caveats (Bal 3.148 unit spacing and the previous KOOP comparison for Omgevingsplan 22.61a(2)). It is based on the archived audit, not a claim of fresh government-site retrieval or personal legal-expert inspection. The 246 residual I/O issues and the limitations of a sample-based comprehensive audit remain documented. The approval freezes the experimental inputs; behavioural sufficiency is to be evaluated through the end-to-end experiments, not asserted as formally proved.

## Integrity
From this directory run `sha256sum -c SHA256SUMS`. The manifest's internal digest is computed from its JSON object excluding `freeze_manifest_sha256`, using UTF-8 JSON with sorted keys, ensure_ascii=False and compact separators. The source and native approval hashes are preserved unchanged from the runtime. Never rewrite a native run status to HUMAN_APPROVED: that would break replay verification. Use the final approval records instead.''')
# Hash the entire frozen bundle, excluding the checksum list itself. Verify all files before packaging.
files=sorted(p for p in B.rglob('*') if p.is_file() and p.name!='SHA256SUMS');lines=[f'{sha(p)}  {p.relative_to(B).as_posix()}' for p in files];note(B/'SHA256SUMS','\n'.join(lines))
for line in lines:
 h,name=line.split('  ',1);assert sha(B/name)==h
# separate public ZIP, exactly 243 model files + neutral README, no private artifacts
public_zip=D/'rgsa_formalization_inputs_v5121_human_approved.zip';audit_zip=D/'rgsa_v5121_human_approved_freeze.zip'
for out,base,prefix in [(public_zip,PUB,''),(audit_zip,B,B.name+'/')]:
 with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
  for f in sorted(base.rglob('*')):
   if f.is_file():z.write(f,prefix+f.relative_to(base).as_posix())
 with zipfile.ZipFile(out) as z:
  assert z.testzip() is None
  for f in sorted(base.rglob('*')):
   if f.is_file():assert sha_bytes(z.read(prefix+f.relative_to(base).as_posix()))==sha(f)
# Publish directly readable final manifest and status CSV alongside the archives.
cp(PRIV/'freeze_manifest.json',D/'rgsa_v5121_freeze_manifest.json');cp(PRIV/'approval_status.csv',D/'rgsa_v5121_approval_status.csv');cp(PRIV/'human_approval.json',D/'rgsa_v5121_human_approval.json')
print(json.dumps({k:v for k,v in manifest.items() if k not in ('models_manifest','original_archives_sha256','limitations','post_review_differences')},ensure_ascii=False,indent=2));print('files in freeze bundle',len(files)+1)
print('Public zip:',public_zip,public_zip.stat().st_size,sha(public_zip));print('Freeze zip:',audit_zip,audit_zip.stat().st_size,sha(audit_zip))
