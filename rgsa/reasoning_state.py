"""Private, stateless Responses API chains; independent reviewers never inherit state."""
from pathlib import Path
import copy
FAMILIES={'mapping_levels':'mapping','mapping_levels_refinement':'mapping','residual_mismatch_resolution':'adaptation','semantic_referral_resolver':'semantic_referral','semantic_alignment':'semantic_alignment','keyword_query':'keyword_query','keyword_screen':'keyword_screen'}
RECEIPT='reasoning_state_receipt.private.json'
def enabled(a):return getattr(a,'reasoning_state',False)
def family(role):return FAMILIES.get(role)
def scope(role,log):return log.parent.parent if role=='semantic_alignment' else log.parent
def ledger_path(role,log):return scope(role,log)/'reasoning_state.private'/f'{family(role)}.json'
def opaque(response):return sum(x.get('type')=='reasoning' and bool(x.get('encrypted_content')) for x in response.get('output',[]))
def build(base,previous_request,previous_response,cap,digest,canonical):
    if not opaque(previous_response):return base,'NO_OPAQUE_STATE'
    if previous_request['model']!=base['model']:return base,'MODEL_CHANGED'
    # The latest instructions govern the current task. Preserve every prior input/output item.
    b=copy.deepcopy(base);b['input']=previous_request['input']+previous_response['output']+base['input']
    if len(canonical(b).encode())>cap:return base,'HISTORY_BYTE_LIMIT'
    return b,'CONTINUED'
def prepare(role,log,base,a,read,digest,canonical):
    if not enabled(a) or not family(role):return base,None
    p=ledger_path(role,log);s=scope(role,log);cap=getattr(a,'reasoning_state_max_bytes',650000)
    journal=verify_ledger(p,read,digest,canonical,cap)[0] if p.exists() else {'family':family(role),'entries':[]}
    if journal.get('family')!=family(role):raise ValueError('Reasoning chain family changed')
    site=str(log.relative_to(s)); key=digest({'site':site,'base':base})
    def load(e):
        c=(s/e['checkpoint']).resolve()
        if not c.is_relative_to(s.resolve()):raise ValueError('Invalid reasoning checkpoint path')
        request=read(c/'request.json');response=read(c/'response.json')
        if digest(request)!=e['request_sha256'] or digest(response)!=e['response_sha256']:raise ValueError('Reasoning state checkpoint changed')
        return request,response
    for e in journal['entries']:
        if e['key']==key:
            request,_=load(e);return request,(p,journal,e,True)
    prev=journal['entries'][-1] if journal['entries'] else None
    body,reason=build(base,*load(prev),cap,digest,canonical) if prev else (base,'INITIAL')
    e={'key':key,'site':site,'base_sha256':digest(base),'base_input_count':len(base['input']),'parent':prev['key'] if prev else None,'transition':reason,'request_sha256':digest(body)}
    return body,(p,journal,e,False)
def commit(state,log,cache,body,result,dump,digest):
    if state is None:return
    p,journal,e,reused=state
    if reused:
        if e['response_sha256']!=digest(result):raise ValueError('Reasoning state response changed; use fresh --out')
        return
    e.update(checkpoint=str(cache.relative_to(p.parent.parent)),response_sha256=digest(result),opaque_items=opaque(result),effective_context=(result.get('reasoning') or {}).get('context'))
    journal['entries'].append(e);dump(p,journal)
def verify_ledger(p,read,digest,canonical,cap):
    j=read(p);s=p.parent.parent;prev=None;keys=set();requests={}
    if j.get('family')!=p.stem or p.stem not in FAMILIES.values():raise ValueError('Invalid reasoning chain family')
    for e in j['entries']:
        c=(s/e['checkpoint']).resolve()
        if not c.is_relative_to(s.resolve()):raise ValueError('Invalid reasoning checkpoint path')
        req=read(c/'request.json');res=read(c/'response.json');n=e['base_input_count'];base={**req,'input':req['input'][-n:]}
        if not n or e['key'] in keys or digest(base)!=e['base_sha256'] or digest({'site':e['site'],'base':base})!=e['key'] or digest(req)!=e['request_sha256'] or digest(res)!=e['response_sha256'] or e['opaque_items']!=opaque(res) or e['effective_context']!=(res.get('reasoning') or {}).get('context'):raise ValueError('Reasoning ledger integrity failure')
        expected,transition=build(base,prev[1],prev[2],cap,digest,canonical) if prev else (base,'INITIAL')
        if req!=expected or transition!=e['transition'] or e['parent']!=(prev[0]['key'] if prev else None):raise ValueError('Reasoning chain discontinuity')
        keys.add(e['key']);requests[e['key']]=req;prev=(e,req,res)
    return j,requests
def verify_request(role,log,base,actual,a,read,digest,canonical):
    if not enabled(a) or not family(role):return actual==base
    p=ledger_path(role,log)
    if not p.exists():return False
    j,requests=verify_ledger(p,read,digest,canonical,getattr(a,'reasoning_state_max_bytes',650000));key=digest({'site':str(log.relative_to(scope(role,log))),'base':base})
    return requests.get(key)==actual

def receipt(folder,a,read,digest,canonical):
    rows=[]
    if enabled(a):
        for p in sorted(folder.glob('**/reasoning_state.private/*.json')):
            j,_=verify_ledger(p,read,digest,canonical,getattr(a,'reasoning_state_max_bytes',650000));rows.append({'path':str(p.relative_to(folder)),'sha256':digest(j),'turns':len(j['entries']),'continued':sum(e['transition']=='CONTINUED' for e in j['entries']),'opaque_items':sum(e['opaque_items'] for e in j['entries'])})
    return {'enabled':enabled(a),'chains':rows}
