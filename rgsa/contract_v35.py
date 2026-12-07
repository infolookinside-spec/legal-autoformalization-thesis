"""Corpus-grounded semantic constructor; no reference graph in its request."""
import copy,json,re
import contract_v33 as c33
import contract_v34 as c34
import runtime
POLICY={**c34.POLICY,'version':'3.5','materiality':'Interpret supplied facts only; preserve material legal concept correspondence, not fact acquisition procedures.'}

def prepare(pkg,corpus):
    inputs=[]
    for i in pkg['interface_source_metadata']['inputs']:
        domain=c33.analyze(pkg,i)[0]
        b={'name':i['name'],'type_ref':i['type_ref'],'definition':'','domain':domain}
        grouped,trace=c34.semantics(pkg,i,b)
        # Only original STTR text/option evidence, not mapped definitions or reference rules.
        evidence=[]
        for n,row in enumerate(trace['source_trace']):
            evidence.append({'id':f'S{n+1}','text':row['source_text'],'option':row['option'],'groups':row['groups'],'kind':row['disposition']})
        groups=[{'category':g['category'],'domain_meaning':g['definition'],'documented_labels':[e['value'] for e in g['documented_examples']]} for g in grouped['value_definitions']]
        inputs.append({**{k:b[k] for k in ('name','type_ref','domain')},'groups':groups,'sttr_evidence':evidence})
    return {'model_id':pkg['model_id'],'legal_corpus':copy.deepcopy(corpus),'inputs':inputs,'output':{**pkg['interface_source_metadata']['output'],'external_contract':c33.output_contract(pkg)}}

def apply(payload,reply):
    def check(ok,msg):
        if not ok: raise ValueError(msg)
    check(isinstance(reply,dict) and set(reply)=={'inputs'} and isinstance(reply['inputs'],list),'Invalid semantic response envelope')
    check(len(reply['inputs'])==len(payload['inputs']),'Wrong semantic input count')
    legal={r['source_id'] for k in ('provisions','contextual_provisions','official_documents') for r in payload['legal_corpus'][k]}
    public=[];trace=[]
    for src,row in zip(payload['inputs'],reply['inputs']):
        check(isinstance(row,dict) and set(row)=={'name','definition','semantic_constraints','groups','assessment','materiality_reason','evidence_refs'},'Invalid semantic input fields')
        check(row['name']==src['name'],'Input order/name changed')
        valid=legal|{r['id'] for r in src['sttr_evidence']}
        def refs(v):return isinstance(v,list) and all(isinstance(x,str) and x in valid for x in v)
        def text(v):return isinstance(v,str) and not re.search(r'__GRAUS_OTHER__|<decisionTable|<inputEntry|\bcontains\s*\(|\bnot\s*\(',v,re.I)
        check(text(row['definition']) and isinstance(row['semantic_constraints'],list) and all(text(x) for x in row['semantic_constraints']),'Invalid semantic text')
        check(row['assessment'] in ('DIRECT','NEEDS_CLARIFICATION','NO_CORPUS_MATCH','UNRESOLVED'),'Invalid assessment')
        check(text(row['materiality_reason']) and bool(row['materiality_reason'].strip()),'Missing materiality rationale')
        check(refs(row['evidence_refs']),'Unknown evidence reference')
        check(not (row['definition'] or row['semantic_constraints']) or bool(row['evidence_refs']),'Ungrounded semantic text')
        check(isinstance(row['groups'],list) and len(row['groups'])==len(src['groups']),'Group count changed')
        groups=[]
        for g,base in zip(row['groups'],src['groups']):
            check(isinstance(g,dict) and set(g)=={'category','definition','evidence_refs','assessment','materiality_reason'},'Invalid group fields')
            check(runtime.canonical(g['category'])==runtime.canonical(base['category']),'Group changed')
            check(g['assessment'] in ('DIRECT','NEEDS_CLARIFICATION','NO_CORPUS_MATCH','UNRESOLVED') and text(g['materiality_reason']) and bool(g['materiality_reason'].strip()),'Invalid group assessment')
            check(text(g['definition']) and refs(g['evidence_refs']) and (not g['definition'] or bool(g['evidence_refs'])),'Ungrounded group')
            groups.append({'category':base['category'],'definition':g['definition']})
        public.append({**{k:src[k] for k in ('name','type_ref','domain')},'definition':row['definition'],'semantic_constraints':row['semantic_constraints'],'value_definitions':groups})
        trace.append(copy.deepcopy(row))
    return {'model_id':payload['model_id'],'inputs':public,'output':payload['output'],'policy':POLICY},{'payload_sha256':runtime.digest(payload),'response':copy.deepcopy(reply),'inputs':trace}

def construct(pkg,project,a,folder,root,dump,read,require,logname='semantic_v35'):
    payload=prepare(pkg,project['legal_corpus.json'])
    dump(folder/'semantic_input.private.json',payload)
    reply=runtime.call('semantic',payload,a,folder/logname,root,dump,read,require)
    io,trace=apply(payload,reply)
    project={**project,'interface_contract.json':io}
    verify(pkg,project,trace)
    return project,trace

def verify(pkg,project,trace):
    io,expected=apply(prepare(pkg,project['legal_corpus.json']),trace['response'])
    if io!=project['interface_contract.json'] or trace!=expected:raise ValueError('Semantic projection/trace mismatch')
    # Internal IDs are checked locally, never supplied to the constructor.
    identifiers={v for n in pkg['audit_only']['reference_model']['index']['nodes'] for v in [n['id'],*(r['id'] for r in n['rules'])] if len(v)>5}
    texts=[t for i in io['inputs'] for t in [i['definition'],*i['semantic_constraints'],*(g['definition'] for g in i['value_definitions'])]]
    if any(v in t for v in identifiers for t in texts):raise ValueError('Internal reference identifier in semantic text')
    return True

def blockers(trace):
    return [{'kind':'SEMANTIC_INTERFACE_UNRESOLVED','input':r['name']} for r in trace['inputs'] if r['assessment']=='UNRESOLVED' or any(g['assessment']=='UNRESOLVED' for g in r['groups'])]
