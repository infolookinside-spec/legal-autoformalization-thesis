"""Deterministic local evidence projection for Mapping refinement (not legal inference)."""
import copy, json
import reference_execution_semantics as execution_semantics

UNCLEAR={'UNRESOLVED','CONFLICTING','REFERENCE_DERIVED'}


def targets_for_request(q,reg,exp):
    """Explicit row IDs take precedence over a parent node anchor.
    A node-only question revisits its header and currently unclear rows, not all rows.
    Untargeted lookups are assessed in Assembly, never trigger broad remapping.
    """
    ns=set(q.get('affected_node_ids',[]));rs=set(q.get('affected_rule_ids',[]))
    headers=[];rows={}
    for n,ids in exp.items():
        explicit=[r for r in ids if r in rs]
        if n in ns:
            if not explicit or reg['nodes'].get(n,{}).get('status') in UNCLEAR:
                headers.append(n)
            if not explicit:
                explicit=[r for r in ids if reg['rules'].get(n,{}).get(r,{}).get('status') in UNCLEAR]
        if explicit:rows[n]=explicit
    return {'node_ids':headers,'rules':rows}


def request_variants(q):
    # Older records may lack per-question target metadata; retain their aggregate
    # associations without inventing a more precise provenance.
    return [{**v,'affected_node_ids':v.get('affected_node_ids',q.get('affected_node_ids',[])), 'affected_rule_ids':v.get('affected_rule_ids',q.get('affected_rule_ids',[]))} for v in q.get('request_variants',[]) or [q]]


def schedule(reg,exp):
    """Schedule successful lookup/target associations once. Persist the pending
    patch in the same checkpoint. Cached material can inform a newly associated row.
    Different questions may share one retrieved document; do not merge their scope.
    """
    seen=reg.setdefault('mapping_refinement_scheduled',{})
    todo={'node_ids':[],'rules':{}};new=[]
    for key,q in reg['requests'].items():
        if q.get('retrieval_status')!='RESOLVED' or not q.get('retrieved_ids'):continue
        returned=set(q['retrieved_ids']);old=seen.get(key,{})
        if set(old.get('retrieved_ids',[]))!=returned:old={}
        signatures=set(old.get('target_signatures',[]));headers=set(old.get('scheduled_node_ids',[]));rows=set(old.get('scheduled_rule_ids',[]));changed=key not in seen or not old
        for v in request_variants(q):
            sig=json.dumps([sorted(set(v.get('affected_node_ids',[]))),sorted(set(v.get('affected_rule_ids',[])))],separators=(',',':'))
            if sig in signatures:continue
            changed=True;signatures.add(sig);t=targets_for_request(v,reg,exp)
            for n in t['node_ids']:
                if n not in headers:
                    if n not in todo['node_ids']:todo['node_ids'].append(n)
                    headers.add(n)
            for n,rr in t['rules'].items():
                fresh=[r for r in rr if r not in rows]
                if fresh:todo['rules'][n]=list(dict.fromkeys(todo['rules'].get(n,[])+fresh));rows.update(fresh)
        if changed:
            seen[key]={'target_signatures':sorted(signatures),'scheduled_node_ids':sorted(headers),'scheduled_rule_ids':sorted(rows),'retrieved_ids':sorted(returned)};new.append(key)
    return todo,new


def local_view(view,target,context_node_ids=()):
    """Exact target table rows, read-only siblings, immediate dependency tables and
    immediate consumers' headers. Only inputs in this local graph are supplied.
    Full graph remains unchanged in the verified reference package.
    """
    ix=view['reference_index'];nodes={n['id']:n for n in ix['nodes']}
    editable=set(target['node_ids'])|set(target['rules'])
    upstream={d['id'] for k in editable for d in nodes[k]['dependencies'] if d['id'] in nodes}-editable
    downstream={k for k,n in nodes.items() if any(d['id'] in editable for d in n['dependencies'])}-editable-upstream
    full=editable|upstream|(set(context_node_ids)&set(nodes));shown=full|downstream
    chosen=[];input_ids=set();boundary=[]
    input_index={i['id']:i for i in ix['inputs']}
    for n in ix['nodes']:
        k=n['id']
        if k not in shown:continue
        if k in full:
            chosen.append(copy.deepcopy(n))
            input_ids.update(d['id'] for d in n['dependencies'] if d['id'] in input_index)
        else:
            chosen.append({k2:copy.deepcopy(v) for k2,v in n.items() if k2!='rules'})
    # Boundary stubs identify omitted graph endpoints, not inferred decision logic.
    boundary_ids={d['id'] for n in chosen for d in n['dependencies'] if d['id'] in nodes and d['id'] not in shown}
    for n in ix['nodes']:
        if n['id'] in boundary_ids:boundary.append({k:n[k] for k in ('id','name','type')})
    out={k:copy.deepcopy(view[k]) for k in ('model_id','provenance')}
    out['interface']={'inputs':[copy.deepcopy(i) for i in view['interface']['inputs'] if i['input_id'] in input_ids], 'output':copy.deepcopy(view['interface']['output'])}
    out['reference_index']={'inputs':[copy.deepcopy(i) for i in ix['inputs'] if i['id'] in input_ids], 'nodes':chosen,'terminal_ids':[k for k in ix['terminal_ids'] if k in shown]}
    if 'private_execution_semantics' in view:out['private_execution_semantics']=execution_semantics.restrict(view['private_execution_semantics'],out['reference_index'])
    out['local_context']={'editable_node_headers':list(target['node_ids']), 'editable_rules':copy.deepcopy(target['rules']), 'read_only_upstream_tables':[n['id'] for n in chosen if n['id'] in upstream], 'read_only_consumer_headers':[n['id'] for n in chosen if n['id'] in downstream], 'omitted_dependency_headers':boundary, 'omitted_input_headers':[copy.deepcopy(i) for i in ix['inputs'] if i['id'] not in input_ids and any(d['id']==i['id'] for n in chosen for d in n['dependencies'])], 'full_model_omitted':True}
    return out,full


def intersects(q,target,exp):
    ns=set(q.get('affected_node_ids',[]));qrs=set(q.get('affected_rule_ids',[]))
    if ns.intersection(target['node_ids']):return True
    for n,rr in target['rules'].items():
        if qrs.intersection(rr):return True
        if n in ns and not qrs.intersection(exp[n]):return True
    return False


def filter_feedback(feedback,target,visible,exp):
    ns=set(target['node_ids'])|set(target['rules']);rs={r for rr in target['rules'].values() for r in rr};allrules={r for rr in exp.values() for r in rr}
    out=[]
    for f in feedback:
        if not isinstance(f,dict):continue
        ids=set(f.get('ids',[]))|set(f.get('node_ids',[]))|set(f.get('rule_ids',[]));requested=set(f.get('source_ids',[]))
        if ids.intersection(set(exp)|allrules) and not ids.intersection(ns|rs):continue
        if requested and not requested.intersection(visible) and not ids.intersection(ns|rs):continue
        x=copy.deepcopy(f)
        for field in ('ids','source_ids','node_ids','rule_ids'):
            if field in x:x[field]=[k for k in x[field] if k in visible or k in ns or k in rs]
        if 'missing' in x and isinstance(x['missing'],dict):
            m=x['missing'];x['missing']={'node_ids':[n for n in m.get('node_ids',[]) if n in ns], 'rules':{n:[r for r in rr if r in rs] for n,rr in m.get('rules',{}).items() if n in ns}}
        out.append(x)
    return out


def build_payload(view,target,reg,sources,aliases,local_index,ext_index,feedback,existing,compact_sources,source_neighborhood,convert_refs,exp,reference_edges=()):
    model,full_nodes=local_view(view,target)
    # Use existing evidence for target table(s) and immediate prerequisite tables.
    evidence=set();context=[]
    for n in exp:
        if n not in full_nodes:continue
        record={'node_id':n,'status':reg['nodes'].get(n,{}).get('status'),'rule_mappings':[]}
        for r in exp[n]:
            old=reg['rules'].get(n,{}).get(r)
            if not old:continue
            if n not in (set(target['node_ids'])|set(target['rules'])) or n in target['node_ids'] or r in target['rules'].get(n,[]):
                evidence.update(e['source_id'] for e in old.get('evidence',[]))
            if r not in target['rules'].get(n,[]):record['rule_mappings'].append({k:copy.deepcopy(old[k]) for k in ('rule_id','status','evidence')})
        if record['rule_mappings']:context.append(record)
    requests=[]
    for q in reg['requests'].values():
        variants=[v for v in request_variants(q) if intersects(v,target,exp)]
        if q.get('retrieval_status')=='RESOLVED' and q.get('retrieved_ids') and variants:
            evidence.update(q['retrieved_ids'])
            # Keep the actual referring primary norm when a first-hop provision is returned,
            # even if the previous unresolved row did not cite any primary evidence.
            returned=set(q['retrieved_ids'])
            returned_roots=returned|{sources[k].get('article_id') for k in returned if k in sources}|{p for k in returned if k in sources for p in sources[k].get('parent_ids',[])}
            for edge in reference_edges:
                if edge.get('target_id') in returned_roots:
                    evidence.update(k for k in edge.get('effective_source_roots',[]) if k in sources)
            rec={k:copy.deepcopy(q[k]) for k in ('request_id','document','query','reason','source_ids','affected_node_ids','affected_rule_ids','retrieval_status','retrieved_ids','matched_ids','verification_status') if k in q}
            # Preserve the question for this target, not a later unrelated query for the same source.
            ns=set(target['node_ids'])|set(target['rules']);rs={r for rr in target['rules'].values() for r in rr}
            def local_question(v):
                return {**{k:v[k] for k in ('document','query','reason') if k in v},'affected_node_ids':[n for n in v.get('affected_node_ids',[]) if n in ns],'affected_rule_ids':[r for r in v.get('affected_rule_ids',[]) if r in rs]}
            rec['request_variants']=[local_question(v) for v in variants]
            rec.update({k:v for k,v in rec['request_variants'][0].items() if k in ('document','query','reason')});rec['affected_node_ids']=sorted({n for v in rec['request_variants'] for n in v['affected_node_ids']});rec['affected_rule_ids']=sorted({r for v in rec['request_variants'] for r in v['affected_rule_ids']})
            # Retrieval IDs are short aliases in the LLM view only.
            for k in ('retrieved_ids','matched_ids'):
                if k in rec:rec[k]=[aliases.get(s,s) for s in rec[k]]
            requests.append(rec)
    for f in feedback:
        if not isinstance(f,dict):continue
        # Source-only feedback for a multi-target retrieval is handled by the matched
        # request above; do not pull all other retrieved texts into each chunk.
        ids=set(f.get('ids',[]))|set(f.get('node_ids',[]))|set(f.get('rule_ids',[]))
        if ids.intersection(set(target['node_ids'])|set(target['rules'])|{r for rr in target['rules'].values() for r in rr}):
            evidence.update(s for s in f.get('source_ids',[])+f.get('ids',[]) if s in sources)
    reverse={v:k for k,v in aliases.items()}
    evidence.update(reverse[a] for i in model['interface']['inputs'] for a in i['source_ids'] if a in reverse)
    # Full norm family gives lead-ins, exceptions, and the reconstructible compact text.
    visible=set(source_neighborhood(evidence,sources))
    selected={k:v for k,v in sources.items() if k in visible}
    for node in context:
        for row in node['rule_mappings']:
            ev=row['evidence'];row['evidence']=[e for e in ev if e['source_id'] in visible]
            if len(ev)!=len(row['evidence']):row['other_evidence_omitted']=True
    records=compact_sources(selected,aliases)
    extra={'target':target,'existing_target_records':existing,'read_only_context_mappings':context,'feedback':filter_feedback(feedback,target,visible,exp),'known_requests':requests}
    return {'model':model,'source_records':records,'catalog_index':local_index,'external_index':ext_index,'_initial_source_ids':list(records),**convert_refs(extra,aliases)},selected
