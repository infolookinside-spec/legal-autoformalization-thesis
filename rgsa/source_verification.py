"""Deferred verification: immutable evidence, explicit human attestations, no bypass.
A receipt only attests the exact reviewed extraction, never edits the catalogue.
"""
import collections, hashlib
import runtime
import historical_definitions as hd

PENDING='PROVISIONAL_CANDIDATE_SOURCE_VERIFICATION_REQUIRED'
READY='CANDIDATE_READY_FOR_HUMAN_APPROVAL'
QUEUE='source_verification_queue.private.json'
RECEIPT='source_verification_receipt.private.json'


def split(gates,sources):
    deferred=[]; hard=[]
    for g in gates:
        v=sources.get(g.get('source_id'),{})
        # Unknown verification/alignment can be deferred; known adverse statuses
        # or scope/edition/structural conflicts must not be bypassed.
        if ((g['kind']=='SOURCE_NOT_FULLY_VERIFIED' and v.get('verification_status') in ('UNVERIFIED','NOT_ASSESSED')) or
            (g['kind']=='SOURCE_NOT_ALIGNED_2024' and v.get('alignment_status') in ('UNVERIFIED','NOT_ASSESSED'))):
            deferred.append(g)
        else:hard.append(g)
    return hard,deferred


def queue(reg,sources,blockers,selected):
    grouped=collections.defaultdict(list)
    for g in blockers:grouped[g['source_id']].append(g['kind'])
    entries=[]
    for sid,kinds in sorted(grouped.items()):
        v=sources[sid]
        entries.append({'source_id':sid,'source_fingerprint':runtime.digest(v),
                        'document_id':v.get('document_id'),'article_number':v.get('article_number'),
                        'article_id':v.get('article_id'),'version':v.get('version'),
                        'version_date':v.get('version_date'),'kind':v['kind'],
                        'origin':v.get('official_url') or v.get('origin'),
                        'parent_ids':v.get('parent_ids',[]),'text_sha256':hashlib.sha256(v.get('text','').encode('utf-8')).hexdigest(),
                        'structure_sha256':runtime.digest({k:v.get(k) for k in ('kind','article_id','article_number','parent_ids','span_start','span_end','structural_markup')}|{k:v[k] for k in ('definition_scope','definition_term','heading') if k in v and v.get('definition_term')}),
                        **({k:v[k] for k in ('definition_scope','definition_term','heading') if k in v} if v.get('definition_term') else {}),
                        **({'permitted_use':hd.USE,'historical_reference_anchor_ids':hd.anchors(v,{k:sources[k] for k in selected})} if hd.is_historical(v) else {}),
                        'reasons':sorted(set(kinds)), 'mapping_targets':sorted(selected[sid]['targets'])})
    return {'model_id':reg['model_id'],'entries':entries}


def aggregate(queues):
    out={}
    for q in queues:
        for entry in q['entries']:
            key=(entry['source_id'],entry['source_fingerprint'])
            item=out.setdefault(key,{**{k:v for k,v in entry.items() if k not in ('mapping_targets','reasons')},'reasons':[],'dependencies':{}})
            item['reasons']=sorted(set(item['reasons'])|set(entry['reasons']))
            item['dependencies'][q['model_id']]=entry['mapping_targets']
            if 'historical_reference_anchor_ids' in entry:item['historical_reference_anchor_ids']=sorted(set(item.get('historical_reference_anchor_ids',[]))|set(entry['historical_reference_anchor_ids']))
    entries=[out[k] for k in sorted(out)]
    groups={}
    for e in entries:
        key=(e['document_id'] or '',e['article_number'] or e['article_id'] or e['source_id'],e['version'] or '')
        g=groups.setdefault(key,{'document_id':e['document_id'],'article_number':e['article_number'],'article_id':e['article_id'],'version':e['version'],'fragments':[],'models':[]})
        g['fragments'].append({'source_id':e['source_id'],'source_fingerprint':e['source_fingerprint']})
        g['models']=sorted(set(g['models'])|set(e['dependencies']))
    return {'policy':'DEFERRED_SOURCE_VERIFICATION_V389','unique_fragments':len(out),'article_groups':len(groups),'models_with_pending_sources':sum(bool(q['entries']) for q in queues),'groups':[groups[k] for k in sorted(groups)],'entries':entries}


def pending_queues(out,read):
    """Include all still-provisional models, even after a subset resume."""
    result=[]
    for path in sorted(out.glob('audit/*/status.json')):
        status=read(path)
        if status.get('status')==PENDING:
            qpath=path.parent/QUEUE
            expected=status['artifact_sha256'][QUEUE]
            if hashlib.sha256(qpath.read_bytes()).hexdigest()!=expected:raise ValueError('Provisional source queue changed: '+str(qpath))
            result.append(read(qpath))
    return result


def attestation_template(queue):
    return [{**{k:e[k] for k in ('source_id','source_fingerprint','text_sha256','structure_sha256')},'text_verified':False,'structure_verified':False,'historical_alignment_verified':False,'reviewer':'','evidence':''} for e in queue['entries']]



def validate_attestations(q,attestations):
    if not isinstance(attestations,list):raise ValueError('Expected a list of explicit human source attestations')
    keys=('source_id','source_fingerprint')
    expected={(x['source_id'],x['source_fingerprint']):x for x in q['entries']}
    supplied={}
    for item in attestations:
        if not isinstance(item,dict) or not all(isinstance(item.get(k),str) and item[k] for k in keys):raise ValueError('Malformed source attestation')
        key=tuple(item[k] for k in keys)
        if key in supplied:raise ValueError('Duplicate source attestation')
        supplied[key]=item
    result=[]
    for key,entry in sorted(expected.items()):
        item=supplied.get(key)
        if not item or (item.get('text_sha256')!=entry['text_sha256'] or item.get('structure_sha256')!=entry['structure_sha256']) or any(item.get(k) is not True for k in ('text_verified','structure_verified','historical_alignment_verified')) or any(not isinstance(item.get(k),str) or not item[k].strip() for k in ('reviewer','evidence')):
            raise ValueError('Missing or invalid exact-source attestation: '+key[0])
        result.append({k:item[k] for k in ('source_id','source_fingerprint','text_sha256','structure_sha256','text_verified','structure_verified','historical_alignment_verified','reviewer','evidence')})
    return result


if __name__=='__main__':
    import argparse,json
    from pathlib import Path
    p=argparse.ArgumentParser(description='Create a deliberately UNAPPROVED human source-verification template')
    p.add_argument('--queue',required=True);p.add_argument('--out',required=True);a=p.parse_args()
    queue=json.loads(Path(a.queue).read_text(encoding='utf-8'))
    with Path(a.out).open('x',encoding='utf-8') as f:json.dump(attestation_template(queue),f,indent=2,ensure_ascii=False);f.write('\n')
