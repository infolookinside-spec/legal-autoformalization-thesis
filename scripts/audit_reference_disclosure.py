#!/usr/bin/env python3
"""Deterministic direct-disclosure screen; run outside formalization context."""
import argparse, collections, hashlib, json, pathlib, re, shutil, tempfile, xml.etree.ElementTree as ET

NAMES = {'legal_corpus.json','interface_contract.json','reference_adaptations.json'}
ID = re.compile(r'(?<!\w)(?:[NIR]\d{3}|_\d{4,}(?:_BizRule)?|(?:Decision|InputData|DecisionRule|DecisionTable)_[A-Za-z0-9]+)(?!\w)',re.I)
CODE = re.compile(r'<(?:\w+:)?(?:definitions|decisionTable|decisionRule|inputEntry|outputEntry|informationRequirement|literalExpression)\b|\b(?:hit[_ ]polic(?:y|ies)|case_id|test_vectors?|gold_outputs?|truth table|decision table|decision graph|rule ID|node ID)\b|```|\b(?:contains|not|date)\s*\(|\bif\s+[^\n]{1,250}\s+then\s+[^\n]{1,250}\s+else\b|\.jsonl(?:\.gz)?\b|\.dmn\b|\.i32\b|\.npy\b|dataset/private|compression_v5',re.I)
# Additional markers from the existing RGSA public-text guard, plus explicit
# evaluation/private-data indicators. Metadata references are not payloads.
PRIVATE = re.compile(r'__GRAUS_OTHER__|\b(?:INPUT_SEMANTICS_|OUTPUT_SEMANTICS_|INPUT_ENCODING_|INPUT_BEHAVIOR_|STTR_TEXT_)\w+|\b(?:RULE|NODE|INPUT):[^\s]+|\b(?:DMN|FEEL|Drools|benchmark|test vector|test scenario|reference model|reference decision|terminal table|direct producer|downstream node|upstream node|waarheidstabel|beslistabel|beslisregel|referentiemodel|scenario-output associations|output distributions|reviewer records|local_table_evidence|rule_lineage)\b|["\'](?:nodes|edges|rules|hit_policy|test_vectors|case_id|gold_output|expected_output|decision_results)["\']\s*:|\bif\b[^.\n]{0,300}\bthen\b',re.I)
# This explicit denylist is separate from the observed, reviewed schema baseline.
LEGAL_MARKUP_TAGS = {'p', 'font', 'b', 'sup', 'sub'} | {'{https://standaarden.overheid.nl/stop/imop/tekst/}'+t for t in ('Al','Li','LiNummer','Inhoud','Lid','LidNummer','sup','sub','Lijst','IntRef','Artikel','Kop','Label','Nummer','Opschrift')}
FORBIDDEN_KEYS = {'nodes','edges','rules','rule_lineage','hit_policy','terminal','top_node','input_columns','output_columns','test_vectors','case_id','scenarios','gold_outputs','expected_output','expected_outputs','output_distribution','output_distributions','decision_results','local_table_evidence','local_label_hints','private_mapping','mapping_records','reviewer_records','target_key','graph_id','evidence_refs','rule_id','node_id','counterexample_id'}

POLICY_METADATA = {
    '/policy/domain': 'Preserve the immutable original-DMN reference domain and its structural value classes. STTR and law supply meaning only within that scope; neither expands or restricts it. Operational profiles describe only final-output sensitivity in the verified finite domain, conditioned on proven fixed inputs.',
    '/policy/non_leakage': 'Controlled public L2 exposure: input sensitivity, external encoding and independently reviewed reconstructed external meaning only. Private semantic evidence consists of the verified compressed graph and compact original local label/encoding hints. No reference decision logic, scenario-output associations, test vectors or output distributions in the exported contract.',
}

def sha(b): return hashlib.sha256(b).hexdigest()
def walk(x,p=(),q=()):
    yield '/'+ '/'.join(p) if p else '', '/'+ '/'.join(q) if q else '', x
    if isinstance(x,dict):
        for k,v in x.items(): yield from walk(v,p+(k,),q+(k,))
    elif isinstance(x,list):
        for i,v in enumerate(x): yield from walk(v,p+(str(i),),q+('*',))
def unique(pairs):
    d={}
    for k,v in pairs:
        if k in d: raise ValueError('Duplicate JSON key '+k)
        d[k]=v
    return d
def load(p): return json.loads(p.read_text(encoding='utf-8'),object_pairs_hook=unique)
def run(root,baseline):
    dataset=root/'dataset'; models=dataset/'formalization_inputs/models'; ref=dataset/'private/benchmark/converted_models'; xml=root/'sources/graus/reference_models'; graphs=root/'rgsa/compression_v5/graphs'
    manifest={line.split('  ',1)[1]:line.split('  ',1)[0] for line in (dataset/'SHA256SUMS').read_text().splitlines() if line.strip()}
    issues=[]; candidates=[]; files=[]; counts=collections.Counter(); schema=collections.defaultdict(lambda:collections.defaultdict(set)); all_names=set(); all_ids=set(); nstrings=0; metadata_markers=collections.Counter(); schema_visits=0; reference_files=[]; baseline_hashes={f['file']:f['sha256'] for f in baseline.get('files',[])}
    dirs=sorted(models.iterdir())
    if len(dirs)!=81 or not all(d.is_dir() and not d.is_symlink() for d in dirs):raise ValueError('Expected exactly 81 real model directories')
    expected={p for p in manifest if p.startswith('formalization_inputs/models/')}
    if len(expected)!=243:raise ValueError('Expected 243 manifest model files')
    for d in dirs:
        if {p.name for p in d.iterdir()}!=NAMES or not all(p.is_file() and not p.is_symlink() for p in d.iterdir()):raise ValueError(f'Unexpected file inventory: {d.name}')
        g=load(ref/(d.name+'.json')); cg=load(graphs/(d.name+'.json'))
        for p in (ref/(d.name+'.json'),graphs/(d.name+'.json'),xml/(d.name+'.xml')):
            reference_files.append({'file':p.relative_to(root).as_posix(),'sha256':sha(p.read_bytes())})
        internal={n['id'] for n in g['nodes']}-{g['top_node']}-{v['id'] for v in g['external_variables']}; all_names.update(internal)
        ids={e.attrib['id'] for e in ET.fromstring((xml/(d.name+'.xml')).read_text(encoding='utf-8-sig').replace('${oin}','oin')).iter() if 'id' in e.attrib}; ids.update(n['id'] for n in cg['nodes']); ids.update(r['id'] for n in cg['nodes'] for r in n.get('rules',[])); ids={s for s in ids if len(s)>=6 and re.search(r'\d',s)};all_ids.update(ids)
        namepat=[(n,re.compile(r'(?<!\w)'+re.escape(n)+r'(?!\w)',re.I)) for n in sorted(internal) if n]
        # Original opaque identifiers and compressed IDs, excluding generic short names.
        idpat=re.compile(r'(?<!\w)(?:'+'|'.join(re.escape(s) for s in sorted(ids,key=lambda x:(-len(x),x)))+r')(?!\w)') if ids else None
        for f in sorted(d.iterdir()):
            rel=f.relative_to(dataset).as_posix(); digest=sha(f.read_bytes()); x=load(f); counts[f.name]+=1
            if x['model_id']!=d.name:issues.append([rel,'model_identity_mismatch'])
            if manifest.get(rel)!=digest: issues.append([rel,'hash_mismatch'])
            if baseline_hashes and baseline_hashes.get(rel)!=digest: issues.append([rel,'reviewed_snapshot_hash_mismatch'])
            files.append({'file':rel,'sha256':digest})
            if f.name=='legal_corpus.json': counts['provisions']+=len(x['provisions'])
            elif f.name=='interface_contract.json':
                counts['inputs']+=len(x['inputs']);counts['outputs']+=1
                public_names=[i['name'] for i in x['inputs']]; expected_names=[i['name'] for i in cg['inputs']]
                if sorted(public_names)!=sorted(expected_names) or x['output']['name']!=g['top_node']:issues.append([rel,'external_interface_mismatch'])
                else:counts['external_interface_match']+=1
                counts['presence_only']+=sum(i['operational_semantics']['classification']=='PRESENCE_ONLY_STATICALLY_PROVEN' for i in x['inputs'])
            else:
                for a in x['adaptations']:counts[a['type']]+=1
            for loc,shape,v in walk(x):
                typ=type(v).__name__;schema[f.name][shape].add(typ);schema_visits+=1
                if isinstance(v,dict):
                    for key in v:
                        if key.lower() in FORBIDDEN_KEYS:issues.append([rel,loc,'forbidden_payload_key',key])
                if baseline and typ not in baseline['schema'].get(f.name,{}).get(shape,[]):issues.append([rel,loc,'unexpected_structure_or_type',typ])
                if not isinstance(v,str):continue
                nstrings+=1
                if shape=='/provisions/*/structural_markup':
                    try:
                        fragment=ET.fromstring('<audit_root>'+v+'</audit_root>')
                        unexpected={e.tag for e in fragment.iter() if e is not fragment}-LEGAL_MARKUP_TAGS
                        if unexpected:issues.append([rel,loc,'unexpected_legal_markup_tags',sorted(unexpected)])
                        else:counts['legal_markup_fragments_validated']+=1
                    except ET.ParseError:issues.append([rel,loc,'unparseable_legal_markup'])
                if ID.search(v) or (idpat and idpat.search(v)):issues.append([rel,loc,'opaque_reference_identifier',v])
                marker=CODE.search(v) or PRIVATE.search(v)
                if marker:
                    if (shape.endswith('/type_ref') and v in {'feel:boolean','feel:string','feel:date','feel:number'}) or (f.name=='interface_contract.json' and POLICY_METADATA.get(shape)==v):
                        metadata_markers[(shape,v)]+=1
                    else:candidates.append({'file':rel,'pointer':loc,'kind':'implementation_marker','match':marker.group(),'text':v})
                for n,p in namepat:
                    if p.search(v):candidates.append({'file':rel,'pointer':loc,'kind':'internal_name_overlap','match':n,'text':v})
                if shape.endswith('/reference_exposure') and v!='L2':issues.append([rel,loc,'unexpected_exposure',v])
    if {f['file'] for f in files}!=expected:issues.append(['inventory','manifest_inventory_mismatch'])
    if baseline.get('reference_files') and baseline['reference_files']!=reference_files:issues.append(['reference_sources','reviewed_snapshot_hash_mismatch'])
    schema={k:{p:sorted(t) for p,t in sorted(v.items())} for k,v in sorted(schema.items())}
    candidates.sort(key=lambda c:(c['file'],c['pointer'],c['kind'],c['match']))
    for c in candidates:c['candidate_sha256']=sha(json.dumps(c,ensure_ascii=False,sort_keys=True).encode())
    reviewed={c['candidate_sha256']:c['disposition'] for c in baseline.get('candidates',[]) if c['disposition'].startswith('ALLOWED_')} if baseline else {}
    for c in candidates:
        c['disposition']=reviewed.get(c['candidate_sha256'],'UNREVIEWED')
        if c['disposition']=='UNREVIEWED':issues.append([c['file'],c['pointer'],'unreviewed_candidate',c['match']])
    return {'scope':'Direct artifact disclosure only; not semantic leakage or runtime isolation','counts':dict(counts),'strings_scanned':nstrings,'json_values_visited':schema_visits,'metadata_marker_matches': [{'path':p,'text':v,'count':n} for (p,v),n in sorted(metadata_markers.items())],'distinct_internal_names':len(all_names),'distinct_opaque_reference_ids':len(all_ids),'schema':schema,'files':files,'reference_files':reference_files,'candidates':candidates,'issues':issues,'verdict':'PASS' if not issues else 'REVIEW_REQUIRED'}
def negative_controls(root, baseline):
    """Inject representative payloads into a temporary copy, never into the freeze."""
    results=[]
    with tempfile.TemporaryDirectory(prefix='disclosure-controls-') as name:
        scratch=pathlib.Path(name)
        (scratch/'dataset').mkdir()
        for path in ('sources','rgsa','dataset/private'):
            (scratch/path).symlink_to((root/path).resolve(),target_is_directory=True)
        shutil.copytree(root/'dataset/formalization_inputs',scratch/'dataset/formalization_inputs')
        shutil.copy2(root/'dataset/SHA256SUMS',scratch/'dataset/SHA256SUMS')
        model=next(iter(sorted((scratch/'dataset/formalization_inputs/models').iterdir())))
        interface=model/'interface_contract.json'
        corpus=model/'legal_corpus.json'
        adapted=model/'reference_adaptations.json'
        graph=load(root/'dataset/private/benchmark/converted_models'/(model.name+'.json'))
        internal=sorted({n['id'] for n in graph['nodes']}-{graph['top_node']}-{v['id'] for v in graph['external_variables']})[0]
        ref_graph=load(root/'rgsa/compression_v5/graphs'/(model.name+'.json'))
        rule_id=next(r['id'] for n in ref_graph['nodes'] for r in n.get('rules',[]))
        tests=[
            ('embedded_graph',corpus,lambda x:x.update(nodes=[{'id':'N999','rules':[]}]),'forbidden_payload_key'),
            ('opaque_alias',interface,lambda x:x['inputs'][0].update(definition='Internal N999 result.'),'opaque_reference_identifier'),
            ('original_rule_id',interface,lambda x:x['inputs'][0].update(definition='Internal '+rule_id+' result.'),'opaque_reference_identifier'),
            ('serialized_decision_table',interface,lambda x:x['inputs'][0].update(definition='<decisionTable><inputEntry>true</inputEntry></decisionTable>'),'unreviewed_candidate'),
            ('serialized_feel',interface,lambda x:x['inputs'][0].update(definition='if contains(x, "a") then true else false'),'unreviewed_candidate'),
            ('embedded_evaluation_cases',adapted,lambda x:x.update(test_vectors=[{'inputs':[True],'expected_output':False}]),'forbidden_payload_key'),
            ('private_evidence_alias',interface,lambda x:x['inputs'][0].update(definition='See STTR_TEXT_999.'),'unreviewed_candidate'),
            ('internal_decision_name',interface,lambda x:x['inputs'][0].update(definition='Use internal decision '+internal),'unreviewed_candidate'),
            ('policy_field_payload',interface,lambda x:x['policy'].update(non_leakage='decision table: copied internal row'),'unreviewed_candidate'),
            ('unexpected_external_input',interface,lambda x:x['inputs'][0].update(name='invented input'),'external_interface_mismatch'),
        ]
        for name,path,mutate,expected in tests:
            original=path.read_bytes()
            try:
                x=load(path);mutate(x);path.write_text(json.dumps(x,ensure_ascii=False),encoding='utf-8')
                r=run(scratch,baseline)
                detected=any(expected in issue for issue in r['issues'])
                results.append({'control':name,'expected_detector':expected,'detected':detected,'verdict':r['verdict']})
            finally:path.write_bytes(original)
        if run(scratch,baseline)['verdict']!='PASS':raise RuntimeError('Negative-control copy did not restore to PASS')
    return results

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=pathlib.Path,default=pathlib.Path(__file__).resolve().parents[1])
    p.add_argument('--baseline',type=pathlib.Path,help='Reviewed audit JSON; default is the repository audit record')
    p.add_argument('--output',type=pathlib.Path,help='Optional fresh JSON report; do not overwrite reviewed baseline')
    p.add_argument('--self-test',action='store_true',help='Run injected-disclosure negative controls in a temporary copy')
    a=p.parse_args();a.root=a.root.resolve()
    baseline_path=a.baseline or a.root/'provenance/audits/reference_disclosure_audit.json'
    if a.output and a.output.resolve()==baseline_path.resolve():p.error('Use a distinct output path; preserve the reviewed baseline')
    b=load(baseline_path);r=run(a.root,b)
    if a.self_test:
        r['negative_controls']=negative_controls(a.root,b)
        if not all(t['detected'] and t['verdict']=='REVIEW_REQUIRED' for t in r['negative_controls']):
            r['issues'].append(['negative_controls','expected_detection_failed']);r['verdict']='REVIEW_REQUIRED'
    if a.output:a.output.write_text(json.dumps(r,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    omitted={'files','schema','candidates','issues','metadata_marker_matches','reference_files','negative_controls'}
    print(json.dumps({k:v for k,v in r.items() if k not in omitted},indent=2))
    print('Candidates:',len(r['candidates']),'Issues:',len(r['issues']))
    if a.self_test:print('Negative controls:',sum(t['detected'] for t in r['negative_controls']),'/',len(r['negative_controls']))
    raise SystemExit(bool(r['issues']))
