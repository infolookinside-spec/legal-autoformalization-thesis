#!/usr/bin/env python3
"""RGSA 5.0: verified compressed input, joint grounding, frozen local completion.
The canonical execution journal is reconstructed deterministically on resume and
export. No compressor or benchmark interpreter is called by this runtime.
"""
from __future__ import annotations
import source_paths
import argparse, copy, fcntl, hashlib, json, os, sys, uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from types import SimpleNamespace
import runtime, legal_grounding, source_verification as sv
import joint_grounding as joint, retrieval as retrieval, adaptation as adaptation
import preflight as preflight
import normative_mapping as mapping
import keyword_resolution as keyword
import source_policy as scope
import temporal_resolution as temporal

ROOT=Path(__file__).resolve().parent
POLICY='RGSA_V50_COMPRESSED_JOINT_RUNTIME_V12_SUBSTANTIVE_NON_NORMATIVE_PATCH'
MAX_COUNTEREXAMPLE_REPAIRS=2
require=joint.require
read=legal_grounding.read;dump=legal_grounding.dump;digest=runtime.digest
VALIDATION_ERRORS=(ValueError,TypeError,KeyError,IndexError,AttributeError)

def json_bytes(obj):return (json.dumps(obj,ensure_ascii=False,indent=2,sort_keys=True)+'\n').encode('utf-8')
def dump_final(path,obj):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);tmp=path.with_suffix(path.suffix+'.tmp');tmp.write_bytes(json_bytes(obj));tmp.replace(path)
def artifact_sha(obj):return hashlib.sha256(json_bytes(obj)).hexdigest()


def implementation_digest(root):
    # Bind the actual code and active prompts, including reused validators,
    # original-model semantic evidence builders and literal-source resolvers.
    files=[*root.glob('*.py'),*root.glob('contracts/*.py'),*root.glob('prompts/v50_*.txt'),root/'refactor_bindings.json']
    files=[p for p in files if not p.name.startswith('test_')]
    return digest({str(p.relative_to(root)):preflight.sha(p) for p in sorted(files)})


def config_dict(a,root,policy,catalog,preflight_dir):
    return {'policy':POLICY,'implementation_sha256':implementation_digest(root),'source_policy_sha256':policy.sha256,'keyword_catalog':catalog.fingerprint,'preflight_summary_sha256':preflight.sha(preflight_dir/'summary.json'),**{k:getattr(a,k) for k in ('model','reviewer_model','endpoint','threshold','rounds','source_rounds','reviewer_source_rounds','validation_rounds','adaptation_rounds','cache_mode','service_tier','max_completion_tokens')}}


def load_config(config):
    return SimpleNamespace(**config,reasoning_state=False,resume=True,timeout=900,retries=5,max_retry_wait=180,bytes_per_token=2.5,run_id=None)


def verify_config(a,config,root,policy,catalog,preflight_dir):
    require(config_dict(a,root,policy,catalog,preflight_dir)==config,'Run configuration, code, prompts, source index or preflight identity changed; use original inputs or a new output directory')


class Journal:
    """Append-only sequence of hashed transitions; API receipts are separate.
    Replay can read only; normal resume never reissues recorded calls.
    """
    def __init__(self,folder,config,*,replay=False,transport=None):
        self.folder=Path(folder);self.config=config;self.replay=replay;self.transport=transport
        self.events=self.folder/'events';self.i=0;self.parent=digest(config);self.calls=0
        self.existing=sorted(self.events.glob('*.json'));self.diagnostics=None
        require([p.name for p in self.existing]==[f'{i:05d}.json' for i in range(len(self.existing))],'Journal has missing/foreign events')
        if not replay:self.events.mkdir(parents=True,exist_ok=True)
    def record(self,kind,data):
        obj={'index':self.i,'kind':kind,'previous_sha256':self.parent,'data':data};obj['event_sha256']=digest(obj)
        path=self.events/f'{self.i:05d}.json'
        if path.exists():require(read(path)==obj,'Journal replay mismatch: '+str(path))
        else:
            require(not self.replay,'Missing replay event: '+str(path));dump(path,obj)
            self.report(kind,data)
        self.i+=1;self.parent=obj['event_sha256'];return obj
    def report(self,kind,data):
        if self.diagnostics is None or self.replay:return
        fields=dict(self.diagnostics);fields['v50_diagnostics']=True
        if kind=='VALIDATION_ERROR':
            role=data['role'];fields.update(validation_attempt=getattr(self,'last_validation_attempt',None),stage=role,phase='ADAPTATION' if role.startswith('adaptation') else 'JOINT_GROUNDING',error=data['error'])
            if role.endswith('_review'):fields['phase']='ADAPTATION_REVIEW' if role.startswith('adaptation') else 'JOINT_REVIEW'
            fields['target_count']=len(data.get('assigned',[])) if 'assigned' in data else fields['total_targets']
            if 'accepted_target_keys' in data:fields['accepted_targets']=len(data['accepted_target_keys'])
        elif kind=='SOURCE_RETRIEVAL':
            keys={k for q in data['requests'].values() for k in q['target_keys']}
            fields.update(phase='JOINT_GROUNDING',stage=kind,target_count=len(keys),source_stage=data['stage'],round=data['round'],requests=len(data['requests']),skipped_requests=len(data.get('skipped_requests',[])),new_sources=len(data['added_source_ids']),deferred_sources=len(data['deferred_source_ids']),working_sources=len(data['working_source_fingerprints']))
        elif kind=='SOURCE_REASSESSMENT_SKIPPED':
            fields.update(phase='JOINT_GROUNDING',stage=kind,target_count=0,**data)
        elif kind in ('REQUEST_REJECTED','VALIDATION_IGNORED'):
            fields.update(phase='ADAPTATION' if data['role'].startswith('adaptation') else 'JOINT_GROUNDING',stage=kind,target_count=len({k for e in data['errors'] for k in e.get('target_keys',[])}),error=runtime.canonical(data['errors']))
        elif kind in ('JOINT_REVIEW','ADAPTATION_REVIEW'):
            review=data['review'];fields.update(phase=kind,stage=kind,verdict=review['verdict'],issue_count=len(review['issues']))
        elif kind=='JOINT_EXIT':
            fields.update(phase='JOINT_FREEZE',stage=kind,verdict=data['verdict'],reason=data['reason'],issue_count=len(data['outstanding_issues']),repairs_used=data['repairs_used'],repair_budget=data['repair_budget'])
        elif kind in ('JOINT_REPAIR_NO_CHANGE','JOINT_COUNTEREXAMPLE_DEFERRED'):
            fields.update(phase='JOINT_REVIEW',stage=kind,**data)
        elif kind in ('ADAPTATION_ATTEMPT','ADAPTATION_REPAIR_NO_CHANGE','ADAPTATION_NO_ELIGIBLE_OWNER','ADAPTATION_SKIPPED'):
            fields.update(phase='ADAPTATION',stage=kind,**data)
        elif kind=='BLOCKED':
            fields.update(phase='FINALIZATION',stage=kind,reason=data['reason'])
        elif kind=='REGISTRY':
            phase=data['phase']
            if phase not in ('JOINT_PATCH','ADAPTATION_PATCH'):return
            fields.update(phase='ADAPTATION' if phase=='ADAPTATION_PATCH' else 'JOINT_GROUNDING',stage='VALIDATION_OK',target_count=getattr(self,'last_assigned_count',fields['total_targets']))
            kind='VALIDATION_OK'
        else:return
        runtime.emit(kind,**fields)
    def call(self,role,body,a,mid,*,assigned,total,attempt,reason):
        self.last_assigned_count=len(assigned)
        self.last_validation_attempt=attempt+1
        index=self.i;log=self.folder/'calls'/f'{index:05d}_{role}';p=log.with_suffix('.request.json');r=log.with_suffix('.response.json')
        has_event=(self.events/f'{index:05d}.json').exists()
        if has_event or self.replay:
            require(p.is_file() and r.is_file() and read(p)==body,'Missing or changed recorded API request/response')
            raw=read(r)
        elif self.transport is not None:
            # Test harness only; CLI has no option for fixture injection.
            reply=self.transport(role,body);raw={'status':'completed','output':[{'type':'message','role':'assistant','content':[{'type':'output_text','text':runtime.canonical(reply)}]}],'fixture_only':True}
            dump(p,body);dump(r,raw)
        else:
            # Same transport, cache, HTTP retries and usage accounting as v4.11.
            # The prebuilt body is not routed through any legacy prompt builder.
            raw=runtime.call(role,{'model_id':mid},a,log,ROOT,dump,read,require,log_context={'model_id':mid,'phase':('ADAPTATION_REVIEW' if role.endswith('_review') else 'ADAPTATION') if role.startswith('v50_adaptation') else ('JOINT_REVIEW' if role.endswith('_review') else 'JOINT_GROUNDING'),'stage':role,'target_count':len(assigned),'total_targets':total,'validation_attempt':attempt+1,'call_reason':reason,'v50_diagnostics':True},prebuilt_body=body,raw_response=True)
            require(read(r)==raw,'Transport response mismatch')
        require(self.transport is not None or not raw.get('fixture_only'),'Test fixture cannot be used for production resume/export')
        self.record('API_CALL',{'role':role,'request_file':str(p.relative_to(self.folder)),'response_file':str(r.relative_to(self.folder)),'request_sha256':digest(body),'response_sha256':digest(raw),'reasoning':body['reasoning']['effort']})
        self.calls+=1
        try:return runtime.parse_result(raw,require)
        except VALIDATION_ERRORS as e:return {'__rgsa_invalid_api_output__':str(e)}
    def finish(self):
        require(self.i==len(list(self.events.glob('*.json'))),'Unconsumed execution journal events')
        return {'events':self.i,'last_event_sha256':self.parent,'llm_calls':self.calls}


def atomic_state(j,ctx,state,history,phase,**extra):
    data={'policy':POLICY,'phase':phase,'context_sha256':ctx.binding_sha256,'state':state,'retrieval_rounds':history,**extra}
    # The journal/recorded raw responses are the authority, not this convenience
    # snapshot. A crash between events cannot advance the accepted state.
    j.record('REGISTRY',{'phase':phase,'sha256':digest(data)})
    if not j.replay:dump(j.folder/'registry.private.json',data)
    return data


def checked_reply(reply):
    if set(reply)=={'__rgsa_invalid_api_output__'}:raise ValueError('Invalid API output: '+str(reply['__rgsa_invalid_api_output__']))
    return reply

def body_settings(body,a):
    body=copy.deepcopy(body);body['service_tier']=a.service_tier
    if a.max_completion_tokens is not None:body['max_output_tokens']=a.max_completion_tokens
    runtime.validate_json_mode(body);return body


def prepare_freeze(ctx,state,receipt,*,exit_reason=None):
    """Use the established literal assembly/verification gates for the UNION
    of Mapping and I/O-only legal support. No LLM source assembly.
    """
    f=joint.freeze_selection(ctx,state,receipt,allow_exhausted=True,exit_reason=exit_reason)
    chosen=f['official_source_targets'];src=ctx.canonical_sources
    selected={sid:src[sid] for sid in chosen}
    require(all(temporal.admissible(v) for v in selected.values()),'Selected law outside temporal policy')
    # Unincorporated historical definitions are terminology context, not law.
    contextual={sid for sid,v in selected.items() if temporal.definition_only(v) and not temporal.anchors(v,selected)}
    def registry(ids):
        return {'model_id':state['model_id'],'targets':{k:v for k,v in ctx.targets.items()},'records':{k:{'basis':[{'source_id':sid} for sid,owners in chosen.items() if sid in ids and k in owners]} for k in ctx.targets}}
    reg=registry(set(chosen)-contextual)
    _,_,issues,gates=mapping.assemble(reg,src,ctx.original_pkg,legal_grounding)
    context_decisions=[{'source_id':sid,'decision':'SCOPE_ONLY','covered_by':None,'target_keys':chosen[sid]} for sid in sorted(contextual)]
    gates.extend(scope.strict_source_blockers({'source_decisions':context_decisions},src))
    hard,deferred=sv.split(gates,src)
    if issues or hard:return None,issues,hard
    decisions,corpus,issues,gates=mapping.assemble(reg,src,ctx.original_pkg,legal_grounding,defer_verification=True)
    require(not issues and not gates and corpus is not None,'Literal corpus assembly failed after source gate split')
    decisions['source_decisions'].extend(context_decisions)
    corpus=legal_grounding.legal_projection(decisions,src,ctx.original_pkg)
    require(not legal_grounding.legal_projection_check(corpus,ctx.original_pkg),'Invalid literal corpus projection')
    project={'legal_corpus.json':corpus,'interface_contract.json':f['interface_contract']}
    structural=legal_grounding.contract_blockers(project)
    if structural:return None,[],structural
    queue=sv.queue(registry(set(chosen)),src,deferred,{s:{'targets':owners} for s,owners in chosen.items()})
    f.update(status='JOINT_FROZEN',source_decisions=decisions['source_decisions'],legal_corpus=corpus,source_verification_queue=queue)
    return f,[],[]


def issue_aliases(ctx,issues):
    return [{**i,'kind':'EVIDENCE_RETENTION','source_ids':[ctx.source_aliases[s] for s in i['source_ids']]} for i in issues]


def issue_key(issue):
    # The reviewer owns semantic identity. Exact duplicate fallback does not
    # conflate different objections merely because they share target/source IDs.
    if issue.get('counterexample_id'):return issue['counterexample_id']
    return 'EXACT:'+digest({'kind':issue['kind'],'target_keys':sorted(issue['target_keys']),
                           'source_ids':sorted(issue['source_ids']),
                           'description':' '.join(issue['description'].split())})[:24]


def joint_phase(ctx,a,j,catalog):
    state=joint.blank_state(ctx);history=[];rejected_requests=[];review_index=0;repairs=0;issue_ledger={}
    def ledger_feedback():
        return [{'kind':'COUNTEREXAMPLE_LEDGER','max_repairs_per_objection':MAX_COUNTEREXAMPLE_REPAIRS,
                 'prior_objections':[issue_ledger[k] for k in sorted(issue_ledger)]}] if issue_ledger else []
    def track_issues(issues):
        for issue in issues:
            k=issue_key(issue);count=issue_ledger.get(k,{}).get('repairs_used',0)
            issue_ledger[k]={'key':k,'repairs_used':count,'last_issue':copy.deepcopy(issue)}
    def count_repairs(issues):
        track_issues(issues)
        for k in {issue_key(i) for i in issues}:issue_ledger[k]['repairs_used']+=1

    def reject_requests(errors):
        if errors:
            rejected_requests.extend(copy.deepcopy(errors))
            j.record('REQUEST_REJECTED',{'role':'joint_solver','errors':errors})
    def remaining():
        phase='INITIAL' if review_index==0 else 'REVIEWER'
        return max(0,(a.source_rounds if phase=='INITIAL' else a.reviewer_source_rounds)-sum(e['stage']==phase and bool(e['requests']) for e in history))
    def patch(assigned,feedback,reason='INITIAL'):
        nonlocal state,ctx
        initial=list(assigned);pending=list(initial);queued=[]
        fb=copy.deepcopy(list(feedback));last=None
        for attempt in range(a.validation_rounds+1):
            body=joint.request_body(ctx,state=state,assigned=pending,feedback=fb,model=a.model,reviewer_model=a.reviewer_model,source_rounds_remaining=remaining(),cache_mode=a.cache_mode)
            if attempt:body['reasoning']['effort']='medium'
            reply=j.call('v50_joint_solver',body_settings(body,a),a,state['model_id'],assigned=pending,total=len(ctx.targets),attempt=attempt,reason='VALIDATION_REPAIR' if attempt else reason)
            try:
                trial,next_pending,errors,request_errors=joint.collect_patch(ctx,state,checked_reply(reply),pending,source_rounds_remaining=remaining())
            except VALIDATION_ERRORS as e:
                # An invalid top-level envelope cannot be attributed to rows.
                last=str(e);j.record('VALIDATION_ERROR',{'role':'joint_solver','assigned':pending,'error':last});fb.append({'kind':'VALIDATION_ERROR','description':last,'target_keys':pending});continue
            accepted=[k for k in pending if k not in next_pending]
            for q in trial['source_requests']:
                if q not in queued:queued.append(q)
            trial['source_requests']=copy.deepcopy(queued);state=trial
            reject_requests(request_errors)
            ignored=[e for e in errors if not e['target_keys']]
            if ignored:j.record('VALIDATION_IGNORED',{'role':'joint_solver','errors':ignored})
            pending=next_pending
            if pending:
                # Canonically retain every validated row, including valid
                # replacements of old records. Pending replacements cannot be
                # treated as complete merely because an old row exists.
                relevant=[e for e in errors if e['target_keys']]
                last=runtime.canonical(relevant)
                j.record('VALIDATION_ERROR',{'role':'joint_solver','assigned':pending,'accepted_target_keys':accepted,'errors':relevant,'error':last})
                atomic_state(j,ctx,state,history,'JOINT_PARTIAL_PATCH',pending_targets=pending)
                fb=[*feedback,*[{'kind':'VALIDATION_ERROR',**e} for e in relevant]]
                continue
            # A request queued before another row was repaired must still be
            # authorized by the final accepted assessment and original scope.
            queue,rejected=joint.collect_requests(queued,ctx,initial,state['mappings'],remaining=remaining())
            reject_requests(rejected)
            state['source_requests']=queue
            joint.validate_state(ctx,state)
            atomic_state(j,ctx,state,history,'JOINT_PATCH')
            # Resolver failures of catalogue/provenance checks are hard errors,
            # not evidence that the solver should regenerate a valid mapping.
            return retrieval.resolve_round(ctx,queue,history,catalog,'INITIAL' if review_index==0 else 'REVIEWER') if queue else None
        raise Blocked('JOINT_SOLVER_VALIDATION_BUDGET_EXHAUSTED',description=last,pending_targets=pending)
    def drain(resolved):
        nonlocal ctx,state
        while resolved is not None:
            new,receipt=resolved;keys=receipt['reassessment_target_keys']
            history.append(receipt);ctx=new;j.record('SOURCE_RETRIEVAL',receipt)
            state={**state,'source_requests':[]};atomic_state(j,ctx,state,history,'SOURCE_RETRIEVAL')
            if not keys:
                # Negative/duplicate lookups are operational feedback for the
                # next global review, not a reason to run the solver again.
                j.record('SOURCE_REASSESSMENT_SKIPPED',{'round':receipt['round'],'reason':'NO_NEW_EVIDENCE_OR_DEFERRED_CANDIDATES'})
                return
            resolved=patch(keys,[retrieval.feedback(ctx,history,keys)],'SOURCE_REASSESSMENT')
    def independent_review():
        nonlocal review_index
        fb=([retrieval.feedback(ctx,history,list(ctx.targets))] if history else [])+ledger_feedback();last=None
        if rejected_requests:fb.append({'kind':'SOURCE_REQUESTS_REJECTED','description':'These individual requests were not executed. Assess any residual evidence limitations; their rejection is not a legal finding.','requests':copy.deepcopy(rejected_requests)})
        for attempt in range(a.validation_rounds+1):
            body=joint.request_body(ctx,role='review',state=state,feedback=fb,review_index=review_index,model=a.model,reviewer_model=a.reviewer_model,source_rounds_remaining=a.reviewer_source_rounds if review_index==0 else remaining(),cache_mode=a.cache_mode)
            if attempt:body['reasoning']['effort']='medium'
            reply=j.call('v50_joint_review',body_settings(body,a),a,state['model_id'],assigned=list(ctx.targets),total=len(ctx.targets),attempt=attempt,reason='VALIDATION_REPAIR' if attempt else ('FIRST_REVIEW' if review_index==0 else 'RE_REVIEW'))
            try:receipt=joint.validate_review(ctx,state,checked_reply(reply))
            except VALIDATION_ERRORS as e:
                last=str(e);j.record('VALIDATION_ERROR',{'role':'joint_review','error':last});fb.append({'kind':'VALIDATION_ERROR','description':last});continue
            j.record('JOINT_REVIEW',receipt);track_issues(receipt['review']['issues']);review_index+=1;return receipt
        raise Blocked('JOINT_REVIEW_VALIDATION_BUDGET_EXHAUSTED',description=last)
    drain(patch(list(ctx.targets),[]))
    receipt=independent_review()
    while True:
        review=receipt['review'];issues=review['issues']
        actionable=[i for i in issues if issue_ledger[issue_key(i)]['repairs_used']<MAX_COUNTEREXAMPLE_REPAIRS]
        deferred=[i for i in issues if i not in actionable]
        if deferred:
            j.record('JOINT_COUNTEREXAMPLE_DEFERRED',{'issue_count':len(deferred),'target_count':len({k for i in deferred for k in i['target_keys']}),'counterexample_keys':sorted({issue_key(i) for i in deferred}),'repairs_used':repairs,'per_objection_limit':MAX_COUNTEREXAMPLE_REPAIRS})
        if review['verdict']=='PASS' or repairs>=a.rounds or not actionable:
            reason='PASS' if review['verdict']=='PASS' else 'REPAIR_BUDGET_EXHAUSTED' if repairs>=a.rounds else 'COUNTEREXAMPLE_LIMIT_REACHED'
            frozen,structural,hard=prepare_freeze(ctx,state,receipt,exit_reason=reason)
            if hard:raise Blocked('JOINT_FREEZE_SOURCE_OR_INTERFACE_GATE',blockers=hard)
            if not structural:
                require(frozen is not None,'No freeze after passing deterministic checks')
                j.record('JOINT_EXIT',{'reason':frozen['joint_exit_reason'],'repairs_used':repairs,'repair_budget':a.rounds,'verdict':review['verdict'],'outstanding_issues':issues,'objection_ledger':issue_ledger})
                atomic_state(j,ctx,state,history,'JOINT_FREEZE',joint_freeze=frozen,joint_review=receipt);return ctx,state,history,frozen,receipt
            if repairs>=a.rounds:raise Blocked('JOINT_FREEZE_STRUCTURAL_GATE',issues=[*issues,*issue_aliases(ctx,structural)])
            # The counterexample limit never suppresses a structural assembly
            # error. Only Reviewer objections are subject to that cap.
            repair_issues=[*actionable,*issue_aliases(ctx,structural)]
        else:repair_issues=actionable
        repairs+=1;count_repairs(actionable);assigned=sorted({k for i in repair_issues for k in i['target_keys']});before=digest(state);context_before=ctx.binding_sha256
        feedback=[*repair_issues,*ledger_feedback()]
        if history:feedback.append(retrieval.feedback(ctx,history,assigned))
        drain(patch(assigned,feedback,'JOINT_REPAIR'))
        # A no-op consumes a repair round; never ask the reviewer to change its
        # verdict on the identical rejected state. Reuse its bound receipt.
        if before==digest(state) and context_before==ctx.binding_sha256:
            j.record('JOINT_REPAIR_NO_CHANGE',{'repairs_used':repairs,'repair_budget':a.rounds})
        else:receipt=independent_review()


class Blocked(Exception):
    def __init__(self,reason,**details):super().__init__(reason);self.reason=reason;self.details=details


def adaptation_skip_receipt(ctx,state,freeze,joint_review):
    """Only a clean, bound joint approval can waive the unchanged overlay review."""
    if (freeze['joint_review_verdict']!='PASS' or freeze['joint_exit_reason']!='PASS'
        or joint_review['review']['verdict']!='PASS' or joint_review['review']['issues']
        or joint_review['review']['adaptation_targets'] or freeze['adaptation_targets']
        or freeze['outstanding_joint_issues'] or freeze['unresolved_io_issues']
        or any(row['assessment'] not in ('SUPPORTED','NON_NORMATIVE') for row in state['mappings'].values())):
        return None
    require(joint_review==joint.validate_review(ctx,state,joint_review['review']),'Stale joint review at skip gate')
    return {'status':'SKIPPED','reason':'CLEAN_JOINT_PASS_NO_ADAPTATION_REQUIRED',
            'freeze_sha256':digest(freeze),'joint_review_sha256':digest(joint_review),
            'overlay_sha256':digest({})}


def adaptation_phase(ctx,state,history,freeze,joint_review,a,j):
    overlay={};review_index=0;review_history=[];synthetic_allowed_targets=[];round_index=1;max_attempts=max(1,a.adaptation_rounds)
    require(1<=max_attempts<=5,'Adaptation budget must not exceed five substantive attempts')
    require(freeze==prepare_freeze(ctx,state,joint_review,exit_reason=freeze['joint_exit_reason'])[0],'Frozen joint baseline changed')
    def patch(assigned,feedback,reason='INITIAL'):
        nonlocal overlay
        pending=list(assigned);last=None;fb=copy.deepcopy(list(feedback))
        for attempt in range(a.validation_rounds+1):
            body=adaptation.request_body(ctx,state,freeze,overlay,role='solver',assigned=pending,feedback=fb,model=a.model,reviewer_model=a.reviewer_model,cache_mode=a.cache_mode,adaptation_attempt=round_index,max_adaptation_attempts=max_attempts,synthetic_allowed_targets=synthetic_allowed_targets)
            reply=j.call('v50_adaptation_solver',body_settings(body,a),a,state['model_id'],assigned=pending,total=len(ctx.targets),attempt=attempt,reason='VALIDATION_REPAIR' if attempt else reason)
            try:trial,next_pending,errors=adaptation.collect_patch(ctx,state,freeze,overlay,checked_reply(reply),pending,adaptation_attempt=round_index,synthetic_allowed_targets=synthetic_allowed_targets)
            except VALIDATION_ERRORS as e:
                last=str(e);j.record('VALIDATION_ERROR',{'role':'adaptation_solver','assigned':pending,'error':last});fb.append({'kind':'VALIDATION_ERROR','description':last,'target_keys':pending});continue
            accepted=[k for k in pending if k not in next_pending]
            overlay=trial;pending=next_pending
            ignored=[e for e in errors if not e['target_keys']]
            if ignored:j.record('VALIDATION_IGNORED',{'role':'adaptation_solver','errors':ignored})
            if pending:
                relevant=[e for e in errors if e['target_keys']];last=runtime.canonical(relevant)
                j.record('VALIDATION_ERROR',{'role':'adaptation_solver','assigned':pending,'accepted_target_keys':accepted,'errors':relevant,'error':last})
                atomic_state(j,ctx,state,history,'ADAPTATION_PARTIAL_PATCH',joint_freeze=freeze,joint_review=joint_review,local_provisions=overlay,pending_targets=pending)
                fb=[*feedback,*[{'kind':'VALIDATION_ERROR',**e} for e in relevant]];continue
            adaptation.validate_overlay(ctx,state,freeze,overlay,adaptation_attempt=round_index,synthetic_allowed_targets=synthetic_allowed_targets)
            atomic_state(j,ctx,state,history,'ADAPTATION_PATCH',joint_freeze=freeze,joint_review=joint_review,local_provisions=overlay);return
        raise Blocked('ADAPTATION_VALIDATION_BUDGET_EXHAUSTED',description=last,pending_targets=pending)
    def independent_review():
        nonlocal review_index
        last=None;fb=[]
        for attempt in range(a.validation_rounds+1):
            body=adaptation.request_body(ctx,state,freeze,overlay,role='review',feedback=fb,review_history=review_history,review_index=review_index,model=a.model,reviewer_model=a.reviewer_model,cache_mode=a.cache_mode,adaptation_attempt=round_index,max_adaptation_attempts=max_attempts,synthetic_allowed_targets=synthetic_allowed_targets)
            if attempt:body['reasoning']['effort']='medium'
            reply=j.call('v50_adaptation_review',body_settings(body,a),a,state['model_id'],assigned=list(ctx.targets),total=len(ctx.targets),attempt=attempt,reason='VALIDATION_REPAIR' if attempt else ('FIRST_REVIEW' if review_index==0 else 'RE_REVIEW'))
            try:receipt=adaptation.validate_review(ctx,state,freeze,overlay,checked_reply(reply),synthetic_allowed_targets=synthetic_allowed_targets)
            except VALIDATION_ERRORS as e:
                last=str(e);j.record('VALIDATION_ERROR',{'role':'adaptation_review','error':last});fb.append({'kind':'VALIDATION_ERROR','description':last});continue
            j.record('ADAPTATION_REVIEW',receipt)
            review_history.append({'attempt':round_index,'overlay_sha256':receipt['overlay_sha256'],**copy.deepcopy(receipt['review'])})
            review_index+=1;return receipt
        raise Blocked('ADAPTATION_REVIEW_VALIDATION_BUDGET_EXHAUSTED',description=last)
    receipt=None;assigned=sorted(set(freeze['adaptation_targets'])|set(adaptation.repair_targets(ctx,state,{'issues':freeze['outstanding_joint_issues']})));feedback=[]
    for round_index in range(1,max_attempts+1):
        j.record('ADAPTATION_ATTEMPT',{'adaptation_attempt':round_index,'max_adaptation_attempts':max_attempts,'synthetic_allowed_targets':list(synthetic_allowed_targets),'target_count':len(assigned)})
        before=digest(overlay)
        if assigned:patch(assigned,feedback,'INITIAL' if round_index==1 else 'ADAPTATION_REPAIR')
        elif round_index>1:j.record('ADAPTATION_NO_ELIGIBLE_OWNER',{'adaptation_attempt':round_index,'target_count':0})
        # A no-op is still one substantive attempt, not an immediate block.
        # Reuse the independent verdict on identical frozen state and overlay.
        if receipt is None or before!=digest(overlay):
            receipt=independent_review()
            new_allowed=receipt['next_synthetic_allowed_targets']
            if new_allowed!=synthetic_allowed_targets:
                j.record('SYNTHETIC_AUTHORIZATION_UPDATE',{'adaptation_attempt':round_index,'previous_targets':list(synthetic_allowed_targets),'authorized_targets':list(new_allowed),'granted':sorted(set(new_allowed)-set(synthetic_allowed_targets)),'revoked':sorted(set(synthetic_allowed_targets)-set(new_allowed)),'review_sha256':digest(receipt),'decisions':[i for i in receipt['review']['issues'] if 'synthetic_allowed' in i]})
                synthetic_allowed_targets=list(new_allowed)
        elif round_index>1:j.record('ADAPTATION_REPAIR_NO_CHANGE',{'adaptation_attempt':round_index,'max_adaptation_attempts':max_attempts})
        review=receipt['review']
        if review['verdict']=='PASS':
            atomic_state(j,ctx,state,history,'ADAPTATION_FREEZE',joint_freeze=freeze,joint_review=joint_review,local_provisions=overlay,adaptation_review=receipt,adaptation_attempts_used=round_index);return overlay,receipt,round_index
        assigned=adaptation.repair_targets(ctx,state,review);feedback=review['issues']
    atomic_state(j,ctx,state,history,'ADAPTATION_EXHAUSTED',joint_freeze=freeze,joint_review=joint_review,local_provisions=overlay,adaptation_review=receipt,adaptation_attempts_used=max_attempts)
    raise Blocked('ADAPTATION_REPAIR_BUDGET_EXHAUSTED',issues=review['issues'],adaptation_attempts_used=max_attempts)


def produce(ctx,state,history,freeze,joint_review,overlay,adapt_review,j,adaptation_attempts_used):
    require(freeze==prepare_freeze(ctx,state,joint_review,exit_reason=freeze['joint_exit_reason'])[0],'Joint freeze changed before projection')
    if adapt_review.get('status')=='SKIPPED':
        require(not overlay and adaptation_attempts_used==0 and adapt_review==adaptation_skip_receipt(ctx,state,freeze,joint_review),'Invalid adaptation skip receipt')
    else:
        require(adaptation_attempts_used>=1 and adapt_review==adaptation.validate_review(ctx,state,freeze,overlay,adapt_review['review'],synthetic_allowed_targets=adapt_review['synthetic_allowed_targets']) and adapt_review['review']['verdict']=='PASS','Local provision layer is not independently approved')
    ras,metrics=adaptation.public_projection(ctx,state,freeze,overlay,synthetic_allowed_targets=adapt_review.get('synthetic_allowed_targets',[]))
    project={'legal_corpus.json':freeze['legal_corpus'],'interface_contract.json':freeze['interface_contract']}
    if ras['adaptations']:project['reference_adaptations.json']=ras
    pending=freeze['source_verification_queue'];registry=atomic_state(j,ctx,state,history,'FINAL',joint_freeze=freeze,joint_review=joint_review,local_provisions=overlay,adaptation_review=adapt_review,adaptation_attempts_used=adaptation_attempts_used)
    artifacts={'joint_freeze.private.json':freeze,'mapping_registry.private.json':state['mappings'],'io_registry.private.json':state['io_records'],'adaptation_registry.private.json':overlay,'joint_review.json':joint_review,'adaptation_review.json':adapt_review,'sources.json':ctx.canonical_sources,'source_aliases.json':ctx.source_aliases,sv.QUEUE:pending,'reference_adaptation_assessment.private.json':metrics,'registry.private.json':registry}
    if ctx.static_presence_evidence is not None:artifacts['static_presence_evidence.private.json']=ctx.static_presence_evidence
    j.record('FINAL_PROJECTION',{'project':{k:digest(v) for k,v in project.items()},'artifacts':{k:digest(v) for k,v in artifacts.items()}})
    info=j.finish()
    status={'status':sv.PENDING if pending['entries'] else sv.READY,'model_id':state['model_id'],'review_policy':POLICY,'target_counts':ctx.plan['target_counts'],'total_targets':ctx.plan['total_targets'],'initial_reasoning':ctx.plan['initial_solver_reasoning'],'source_policy_sha256':ctx.scope['policy_sha256'],'joint_freeze_sha256':digest(freeze),'joint_review_verdict':freeze['joint_review_verdict'],'joint_exit_reason':freeze['joint_exit_reason'],'outstanding_joint_issue_count':len(freeze['outstanding_joint_issues']),'unresolved_io_issue_count':len(freeze['unresolved_io_issues']),'adaptation_sha256':digest(overlay),'frozen_legal_source_count':len(freeze['official_source_targets']),'official_provision_count':len(freeze['legal_corpus']['provisions']),'pending_source_count':len(pending['entries']),'model_class':ras['model_class'],'adaptation_count':metrics['adaptation_count'],'adaptation_attempts_used':adaptation_attempts_used,'adaptation_phase_status':'SKIPPED' if adapt_review.get('status')=='SKIPPED' else 'REVIEWED','assessment_counts':metrics['assessment_counts'],'legal_expert_validation':False,'journal':info,'run_config_sha256':digest(j.config),'projection_sha256':{k:artifact_sha(v) for k,v in project.items()},'artifact_sha256':{k:artifact_sha(v) for k,v in artifacts.items()},'fixture_only':j.transport is not None}
    status['approval_sha256']=mapping.approval_sha(status)
    if not j.replay:
        for k,v in artifacts.items():dump_final(j.folder/k,v)
        for k,v in project.items():dump_final(j.folder/'projection'/k,v)
        dump(j.folder/'status.json',status)
    else:
        require({p.name for p in (j.folder/'projection').glob('*.json')}==set(project),'Unexpected or missing public projection file')
        for k,v in artifacts.items():require((j.folder/k).read_bytes()==json_bytes(v),'Private artifact changed: '+k)
        for k,v in project.items():require((j.folder/'projection'/k).read_bytes()==json_bytes(v),'Public projection changed: '+k)
    return status,project


def execute(ctx,a,config,folder,catalog,*,replay=False,transport=None):
    j=Journal(folder,config,replay=replay,transport=transport)
    if getattr(a,'run_id',None) and not replay:
        j.diagnostics={'run_id':a.run_id,'model_id':ctx.plan['model_id'],'total_targets':len(ctx.targets),'target_count':len(ctx.targets)}
    j.record('START',{'model_id':ctx.plan['model_id'],'initial_context_sha256':ctx.binding_sha256,'config_sha256':digest(config),'fixture_only':transport is not None})
    try:
        ctx,state,history,frozen,review=joint_phase(ctx,a,j,catalog)
        skip=adaptation_skip_receipt(ctx,state,frozen,review)
        if skip is not None:
            overlay,adapt_review,adaptation_attempts_used={},skip,0
            j.record('ADAPTATION_SKIPPED',skip)
        else:
            overlay,adapt_review,adaptation_attempts_used=adaptation_phase(ctx,state,history,frozen,review,a,j)
        return produce(ctx,state,history,frozen,review,overlay,adapt_review,j,adaptation_attempts_used)
    except Blocked as e:
        j.record('BLOCKED',{'reason':e.reason,**e.details});info=j.finish()
        status={'status':'REVIEW_REQUIRED','model_id':ctx.plan['model_id'],'review_policy':POLICY,'reason':e.reason,**e.details,'journal':info,'fixture_only':transport is not None}
        if not replay:dump(Path(folder)/'status.json',status)
        return status,None


def environment(root,preflight_dir):
    br=joint.behavior.load(root);rr=joint.reach.load(root,br)
    p=scope.Policy(source_paths.policy(root),source_paths.prepared(root),source_paths.external(root),read(source_paths.prepared(root)/'source_catalog.json'))
    c=keyword.Catalog(root,p)
    summary=read(preflight_dir/'summary.json')
    require(summary['verification_mode']=='RECOMPUTED' and summary['baseline_sha256']==br['archive_sha256'],'Need independently recomputed, registry-bound preflight receipts')
    return br,rr,p,c


def context(root,preflight_dir,mid,a,env,*,static_presence=True,joint_prompt_dir=None):
    br,rr,p,c=env
    return joint.make_context(root,mid,preflight_dir,threshold=a.threshold,policy=p,behavior_registry=br,reach_registry=rr,static_presence=static_presence,joint_prompt_dir=joint_prompt_dir)


def config_path(folder):return Path(folder)/'run_configuration.json'


def audit(a):
    root=ROOT;preflight_dir=Path(a.preflight or root/'verification_v50_preflight').resolve();out=Path(a.out).resolve();out.mkdir(parents=True,exist_ok=True)
    require(Path(a.prepared).resolve()==(source_paths.prepared(root)).resolve(),'v5 uses the packaged, receipt-bound prepared dataset')
    require(a.endpoint.rstrip('/').endswith('/responses'),'v5 requires the Responses API')
    require(a.threshold>0 and a.workers>0 and a.bytes_per_token>0 and a.timeout>0 and all(getattr(a,k)>=0 for k in ('rounds','source_rounds','reviewer_source_rounds','validation_rounds','adaptation_rounds','retries','rpm','tpm','max_retry_wait')),'Invalid runtime budgets')
    require(a.max_completion_tokens is None or a.max_completion_tokens>0,'Invalid completion token limit')
    a.reasoning_state=False;a.limiter=runtime.Limiter(a.rpm,a.tpm);a.run_id=uuid.uuid4().hex
    env=environment(root,preflight_dir);br,rr,p,c=env;names=a.select or sorted(br['models']);require(len(names)==len(set(names)) and set(names)<=set(br['models']),'Unknown/duplicate model selection')
    cfg=config_dict(a,root,p,c,preflight_dir)
    with (out/'.run.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if (out/'run_configuration.json').exists():
            require(a.resume,'Existing run: resume or use fresh output');verify_config(a,read(out/'run_configuration.json'),root,p,c,preflight_dir)
        else:dump(out/'run_configuration.json',cfg)
        if not a.dry_run:require(os.environ.get('OPENAI_API_KEY') or all((out/'audit'/mid/'status.json').is_file() and read(out/'audit'/mid/'status.json').get('status') in (sv.READY,sv.PENDING) for mid in names),'Set OPENAI_API_KEY')
        def one(mid):
            folder=out/'audit'/mid;folder.mkdir(parents=True,exist_ok=True)
            ctx=context(root,preflight_dir,mid,a,env)
            if a.dry_run:
                require(not (folder/'events').exists(),'Dry run cannot modify live audit folder')
                body=body_settings(joint.request_body(ctx,model=a.model,reviewer_model=a.reviewer_model,cache_mode=a.cache_mode,source_rounds_remaining=a.source_rounds),a)
                dump(folder/'initial_joint_request.private.json',body)
                status={'status':'DRY_RUN_NOT_AUDITED','model_id':mid,'total_targets':len(ctx.targets),'initial_reasoning':body['reasoning']['effort'],'llm_calls':0}
                dump(folder/'dry_run_status.json',status);return status
            if config_path(folder).exists():require(read(config_path(folder))==cfg,'Model run configuration changed')
            else:dump(config_path(folder),cfg)
            existing=read(folder/'status.json') if (folder/'status.json').exists() else None
            if existing and existing['status'] in (sv.READY,sv.PENDING):
                checked,_=verify_candidate(root,preflight_dir,folder,mid,env=env);return checked
            status,_=execute(ctx,a,cfg,folder,c);return status
        rows=[]
        with runtime.capture_events(a.run_id,out/'events'/f'{a.run_id}.jsonl',a.verbose_events,prices=read(a.prices)):
            runtime.emit('RUN_START',run_id=a.run_id,phase='RGSA_V50',model_count=len(names))
            with ThreadPoolExecutor(max_workers=a.workers) as pool:
                jobs={pool.submit(one,mid):mid for mid in names}
                for future in as_completed(jobs):
                    mid=jobs[future]
                    try:result=future.result()
                    except Exception as e:
                        result={'status':'ERROR','model_id':mid,'review_policy':POLICY,'error_type':type(e).__name__,'error':str(e)}
                        # Do not overwrite an existing approved candidate or its receipts.
                        dump(out/'audit'/mid/'last_error.json',result)
                    rows.append(result);runtime.emit('MODEL_RESULT',run_id=a.run_id,**result)
            runtime.emit('RUN_COMPLETE',run_id=a.run_id,phase='RGSA_V50',model_count=len(rows))
        rows.sort(key=lambda x:x['model_id']);dump(out/'run_summary.json',rows)
        if not a.dry_run:
            runtime.summarize(out,dump,read,read(a.prices),a.run_id)
            queues=sv.pending_queues(out,read)
            dump(out/'source_verification_queue.json',sv.aggregate(queues))
        if any(r['status']=='ERROR' for r in rows):raise SystemExit(1)


def verify_candidate(root,preflight_dir,folder,mid,*,env=None):
    """Full deterministic replay of recorded API decisions and retrieval, never
    a new model call or compression benchmark. Verify exact public/private files.
    """
    folder=Path(folder);cfg=read(config_path(folder));a=load_config(cfg);env=env or environment(root,preflight_dir)
    br,rr,p,c=env;require(mid in br['models'],'Unknown model selection');verify_config(a,cfg,root,p,c,preflight_dir)
    ctx=context(root,preflight_dir,mid,a,env);status,project=execute(ctx,a,cfg,folder,c,replay=True)
    require(project is not None and not status['fixture_only'],'No completed production candidate')
    saved=read(folder/'status.json')
    if saved!=status:
        require(status['status']==sv.PENDING and saved['status']==sv.READY,'Candidate status differs from replay')
        receipt=read(folder/sv.RECEIPT);queue=read(folder/sv.QUEUE)
        require(receipt=={'queue_sha256':digest(queue),'attestations':sv.validate_attestations(queue,receipt['attestations']),'eligible_for_human_approval':True},'Invalid human verification receipt')
        require((folder/sv.RECEIPT).read_bytes()==json_bytes(receipt),'Human verification receipt bytes changed')
        status.update(status=sv.READY,pending_source_count=0,source_verification_receipt_sha256=artifact_sha(receipt));status['approval_sha256']=mapping.approval_sha(status)
        require(status==saved,'Finalized status differs from replay and exact source attestations')
    return status,project


def finalize_sources(a):
    root=ROOT;out=Path(a.audit).resolve();folder=out/'audit'/a.select;preflight_dir=Path(a.preflight or root/'verification_v50_preflight').resolve()
    require(Path(a.prepared).resolve()==source_paths.prepared(root),'Prepared dataset differs')
    with (out/'.run.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        status,_=verify_candidate(root,preflight_dir,folder,a.select)
        require(status['status']==sv.PENDING and a.provisional_sha==status['approval_sha256'],'Exact provisional candidate approval hash required')
        queue=read(folder/sv.QUEUE);att=sv.validate_attestations(queue,read(a.verification_file))
        receipt={'queue_sha256':digest(queue),'attestations':att,'eligible_for_human_approval':True};dump_final(folder/sv.RECEIPT,receipt)
        status.update(status=sv.READY,pending_source_count=0,source_verification_receipt_sha256=artifact_sha(receipt));status['approval_sha256']=mapping.approval_sha(status);dump(folder/'status.json',status)
        verify_candidate(root,preflight_dir,folder,a.select)
        if (out/'run_summary.json').is_file():
            summary=read(out/'run_summary.json');dump(out/'run_summary.json',[status if r['model_id']==a.select else r for r in summary])
        queues=sv.pending_queues(out,read);dump(out/'source_verification_queue.json',sv.aggregate(queues))
        print(json.dumps(status,ensure_ascii=False,indent=2))


def export(a):
    root=ROOT;out=Path(a.audit).resolve();folder=out/'audit'/a.select;preflight_dir=Path(a.preflight or root/'verification_v50_preflight').resolve()
    require(Path(a.prepared).resolve()==source_paths.prepared(root),'Prepared dataset differs')
    with (out/'.run.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        status,project=verify_candidate(root,preflight_dir,folder,a.select)
        require(status['status']==sv.READY and a.approve_sha==status['approval_sha256'],'Exact human approval hash of verified ready candidate required')
        dest=Path(a.out)/a.select;require(not dest.exists() or not any(dest.iterdir()),'Use fresh export directory');dest.mkdir(parents=True,exist_ok=True)
        # All files are reconstructed/compared above; copy exact reviewed bytes.
        for name in project:
            tmp=dest/(name+'.tmp');tmp.write_bytes((folder/'projection'/name).read_bytes());tmp.replace(dest/name)
        import legal_complexity
        metrics,occurrences=legal_complexity.measure_model(a.select,project['legal_corpus.json']['provisions'],read(folder/'sources.json'),scope='APPROVED_CORPUS_UNCALIBRATED')
        private=Path(a.out)/'_audit_metrics'/a.select;dump(private/'complexity_metrics.json',metrics);dump(private/'complexity_occurrences.json',occurrences);dump(private/'model_classification.json',{'model_id':a.select,'model_class':status['model_class'],'approval_sha256':status['approval_sha256'],'metrics':read(folder/'reference_adaptation_assessment.private.json')})
        print('Exported explicitly approved v5 candidate:',dest)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='command',required=True)
    b=sub.add_parser('audit');b.add_argument('--prepared',default=str(source_paths.prepared(ROOT)));b.add_argument('--preflight');b.add_argument('--out',required=True);b.add_argument('--select',action='append');b.add_argument('--model',default='gpt-6.1-terra');b.add_argument('--reviewer-model');b.add_argument('--endpoint',default='https://api.openai.com/v1/responses');b.add_argument('--threshold',type=int,default=50);b.add_argument('--rounds',type=int,default=5);b.add_argument('--source-rounds',type=int,default=3);b.add_argument('--reviewer-source-rounds',type=int,default=2);b.add_argument('--validation-rounds',type=int,default=2);b.add_argument('--adaptation-rounds',type=int,choices=range(6),default=5,help='Total substantive adaptation attempts including initial proposal; 0 means initial attempt only; synthetic norms require explicit target-scoped reviewer authorization');b.add_argument('--timeout',type=int,default=900);b.add_argument('--max-completion-tokens',type=int);b.add_argument('--workers',type=int,default=8);b.add_argument('--rpm',type=int,default=0);b.add_argument('--tpm',type=int,default=0);b.add_argument('--bytes-per-token',type=float,default=2.5);b.add_argument('--retries',type=int,default=5);b.add_argument('--max-retry-wait',type=float,default=180);b.add_argument('--cache-mode',choices=('explicit','auto'),default='explicit');b.add_argument('--service-tier',choices=('default','flex'),default='default');b.add_argument('--resume',action=argparse.BooleanOptionalAction,default=True);b.add_argument('--dry-run',action='store_true');b.add_argument('--verbose-events',action='store_true');b.add_argument('--prices',default=str(ROOT/'prices_2026-11-25.json'));b.set_defaults(func=audit)
    for name,fn in [('export',export),('finalize-sources',finalize_sources)]:
        b=sub.add_parser(name);b.add_argument('--prepared',default=str(source_paths.prepared(ROOT)));b.add_argument('--preflight');b.add_argument('--audit',required=True);b.add_argument('--select',required=True)
        if name=='export':b.add_argument('--approve-sha',required=True);b.add_argument('--out',required=True)
        else:b.add_argument('--provisional-sha',required=True);b.add_argument('--verification-file',required=True)
        b.set_defaults(func=fn)
    a=p.parse_args(argv);a.func(a)

if __name__=='__main__':main()
