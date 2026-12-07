"""Import verified v4.3 mapping proposals, not approvals, into v4.4.

Old receipts are checked against the exact archived prompts and original
source catalogue. Imported retrieval is historical; fresh budgets and a new
full independent review apply. Rows affected by removed constants are regenerated.
"""
import copy
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import tempfile
import types
import zipfile
import runtime
import bounded_grounding as bg

RECEIPT='mapping_replay_origin.private.json'
POLICY='MAPPING_REFINEMENT_REPLAY_V44'
V43_PIPELINE_SHA256='bdac809e70e1d2bc4262f061f2488f7a880d9b20a2749f05134b3f1475081e17'


def require(ok,msg):
    if not ok:raise ValueError(msg)


def sha(data):return hashlib.sha256(data).hexdigest()


def import_seed(r,a,folder,reg,sources,allcat,catalog,scope,sttr,pkg,config,raw,p,view,aliases,local_index,ext_index,initial_ids):
    import three_level_mapping as t
    mid=reg['model_id'];seed=Path(a.mapping_replay_seed)
    require(bg.active(reg) and config['mapping_replay_seed_sha256']==sha(seed.read_bytes()),'Mapping replay seed identity changed')
    with zipfile.ZipFile(seed) as z, tempfile.TemporaryDirectory(prefix='mapping-replay-') as td:
        manifest=json.loads(z.read('manifest.json'));require(manifest['policy']==POLICY and mid in manifest['models'],'Unsupported mapping seed/model')
        files=manifest['models'][mid];prefix='audit/'+mid+'/';oldfolder=Path(td)
        for name,digest in files.items():
            path=PurePosixPath(name);require(not path.is_absolute() and '..' not in path.parts and '\\' not in name,'Unsafe seed path')
            require(z.namelist().count(prefix+name)==1,'Duplicate or missing seed member')
            data=z.read(prefix+name);require(sha(data)==digest,'Mapping seed artifact changed: '+name)
            dest=oldfolder/name;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(data)
        old=r.read(oldfolder/'registry.json');cfg=r.read(oldfolder/'run_configuration.json');status=r.read(oldfolder/'status.json')
        require(old['model_id']==mid and old['identity']==cfg['identity'] and old['targets']==reg['targets'],'Original registry model/identity/target inventory changed')
        require(cfg['protocol']=='4.3' and not old.get('legal_freeze') and not old.get('pending_refinement') and not old.get('legal_evidence_pending') and status['status']=='REVIEW_REQUIRED' and status['reason']=='MAPPING_REVIEW_NOT_PASSED','Seed must be an exhausted structurally valid v4.3 mapping run')
        require(all(old.get(k)==reg.get(k) for k in ('external_io_targets','input_behavior_profiles','input_encoding_profiles','external_input_types','structural_mapping_pruning','_wire_aliases')),'Original target/interface metadata changed')
        require(cfg['pipeline_sha256']==manifest['v43_pipeline_sha256']==V43_PIPELINE_SHA256,'Unknown v4.3 implementation')
        legacy=r.ROOT/'legacy_v43'
        require(all(sha((legacy/'prompts'/f'{k}.txt').read_bytes())==v for k,v in cfg['prompt_sha256'].items()),'Historical prompt checksums changed')
        for k in ('catalog_sha256','source_policy_sha256','keyword_catalog_fingerprint','reference_input_behavior_sha256','reachability_registry_sha256','runtime_sha256','contract_sha256'):
            require(cfg[k]==config[k],'Mapping replay catalogue/reference/runtime identity changed: '+k)
        require(r.read(oldfolder/'source_scope.private.json')==scope,'Original source scope changed')
        historical_config={k:v for k,v in cfg.items() if k not in ('identity','run_id','validation_rounds')}
        external=r.load_external(a.external_sources)
        seed_ids={k:v for k,v in sources.items() if k in external}
        identity_fields={'package_sha256':sha(p.read_bytes()),'reference_sha256':sha(raw),'external_catalog_sha256':runtime.digest(external),'external_seed_fingerprints':{k:runtime.digest(v) for k,v in seed_ids.items()},'source_scope_sha256':runtime.digest(scope)}
        require(cfg['identity']==runtime.digest({**historical_config,**identity_fields}),'Original package/reference/catalog/config identity mismatch')
        require(r.read(oldfolder/'dmn_projection.private.json')==pkg['audit_only']['reference_model']['index'],'Original projected reference model changed')
        require(r.read(oldfolder/'fixed_inputs.private.json')['reference_sha256']==sha(raw),'Original reference checksum changed')
        original_sources=r.read(oldfolder/'sources.json')
        require(old['source_fingerprints']=={k:runtime.digest(v) for k,v in original_sources.items()},'Original source fingerprint set changed')
        require(set(sources)<=set(original_sources),'Missing initial sources in original seed')
        for sid,record in original_sources.items():
            current=allcat.get(sid) or catalog.records.get(sid)
            require(current is not None and current==record,'Original law or administrative evidence changed: '+sid)
            sources[sid]=current
        t.validate_registry(old,reg['targets'],sources,r)
        t.verify_source_round_budget(old,cfg['source_rounds'],complete=True)
        t.verify_legal_repair_budget(old,cfg['review_rounds'],cfg.get('legal_evidence_rounds',2))
        import keyword_resolution
        keyword_resolution.verify_used(r,scope,sources,sttr,old,catalog,cfg['keyword_rounds'],replay=True)
        ar=types.SimpleNamespace(**cfg);ar.rounds=cfg['review_rounds']
        t.verify_review_history(r,ar,oldfolder,old,sources,view,aliases,local_index,ext_index,initial_ids,scope,strict_latest=True,prompt_root_override=legacy)
        require(t.final_review(old,sources)['verdict']=='REVISE','Original mapping review was not REVISE')
        # Never pass historical fixed-context assertions back to the new solver.
        affected_nodes={n['id'] for n in pkg['audit_only']['reference_model']['index']['nodes'] if any(k in n for k in bg.FIXED_METADATA)}
        removed_names=[v['condition'].casefold() for n in pkg['audit_only']['reference_model']['index']['nodes'] for v in n.get('substituted_decision_context',[])]
        contaminated=re.compile(r'\b(?:fixed\s+(?:fact(?:ual)?|context|input|condition|value|predicate|plan)|substitut(?:ed|ion)\s+(?:fact|context|condition)|vaste waarde)\b',re.I)
        reset=[]
        for key,row in old['records'].items():
            prose=' '.join([row.get('rationale',''),*(b.get('reason','') for b in row.get('basis',[])+row.get('excluded_dependencies',[]))])
            if reg['targets'][key]['node_id'] in affected_nodes or contaminated.search(prose) or any(n in prose.casefold() for n in removed_names):reset.append(key)
        reg['records']={k:copy.deepcopy(v) for k,v in old['records'].items() if k not in reset}
        for k in ('requests','scheduled','source_retrieval_rounds'):reg[k]=copy.deepcopy(old[k])
        receipt={'policy':POLICY,'model_id':mid,'seed_sha256':config['mapping_replay_seed_sha256'],'original_archive_sha256':manifest['original_archive_sha256'],
                 'prior_registry_sha256':files['registry.json'],'prior_review_sha256':runtime.digest(old['review_journal'][-1]),'prior_review_verdict':'REVISE',
                 'prior_retrieval_round_count':len(old['source_retrieval_rounds']),'prior_retrieval_sha256':runtime.digest(old['source_retrieval_rounds']),
                 'prior_request_ids':sorted(old['requests']),'prior_source_fingerprints':old['source_fingerprints'],'reused_target_keys':list(reg['records']),'regenerate_target_keys':reset,
                 'note':'Historical proposals and retrieved evidence reused; no prior approval carried forward. Fresh budgets and full independent review.'}
        r.dump(folder/RECEIPT,receipt);reg['mapping_replay']={k:v for k,v in receipt.items() if k not in ('prior_source_fingerprints','note')}
        reg['mapping_replay']['receipt_sha256']=runtime.digest(receipt)
        verify_origin(r,folder,reg,config,sources)
        runtime.emit('PIPELINE_STEP',run_id=a.run_id,model_id=mid,phase='PREFLIGHT',stage='mapping_replay_verified',engine='python',target_count=len(reg['records']),regenerate_count=len(reset))


def verify_origin(r,folder,reg,config,sources):
    saved=r.read(folder/RECEIPT);meta=reg['mapping_replay']
    require(saved.get('policy')==POLICY and saved['model_id']==reg['model_id'] and config.get('mapping_replay_seed_sha256')==saved['seed_sha256'],'Mapping replay identity changed')
    require(meta=={**{k:v for k,v in saved.items() if k not in ('prior_source_fingerprints','note')},'receipt_sha256':runtime.digest(saved)},'Mapping replay receipt changed')
    n=saved['prior_retrieval_round_count']
    require(runtime.digest(reg['source_retrieval_rounds'][:n])==saved['prior_retrieval_sha256'],'Imported retrieval history changed')
    require(set(saved['prior_request_ids'])<=set(reg['requests']),'Imported requests disappeared')
    require(all(s in sources and runtime.digest(sources[s])==h for s,h in saved['prior_source_fingerprints'].items()),'Imported source evidence changed')
    require(set(saved['reused_target_keys']).isdisjoint(saved['regenerate_target_keys']) and set(saved['reused_target_keys']+saved['regenerate_target_keys'])==set(reg['targets']),'Imported mapping target partition changed')
