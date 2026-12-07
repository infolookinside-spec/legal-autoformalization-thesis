"""Model vocabulary extraction, not proof of behavioral equivalence or closed domains."""
import json,re
from contract_v32 import output_contract
STRING=r'"(?:[^"\\]|\\.)*"'
POLICY={'version':'3.3','primary':'Model semantic categories; use concrete representatives for residual categories.','null':'Separate unless independently admitted; do not infer null handling from reference rules.','sttr':'Audit only; do not extend model vocabulary using STTR options.','limitations':'Observed literals are not declared allowed values or proven equivalence classes. Substring tests may distinguish compound strings.'}

def analyze(pkg,i):
    name=i['name']; typ=i['type_ref'].split(':')[-1]; expressions=[]; declarations=[]
    for n in pkg['audit_only']['reference_model']['index']['nodes']:
        for j,c in enumerate(n['columns']):
            if c['expression']==name:
                expressions.extend(r['when'][j] for r in n['rules']);
                if c.get('input_values'):declarations.append(c['input_values'])
    literals=set(); unknown=[]; contains=False
    for expr in expressions:
        if expr in ('-','null','not(null)','true','false'):continue
        if typ!='string':unknown.append(expr);continue
        try:
            tokens=re.findall(STRING,expr); stripped=re.sub(STRING,'S',expr)
            if re.fullmatch(r'\s*(?:S(?:\s*,\s*S)*|not\s*\(\s*(?:null|S)(?:\s*,\s*(?:null|S))*\s*\))\s*',stripped):pass
            elif 'contains' in stripped and re.fullmatch(r'(?:\s|if|then|else|false|true|not|contains|and|or|null|S|[?=(),])+',stripped):contains=True
            else:unknown.append(expr);continue
            literals.update(json.loads(t) for t in tokens)
        except (ValueError,TypeError):unknown.append(expr)
    if declarations or i.get('declared_domain') is not None:unknown.append('UNPARSED_DECLARATION')
    if not expressions:unknown.append('NO_DIRECT_COLUMN')
    if typ=='boolean':domain={'kind':'BOOLEAN','values':[False,True]}
    elif typ=='string':domain={'kind':'STRING_SUBSTRING_VOCABULARY' if contains else 'OPEN_CATEGORICAL' if literals else 'TYPED_STRING','explicit_values':sorted(literals),'residual_category':'OTHER' if literals and not contains else None}
    else:domain={'kind':'TYPED_'+typ.upper()}
    domain.update(nullable='UNSPECIFIED',extraction_status='REVIEW_REQUIRED' if unknown else 'OBSERVED_VOCABULARY',provenance='REFERENCE_INPUT_COLUMN_VOCABULARY_NOT_BEHAVIORAL_PARTITION')
    opts=sorted({o['text'] for r in i['rules'] for o in r.get('options',[]) if isinstance(o.get('text'),str)})
    report={'name':name,'type_ref':i['type_ref'],'model_domain':domain,'sttr_options':opts,'sttr_only_values':sorted(set(opts)-literals) if typ=='string' and opts else [],'model_only_values':sorted(literals-set(opts)) if typ=='string' and opts else [],'sttr_types':sorted({r['administrative_type'] for r in i['rules'] if r.get('administrative_type')}),'sttr_selection_types':sorted({r['selection_type'] for r in i['rules'] if r.get('selection_type')}),'sttr_present':bool(i['rules']),'direct_predicate_count':len(expressions),'unparsed_predicates':sorted(set(unknown)),'frontend_compensation':'UNVERIFIED'}
    if typ=='string' and opts:
        report['comparison_basis']='LITERAL_LABELS_NOT_CONFIRMED_ENCODING'
        report['comparison_status']='STTR_ONLY_LITERALS' if report['sttr_only_values'] and not report['model_only_values'] else 'MODEL_ONLY_LITERALS' if report['model_only_values'] and not report['sttr_only_values'] else 'BIDIRECTIONAL_LITERAL_DIFFERENCE' if report['sttr_only_values'] and report['model_only_values'] else 'LITERALS_MATCH'
    else:report['comparison_status']='NO_COMPARABLE_ENUMERATION'
    # The source itself may document a manual change of activity. This is not proof
    # of executed frontend routing, which remains explicitly unverified.
    def walk(n):
        if isinstance(n,dict):
            t=n.get('text')
            if isinstance(t,str) and re.search(r'andere werkzaamheid kiezen|kies de passende werkzaamheid|ga dan terug naar stap',t,re.I):yield t
            for v in n.values():yield from walk(v)
        elif isinstance(n,list):
            for v in n:yield from walk(v)
    report['documented_navigation_guidance']=[{'sttr_rule_id':r['rule_id'],'text':t} for r in i['rules'] for t in dict.fromkeys(walk(r.get('metadata',{})))]
    return domain,report

def discrepancy(pkg):
    return {'model_id':pkg['model_id'],'inputs':[analyze(pkg,i)[1] for i in pkg['interface_source_metadata']['inputs']]}

def interface(pkg,d):
    mapped={i['name']:i for i in d['io_specification']['inputs']}
    inputs=[]
    for i in pkg['interface_source_metadata']['inputs']:
        a=mapped[i['name']]; inputs.append({'name':i['name'],'type_ref':i['type_ref'],'definition':a['definition'],'domain':analyze(pkg,i)[0]})
    return {'model_id':pkg['model_id'],'inputs':inputs,'output':{**pkg['interface_source_metadata']['output'],'external_contract':output_contract(pkg)},'policy':POLICY}
