"""Deterministic finite input-domain extraction from a converted Graus DMN model.

The original lexical rules are preserved. Non-Boolean domains are finite test
representatives, not exhaustive legal domains. Explicit fixed Vaste Waarde
inputs are identified here; additional STTR restrictions are applied separately.
"""
import collections
import datetime
import hashlib
import json
import re

QUOTE = re.compile(r'"(?:\\.|[^"\\])*"')

NUM_TEST = re.compile(r'(?<![\w.])(?:<=|>=|!=|<|>|=)\s*(-?\d+(?:\.\d+)?)')

DATE_LITERAL = re.compile(r'\bdate\s*\(\s*"(\d{4}-\d{2}-\d{2})"\s*\)',re.I)

NULL_TOKEN = re.compile(r'(?<![\w])null(?![\w])', re.I)

def explicitly_tests_null(feel):
    """Conservative lexical detection in an *input* FEEL unary test.

    Ignores quoted strings (including the literal "null"). Recognizes
    null, not(null), not(null, "x"), ? = null, and if ? = null ... .
    This identifies an explicit null mention, not a proof of admissible domain.
    """
    return bool(NULL_TOKEN.search(unquoted(feel)))

def dump(obj):return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':'))

def uniq(items):
    seen=set();out=[]
    for item in items:
        key=dump(item)
        if key not in seen:seen.add(key);out.append(item)
    return out

def unquoted(text):return QUOTE.sub(' ',text)

def extract_quoted(text):
    out=[]
    for match in QUOTE.finditer(text):
        try:out.append(json.loads(match.group()))
        except ValueError:pass
    return out

def analyze_input(name,typ,conditions,dependent_conditions,include_other, null_policy="explicit"):
    kind=typ.split(':')[-1].lower()
    evidence=uniq(conditions)
    tests=[c['test'] for c in evidence]
    vals=[]; warnings=[]
    if kind=='boolean':vals=[False,True]
    elif kind=='string':
        for t in tests:
            vals+=extract_quoted(t)
        # A string containing a literal and a string different from all literals can
        # behave differently under FEEL contains(), hence explicit OTHER representative.
        if include_other:
            other='__GRAUS_OTHER__'
            if any(other in str(v) or str(v) in other for v in vals if v):
                other='\uE000'
                while any(other in str(v) or str(v) in other for v in vals if v):other+='\uE001'
            vals.append(other)
        if not vals: vals=['__GRAUS_UNSPECIFIED_STRING__'];warnings.append('NO_STRING_LITERALS: representative is not a proven domain member')
    elif kind=='number':
        thresholds=[]
        for t in tests:
            for match in NUM_TEST.finditer(unquoted(t)):
                v=float(match.group(1));thresholds.append(int(v) if v.is_integer() else v)
        for x in sorted(set(thresholds)):
            # Fractional boundary values are tested on both sides; no assumption of integer domain.
            step=1 if isinstance(x,int) else 0.01
            vals.extend([x-step,x,x+step])
        if not thresholds:
            vals=[0,1];warnings.append('NO_NUMERIC_BOUNDARY: only not-null/probe representatives')
    elif kind=='date':
        dates=[]
        for t in tests:
            for value in DATE_LITERAL.findall(t):
                try:dates.append(datetime.date.fromisoformat(value))
                except ValueError:warnings.append('INVALID_DATE_LITERAL: '+value)
        for dt in sorted(set(dates)):
            vals.extend([(dt-datetime.timedelta(days=1)).isoformat(),dt.isoformat(),(dt+datetime.timedelta(days=1)).isoformat()])
        if not dates:
            vals=['2026-01-15','2026-07-15'];warnings.append('NO_DATE_BOUNDARY: representative dates only')
        warnings.append('DATE_SERIALIZATION: Java runner must convert ISO JSON string to FEEL date before validation')
    else:
        vals=[];warnings.append('UNSUPPORTED_TYPE: '+kind)
    vals=uniq(vals)
    explicit_null=[c for c in evidence if explicitly_tests_null(c['test'])]
    # Indirect expressions can be ambiguous: include null conservatively if
    # an input-expression mentioning this variable also mentions null.
    indirect_null=[c for c in uniq(dependent_conditions)
                   if explicitly_tests_null(c['input_expression']) or explicitly_tests_null(c['test'])]
    if null_policy not in ('explicit','all'):
        raise ValueError('Unknown null policy: '+null_policy)
    include_null = null_policy=='all' or bool(explicit_null or indirect_null)
    vals=[v for v in vals if v is not None]+([None] if include_null else [])
    if indirect_null:
        warnings.append('INDIRECT_NULL_REFERENCE_REVIEW: null may refer to a different subexpression')
    if dependent_conditions:
        warnings.append('INDIRECT_OR_COMPOSITE_EXPRESSIONS_REQUIRE_REVIEW')
    return {'name':name,'type':kind,'type_ref':typ,'conditions':evidence,
            'indirect_conditions':uniq(dependent_conditions),'test_values':vals,
            'non_null_values':sum(v is not None for v in vals),'warnings':warnings,
            'null_policy':null_policy,'null_included':include_null,
            'explicit_null_conditions':explicit_null,
            'indirect_null_conditions':indirect_null,
            'domain_claim':'finite test representatives only (not necessarily complete)',
            'completeness':'complete_boolean_non_null' if kind=='boolean' else 'representative_not_exhaustive'}

def inventory(name,xml,model,include_other=True,null_policy="explicit"):
    ins=model['external_variables'];byname={v['id']:v for v in ins}
    conditions=collections.defaultdict(list); indirect=collections.defaultdict(list)
    for node in model['nodes']:
        for col in node['inputs']:
            for ri,rule in enumerate(node['logic'],1):
                t=rule['when'][col]['feel']
                info={'decision':node['id'],'rule_id':rule.get('rule_id'), 'rule_index':ri,
                      'input_expression':col,'test':t}
                if col in byname:
                    conditions[col].append(info)
                else:
                    # Reports mentions in compound expressions, but does not falsely
                    # turn an indirect predicate into a unary input predicate.
                    stripped=unquoted(col)
                    for v in byname:
                        if v in stripped:indirect[v].append(info)
    outputs=[]
    for v in ins:
        typ=v.get('type','string')
        outputs.append(analyze_input(v['id'],typ,conditions[v['id']],indirect[v['id']],include_other,null_policy))
    return {'model':name,'source_sha256':hashlib.sha256(xml).hexdigest(),
            'inputs':outputs,'input_count':len(outputs),'decision_count':len(model['nodes']),
            'top_node':model.get('top_node'),'conversion_warnings':model.get('conversion_warnings',[])}

def model_fixed(inputs):
    fixed={}
    for inp in inputs:
        s=inp['name'].casefold().strip()
        if s.startswith('vaste waarde'):
            if s.endswith('true'):fixed[inp['name']]=True
            elif s.endswith('false'):fixed[inp['name']]=False
            else:raise ValueError('Unresolved fixed input: '+inp['name'])
    return fixed
