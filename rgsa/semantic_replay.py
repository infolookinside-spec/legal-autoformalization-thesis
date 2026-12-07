#!/usr/bin/env python3
"""Explicit, fail-closed v4.0/v4.2 -> v4.3 semantic-only replay.

Copy a frozen audit into a new output directory; verify original identity and
upstream review receipts with the normal pipeline before any semantic call.
No old semantic answers, approval or usage receipts are imported.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import sys
import tempfile
import zipfile

import runtime

ROOT=Path(__file__).resolve().parent
ORIGIN='semantic_replay_origin.private.json'
BASELINE='semantic_replay_v4_baseline.json'
BASELINES={'4.0':(BASELINE,'legacy_v40'),'4.2':('semantic_replay_v42_baseline.json','legacy_v42')}
MODEL='Outcome - KleinschaligGravenBovenInt'
POLICY='V4_FROZEN_LEGAL_ADAPTATION_REPLAY_V4_3'
SEMANTIC_ROLES={'semantic_alignment','semantic_alignment_review'}
EXCLUDED_FILES={'semantic_trace.private.json','semantic_review_registry.private.json','semantic_review.json','review.json','status.json','export_gate.json','error.json','corpus_expansion.private.json','source_verification_queue.json','source_verification_receipt.json','source_verification_queue.private.json','source_verification_receipt.private.json'}
FROZEN_FILES=('sources.json','legal_mapping_registry.private.json','adaptation_registry.private.json','candidate.json','source_decisions.private.json','semantic_handoff.private.json','projection/legal_corpus.json','reference_adaptation_assessment.private.json')


def require(ok,message):
    if not ok:raise ValueError(message)


def baseline_for(cfg):
    protocol=cfg.get('protocol');require(protocol in BASELINES,'Unsupported original replay protocol')
    name,legacy=BASELINES[protocol]
    return json.loads((ROOT/name).read_text()),ROOT/legacy

def sha_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def frozen_digest(reg):
    # Identity and the append-only progress log change; no substantive state may.
    return runtime.digest({k:v for k,v in reg.items() if k not in ('identity','history')})


def keep(relative):
    p=PurePosixPath(relative)
    if not p.parts or p.is_absolute() or any(x in ('.','..') for x in p.parts):return False
    if any(x in ('checkpoints','semantic_rounds','reasoning_state') for x in p.parts):return False
    if p.name in EXCLUDED_FILES or p.name.startswith('semantic_alignment_'):return False
    if p.parts[0]=='projection' and p.name!='legal_corpus.json':return False
    if p.name==ORIGIN:return False
    return True


def extract_model(source,mid,dest):
    """Return original status; copy only upstream audit artifacts, not usage."""
    source=Path(source)
    if source.is_file():
        require(zipfile.is_zipfile(source),'Replay source is not a ZIP archive')
        with zipfile.ZipFile(source) as z:
            suffix='/audit/'+mid+'/registry.json'
            names=[n for n in z.namelist() if ('/'+n).endswith(suffix)]
            require(len(names)==1,'Expected exactly one selected model in replay ZIP')
            prefix=names[0][:-len('registry.json')]
            status=json.loads(z.read(prefix+'status.json'))
            seen=set()
            for info in z.infolist():
                if not info.filename.startswith(prefix) or info.is_dir():continue
                rel=info.filename[len(prefix):];path=PurePosixPath(rel)
                require(rel and not path.is_absolute() and '..' not in path.parts and '\\' not in rel,'Unsafe ZIP path')
                require(rel not in seen,'Duplicate ZIP member');seen.add(rel)
                if not keep(rel):continue
                target=dest.joinpath(*path.parts);target.parent.mkdir(parents=True,exist_ok=True)
                with z.open(info) as inp,target.open('wb') as out:shutil.copyfileobj(inp,out)
        origin={'kind':'ZIP','sha256':sha_file(source),'name':source.name}
    else:
        folder=source/'audit'/mid
        if not folder.is_dir() and source.name==mid and (source/'registry.json').is_file():folder=source
        require(folder.is_dir(),'Cannot find selected model in original audit directory')
        status=json.loads((folder/'status.json').read_text())
        for path in sorted(folder.rglob('*')):
            if not path.is_file():continue
            rel=path.relative_to(folder).as_posix()
            if not keep(rel):continue
            require(not path.is_symlink(),'Unexpected symlink in source audit')
            target=dest/rel;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(path,target)
        origin={'kind':'DIRECTORY','name':source.name,'registry_sha256':sha_file(folder/'registry.json')}
    return origin,status


def prepare(source,out,mid=MODEL):
    import rgsa as r
    require(mid and '/' not in mid and '\\' not in mid and mid not in ('.','..'),'Invalid model name')
    out=Path(out).resolve();folder=out/'audit'/mid
    if (folder/ORIGIN).is_file():
        receipt=r.read(folder/ORIGIN)
        require(receipt.get('policy')==POLICY and receipt.get('model_id')==mid,'Invalid existing replay origin')
        # Resume never imports or overwrites the original artifacts again.
        if source is not None and Path(source).is_file() and receipt['origin']['kind']=='ZIP':
            require(sha_file(source)==receipt['origin']['sha256'],'Different original replay archive; choose a fresh output directory')
        return receipt['original_configuration']
    require(not out.exists() or not any(out.iterdir()),'Replay requires a fresh output directory (or an existing replay receipt)')
    require(source is not None and Path(source).exists(),'Missing original v4.0/v4.2 audit ZIP/directory')
    out.parent.mkdir(parents=True,exist_ok=True)
    # Build in a temporary directory, then commit the imported snapshot at once.
    with tempfile.TemporaryDirectory(prefix='.semantic-replay-',dir=out.parent) as temp:
        stage=Path(temp)/'model';stage.mkdir()
        origin,status=extract_model(source,mid,stage)
        reg=r.read(stage/'registry.json');cfg=r.read(stage/'run_configuration.json');baseline,_=baseline_for(cfg)
        require(all(cfg.get(k)==v for k,v in baseline.items()),'Replay requires an exact supported frozen upstream implementation')
        require(not cfg.get('reasoning_state') and reg.get('model_id')==mid and reg.get('identity')==cfg.get('identity'),'Incompatible original run configuration')
        require(reg.get('legal_freeze_sha256') and reg.get('adaptation_freeze_sha256') and reg.get('review_journal') and reg['review_journal'][-1]['review']['verdict']=='PASS','Both upstream phases must already be frozen and independently passed')
        require(not reg.get('semantic_gap_history'),'Historical cross-corpus semantic reopening is unsupported')
        require(status.get('model_id')==mid and (status.get('status') in ('CANDIDATE_READY_FOR_HUMAN_APPROVAL','PROVISIONAL_CANDIDATE_SOURCE_VERIFICATION_REQUIRED') or (status.get('status')=='REVIEW_REQUIRED' and status.get('reason') in ('SEMANTIC_REVIEW_OR_CONTRACT_GATE','SEMANTIC_LEGAL_GAP_UNRESOLVED'))),'Original audit must have reached semantic alignment after both freezes')
        receipt={'policy':POLICY,'model_id':mid,'origin':origin,'original_configuration':cfg,'original_status':status,'original_registry_sha256':sha_file(stage/'registry.json'),'frozen_registry_sha256':frozen_digest(reg),'legal_freeze_sha256':reg['legal_freeze_sha256'],'adaptation_freeze_sha256':reg['adaptation_freeze_sha256'],'frozen_file_sha256':{f:sha_file(stage/f) for f in FROZEN_FILES},'note':'Only frozen upstream audit reused. All semantic records, reviewer responses, approvals and usage are new.'}
        r.dump(stage/ORIGIN,receipt)
        r.dump(stage/'status.json',{'status':'SEMANTIC_REPLAY_PREPARED','model_id':mid})
        folder.parent.mkdir(parents=True,exist_ok=True);stage.rename(folder)
    return cfg


def migrate(r,folder,config,identity_fields,identity,a):
    """Authorize ONLY the explicit semantic-only migration of a proven supported snapshot."""
    receipt=r.read(folder/ORIGIN);old=receipt['original_configuration'];baseline,legacy=baseline_for(old)
    require(receipt.get('policy')==POLICY and config['protocol']=='4.3','Invalid replay policy/version')
    require(config['runtime_sha256']==baseline['runtime_sha256'] and not config['reasoning_state'],'Changed API transport or state policy')
    require(all(sha_file(legacy/'prompts'/f'{k}.txt')==v for k,v in baseline['prompt_sha256'].items() if k not in SEMANTIC_ROLES),'Archived upstream prompt changed; replay refused')
    expected={**config,'protocol':baseline['protocol'],'pipeline_sha256':baseline['pipeline_sha256'],'prompt_sha256':baseline['prompt_sha256'],'semantic_rounds':old['semantic_rounds']}
    require({k:v for k,v in old.items() if k not in ('identity','run_id','validation_rounds')}==expected and old['validation_rounds']==a.validation_rounds,'Original nonsemantic configuration differs')
    original_identity=runtime.digest({**expected,**identity_fields})
    require(old['identity']==original_identity,'Original package/reference/catalog/config identity mismatch')
    reg=r.read(folder/'registry.json')
    require(reg.get('model_id')==receipt['model_id'] and frozen_digest(reg)==receipt['frozen_registry_sha256'],'Frozen registry changed')
    if reg['identity']==original_identity:
        require(sha_file(folder/'registry.json')==receipt['original_registry_sha256'],'Original registry artifact changed')
        require(all(sha_file(folder/f)==h for f,h in receipt['frozen_file_sha256'].items()),'Original frozen artifact changed')
        reg['identity']=identity;r.dump(folder/'registry.json',reg)
    else:require(reg['identity']==identity,'Replay identity changed; use a new output directory')
    return receipt


def verify_frozen(r,folder,reg,sources,corpus,decisions,handoff,metrics):
    receipt=r.read(folder/ORIGIN)
    require(receipt.get('policy')==POLICY and frozen_digest(reg)==receipt['frozen_registry_sha256'],'Replay frozen registry changed')
    require(receipt['legal_freeze_sha256']==reg.get('legal_freeze_sha256') and receipt['adaptation_freeze_sha256']==reg.get('adaptation_freeze_sha256'),'Replay freeze identity changed')
    objects={'sources.json':sources,'legal_mapping_registry.private.json':reg['legal_freeze'],'adaptation_registry.private.json':r.three_level_mapping.adaptation_overlay(reg),'candidate.json':decisions,'source_decisions.private.json':decisions,'semantic_handoff.private.json':handoff,'projection/legal_corpus.json':corpus,'reference_adaptation_assessment.private.json':metrics}
    require(set(receipt['frozen_file_sha256'])==set(objects),'Missing replay frozen artifact receipt')
    for f,obj in objects.items():
        path=folder/f
        require(sha_file(path)==receipt['frozen_file_sha256'][f] and r.read(path)==obj,'Replay frozen artifact differs: '+f)
    return receipt


def default_source():
    candidates=(ROOT/'replay_seeds'/'v4_kleinschaliggraven_recheck.zip',ROOT.parent/'rgsa_v4'/'runs'/'v4_kleinschaliggraven_recheck',ROOT/'v4_kleinschaliggraven_recheck.zip')
    return next((p for p in candidates if p.exists()),None)


def args_from_config(cfg,out,mid,semantic_rounds=None,validate_only=False,verbose=False):
    # Preserve all upstream request parameters. Only the semantic repair budget
    # may be adjusted for a fresh replay; changed identities cannot be resumed.
    return argparse.Namespace(**{**copy.deepcopy(cfg), 'prepared':str(ROOT/'prepared'),'out':str(out),'select':[mid], 'external_sources':str(ROOT/'national_review/external_catalog_v362_verified.json'),'source_policy':str(ROOT/'source_policy_v362.json'),'external_seeds':None,'seed_v311':None,'seed_audit':None,'dry_run':False,'three_level':True,'resume':True,'workers':1,'rpm':0,'tpm':0,'bytes_per_token':2.5,'timeout':900,'retries':5,'max_retry_wait':180,'prices':str(ROOT/'prices_2026-11-25.json'),'rounds':cfg['review_rounds'],'semantic_rounds':cfg['semantic_rounds'] if semantic_rounds is None else semantic_rounds,'semantic_replay':True,'semantic_replay_validate_only':validate_only,'verbose_events':verbose})


def main():
    import rgsa as r
    import os
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,default=default_source(),help='Original supported v4.0/v4.2 audit directory or ZIP; bundled v4.0 seed by default')
    p.add_argument('--out',type=Path,default=ROOT/'runs/v43_semantic_replay')
    p.add_argument('--select',default=MODEL)
    p.add_argument('--semantic-rounds',type=int)
    p.add_argument('--validate-only',action='store_true',help='Verify frozen evidence and build initial semantic request without API calls')
    p.add_argument('--verbose-events',action='store_true')
    a=p.parse_args();require(a.semantic_rounds is None or a.semantic_rounds>=0,'Invalid semantic repair budget')
    if not a.validate_only:require(bool(os.environ.get('OPENAI_API_KEY')),'Set OPENAI_API_KEY before a live replay')
    cfg=prepare(a.source,a.out,a.select)
    r.audit(args_from_config(cfg,a.out,a.select,a.semantic_rounds,a.validate_only,a.verbose_events))

if __name__=='__main__':main()
