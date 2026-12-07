#!/usr/bin/env python3
"""Controlled adaptation-only experiment; reconstruct v5.0.8 or v5.0.9 Joint Freeze offline.
The old joint journal is replayed with its original policy identity, never with
new API calls. The new adaptation journal starts with an empty overlay and no
old adaptation review history. Experimental output is NOT a normal audit/export.
"""
from __future__ import annotations
import argparse, fcntl, hashlib, json, os, uuid
from pathlib import Path
import pipeline as v
import joint_grounding as joint
import runtime

OLD_POLICIES = {'RGSA_V50_COMPRESSED_JOINT_RUNTIME_V8_CONDITIONAL_ADAPTATION', 'RGSA_V50_COMPRESSED_JOINT_RUNTIME_V9_REVIEW_CONSISTENCY', 'RGSA_V50_COMPRESSED_JOINT_RUNTIME_V10_CONDITIONAL_COMPLETENESS'}
DEFAULT_SEED = v.ROOT / 'replay_seeds/v509_propaan'


def restore(seed, preflight_dir):
    """Re-execute original joint decisions and retrieval using recorded replies.
    Validate the exact frozen state, not just a snapshot imported on trust.
    No original adaptation decisions enter the new adaptation context.
    """
    seed = Path(seed).resolve()
    old_cfg = v.read(seed/'run_configuration.json')
    old_policy = old_cfg['policy']
    v.require(old_policy in OLD_POLICIES, 'Expected a v5.0.8–v5.0.10 source audit')
    a = v.load_config(old_cfg)
    env = v.environment(v.ROOT, preflight_dir)
    _, _, policy, catalog = env
    new_cfg = v.config_dict(a, v.ROOT, policy, catalog, preflight_dir)
    # Preflight summary changes when other models are recompressed. A historical
    # seed remains eligible ONLY if its exact original preflight receipt is still
    # present and its old config binds the archived summary. Original joint
    # prompts are also retained for exact request/journal replay.
    historical = v.ROOT/'replay_seeds/historical_joint_context'
    old_summary = v.read(historical/'summary.json')
    current_summary = v.read(Path(preflight_dir)/'summary.json')
    mid = v.read(seed/'status.json')['model_id']
    v.require(v.preflight.sha(historical/'summary.json') == old_cfg['preflight_summary_sha256']
              and old_summary['model_receipts'].get(mid) is not None
              and old_summary['model_receipts'][mid] == current_summary['model_receipts'].get(mid),
              'Historical preflight or model receipt changed')
    ignored = {'policy', 'implementation_sha256', 'preflight_summary_sha256'}
    v.require({k:x for k,x in old_cfg.items() if k not in ignored} ==
              {k:x for k,x in new_cfg.items() if k not in ignored},
              'Source policy, retrieval index, preflight or settings changed')
    old_status = v.read(seed/'status.json')
    v.require(not old_status['fixture_only'] and old_status['status'] in (v.sv.READY, v.sv.PENDING),
              'Seed must be a completed non-fixture audit')
    v.require(old_status['run_config_sha256'] == v.digest(old_cfg), 'Original config changed')
    mid = old_status['model_id']
    # Verify original final artifacts and event chain. This is not a new legal assessment.
    for name, sha in old_status['artifact_sha256'].items():
        v.require(hashlib.sha256((seed/name).read_bytes()).hexdigest() == sha,
                  'Seed artifact changed: '+name)
    for name, sha in old_status['projection_sha256'].items():
        v.require(hashlib.sha256((seed/'projection'/name).read_bytes()).hexdigest() == sha,
                  'Seed projection changed: '+name)
    j = v.Journal(seed, old_cfg, replay=True)
    parent = v.digest(old_cfg)
    for i, path in enumerate(j.existing):
        event = v.read(path)
        sha = event.pop('event_sha256')
        v.require(event['index']==i and event['previous_sha256']==parent and v.digest(event)==sha,
                  'Seed event chain changed: '+str(path))
        parent = sha
    v.require(len(j.existing)==old_status['journal']['events'] and
              parent==old_status['journal']['last_event_sha256'], 'Seed journal identity changed')
    ctx = v.context(v.ROOT, preflight_dir, mid, a, env, static_presence=False,joint_prompt_dir=historical/'prompts')
    j.record('START', {'model_id':mid, 'initial_context_sha256':ctx.binding_sha256,
                       'config_sha256':v.digest(old_cfg), 'fixture_only':False})
    # Historical joint prompts and model receipt are bound to the original
    # journal. Strict request and response matching remains on.
    active = v.POLICY
    try:
        v.POLICY = old_policy
        ctx, state, history, freeze, review = v.joint_phase(ctx, a, j, catalog)
    finally:
        v.POLICY = active
    v.require(j.i < len(j.existing) and v.read(j.existing[j.i])['kind']=='ADAPTATION_ATTEMPT',
              'Seed does not end its joint phase at the adaptation boundary')
    snap = v.read(seed/'registry.private.json')
    v.require(snap['state']==state and snap['retrieval_rounds']==history and
              snap['context_sha256']==ctx.binding_sha256 and snap['joint_freeze']==freeze and
              snap['joint_review']==review, 'Reconstructed joint state differs from seed')
    v.require(freeze==v.read(seed/'joint_freeze.private.json') and
              review==v.read(seed/'joint_review.json') and
              state['mappings']==v.read(seed/'mapping_registry.private.json') and
              state['io_records']==v.read(seed/'io_registry.private.json') and
              ctx.canonical_sources==v.read(seed/'sources.json') and
              ctx.source_aliases==v.read(seed/'source_aliases.json'), 'Frozen evidence differs from original artifacts')
    v.require(v.digest(freeze)==old_status['joint_freeze_sha256'], 'Joint Freeze digest differs')
    for name, data in [('legal_corpus.json',freeze['legal_corpus']),('interface_contract.json',freeze['interface_contract'])]:
        v.require((seed/'projection'/name).read_bytes()==v.json_bytes(data), 'Frozen public input differs: '+name)
    binding = {'experiment':'ADAPTATION_REPLAY_FROM_'+('V510' if '_V10_' in old_policy else 'V509' if '_V9_' in old_policy else 'V508')+'_JOINT_FREEZE', 'source_config_sha256':v.digest(old_cfg),
               'source_joint_journal_sha256':j.parent, 'source_joint_events':j.i,
               'source_joint_llm_calls_reused':j.calls, 'joint_freeze_sha256':v.digest(freeze),
               'source_final_journal_sha256':old_status['journal']['last_event_sha256']}
    cfg = {**new_cfg, 'adaptation_replay':binding}
    return a, cfg, ctx, state, history, freeze, review, old_status


def review_summary(folder):
    events=[v.read(p) for p in sorted((folder/'events').glob('*.json'))]
    reviews=[]; attempt=None; roles={}
    for e in events:
        if e['kind']=='ADAPTATION_ATTEMPT':attempt=e['data']['adaptation_attempt']
        elif e['kind']=='ADAPTATION_REVIEW':
            r=e['data']['review']
            reviews.append({'attempt':attempt, 'overlay_sha256':e['data']['overlay_sha256'], **r})
        elif e['kind']=='API_CALL' and e['data']['role'].startswith('v50_adaptation'):
            role=e['data']['role'];roles[role]=roles.get(role,0)+1
    seen=set();new_after_first=set()
    for i,r in enumerate(reviews):
        keys={t for issue in r['issues'] for t in issue['target_keys']}
        r['new_issue_target_keys']=sorted(keys-seen)
        if i:new_after_first.update(keys-seen)
        seen.update(keys)
    prices=v.read(v.ROOT/'prices_2026-11-25.json')
    usage=[v.read(p) for p in (folder/'calls/checkpoints').glob('*/receipts/*/usage.json')]
    usage=[r for r in usage if r.get('role','').startswith('v50_adaptation')]
    costs=[runtime.estimate_cost(r,prices) for r in usage]
    return {'reviews':reviews,'attempts':attempt or 0,'adaptation_api_calls':sum(roles.values()),'calls_by_role':roles,
            'distinct_issue_targets':sorted(seen),'new_issue_targets_after_first_review':sorted(new_after_first),
            'successful_http_receipts':len(usage),'estimated_adaptation_cost_usd':sum(costs) if all(c is not None for c in costs) else None,
            'adaptation_tokens':{k:sum(r.get(k) or 0 for r in usage) for k in ('input','output','cached','reasoning','cache_write')}}


def run(seed, out, *, validate_only=False, verify_only=False, retries=5, timeout=900, max_retry_wait=180, verbose=False):
    seed=Path(seed).resolve();out=Path(out).resolve();preflight=v.ROOT/'verification_v50_preflight'
    v.require(not (seed==out or seed in out.parents or out in seed.parents), 'Replay output must be separate from seed')
    a,cfg,ctx,state,history,freeze,review,old=restore(seed,preflight)
    mid=state['model_id']; folder=out/'audit'/mid
    baseline=review_summary(seed)
    baseline.update(adaptation_count=old['adaptation_count'],adaptation_attempts_used=old['adaptation_attempts_used'],
                    final_verdict=v.read(seed/'adaptation_review.json')['review']['verdict'])
    report={'model_id':mid,'adaptation_replay':cfg['adaptation_replay'],'baseline':baseline,
            'frozen_targets':len(ctx.targets),'frozen_legal_sources':len(freeze['official_source_targets']),
            'initial_overlay_count':0,'old_adaptation_reviews_disclosed':False,
            'model':a.model,'reviewer_model':a.reviewer_model or a.model,'max_adaptation_attempts':a.adaptation_rounds}
    if validate_only:
        # Validate first request shape without a paid request or writing a candidate.
        targets=sorted(set(freeze['adaptation_targets'])|set(v.adaptation.repair_targets(ctx,state,{'issues':freeze['outstanding_joint_issues']})))
        if targets:
            body=v.adaptation.request_body(ctx,state,freeze,{},role='solver',assigned=targets,model=a.model,reviewer_model=a.reviewer_model,cache_mode=a.cache_mode,max_adaptation_attempts=max(1,a.adaptation_rounds))
            report['initial_solver_request_sha256']=v.digest(v.body_settings(body,a))
        report['initial_adaptation_targets']=targets
        report['validation']='PASS_OFFLINE_JOINT_REPLAY';report['new_api_calls']=0
        print(json.dumps(report,ensure_ascii=False,indent=2));return report
    v.require(verify_only or os.environ.get('OPENAI_API_KEY'), 'Set OPENAI_API_KEY before running the live experiment')
    v.require(retries>=0 and timeout>0 and max_retry_wait>=0,'Invalid transport settings')
    a.retries=retries;a.timeout=timeout;a.max_retry_wait=max_retry_wait;a.limiter=runtime.Limiter();a.run_id=uuid.uuid4().hex
    if verify_only:
        v.require(out.is_dir(),'Replay output missing')
    else:out.mkdir(parents=True,exist_ok=True)
    with (out/'.run.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        cp=out/'run_configuration.json'
        if cp.exists():v.require(v.read(cp)==cfg,'Replay configuration or seed changed; use a new output directory')
        else:
            v.require(not verify_only,'Missing replay configuration');v.dump(cp,cfg)
        if verify_only:v.require(v.read(folder/'run_configuration.json')==cfg,'Model replay config differs')
        else:
            folder.mkdir(parents=True,exist_ok=True)
            if (folder/'run_configuration.json').exists():v.require(v.read(folder/'run_configuration.json')==cfg,'Model replay config differs')
            else:v.dump(folder/'run_configuration.json',cfg)
        # The new journal never contains paid joint requests or the old overlay.
        def execute(replay):
            j=v.Journal(folder,cfg,replay=replay)
            if not replay:j.diagnostics={'run_id':a.run_id,'model_id':mid,'total_targets':len(ctx.targets),'target_count':len(ctx.targets)}
            j.record('ADAPTATION_REPLAY_START',{'model_id':mid,'seed':cfg['adaptation_replay'],'initial_overlay_sha256':v.digest({})})
            try:
                overlay,receipt,attempts=v.adaptation_phase(ctx,state,history,freeze,review,a,j)
                status,project=v.produce(ctx,state,history,freeze,review,overlay,receipt,j,attempts)
                # Frozen input identity checked again after adaptation.
                for name in ('legal_corpus.json','interface_contract.json'):
                    v.require((folder/'projection'/name).read_bytes()==(seed/'projection'/name).read_bytes(),'Replay changed public frozen input: '+name)
            except v.Blocked as e:
                j.record('BLOCKED',{'reason':e.reason,**e.details});status={'status':'REVIEW_REQUIRED','model_id':mid,'review_policy':v.POLICY,'reason':e.reason,**e.details,'journal':j.finish(),'fixture_only':False};project=None
                if not replay:v.dump(folder/'status.json',status)
            if replay:v.require(status==v.read(folder/'status.json'),'Replay status differs')
            return status,project
        if verify_only or (folder/'status.json').is_file():
            status,project=execute(True)
        else:
            prices=v.read(v.ROOT/'prices_2026-11-25.json')
            with runtime.capture_events(a.run_id,out/'events'/f'{a.run_id}.jsonl',verbose,prices=prices):
                try:status,project=execute(False)
                finally:runtime.summarize(out,v.dump,v.read,prices,a.run_id)
        result=review_summary(folder);result.update(status=status['status'],adaptation_count=status.get('adaptation_count'),adaptation_attempts_used=status.get('adaptation_attempts_used'),final_verdict=result['reviews'][-1]['verdict'] if result['reviews'] else None)
        report.update(result=result,experimental_only=True,standard_export_supported=False)
        if not verify_only:
            v.dump(out/'comparison.json',report);v.dump(out/'run_summary.json',[status])
        print(json.dumps(report,ensure_ascii=False,indent=2));return report


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--seed',type=Path,default=DEFAULT_SEED);p.add_argument('--out',type=Path,required=True)
    group=p.add_mutually_exclusive_group();group.add_argument('--validate-only',action='store_true');group.add_argument('--verify-only',action='store_true')
    p.add_argument('--retries',type=int,default=5);p.add_argument('--timeout',type=int,default=900);p.add_argument('--max-retry-wait',type=float,default=180);p.add_argument('--verbose-events',action='store_true');a=p.parse_args()
    run(a.seed,a.out,validate_only=a.validate_only,verify_only=a.verify_only,retries=a.retries,timeout=a.timeout,max_retry_wait=a.max_retry_wait,verbose=a.verbose_events)

if __name__=='__main__':main()
