"""Minimal I/O alignment, independent review and target-local repair.
Bounded input-local and output-local DMN table evidence is visible from the first request with STTR. Only independently reviewed external meaning leaves the semantic stage. No benchmark data, mapping registry or source index is visible to these roles.
Corpus changes require a new mapping approval.
"""
import wire_protocol
import bounded_grounding as bg
import copy
import re
import json
from pathlib import Path
import input_domain_constraints as dc
import runtime, contract_v351 as prior, reference_input_behavior as input_behavior
import reference_input_encoding as input_encoding
import reference_input_domain as input_domain
import reference_input_semantics as reconstruction
import reference_output_semantics as output_reconstruction

POLICY = {'version':'4.11','principle':'Interpret already supplied facts and named classifications; separate interface semantics from fact acquisition and normative consequences.', 'domain':'Preserve the immutable original-DMN reference domain and its structural value classes. STTR and law supply meaning only within that scope; neither expands or restricts it. Operational profiles describe only final-output sensitivity in the verified finite domain, conditioned on proven fixed inputs.', 'non_leakage':'Controlled public L2 exposure: input sensitivity, external encoding and independently reviewed reconstructed external meaning only. Semantic agents may privately inspect bounded input-local nonterminal or output-local terminal and immediate-producer tables from the initial request; only reviewed interface meaning is public. No reference decision logic, scenario-output associations, test vectors or output distributions in the exported contract.'}
ROLES=('semantic_alignment','semantic_alignment_review')

def check(ok,msg):
    if not ok: raise ValueError(msg)

def nonempty(x):return isinstance(x,str) and bool(x.strip())

def safe_text(x):return isinstance(x,str) and not re.search(r'__GRAUS_OTHER__|<decisionTable|<inputEntry|\bcontains\s*\(|\bnot\s*\(',x,re.I)

def prepare(pkg,corpus):
    base=prior.prepare(pkg,corpus);texts={};by_text={};inputs=[]
    hint_pkg=pkg
    if bg.HINT_INDEX in pkg:
        hint_pkg={**pkg,'audit_only':{**pkg['audit_only'],'reference_model':{**pkg['audit_only']['reference_model'],'index':pkg[bg.HINT_INDEX]}}}
    original_inputs={i['name']:i for i in pkg['interface_source_metadata']['inputs']}
    # Deduplicate original raw leaves globally, preserve each association separately.
    for i in base['inputs']:
        i=copy.deepcopy(i);associations=[];seen=set()
        scope=input_domain.for_input(pkg,original_inputs[i['name']])
        i['domain']=scope['domain'];i['groups']=input_domain.align_groups(scope,i['groups'])
        allowed_categories={runtime.canonical(g['category']) for g in i['groups']}
        for e in i.pop('sttr_evidence'):
            raw=e['text'];sid=by_text.get(raw)
            if sid is None:
                sid='STTR_TEXT_'+str(len(texts)+1);by_text[raw]=sid;texts[sid]=raw
            a={'text_id':sid,'option':e['option'],'groups':[g for g in e['groups'] if runtime.canonical(g) in allowed_categories],'kind':e['kind']}
            if e['groups'] and not a['groups']:a['kind']='UNASSIGNED_SUPPLEMENTARY_EVIDENCE'
            k=runtime.canonical(a)
            if k not in seen:seen.add(k);associations.append(a)
        profile=pkg.get(input_behavior.ATTACHMENT,{}).get(i['name'])
        if profile is not None:
            i['operational_semantics']=copy.deepcopy(input_behavior.validate_profile(profile))
            i['behavior_evidence_id']=input_behavior.evidence_id(i['name'])
        encoding=pkg.get(input_encoding.ATTACHMENT,{}).get(i['name'])
        if encoding is not None:
            i['input_encoding']=copy.deepcopy(encoding)
            i['encoding_evidence_id']=input_encoding.evidence_id(i['name'])
        hint=reconstruction.profile(hint_pkg,original_inputs[i['name']])
        if hint is not None:
            i[reconstruction.FIELD]=hint
            i[reconstruction.ID_FIELD]=reconstruction.evidence_id(i['name'])
        inputs.append({'target_key':'INPUT:'+i['name'],**i,'sttr_links':associations})
    input_domain.verify_evidence(pkg,inputs)
    output=copy.deepcopy(base['output']);output.update(target_key='OUTPUT',groups=[{'category':label} for label in output['external_contract']['allowed_labels']],sttr_links=[])
    output_hint=output_reconstruction.profile(hint_pkg,output)
    if output_hint is not None:
        output[output_reconstruction.FIELD]=output_hint
        output[output_reconstruction.ID_FIELD]=output_reconstruction.evidence_id(output['name'])
    return {'model_id':base['model_id'],'legal_corpus':base['legal_corpus'],'inputs':inputs,'output':output,'sttr_texts':texts,**({wire_protocol.FIELD:pkg[wire_protocol.FIELD]} if wire_protocol.FIELD in pkg else {}),**({'input_domain_constraints':copy.deepcopy(pkg['input_domain_constraints'])} if pkg.get('input_domain_constraints') else {}),**({'io_alignment_questions':copy.deepcopy(pkg['io_alignment_questions'])} if pkg.get('io_alignment_questions') else {})}

def targets(evidence):return {i['target_key']:i for i in [*evidence['inputs'],evidence['output']] if i is not None}

def legal_ids(evidence):return {r['source_id'] for k in ('provisions','contextual_provisions','official_documents') for r in evidence['legal_corpus'].get(k,[])}

def links(target):return {r['text_id'] for r in target.get('sttr_links',[])}

def refs(row):return set(row['evidence_refs'])|{v for g in row['value_definitions'] for v in g['evidence_refs']}

def validate_record(row,base,evidence):
    fields={'target_key','definition','semantic_constraints','value_definitions','evidence_refs','unresolved_issues'}
    check(isinstance(row,dict) and set(row)==fields,'Malformed sparse alignment record')
    check(row['target_key']==base['target_key'],'Alignment target changed')
    is_output=base['target_key']=='OUTPUT'
    legal_allowed=legal_ids(evidence)|links(base)
    behavior_id=base.get('behavior_evidence_id');encoding_id=base.get('encoding_evidence_id')
    reconstruction_id=base.get(output_reconstruction.ID_FIELD if is_output else reconstruction.ID_FIELD)
    hint=base.get(output_reconstruction.FIELD if is_output else reconstruction.FIELD)
    def eligible(category=None):
        return (output_reconstruction.eligible(hint,base,category) if is_output
                else reconstruction.reported_fact_candidate(hint,base,category))
    public_safe=output_reconstruction.safe_public_text if is_output else reconstruction.safe_public_text
    allowed=legal_allowed|{x for x in (behavior_id,encoding_id,reconstruction_id) if x}
    categories={runtime.canonical(g['category']) for g in base['groups']}
    def assess(v,category=None,is_value=False):
        check(safe_text(v['definition']),'Invalid definition text')
        rs=v['evidence_refs'];check(isinstance(rs,list) and all(isinstance(x,str) for x in rs) and len(rs)==len(set(rs)) and set(rs)<=allowed,'Unknown or out-of-scope semantic evidence')
        more=v.get('semantic_constraints',[]);check(isinstance(more,list) and all(nonempty(x) and safe_text(x) for x in more),'Invalid semantic constraints')
        has=bool(v['definition'].strip() or more)
        check(not any(re.search(r'\b(?:INPUT_SEMANTICS_|OUTPUT_SEMANTICS_|INPUT_ENCODING_|INPUT_BEHAVIOR_|STTR_TEXT_)\w+',t) for t in [v['definition'],*more]),'Private evidence identifier in semantic text')
        reconstructed=bool(reconstruction_id and reconstruction_id in rs)
        representation=not is_output and not v['definition'].strip() and bool(more) and ((encoding_id in rs and input_encoding.resolvable(base.get('input_encoding'))) or (behavior_id in rs and input_behavior.encoding_resolvable(base.get('operational_semantics'))))
        check(not has or bool(set(rs)&legal_allowed) or (reconstructed and eligible(category)) or representation,'Definitions require legal/STTR evidence or eligible disclosed local semantic evidence; literal context alone is insufficient')
        if has and (is_output or reconstructed or representation):
            check(public_safe(v['definition']) and all(public_safe(x) for x in more),'Clarification must describe external interface meaning only')
        if has and reconstructed:
            check(not is_value or category is not None,'Local reconstruction does not establish missing/null semantics')
            check(eligible(category),'Local evidence does not establish proposed scope')
            if is_value and not is_output and base['type_ref'].split(':')[-1]=='boolean':
                check(type(category) is bool,'Boolean reconstruction does not establish missing/null semantics')
        if is_value:check(has,'Sparse category requires a nonempty clarification')
    assess(row)
    gs=row['value_definitions'];check(isinstance(gs,list),'Invalid sparse category definitions');seen=set()
    for g in gs:
        check(isinstance(g,dict) and set(g)=={'category','definition','evidence_refs'},'Malformed sparse category record')
        key=runtime.canonical(g['category']);check(key in categories and key not in seen,'Unknown or duplicate category');seen.add(key)
        assess(g,g['category'],True)
    unresolved=row['unresolved_issues'];check(isinstance(unresolved,list),'Invalid unresolved issues')
    for q in unresolved:
        check(isinstance(q,dict) and set(q) in ({'description'},{'category','description'}) and nonempty(q['description']),'Malformed unresolved issue')
        if 'category' in q:
            key=runtime.canonical(q['category']);check(key in categories and key not in seen,'Unresolved category absent from domain or already defined')
    check(len({runtime.canonical(q) for q in unresolved})==len(unresolved),'Duplicate unresolved issue')
    return copy.deepcopy(row)

def validate_patch(raw,evidence,keys,reference_keys=()):
    check(isinstance(raw,dict) and set(raw)=={'records'} and isinstance(raw['records'],list),'Wrong semantic alignment envelope')
    ts=targets(evidence);out={}
    for row in raw['records']:
        k=row.get('target_key');check(k in keys and k not in out,'Unrequested/duplicate semantic edit')
        out[k]=validate_record(row,visible_target(ts[k],reference_keys),evidence)
    check(set(out)==set(keys),'Incomplete semantic patch')
    return out

def project(evidence,records,pkg=None,*,record_validator=validate_record):
    ts=targets(evidence);check(set(records)==set(ts),'Incomplete interface alignment')
    if pkg is not None:input_domain.verify_evidence(pkg,evidence['inputs'])
    def public(k,base):
        row=record_validator(records[k],base,evidence)
        # Do not publish the audit of obvious categories or any source/mapping IDs.
        fields={}
        if row['definition'].strip():fields['definition']=row['definition']
        if row['semantic_constraints']:fields['semantic_constraints']=row['semantic_constraints']
        values=[{'category':g['category'],'definition':g['definition']} for g in row['value_definitions'] if g['definition'].strip()]
        if values:fields['value_definitions']=values
        rid=base.get(output_reconstruction.ID_FIELD if k=='OUTPUT' else reconstruction.ID_FIELD)
        if rid and not row['unresolved_issues']:
            used=[v for v in [row,*row['value_definitions']] if v['definition'].strip() or v.get('semantic_constraints')]
            cited=set().union(*(set(v['evidence_refs']) for v in used)) if used else set()
            if rid in cited:
                fields['semantic_origin']='MIXED' if cited & (legal_ids(evidence)|links(base)) else 'REFERENCE_RECONSTRUCTED'
                fields['semantic_reconstruction']=({'scope':'EXPERIMENTAL_OUTPUT_MEANING_ONLY','reference_exposure':'L2','private_evidence_scope':'OUTPUT_LOCAL_TERMINAL_AND_DIRECT_PRODUCER_TABLES','real_world_satisfaction_verified':False} if k=='OUTPUT' else {'scope':'EXPERIMENTAL_INPUT_MEANING_ONLY','reference_exposure':'L2','private_evidence_scope':'INPUT_LOCAL_NONTERMINAL_DECISION_TABLES','frontend_meaning_verified':False})
        # Immutable, independently supplied profile; no LLM paraphrase or omission.
        if 'operational_semantics' in base:fields['operational_semantics']=copy.deepcopy(input_behavior.validate_profile(base['operational_semantics']))
        if 'input_encoding' in base:fields['input_encoding']=copy.deepcopy(base['input_encoding'])
        return fields
    ins=[{**{k:i[k] for k in ('name','type_ref','domain')},**public(i['target_key'],i)} for i in evidence['inputs']]
    out={k:v for k,v in evidence['output'].items() if k not in ('target_key','groups','sttr_links',output_reconstruction.FIELD,output_reconstruction.ID_FIELD)};out=copy.deepcopy(out);out['external_contract'].pop('label_semantics',None);out.update(public('OUTPUT',evidence['output']))
    io={'model_id':evidence['model_id'],'inputs':ins,'output':out,'policy':POLICY}
    if evidence.get('input_domain_constraints'):
        io['input_domain_constraints']=copy.deepcopy(evidence['input_domain_constraints']);dc.validate_contract(io)
    if pkg is not None:
        ids={v for n in pkg['audit_only']['reference_model']['index']['nodes'] for v in [n['id'],*(r['id'] for r in n['rules'])] if len(v)>5}
        texts=[t for i in [*ins,out] for t in [i.get('definition',''),*i.get('semantic_constraints',[]),*(g['definition'] for g in i.get('value_definitions',[]))]]
        texts.extend(runtime.canonical(c) for c in io.get('input_domain_constraints',[]))
        check(not any(v in t for v in ids for t in texts),'Internal reference identifier in semantic text')
        short=set(pkg.get(wire_protocol.FIELD,{}).values())
        check(not any(short.intersection(re.findall(r'\b[RNIrni]\d{3,}\b',t)) for t in texts),'Short internal reference identifier in semantic text')
    return io

def blockers(records):
    return [{'kind':'SEMANTIC_ALIGNMENT_UNRESOLVED','target_key':k,'description':q['description'],**({'category':q['category']} if 'category' in q else {})} for k,r in records.items() for q in r['unresolved_issues']]

def visible_target(target,reference_keys):
    if target['target_key'] in reference_keys:return target
    return {k:v for k,v in target.items() if k not in (reconstruction.FIELD,reconstruction.ID_FIELD,output_reconstruction.FIELD,output_reconstruction.ID_FIELD)}

def sub_evidence(evidence,keys,reference_keys=()):
    # Keep whole approved corpus: absence or ambiguity must be judged against it.
    ts=targets(evidence);ids=set().union(*(links(ts[k]) for k in keys)) if keys else set()
    return {'model_id':evidence['model_id'],'legal_corpus':evidence['legal_corpus'],'inputs':[visible_target(i,reference_keys) for i in evidence['inputs'] if i['target_key'] in keys],'output':visible_target(evidence['output'],reference_keys) if 'OUTPUT' in keys else None,'sttr_texts':{k:v for k,v in evidence['sttr_texts'].items() if k in ids},**({'input_domain_constraints':copy.deepcopy(evidence['input_domain_constraints'])} if evidence.get('input_domain_constraints') else {}),**({'io_alignment_questions':[q for q in evidence['io_alignment_questions'] if q['target_key'] in keys]} if evidence.get('io_alignment_questions') else {})}

def impact(evidence,old,new,requested,issues=()):
    ts=targets(evidence);changed=set(requested)|{k for k in new if old.get(k)!=new[k]}
    # Output semantics may affect consistency of the entire interface.
    if 'OUTPUT' in changed:return list(ts),'FULL'
    # Include any interface records sharing actual evidence, documented source text,
    # or explicit reviewer dependencies. Global cross-variable ambiguity can escalate.
    allrefs=set().union(*(refs(new[k])|refs(old[k])|links(ts[k]) for k in changed)) if changed else set()
    allrefs|={s for i in issues for s in i['source_ids']}
    impacted=set(changed)
    for k in ts:
        if (refs(new[k])|refs(old[k])|links(ts[k]))&allrefs:impacted.add(k)
    if 'OUTPUT' in impacted:return list(ts),'FULL'
    return [k for k in ts if k in impacted], 'FULL' if impacted==set(ts) else 'INCREMENTAL'

def request_payload(evidence,role,keys,records,previous=None,issues=(),mode='FULL',changed=(),reference_keys=()):
    ts=targets(evidence);context_keys=[]
    if mode=='INCREMENTAL':
        shared=set().union(*(links(ts[k])|refs(records[k]) if k in records else links(ts[k]) for k in keys))
        context_keys=[k for k in ts if k not in keys and k in records and (links(ts[k])|refs(records[k]))&shared]
    visible=list(dict.fromkeys([*keys,*context_keys]))
    pl={'evidence':sub_evidence(evidence,visible,reference_keys),'target_keys':list(keys),'mode':mode,'read_only_context':[records[k] for k in context_keys],
        'interface_vocabulary':[{'target_key':k,'name':v['name'],'type_ref':v['type_ref'],'categories':[g['category'] for g in v['groups']]} for k,v in ts.items()]}
    if wire_protocol.FIELD in evidence:pl[wire_protocol.FIELD]=evidence[wire_protocol.FIELD]
    if role==ROLES[0]:
        pl.update(previous_records=[records[k] for k in keys if k in records],feedback=list(issues))
    else:
        pl.update(records=[records[k] for k in keys],previous_records=[previous[k] for k in keys if previous and k in previous],feedback=list(issues),changed_target_keys=list(changed))
    return pl

def validate_review(raw,evidence,keys,mode):
    check(bool(keys) and len(keys)==len(set(keys)) and set(keys)<=set(targets(evidence)),'Invalid semantic review scope')
    if mode=='FULL':check(set(keys)==set(targets(evidence)),'Incomplete full semantic review plan')
    check(isinstance(raw,dict) and set(raw)=={'verdict','issues','summary','notes'},'Malformed alignment review envelope')
    allowed={'PASS','REVISE'}
    check(raw['verdict'] in allowed and nonempty(raw['summary']) and isinstance(raw['notes'],list) and all(isinstance(n,str) for n in raw['notes']),'Invalid semantic review')
    issues=raw['issues'];check(isinstance(issues,list) and ((raw['verdict']=='PASS')==(not issues)),'PASS must have no issues; other verdicts must have issues')
    for i in issues:
        required={'target_keys','source_ids','description','kind','missing_provision'}
        check(isinstance(i,dict) and required<=set(i)<=required|{'repair_hint'},'Malformed semantic issue')
        ks=i['target_keys'];check(isinstance(ks,list) and ks and len(ks)==len(set(ks)) and set(ks)<=set(keys),'Issue outside assigned targets; escalate')
        sids=i['source_ids'];check(isinstance(sids,list) and set(sids)<=legal_ids(evidence),'Only supplied legal source IDs are accepted')
        check(nonempty(i['description']) and ('repair_hint' not in i or nonempty(i['repair_hint'])),'Missing precise issue description or invalid optional repair hint')
        check(i['kind'] in {'DEFECT','MISSING_LEGAL_SOURCE'},'Unknown issue kind')
        missing=i['missing_provision']
        if i['kind']=='MISSING_LEGAL_SOURCE':
            check(isinstance(missing,dict) and set(missing)=={'document','query','reason'} and all(nonempty(v) for v in missing.values()),'A legal gap needs a separate precise mapping referral')
        else:check(missing is None,'Only legal gaps may name an unavailable source')
    return copy.deepcopy(raw)

def effective_review(result,evidence,records):
    """Never accept PASS with outstanding semantic or immutable contract blockers.
    Raw review is preserved in the receipt. Derived issues trigger bounded repair
    of unresolved semantic records; immutable domain blockers stop explicitly.
    """
    result=copy.deepcopy(result)
    check(result['verdict'] in ('PASS','REVISE'),'Only Python may determine terminal semantic verdicts')
    ts=targets(evidence)
    def issue(k,description,action,kind='DEFECT'):
        return {'target_keys':[k],'source_ids':[],'description':description,'repair_hint':action,'kind':kind,'missing_provision':None}
    hard=[]
    for k,b in ts.items():
        if k=='OUTPUT':
            if b['external_contract']['status']=='NEEDS_EXTERNAL_CONTRACT':hard.append(issue(k,'Immutable external output contract is unresolved.','Provide and verify the external output contract before a fresh audit.','DEFECT'))
        elif b['domain']['extraction_status']=='REVIEW_REQUIRED':hard.append(issue(k,'Immutable input domain extraction requires review.','Verify the input vocabulary before a fresh audit; do not invent a domain.','DEFECT'))
    if hard:
        result.update(verdict='BLOCK',issues=result['issues']+hard,summary='Deterministic interface-contract gate failed; immutable vocabulary must be verified.')
        return result
    flagged={k for i in result['issues'] for k in i['target_keys']}
    for b in blockers(records):
        k=b['target_key']
        if k not in flagged:
            result['issues'].append(issue(k,'The semantic record has an unresolved interface issue: '+b['description'],'Resolve the material supplied value meaning with available evidence. Distinguish meaning from acquisition and normative sufficiency; do not guess.'))
    if result['issues'] and result['verdict']=='PASS':
        result.update(verdict='REVISE',summary='Raw reviewer PASS overridden by deterministic unresolved-record gate.')
    return result


def next_step(evidence,events,rounds):
    """Deterministic replay of state machine; every accepted reply has a receipt."""
    ts=targets(evidence);allkeys=list(ts);records={};state={};prev=None;issues=[];changed=[];repairs=0
    role=ROLES[0];keys=allkeys;mode='FULL';done=None
    candidates={k for k,t in ts.items() if reconstruction.FIELD in t or output_reconstruction.FIELD in t}
    reference_keys=set(candidates)
    for ev in events:
        check(done is None and ev['role']==role and ev['keys']==keys and ev['mode']==mode,'Semantic journal sequence changed')
        pl=request_payload(evidence,role,keys,records,prev,issues,mode,changed,reference_keys)
        check(runtime.digest(pl)==ev['base_payload_sha256'],'Semantic base payload changed')
        raw=ev['reply']
        if role==ROLES[0]:
            old=copy.deepcopy(records);records.update(validate_patch(raw,evidence,keys,reference_keys))
            if old:changed=[k for k in allkeys if old[k]!=records[k]]
            else:changed=allkeys
            # Target-local repair, followed by one complete independent review.
            affected=allkeys;mode='FULL'
            for k in affected:state[k]={'status':'PENDING','record_sha256':runtime.digest(records[k])}
            prev=old;keys=affected;role=ROLES[1]
        else:
            result=effective_review(validate_review(raw,evidence,keys,mode),evidence,records);v=result['verdict']
            flagged={k for i in result['issues'] for k in i['target_keys']}
            for k in set(keys)|flagged:state[k]={'status':'PASS' if k not in flagged and v in ('PASS','REVISE') else v,'record_sha256':runtime.digest(records[k]),'review_event':events.index(ev)}
            if v=='PASS':
                check(all(state.get(k,{}).get('status')=='PASS' and state[k]['record_sha256']==runtime.digest(records[k]) for k in allkeys),'Stale or incomplete semantic review')
                done={'verdict':'PASS','issues':[],'summary':result['summary'],'notes':result['notes']}
            elif v=='REVISE' and repairs<rounds:
                repairs+=1;issues=result['issues'];keys=[k for k in allkeys if k in flagged];mode='INCREMENTAL' if set(keys)!=set(allkeys) else 'FULL';role=ROLES[0]
            else:
                done={k:result[k] for k in ('verdict','issues','summary','notes')}
                if v=='REVISE':
                    done['verdict']='MAPPING_GAP' if any(i['kind']=='MISSING_LEGAL_SOURCE' for i in result['issues']) else 'BLOCK'
                    done['summary']=f'Semantic repair budget exhausted ({repairs}/{rounds}); '+result['summary']
    pl=None if done else request_payload(evidence,role,keys,records,prev,issues,mode,changed,reference_keys)
    return {'records':records,'state':state,'done':done,'role':role,'keys':keys,'mode':mode,'payload':pl,'reference_keys':sorted(reference_keys)}

def output_local_disclosed(pkg,corpus,folder):
    evidence=prepare(pkg,corpus);path=journal_path(folder,evidence)/'journal.json'
    if not path.is_file():return False
    events=json.loads(path.read_text())['events']
    # Reconstruct the payload of each accepted event. Merely mentioning the
    # field name in the developer prompt is not a disclosure.
    for n,event in enumerate(events):
        step=next_step(evidence,events[:n],len(events))
        output=step['payload']['evidence'].get('output') or {}
        if output_reconstruction.FIELD in output:return True
    return False

def journal_path(folder,evidence):return folder/'semantic_rounds'/runtime.digest(evidence)

def replay(pkg,corpus,a,folder,root,r,strict=False):
    evidence=prepare(pkg,corpus);dest=journal_path(folder,evidence);path=dest/'journal.json'
    journal=r.read(path) if path.exists() else {'evidence_sha256':runtime.digest(evidence),'events':[]}
    check(journal['evidence_sha256']==runtime.digest(evidence),'Semantic evidence changed')
    events=[]
    for n,ev in enumerate(journal['events']):
        step=next_step(evidence,events,getattr(a,'semantic_rounds',a.rounds));check(step['done'] is None,'Extra semantic events after completion')
        loc=dest/f'{n:04d}';pl=step['payload'];pl={**pl,**({'validation_feedback':ev['validation_feedback']} if ev['validation_feedback'] else {})};body=runtime.body_for(ev['role'],pl,a,root)
        req=loc/'request.json';resp=loc/'response.json'
        check(ev['request_sha256']==r.sha(req.read_bytes()) and ev['response_sha256']==r.sha(resp.read_bytes()) and runtime.rs.verify_request(ev['role'],loc/'call',body,r.read(req),a,r.read,runtime.digest,runtime.canonical),'Semantic historical request/response changed')
        check(ev['reply']==wire_protocol.decode(runtime.parse_result(r.read(resp),r.require),pl.get(wire_protocol.FIELD,{})),'Semantic historical response differs')
        events.append(ev)
    step=next_step(evidence,events,getattr(a,'semantic_rounds',a.rounds))
    if strict:check(step['done'] and step['done']['verdict']=='PASS' and not blockers(step['records']),'Semantic alignment not independently approved')
    return evidence,dest,journal,step

def run(pkg,corpus,a,folder,root,r):
    evidence,dest,journal,step=replay(pkg,corpus,a,folder,root,r)
    dest.mkdir(parents=True,exist_ok=True);r.dump(dest/'evidence.private.json',evidence);r.dump(dest/'corpus.private.json',corpus)
    while not step['done']:
        n=len(journal['events']);loc=dest/f'{n:04d}';loc.mkdir(exist_ok=True);role=step['role'];pl=step['payload'];feedback=None
        earlier=sum(e['role']==role for e in journal['events'])
        stage='semantic_review' if role==ROLES[1] else 'semantic_refinement' if earlier else 'semantic_alignment'
        round_number=earlier if stage=='semantic_refinement' else earlier+1
        for attempt in range(a.validation_rounds+1):
            actual={**pl,**({'validation_feedback':feedback} if feedback else {})};body=runtime.body_for(role,actual,a,root)
            try:
                context={'model_id':evidence['model_id'],'stage':stage,'round':round_number,'round_type':'review' if role==ROLES[1] else 'refinement' if earlier else 'initial','sequence':n+1,'validation_attempt':attempt+1,'target_count':len(step['keys']),'review_mode':step['mode']}
                r.dump(folder/'status.json',{'status':'RUNNING','phase':'SEMANTIC_ALIGNMENT',**context})
                reply=runtime.call(role,actual,a,loc/'call',root,r.dump,r.read,r.require,log_context=context)
                if role==ROLES[0]:validate_patch(reply,evidence,step['keys'],step['reference_keys'])
                else:validate_review(reply,evidence,step['keys'],step['mode'])
                break
            except (ValueError,TypeError,KeyError,AttributeError,IndexError) as e:
                feedback={'attempt':attempt+1,'error':str(e)};r.dump(loc/f'validation_error_{attempt}.json',feedback)
                runtime.emit('VALIDATION_ERROR',run_id=getattr(a,'run_id',None),model_id=evidence['model_id'],phase='SEMANTIC_ALIGNMENT',stage=stage,role=role,round=round_number,sequence=n+1,validation_attempt=attempt+1,error=str(e)[:500])
                if attempt==a.validation_rounds:raise ValueError('Semantic validation budget exhausted: '+str(e)) from e
        req=loc/'request.json';resp=loc/'response.json'
        import shutil
        shutil.copyfile(loc/'call.request.json',req);shutil.copyfile(loc/'call.response.json',resp)
        check(runtime.rs.verify_request(role,loc/'call',body,r.read(req),a,r.read,runtime.digest,runtime.canonical) and wire_protocol.decode(runtime.parse_result(r.read(resp),r.require),actual.get(wire_protocol.FIELD,{}))==reply,'Runtime semantic evidence changed')
        event={'role':role,'keys':step['keys'],'mode':step['mode'],'base_payload_sha256':runtime.digest(pl),'validation_feedback':feedback,'request_sha256':r.sha(req.read_bytes()),'response_sha256':r.sha(resp.read_bytes()),'reply':reply}
        journal['events'].append(event);step=next_step(evidence,journal['events'],getattr(a,'semantic_rounds',a.rounds));r.dump(dest/'journal.json',journal)
        runtime.emit('PIPELINE_STEP',run_id=getattr(a,'run_id',None),model_id=evidence['model_id'],phase='SEMANTIC_ALIGNMENT',stage=stage,round=round_number,sequence=n+1,target_count=len(event['keys']),role=role,reasoning_effort=body.get('reasoning_effort',(body.get('reasoning') or {}).get('effort')),**({'verdict':effective_review(validate_review(reply,evidence,event['keys'],event['mode']),evidence,step['records'])['verdict'],'raw_verdict':reply['verdict'],'review_mode':event['mode']} if role==ROLES[1] else {'status':'PATCH_ACCEPTED'}))
    trace={'evidence_sha256':runtime.digest(evidence),'journal_sha256':runtime.digest(journal),'records':step['records'],'review_registry':step['state']}
    io=project(evidence,step['records'],pkg);r.dump(folder/'semantic_trace.private.json',trace);r.dump(folder/'semantic_review_registry.private.json',step['state'])
    r.dump(folder/'semantic_review.json',step['done']);return io,trace,step['done']

def verify(pkg,corpus,io,trace,a,folder,root,r):
    evidence,dest,journal,step=replay(pkg,corpus,a,folder,root,r,strict=True)
    check(trace=={'evidence_sha256':runtime.digest(evidence),'journal_sha256':runtime.digest(journal),'records':step['records'],'review_registry':step['state']},'Semantic trace changed')
    check(r.read(folder/'semantic_review_registry.private.json')==step['state'] and r.read(folder/'semantic_review.json')==step['done'],'Semantic review registry changed')
    check(io==project(evidence,step['records'],pkg),'Semantic interface projection changed')
    return step['done']
