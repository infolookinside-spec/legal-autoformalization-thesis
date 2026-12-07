"""Frozen v5 local normative layer. Never changes the joint state or its sources."""
from __future__ import annotations
import copy
import validation as validation
import source_view as source_view
import prompt_context as prompt_context
import runtime, legal_grounding, joint_grounding as j, normative_mapping as mapping
from dataclasses import replace

require=j.require
KINDS={'MISSING_PROVISION','UNNECESSARY_PROVISION','INCORRECT_PROVISION','ATTRIBUTION','CONTRADICTION','INTERFACE_DEFECT','MAPPING_DEFECT','OTHER'}


def selected(ctx,freeze):
    require(freeze['context_sha256']==ctx.binding_sha256,'Freeze/context mismatch')
    canon={s:ctx.canonical_sources[s] for s in freeze['official_source_targets']}
    require({s:runtime.digest(v) for s,v in canon.items()}==freeze['official_source_fingerprints'],'Frozen source content changed')
    return {ctx.source_aliases[s]:v for s,v in canon.items()}


def eligible(state):return {k for k,v in state['mappings'].items() if v['assessment']!='NON_NORMATIVE'}


def validate_authorizations(state, targets):
    require(isinstance(targets,(list,tuple,set,frozenset)) and all(isinstance(k,str) for k in targets)
            and len(targets)==len(set(targets)) and set(targets)<=eligible(state),'Invalid synthetic authorization targets')
    return set(targets)


def validate_items(ctx,visible,items,*,target_key=None,synthetic_allowed_targets=(),structural_only=False):
    require(isinstance(items,list),'Adaptations must be an array')
    mapping.validate_local_provisions(items,visible,set(visible),text_validator=lambda text:validation.public_text(text,ctx))
    require(structural_only or target_key in synthetic_allowed_targets or all(item['type']=='NORMATIVE_ADAPTATION' for item in items),
            'SYNTHETIC_NORM not authorized by Adaptation Reviewer for target '+str(target_key))
    return copy.deepcopy(items)


def validate_overlay(ctx,state,freeze,overlay,*,synthetic_allowed_targets=(),structural_only=False,adaptation_attempt=None):
    visible=selected(ctx,freeze);allowed=validate_authorizations(state,synthetic_allowed_targets)
    require(isinstance(overlay,dict) and set(overlay)<=eligible(state),'Invalid local-provision owners')
    for k,items in overlay.items():
        require(isinstance(items,list) and bool(items),'Noncanonical empty overlay entry')
        validate_items(ctx,visible,items,target_key=k,synthetic_allowed_targets=allowed,structural_only=structural_only)
    return True


def collect_patch(ctx,state,freeze,overlay,reply,assigned,*,synthetic_allowed_targets=(),adaptation_attempt=None):
    allowed=validate_authorizations(state,synthetic_allowed_targets)
    require(j.unique_strings(assigned) and assigned and set(assigned)<=eligible(state),'Adaptation assignment outside substantive mapping')
    require(j.keys_exact(reply,('model_id','local_provisions')) and reply['model_id']==state['model_id'] and isinstance(reply['local_provisions'],list),'Wrong adaptation envelope')
    visible=selected(ctx,freeze)
    def validate(k,row):
        require(j.keys_exact(row,('target_key','adaptations')),'Invalid local provision entry')
        return validate_items(ctx,visible,row['adaptations'],target_key=k,synthetic_allowed_targets=allowed)
    accepted,pending,errors=validation.collect_rows(reply['local_provisions'],assigned,validate,'local_provisions')
    trial=copy.deepcopy(overlay)
    for k,items in accepted.items():
        if items:trial[k]=items
        else:trial.pop(k,None)
    return trial,pending,errors


def apply_patch(ctx,state,freeze,overlay,reply,assigned,*,synthetic_allowed_targets=(),adaptation_attempt=None):
    trial,pending,errors=collect_patch(ctx,state,freeze,overlay,reply,assigned,synthetic_allowed_targets=synthetic_allowed_targets)
    require(not pending and not errors,'Invalid adaptation patch: '+str(errors))
    validate_overlay(ctx,state,freeze,trial,synthetic_allowed_targets=synthetic_allowed_targets)
    return trial


def authorization_updates(state,review,previous=()):
    """Only a validated reviewer issue may grant/revoke a single substantive owner.
    No automatic attempt-number fallback and no promotion of technical owners.
    The authorization concerns the effect described in the issue; material
    adequacy and absence of an anchored alternative remain review questions.
    """
    allowed=validate_authorizations(state,previous);updates={}
    for issue in review['issues']:
        if 'synthetic_allowed' not in issue:continue
        grant=issue['synthetic_allowed'];keys=issue['target_keys']
        require(type(grant) is bool and len(keys)==1 and keys[0] in eligible(state),'Synthetic authorization requires exactly one substantive mapping owner')
        require(j.text(issue.get('repair_hint')),'Synthetic authorization or revocation requires a reason in repair_hint')
        key=keys[0]
        if grant:
            require(issue['kind'] in ('MISSING_PROVISION','INCORRECT_PROVISION'),'Synthetic authorization requires a missing or incorrect material provision, not an immutable/technical defect')
        else:
            require(key in allowed,'Cannot revoke a synthetic authorization that was not granted')
        require(key not in updates or updates[key]==grant,'Conflicting synthetic authorization decisions for target '+key)
        updates[key]=grant
    return sorted((allowed|{k for k,v in updates.items() if v})-{k for k,v in updates.items() if not v})


def validate_review(ctx,state,freeze,overlay,reply,*,synthetic_allowed_targets=()):
    allowed=validate_authorizations(state,synthetic_allowed_targets)
    validate_overlay(ctx,state,freeze,overlay,synthetic_allowed_targets=allowed);visible=selected(ctx,freeze)
    require(j.keys_exact(reply,('verdict','issues','summary','notes')),'Wrong adaptation review envelope')
    require(reply['verdict'] in ('PASS','REVISE') and isinstance(reply['issues'],list) and (reply['verdict']=='PASS')==(not reply['issues']),'Adaptation review verdict/issues mismatch')
    require(j.text(reply['summary']) and isinstance(reply['notes'],list) and all(j.text(n) for n in reply['notes']),'Invalid adaptation review summary/notes')
    for issue in reply['issues']:
        required={'target_keys','source_ids','kind','description'};optional={'repair_hint','synthetic_allowed'}
        require(isinstance(issue,dict) and required<=set(issue)<=required|optional,'Malformed adaptation issue')
        require(j.unique_strings(issue['target_keys']) and issue['target_keys'] and set(issue['target_keys'])<=set(ctx.targets),'Adaptation issue outside targets')
        require(j.unique_strings(issue['source_ids']) and set(issue['source_ids'])<=set(visible),'Adaptation review cites unfrozen source')
        require(issue['kind'] in KINDS and j.text(issue['description']) and ('repair_hint' not in issue or j.text(issue['repair_hint'])),'Invalid adaptation issue fields')
    next_allowed=authorization_updates(state,reply,allowed)
    return {'freeze_sha256':runtime.digest(freeze),'overlay_sha256':runtime.digest(overlay),'synthetic_allowed_targets':sorted(allowed),'next_synthetic_allowed_targets':next_allowed,'review':copy.deepcopy(reply)}


def _condition_inputs(condition):
    """Dependencies from the executable predicate, never names or law guesses."""
    if not isinstance(condition,list) or not condition:return set()
    if condition[0]=='test':return {condition[1]}
    if condition[0] in ('and','or','not'):
        return set().union(*(_condition_inputs(x) for x in condition[1:]))
    return set()


def repair_targets(ctx,state,review):
    """Route residual I/O or technical findings to nearest substantive owners.
    No edits to frozen I/O or mapping, no promotion of NON_NORMATIVE. A
    genuinely unrepairable finding remains open for the independent reviewer.
    """
    allowed=eligible(state);result=set();nodes={n['id']:n for n in ctx.graph['nodes']}
    consumers={}
    for node in nodes.values():
        for rule in node['rules']:
            for variable in _condition_inputs(rule['condition']):
                consumers.setdefault(variable,[]).append((node['id'],rule['target_key']))
    def owners(start,own_node=False):
        frontier={start};seen=set();found=set()
        if own_node and start in nodes:
            node=nodes[start];found={r['target_key'] for r in node['rules']} & allowed
            if node.get('target_key') in allowed:found.add(node['target_key'])
            if found:return found
            # A purely technical terminal may have no downstream consumer.
            # Walk toward its actual producers until substantive owners exist.
            upstream={start};visited=set()
            while upstream:
                following=set()
                for nid in sorted(upstream-visited):
                    visited.add(nid)
                    for rule in nodes[nid]['rules']:
                        for dep in sorted(_condition_inputs(rule['condition']) & set(nodes)):
                            producer=nodes[dep]
                            keys={r['target_key'] for r in producer['rules']} & allowed
                            if producer.get('target_key') in allowed:keys.add(producer['target_key'])
                            if keys:found.update(keys)
                            elif dep not in visited:following.add(dep)
                upstream=following
            return found
        while frontier:
            following=set()
            for variable in sorted(frontier-seen):
                seen.add(variable)
                for node_id,key in consumers.get(variable,[]):
                    node_key=nodes[node_id].get('target_key')
                    if key in allowed:found.add(key)
                    elif node_key in allowed:found.add(node_key)
                    elif node_id not in seen:following.add(node_id)
            frontier=following
        return found
    for issue in review['issues']:
        keys=set(issue['target_keys']);direct=keys&allowed;result.update(direct)
        # A reviewer may name only the affected I/O. Use actual graph paths
        # to select responsible normative candidates, never to alter meaning.
        for key in sorted(keys-allowed):
            t=ctx.targets[key]
            result.update(owners(t['graph_id'],own_node=t['level']=='OUTPUT' or t['graph_id']==ctx.graph['terminal']))
    return sorted(result)


def request_body(ctx,state,freeze,overlay,*,role,assigned=None,feedback=(),review_history=(),review_index=0,model,reviewer_model=None,cache_mode='explicit',adaptation_attempt=1,max_adaptation_attempts=5,synthetic_allowed_targets=()):
    require(role in ('solver','review'),'Invalid adaptation role')
    require(type(max_adaptation_attempts) is int and 1<=adaptation_attempt<=max_adaptation_attempts<=5,'Invalid adaptation attempt budget')
    validate_overlay(ctx,state,freeze,overlay,synthetic_allowed_targets=synthetic_allowed_targets,structural_only=(role=='solver'))
    visible=selected(ctx,freeze)
    if role=='solver':require(j.unique_strings(assigned) and assigned and set(assigned)<=eligible(state),'Wrong assigned adaptation targets')
    else:require(assigned is None,'Adaptation review must cover all targets')
    records={s:ctx.canonical_sources[s] for s in freeze['official_source_targets']}
    interface=copy.deepcopy(freeze['interface_contract']);prompt_context.neutral_output_contract(interface['output'])
    stable={'model_id':state['model_id'],'model':ctx.graph,'frozen_interface':interface,'sttr_evidence':prompt_context.adaptation_sttr(ctx.prompt_evidence),'source_records':source_view.compact_sources(records,ctx.source_aliases),'frozen_mapping':list(state['mappings'].values()),'targets':list(ctx.targets.values()),'initial_adaptation_candidates':freeze['adaptation_targets'],'joint_review_verdict':freeze['joint_review_verdict'],'joint_exit_reason':freeze['joint_exit_reason'],'outstanding_joint_issues':freeze['outstanding_joint_issues'],'unresolved_io_issues':freeze['unresolved_io_issues']}
    dynamic={'assigned_target_keys':list(ctx.targets) if role=='review' else assigned,'local_provisions':overlay,'feedback':list(feedback),'adaptation_attempt':adaptation_attempt,'max_adaptation_attempts':max_adaptation_attempts,'synthetic_allowed_targets':sorted(validate_authorizations(state,synthetic_allowed_targets))}
    if role=='review':dynamic['previous_adaptation_reviews']=copy.deepcopy(list(review_history))
    def block(txt,mark=False):
        x={'type':'input_text','text':txt}
        if mark and cache_mode=='explicit':x['prompt_cache_breakpoint']={'mode':'explicit'}
        return x
    effort='high' if role=='review' and review_index==0 else 'medium'
    body={'model':(reviewer_model or model) if role=='review' else model,'input':[{'role':'developer','content':[block((ctx.root/'prompts/v50_adaptation_common.txt').read_text()),block('Stable frozen evidence (JSON):\n'+runtime.canonical(source_view.disclose(stable)),True),block((ctx.root/f'prompts/v50_adaptation_{role}.txt').read_text())]},{'role':'user','content':[block('Current task evidence (JSON):\n'+runtime.canonical(source_view.disclose(dynamic)))]}],'text':{'format':{'type':'json_object'}},'reasoning':{'effort':effort},'store':False,'service_tier':'default'}
    if cache_mode=='explicit':body['prompt_cache_options']={'mode':'explicit','ttl':'30m'}
    return body


def public_projection(ctx,state,freeze,overlay,*,synthetic_allowed_targets=()):
    """Reuse established public schema, retaining target provenance privately."""
    validate_overlay(ctx,state,freeze,overlay,synthetic_allowed_targets=synthetic_allowed_targets)
    reverse={v:k for k,v in ctx.source_aliases.items()}; canon=ctx.canonical_targets
    records={canon[k]:legal_grounding.convert_refs({**v,'target_key':canon[k]},reverse) for k,v in state['mappings'].items()}
    local={canon[k]:legal_grounding.convert_refs(v,reverse) for k,v in overlay.items()}
    reg={'model_id':state['model_id'],'targets':{canon[k]:v for k,v in ctx.targets.items() if k in state['mappings']},'records':records,'legal_freeze':{'records':records},'local_provisions':local}
    return mapping.adaptation_projection(reg,freeze['legal_corpus'],ctx.canonical_sources)
