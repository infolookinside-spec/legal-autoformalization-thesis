"""Minimal I/O alignment, independent review and target-local repair.
Bounded input-local and output-local DMN table evidence is visible from the first request with STTR. Only independently reviewed external meaning leaves the semantic stage. No benchmark data, mapping registry or source index is visible to these roles.
Corpus changes require a new mapping approval.
"""

import wire_protocol
import bounded_grounding as bg
import copy
import re
import input_domain_constraints as dc
import runtime, contracts.evidence as prior, reference_input_behavior as input_behavior
import reference_input_encoding as input_encoding
import reference_input_domain as input_domain
import reference_input_semantics as reconstruction
import reference_output_semantics as output_reconstruction

POLICY = {'version':'4.11','principle':'Interpret already supplied facts and named classifications; separate interface semantics from fact acquisition and normative consequences.', 'domain':'Preserve the immutable original-DMN reference domain and its structural value classes. STTR and law supply meaning only within that scope; neither expands or restricts it. Operational profiles describe only final-output sensitivity in the verified finite domain, conditioned on proven fixed inputs.', 'non_leakage':'Controlled public L2 exposure: input sensitivity, external encoding and independently reviewed reconstructed external meaning only. Semantic agents may privately inspect bounded input-local nonterminal or output-local terminal and immediate-producer tables from the initial request; only reviewed interface meaning is public. No reference decision logic, scenario-output associations, test vectors or output distributions in the exported contract.'}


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
