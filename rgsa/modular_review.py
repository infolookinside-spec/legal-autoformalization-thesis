"""Component reviews with independent exact-request checkpoints and fail-closed receipts."""
import copy,json
import runtime, contract_v351, compact_legal

ROLES=('legal_review','semantic_review')

def legal_payload(view,records,local_index,ext_index,initial_ids,d,corpus,aliases,convert):
    manifest=compact_legal.review_manifest(corpus,records,aliases)
    selected={r['source_id'] for group in ('provisions','contextual_provisions','official_documents') for r in corpus.get(group,[])}
    return {'model':view,'source_records':records,'catalog_index':local_index,'external_index':ext_index,'_initial_source_ids':sorted(initial_ids),'candidate':convert(d,aliases),'formalization_projection':{'legal_corpus.json':manifest},'projection_source_aliases':{sid:aliases[sid] for sid in sorted(selected)},'feedback':[],'validation_warnings':[]}

def semantic_payload(pkg,project,trace):
    contract_v351.verify(pkg,project,trace)
    # Keep private provenance/assessment, not a second copy of public definitions.
    fields=('assessment','materiality_reason','evidence_refs')
    assessments=[{'name':i['name'],**{k:i[k] for k in fields},'groups':[{'category':g['category'],**{k:g[k] for k in fields}} for g in i['groups']]} for i in trace['inputs']]
    return {'evidence':contract_v351.prepare(pkg,project['legal_corpus.json']), 'interface_contract':project['interface_contract.json'],'constructor_assessment':assessments}

def combine(legal,semantic):
    reviews=[x for x in (legal,semantic) if x is not None]
    verdict='BLOCK' if any(x['verdict']=='BLOCK' for x in reviews) else ('REVISE' if any(x['verdict']=='REVISE' for x in reviews) else 'PASS')
    if len(reviews)!=2 and verdict=='PASS':raise ValueError('Both independent reviews required')
    return {'verdict':verdict,'issues':[i for x in reviews for i in x['issues']], 'summary':' | '.join(x['summary'] for x in reviews),'notes':[n for x in reviews for n in x.get('notes',[])]}

def validate_component(role,raw,r,pkg,sources,reverse=None):
    result=r.validate_review(r.convert_refs(raw,reverse) if reverse is not None else raw,pkg,sources)
    if role=='semantic_review':
        r.require(all(not i.get('node_ids') and not i.get('rule_ids') and set(i.get('assembly_fields',[]))<= {'output'} for i in result['issues']),'Semantic reviewer exceeded scope')
    return result

def with_feedback(payload,feedback):
    return {**payload,'review_validation_feedback':feedback} if feedback is not None else payload

def run(role,payload,a,folder,root,r,pkg,sources,reverse=None):
    base_body=runtime.body_for(role,payload,a,root)
    base_hash=runtime.digest({'endpoint':a.endpoint,'body':base_body})
    receipt_path=folder/f'{role}.receipt.json'
    request_path=folder/f'{role}.request.json'
    response_path=folder/f'{role}.response.json'
    criteria=r.sha((root/'prompts'/f'{role}.txt').read_bytes())
    payload_digest=runtime.digest(payload)
    if getattr(a,'resume',True) and receipt_path.exists():
        prior=r.read(receipt_path)
        if prior.get('base_request_hash')==base_hash and prior.get('payload_sha256')==payload_digest:
            r.require(prior['protocol']=='3.6' and prior['role']==role and prior['criteria_sha256']==criteria and prior['endpoint']==a.endpoint,'Invalid component receipt')
            body=runtime.body_for(role,with_feedback(payload,prior['validation_feedback']),a,root)
            r.require(runtime.digest({'endpoint':a.endpoint,'body':body})==prior['request_hash'],'Saved component request fingerprint changed')
            r.require(r.read(request_path)==body and r.sha(response_path.read_bytes())==prior['response_sha256'],'Saved component request or response changed')
            raw=runtime.parse_result(r.read(response_path),r.require)
            result=validate_component(role,raw,r,pkg,sources,reverse)
            r.require(result==prior['review'],'Saved component verdict changed')
            print(json.dumps({'event':'COMPONENT_REVIEW_REUSED','model_id':pkg['model_id'],'stage':role,'request_hash':prior['request_hash'],'verdict':result['verdict']},ensure_ascii=False),flush=True)
            return result
    # Preserve the previous validation budget, independently for each reviewer.
    feedback=None
    for attempt in range(getattr(a,'validation_rounds',2)+1):
        actual=with_feedback(payload,feedback);body=runtime.body_for(role,actual,a,root)
        try:
            raw=runtime.call(role,actual,a,folder/role,root,r.dump,r.read,r.require)
            result=validate_component(role,raw,r,pkg,sources,reverse)
        except (ValueError,KeyError,TypeError,IndexError) as exc:
            failure={'attempt':attempt+1,'error':str(exc),'note':'Previous reply failed response validation. Return a corrected JSON review using the same evidence and criteria.'}
            r.dump(folder/f'{role}.validation_error_{attempt:04d}.json',failure)
            if attempt==getattr(a,'validation_rounds',2):raise ValueError(f'{role}: INVALID_REVIEW_BUDGET_EXHAUSTED: {exc}') from exc
            feedback=failure
            continue
        r.require(r.read(request_path)==body,'Runtime request differs')
        r.require(runtime.parse_result(r.read(response_path),r.require)==raw,'Runtime response differs')
        receipt={'protocol':'3.6','role':role,'base_request_hash':base_hash,'request_hash':runtime.digest({'endpoint':a.endpoint,'body':body}),'endpoint':a.endpoint,'criteria_sha256':criteria,'payload_sha256':payload_digest,'validation_feedback':feedback,'response_sha256':r.sha(response_path.read_bytes()),'review':result}
        r.dump(receipt_path,receipt)
        return result

def recover_legal_payload(body,pkg,d,sources,corpus,reverse,r):
    """Rebuild the legal payload from its saved index and CURRENT validated evidence."""
    def block(i):return json.loads(body['messages'][0]['content'][i]['text'].split('\n',1)[1])
    shared=block(1);static=block(2)
    dynamic=json.loads(body['messages'][1]['content'].split('\n',1)[1]);aliases={v:k for k,v in reverse.items()}
    records={**static['source_records'],**dynamic['additional_source_records']}
    r.require(records==r.compact_sources(sources,aliases),'Legal review source evidence changed')
    r.require(r.convert_refs(dynamic['candidate'],reverse)==d,'Legal review candidate changed')
    r.require(dynamic['formalization_projection']=={'legal_corpus.json':compact_legal.review_manifest(corpus,records,aliases)},'Legal review corpus changed')
    view=r.compact_model(pkg,aliases)
    # Raw XML, if requested, is checked against the package reference checksum.
    if 'original_reference_xml' in static['model']:
        raw=static['model']['original_reference_xml'].encode('utf-8')
        expected=pkg['audit_only']['reference_model']['sha256']
        r.require(expected in (r.sha(raw),r.sha(b'\xef\xbb\xbf'+raw)),'Legal review XML changed')
        view['original_reference_xml']=static['model']['original_reference_xml']
    r.require(static['model']==view,'Legal review reference evidence changed')
    return legal_payload(view,records,shared['catalog_index'],shared['external_index'],static['source_records'],d,corpus,aliases,r.convert_refs)

def check_receipt(folder,role,root,r,pkg,sources,project,trace,strict_criteria=True):
    receipt=r.read(folder/f'{role}.receipt.json');r.require(receipt['role']==role and receipt['protocol']=='3.6','Invalid component receipt')
    body=r.read(folder/f'{role}.request.json');r.require(runtime.digest({'endpoint':receipt['endpoint'],'body':body})==receipt['request_hash'],'Component request changed')
    response=folder/f'{role}.response.json';r.require(r.sha(response.read_bytes())==receipt['response_sha256'],'Component response changed')
    raw=runtime.parse_result(r.read(response),r.require)
    base_body=copy.deepcopy(body)
    feedback=receipt['validation_feedback']
    if role=='legal_review':
        reverse=r.read(folder/'source_aliases.json');raw=r.convert_refs(raw,reverse)
        payload=recover_legal_payload(body,pkg,r.read(folder/'candidate.json'),sources,project['legal_corpus.json'],reverse,r)
        prompt=body['messages'][0]['content'][3]['text'].split('\n',1)[1]
        if strict_criteria:r.require(body['messages'][0]['content'][0]['text']==(root/'prompts'/'common.txt').read_text(),'Legal common criteria changed')
        prefix='Current task evidence (JSON):\n';dynamic=json.loads(body['messages'][1]['content'].split('\n',1)[1])
        base_dynamic={k:v for k,v in payload.items() if k not in ('model','source_records','catalog_index','external_index','_initial_source_ids')}
        base_dynamic['additional_source_records']={k:v for k,v in payload['source_records'].items() if k not in set(payload['_initial_source_ids'])}
        r.require(dynamic==with_feedback(base_dynamic,feedback),'Legal review dynamic evidence changed')
        base_body['messages'][1]['content']=prefix+runtime.canonical(base_dynamic)
    else:
        payload=semantic_payload(pkg,project,trace)
        r.require(json.loads(body['messages'][1]['content'])==with_feedback(payload,feedback),'Semantic evidence changed')
        base_body['messages'][1]['content']=runtime.canonical(payload)
        prompt=body['messages'][0]['content']
        r.require(all(not i.get('node_ids') and not i.get('rule_ids') and set(i.get('assembly_fields',[]))<= {'output'} for i in raw['issues']),'Semantic reviewer exceeded scope')
    r.require(runtime.digest({'endpoint':receipt['endpoint'],'body':base_body})==receipt['base_request_hash'],'Base component request changed')
    r.require(receipt['payload_sha256']==runtime.digest(payload),'Component payload changed')
    r.require(r.sha(prompt.encode())==receipt['criteria_sha256'],'Component criteria receipt mismatch')
    if strict_criteria:r.require(receipt['criteria_sha256']==r.sha((root/'prompts'/f'{role}.txt').read_bytes()),'Component criteria changed')
    r.require(raw==receipt['review'] and r.validate_review(raw,pkg,sources)==raw,'Component verdict changed')
    return raw

def verify_receipts(folder,status,root,r,pkg,sources,project,trace,review):
    r.require(set(status['modular_receipt_sha256'])==set(ROLES),'Missing component receipt')
    receipts=[]
    for role in ROLES:
        f=folder/f'{role}.receipt.json';r.require(r.sha(f.read_bytes())==status['modular_receipt_sha256'][role],'Component receipt changed')
        raw=check_receipt(folder,role,root,r,pkg,sources,project,trace)
        r.require(raw['verdict']=='PASS','Component not passed');receipts.append(raw)
    r.require(combine(*receipts)==review,'Combined review mismatch')


def approval_sha(status):
    """One human approval identifier binds exact sources, interface and both reviews."""
    keys=('model_id','candidate_sha256','source_sha256','registry_sha256','reference_sha256','package_sha256','review_sha256','semantic_trace_sha256','projection_sha256','modular_receipt_sha256')
    return runtime.digest({k:status[k] for k in (*keys,*(['source_policy_sha256','source_scope_sha256'] if status.get('source_policy_sha256') else []))})
