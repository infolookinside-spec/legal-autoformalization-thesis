"""Structural-only validation for the v5 joint registry.

The legacy semantic validator is intentionally not used by this runtime.  A
reference to disclosed evidence is checkable here; its semantic sufficiency,
legal applicability, and any material residual uncertainty are review questions.
"""
from __future__ import annotations
from collections import Counter
import copy
import re
import runtime
import semantic_alignment as semantics
import reference_input_semantics as input_semantics
import reference_output_semantics as output_semantics
import wire_protocol

VALIDATION_ERRORS=(ValueError,TypeError,KeyError,IndexError,AttributeError)


def require(ok,message):
    if not ok:raise ValueError(message)


def nonempty(x):return isinstance(x,str) and bool(x.strip())


def public_text(text,ctx):
    """Explicit private artifacts only; never infer meaning from prose/syntax."""
    require(isinstance(text,str),'Public text must be a string')
    require(not re.search(r'__GRAUS_OTHER__|<\s*/?\s*(?:decisionTable|inputEntry|outputEntry)\b|\b(?:DMN|FEEL|benchmark|decision table|truth table|test vectors?)\b|\b(?:INPUT_SEMANTICS_|OUTPUT_SEMANTICS_|INPUT_ENCODING_|INPUT_BEHAVIOR_|STTR_TEXT_)\w+',text,re.I),'Private reference artifact in public text')
    require(not re.search(r'\b(?:RULE|NODE|INPUT):[^\s]+',text),'Private reference key in public text')
    aliases=set(ctx.semantic_pkg.get(wire_protocol.FIELD,{}).values())|set(ctx.source_aliases.values())
    words=set(re.findall(r'\b[A-Za-z]+\d{3,}\b',text))
    require(not (aliases&words),'Private reference alias in public text')
    original=ctx.original_pkg['audit_only']['reference_model']['index']
    ids={v for n in original['nodes'] for v in [n['id'],*(r['id'] for r in n['rules'])] if len(v)>5}
    require(not any(v in text for v in ids),'Internal reference identifier in public text')
    return True


def io_record(row,base,ctx):
    fields={'target_key','definition','semantic_constraints','value_definitions','evidence_refs','unresolved_issues'}
    require(isinstance(row,dict) and set(row)==fields,'Malformed sparse alignment record')
    require(row['target_key']==base['target_key'],'Alignment target changed')
    is_output=base['target_key']=='OUTPUT'
    allowed=semantics.legal_ids(ctx.evidence)|semantics.links(base)|{x for x in (
        base.get('behavior_evidence_id'),base.get('encoding_evidence_id'),
        base.get(output_semantics.ID_FIELD if is_output else input_semantics.ID_FIELD)) if x}
    categories={runtime.canonical(g['category']) for g in base['groups']}
    def assess(v,field,value=False):
        try:public_text(v['definition'],ctx)
        except VALIDATION_ERRORS as e:raise ValueError(f'{field}.definition: {e}') from e
        rs=v['evidence_refs']
        require(isinstance(rs,list) and all(isinstance(x,str) for x in rs),f'{field}.evidence_refs: expected string array')
        require(len(rs)==len(set(rs)),f'{field}.evidence_refs: duplicate identifiers')
        require(set(rs)<=allowed,f'{field}.evidence_refs: unknown/out-of-scope IDs {sorted(set(rs)-allowed)}')
        more=v.get('semantic_constraints',[])
        require(isinstance(more,list) and all(nonempty(x) for x in more),f'{field}.semantic_constraints: invalid string array')
        for i,x in enumerate(more):
            try:public_text(x,ctx)
            except VALIDATION_ERRORS as e:raise ValueError(f'{field}.semantic_constraints[{i}]: {e}') from e
        has=bool(v['definition'].strip() or more)
        require(not has or bool(rs),f'{field}: nonempty clarification needs at least one disclosed evidence reference')
        if value:require(has,f'{field}: sparse category requires a nonempty clarification')
    assess(row,'record')
    gs=row['value_definitions'];require(isinstance(gs,list),'value_definitions: expected array');seen=set()
    for i,g in enumerate(gs):
        path=f'value_definitions[{i}]'
        require(isinstance(g,dict) and set(g)=={'category','definition','evidence_refs'},f'{path}: malformed category record')
        key=runtime.canonical(g['category']);require(key in categories,f'{path}.category: outside domain: {key}')
        require(key not in seen,f'{path}.category: duplicate definition: {key}');seen.add(key)
        assess(g,path,True)
    unresolved=row['unresolved_issues'];require(isinstance(unresolved,list),'unresolved_issues: expected array')
    for i,q in enumerate(unresolved):
        require(isinstance(q,dict) and set(q) in ({'description'},{'category','description'}) and nonempty(q['description']),f'unresolved_issues[{i}]: malformed issue')
        if 'category' in q:
            key=runtime.canonical(q['category']);require(key in categories,f'unresolved_issues[{i}].category: outside domain: {key}')
        # A partial definition and a remaining uncertainty are compatible.
    require(len({runtime.canonical(q) for q in unresolved})==len(unresolved),'Duplicate unresolved issue')
    return copy.deepcopy(row)


def collect_rows(rows,assigned,validator,field):
    """Validate requested rows individually; never accept either duplicate.

    Return valid rows, still-pending assigned keys, and deterministic diagnostics.
    Unknown/readonly rows are ignored, never committed. Missing/invalid replacements
    remain pending even when an older valid value exists in the state.
    """
    allowed=set(assigned);accepted={};errors=[]
    require(isinstance(rows,list),f'{field}: expected array')
    counts=Counter(r['target_key'] for r in rows if isinstance(r,dict) and isinstance(r.get('target_key'),str))
    for i,row in enumerate(rows):
        k=row.get('target_key') if isinstance(row,dict) else None
        if not isinstance(k,str) or k not in allowed:
            errors.append({'target_keys':[],'field':f'{field}[{i}]','description':'Ignored malformed, unknown or unassigned target','returned_target_key':k})
            continue
        if counts[k]!=1:
            if not any(k in e['target_keys'] for e in errors):errors.append({'target_keys':[k],'field':field,'description':'Duplicate target; no duplicate row accepted'})
            continue
        try:accepted[k]=validator(k,row)
        except VALIDATION_ERRORS as e:errors.append({'target_keys':[k],'field':field,'description':str(e)})
    for k in assigned:
        if k not in counts:errors.append({'target_keys':[k],'field':field,'description':'Missing assigned target'})
    return accepted,[k for k in assigned if k not in accepted],errors
