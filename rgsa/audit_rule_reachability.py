#!/usr/bin/env python3
"""Private finite-grid rule audit for RGSA 3.8.16. No API / no model execution.
Reconstructs rule matches from saved external and decision values; validates every
reconstructed decision against Drools results and the existing golden audit.
Never writes or modifies an executable DMN or an RGSA legal registry.
"""
from __future__ import annotations
import source_paths
import argparse, csv, gzip, hashlib, io, json, math, os, re, sys, time, zipfile
from collections import Counter, deque
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path
import numpy as np

VERSION='RULE_REACHABILITY_RECONSTRUCTION_V1'
MISSING=('missing',)
NULL=('null',)
TRUE=('bool',True)
FALSE=('bool',False)
HEX64=re.compile(r'[0-9a-f]{64}\Z')
try:
    import orjson
    loads=orjson.loads
except ImportError:
    loads=json.loads

def require(ok,msg):
    if not ok: raise ValueError(msg)

def sha(b): return hashlib.sha256(b).hexdigest()
def read(p): return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def digest(x): return sha(json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode())
def write(p,x):
    p=Path(p);tmp=p.with_suffix(p.suffix+'.tmp');tmp.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');os.replace(tmp,p)
def csvwrite(p,rows):
    fields=list(dict.fromkeys(k for row in rows for k in row))
    with open(p,'w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)

def freeze(v):
    # Python bool == 1 is NOT FEEL Boolean == number.
    if v is None:return NULL
    if type(v) is bool:return ('bool',v)
    if type(v) is str:return ('str',v)
    if type(v) in (int,float):
        require(math.isfinite(v),'Nonfinite numeric value');return ('num',v)
    if type(v) is list:return ('list',tuple(freeze(x) for x in v))
    if type(v) is dict:
        return ('object',tuple(sorted((k,freeze(x)) for k,x in v.items())))
    raise ValueError('Unsupported JSON value: '+repr(v))

def thaw_code(code):
    if code=='M':return MISSING
    require(isinstance(code,str) and code.startswith('V'),'Invalid audit value encoding')
    return freeze(json.loads(code[1:]))

def literal(s):
    v=json.loads(s)
    require(v is None or type(v) in (bool,str,int,float),'Not a scalar literal: '+s)
    return freeze(v)

TOK=re.compile(r'\s*(contains\b|not\b|and\b|or\b|\?|\(|\)|,|"(?:[^"\\]|\\.)*")')
def parse_contains(text):
    tokens=[];p=0;text=text.strip()
    while p<len(text):
        m=TOK.match(text,p)
        require(m is not None,'Unsupported FEEL expression at '+text[p:]);tokens.append(m[1]);p=m.end()
    i=0
    def peek():return tokens[i] if i<len(tokens) else None
    def take(t=None):
        nonlocal i
        require(i<len(tokens) and (t is None or tokens[i]==t),'Invalid FEEL token sequence: '+text)
        x=tokens[i];i+=1;return x
    def atom():
        if peek()=='not':
            take('not');take('(');x=expr();take(')');return ('not',x)
        if peek()=='(':
            take('(');x=expr();take(')');return x
        take('contains');take('(');take('?');take(',');v=take();require(v.startswith('"'),'Expected quoted string');s=json.loads(v);take(')');return ('contains',s)
    def conjunction():
        x=atom()
        while peek()=='and':take('and');x=('and',x,atom())
        return x
    def expr():
        x=conjunction()
        while peek()=='or':take('or');x=('or',x,conjunction())
        return x
    a=expr();require(i==len(tokens),'Trailing FEEL expression: '+text);return a

@lru_cache(maxsize=None)
def compile_test(s):
    if not isinstance(s,str):return ('unsupported',repr(s))
    s=s.strip()
    try:
        if s=='-':return ('any',)
        if s in ('true','false','null'):return ('eq',literal(s))
        if s.startswith('"'):
            values=json.loads('['+s+']')
            require(values and all(type(v) is str for v in values),'Unsupported string alternative')
            return ('eq',freeze(values[0])) if len(values)==1 else ('in',tuple(freeze(v) for v in values))
        m=re.fullmatch(r'not\s*\((.*)\)',s,re.S)
        if m:
            vs=json.loads('['+m[1]+']')
            require(vs and all(v is None or type(v) in (bool,str,int,float) for v in vs),'Unsupported negated unary test')
            # Current dataset uses not(null) and not(null, string literals...).
            # Other forms are deliberately unsupported, not approximated.
            require(vs[0] is None and all(type(v) is str for v in vs[1:]),'Unsupported negated unary test')
            return ('not_in',tuple(freeze(v) for v in vs))
        m=re.fullmatch(r'if\s*\?\s*=\s*null\s+then\s+false\s+else\s+(.+)',s,re.S)
        if m:return ('guarded_contains',parse_contains(m[1]))
    except (ValueError,TypeError,IndexError):pass
    return ('unsupported',s)

def eval_contains(ast,s):
    op=ast[0]
    if op=='contains':return ast[1] in s
    if op=='not':return not eval_contains(ast[1],s)
    if op=='and':return eval_contains(ast[1],s) and eval_contains(ast[2],s)
    if op=='or':return eval_contains(ast[1],s) or eval_contains(ast[2],s)
    raise ValueError('Unsupported contains operator')

def eval_test(ast,value,typ):
    """1 definite hit, 0 definite miss, -1 unsupported/unknown. Never coerce.
    Dates/numbers in this corpus are used only by not(null); their JSON
    serialization is not interpreted as a FEEL date or numeric expression.
    """
    op=ast[0]
    if value==MISSING or op=='unsupported':return -1
    if value!=NULL:
        if typ=='boolean' and value[0]!='bool':return -1
        if typ=='string' and value[0]!='str':return -1
        if typ=='number' and value[0]!='num':return -1
        if typ not in ('boolean','string','number','date'):return -1
    if op=='any':return 1
    if op=='eq':return int(value==ast[1])
    if op=='in':return int(value in ast[1]) if typ=='string' else -1
    if op=='not_in':
        if len(ast[1])>1 and typ!='string':return -1
        return int(value not in ast[1])
    if op=='guarded_contains':
        if value==NULL:return 0
        if value[0]!='str':return -1
        return int(eval_contains(ast[1],value[1]))
    return -1


def build_plan(pkg):
    ix=pkg['audit_only']['reference_model']['index'];ins=ix['inputs'];nodes=ix['nodes'];allvars=ins+nodes
    ids={x['id']:i for i,x in enumerate(allvars)}
    require(len(ids)==len(allvars) and len({x['name'] for x in allvars})==len(allvars),'Ambiguous reference IDs/names')
    plan=[];seen=set()
    for n in nodes:
        reasons=[];cols=[]
        for c in n['columns']:
            binding=[d['id'] for d in n['dependencies'] if d['id'] in ids and allvars[ids[d['id']]]['name']==c['expression']]
            typ=(c.get('type') or '').split(':')[-1]
            if len(binding)!=1 or c.get('input_values') or typ!=(allvars[ids[binding[0]]]['type'] or '').split(':')[-1]:
                reasons.append('UNSUPPORTED_COLUMN_BINDING_OR_CONSTRAINT');cols.append((-1,typ))
            else:cols.append((ids[binding[0]],typ))
        if n['hit_policy'] not in ('FIRST','UNIQUE','ANY','COLLECT') or n.get('aggregation') is not None:reasons.append('UNSUPPORTED_HIT_POLICY')
        if len(n['outputs'])!=1 or any(o.get('default') is not None or o.get('output_values') for o in n['outputs']):reasons.append('UNSUPPORTED_OUTPUT_SCHEMA')
        if n['hit_policy']=='COLLECT' and n['id'] not in ix['terminal_ids']:reasons.append('NONTERMINAL_COLLECT')
        rules=[]
        for r in n['rules']:
            require(r['id'] not in seen,'Duplicate rule ID');seen.add(r['id'])
            require(len(r['when'])==len(cols),'Rule arity mismatch')
            tests=tuple(compile_test(t) for t in r['when'])
            if any(t[0]=='unsupported' for t in tests):reasons.append('UNSUPPORTED_UNARY_TEST')
            try:
                require(len(r['then'])==1,'Unsupported output arity');out=literal(r['then'][0])
                require(out[0] in ('bool','str','num','null'),'Unsupported output literal')
            except (ValueError,TypeError,IndexError):out=MISSING;reasons.append('UNSUPPORTED_OUTPUT_LITERAL')
            rules.append({'id':r['id'],'tests':tests,'out':out})
        if not rules:reasons.append('EMPTY_ORIGINAL_TABLE')
        plan.append({'id':n['id'],'name':n['name'],'position':ids[n['id']],'policy':n['hit_policy'],'cols':cols,'rules':rules,'unsupported':sorted(set(reasons))})
    return plan


def _scoped_count(mask,projected):
    # [original, fixed-STTR projected]
    return np.array([np.count_nonzero(mask),np.count_nonzero(mask & projected)],dtype=np.int64)


def analyze_batch(plan,book,matrix,projected):
    """Vectorized ternary unary tests, conjunctions, hit policy and replay."""
    N=len(matrix);S=np.array([N,int(projected.sum())],dtype=np.int64)
    book=tuple(book);L=len(book);lut_cache={};value_codes={v:i for i,v in enumerate(book)}
    # Rule fields: match, definite selection, unknown predicate, unknown selection.
    # Node fields: evaluated rows, unsupported predicate rows, inconsistent hit
    # policy rows, output mismatch rows, replay-verified rows, no-hit rows.
    rule_stats=[];node_stats=[];dist=[]
    alltrue=np.ones(N,dtype=bool);allfalse=np.zeros(N,dtype=bool)
    for n in plan:
        nr=len(n['rules']);actual=matrix[:,n['position']]
        # Original result-set distribution for independent audit reconciliation.
        dist.append({book[k]:int(c) for k,c in enumerate(np.bincount(actual,minlength=L)) if c})
        matches=np.zeros((nr,N),dtype=bool);unknown=np.zeros((nr,N),dtype=bool)
        cache={}
        for i,r in enumerate(n['rules']):
            definitely_false=np.zeros(N,dtype=bool);uncertain=np.zeros(N,dtype=bool)
            for (pos,typ),t in zip(n['cols'],r['tests']):
                if pos<0:
                    uncertain[:]=True;continue
                ck=(pos,typ,t)
                if ck not in cache:
                    key=(typ,t)
                    if key not in lut_cache:lut_cache[key]=np.array([eval_test(t,v,typ) for v in book],dtype=np.int8)
                    cache[ck]=lut_cache[key][matrix[:,pos]]
                v=cache[ck];definitely_false|=v==0;uncertain|=v<0
            unknown[i]=~definitely_false & uncertain
            matches[i]=~definitely_false & ~uncertain
        unknown_rows=unknown.any(axis=0)
        if n['unsupported']:unknown_rows[:]=True
        known=~unknown_rows
        hits=matches.sum(axis=0,dtype=np.int32)
        first=np.argmax(matches,axis=0) if nr else np.zeros(N,dtype=np.int32)
        has=hits>0;invalid=np.zeros(N,dtype=bool);mismatch=np.zeros(N,dtype=bool)
        selected=matches.copy()
        if n['policy']=='FIRST':
            selected=matches & (np.arange(nr)[:,None]==first[None,:])
        elif n['policy']=='UNIQUE':invalid=hits>1
        elif n['policy']=='ANY' and nr:
            output_groups={v for v in (r['out'] for r in n['rules'])}
            # A matching rule with an output different from the first hit is invalid.
            for v in output_groups:
                mask=np.array([r['out']==v for r in n['rules']],dtype=bool)
                invalid|=has & mask[first] & (matches[~mask].any(axis=0) if (~mask).any() else allfalse)
        if not n['unsupported']:
            if n['policy']=='COLLECT':
                # COLLECT order is unspecified. Compare multisets; the saved
                # runner represents singleton collections as a scalar in this
                # dataset. Do not equate null and an empty collection.
                outs={r['out'] for r in n['rules']}
                def bag(v):return Counter(v[1] if v[0]=='list' else (v,))
                bags=[bag(v) for v in book]
                for v in outs:
                    hit_v=matches[[r['out']==v for r in n['rules']]].sum(axis=0,dtype=np.int32)
                    act_v=np.array([b.get(v,0) for b in bags],dtype=np.int32)[actual]
                    mismatch|=hit_v!=act_v
                mismatch|=hits!=np.array([sum(b.values()) for b in bags],dtype=np.int32)[actual]
            else:
                predicted=np.full(N,value_codes.get(NULL,-1),dtype=np.int32)
                if nr:
                    outcodes=np.array([value_codes.get(r['out'],-1) for r in n['rules']],dtype=np.int32)
                    predicted[has]=outcodes[first[has]]
                mismatch=predicted!=actual
        invalid &= known;mismatch &= known & ~invalid
        verified=known & ~invalid & ~mismatch
        stats=np.zeros((nr,4,2),dtype=np.int64)
        for i in range(nr):
            stats[i,0]=_scoped_count(matches[i],projected)
            stats[i,1]=_scoped_count(selected[i]&verified,projected)
            stats[i,2]=_scoped_count(unknown[i] | (alltrue if n['unsupported'] else allfalse),projected)
            stats[i,3]=_scoped_count(~verified,projected)
        rule_stats.append(stats)
        node_stats.append(np.stack([S,_scoped_count(unknown_rows,projected),_scoped_count(invalid,projected),_scoped_count(mismatch,projected),_scoped_count(verified,projected),_scoped_count(verified & ~has,projected)]))
    return rule_stats,node_stats,dist


class Model:
    def __init__(self,pkg,source_bytes,refrec,manifest,grid,intermediate,legal_grounding):
        self.mid=pkg['model_id'];self.pkg=pkg;self.refrec=refrec;self.manifest=manifest;self.grid=grid;self.intermediate=intermediate
        rm=pkg['audit_only']['reference_model'];ix=rm['index'];self.ins=ix['inputs'];self.nodes=ix['nodes'];self.plan=build_plan(pkg)
        require(sha(source_bytes)==rm['sha256']==pkg['provenance']['source_sha256']==refrec['reference_sha256'],self.mid+': original XML hash mismatch')
        require(legal_grounding['xml_index'](source_bytes)==ix,self.mid+': XML index differs from package')
        require(refrec['package_signature']==legal_grounding['signature'](pkg),self.mid+': behavior registry package mismatch')
        self.signature=refrec['package_signature'];self.xml_sha=rm['sha256'];self.index_sha=digest(ix)
        self.keys=manifest['keys'];self.domains=[tuple(thaw_code(v) for v in x) for x in manifest['values']]
        require(len(self.keys)==len(set(self.keys))==len(self.domains) and set(self.keys)=={i['name'] for i in self.ins},self.mid+': wrong baseline input keys')
        domains={d['name']:{MISSING if v=={'$missing':True} else freeze(v) for v in d['test_values']} for d in pkg['audit_only']['input_test_domains']}
        require(all(len(v)==len(set(v)) and set(v)==domains[k] for k,v in zip(self.keys,self.domains)),self.mid+': domain mismatch')
        self.lookups=[{v:i for i,v in enumerate(d)} for d in self.domains];self.sizes=[len(d) for d in self.domains]
        self.size=math.prod(self.sizes)
        require(self.size==manifest['size']==refrec['original_cases']==len(grid),self.mid+': wrong grid size')
        require(manifest['shape']==self.sizes and manifest['rows']==manifest['valid_rows']==self.size and all(manifest[x]==0 for x in ('error_rows','out_of_domain_rows','duplicates','conflicts')),self.mid+': incomplete baseline')
        self.expected_outputs=tuple(thaw_code(v) for v in manifest['outputs']);require(np.all((grid>=0)&(grid<len(self.expected_outputs))),self.mid+': invalid golden grid codes')
        self.fixed={k:freeze(v) for k,v in refrec['fixed_inputs'].items()};require(set(self.fixed)<=set(self.keys),self.mid+': unknown fixed input')
        require(all(v in self.lookups[self.keys.index(k)] for k,v in self.fixed.items()),self.mid+': fixed value outside grid')
        projected_size=math.prod(len(v) for k,v in zip(self.keys,self.domains) if k not in self.fixed)
        require(projected_size==refrec['projected_cases'],self.mid+': projected size mismatch')
        self.projected_size=projected_size
        self.input_indices=[self.keys.index(i['name']) for i in self.ins]
        require(len(ix['terminal_ids'])==1,self.mid+': unexpected multiple terminal decisions')
        self.terminal_index=next(i for i,n in enumerate(self.nodes) if n['id']==ix['terminal_ids'][0])
        self.seen=bytearray((self.size+7)//8);self.rows=0;self.projected_rows=0;self.executed_hash=None;self.normalized=None
        self.book=[];self.code={};self.buffer=[];self.proj=[]
        self.rule_stats=[np.zeros((len(n['rules']),4,2),dtype=np.int64) for n in self.plan]
        self.node_stats=[np.zeros((6,2),dtype=np.int64) for n in self.plan]
        self.dist=[Counter() for n in self.plan]
        require(set(intermediate)=={n['name'] for n in self.nodes},self.mid+': baseline intermediate inventory mismatch')
        self.allowed_inputs=set(self.keys);self.decision_names={n['name'] for n in self.nodes}
    def enc(self,v):
        if v not in self.code:self.code[v]=len(self.book);self.book.append(v)
        return self.code[v]
    def ingest(self,row):
        mid=self.mid
        require(row.get('kind')=='EXHAUSTIVE_TEST_GRID' and row.get('sha256')==self.xml_sha,mid+': incorrect scenario/source identity')
        h=row.get('executed_sha256');require(isinstance(h,str) and HEX64.fullmatch(h),mid+': missing or invalid executed SHA')
        normalized=row.get('namespace_normalized');require(type(normalized) is bool,mid+': missing normalization flag')
        if self.executed_hash is None:self.executed_hash=h;self.normalized=normalized
        require(h==self.executed_hash and normalized==self.normalized,mid+': mixed executed model identity')
        if not normalized:require(h==self.xml_sha,mid+': unnormalized execution SHA mismatch')
        x=row.get('inputs');ref=row.get('reference',{});dd=ref.get('decisions')
        require(isinstance(x,dict) and set(x)<=self.allowed_inputs,mid+': unexpected input')
        require(ref.get('status')=='OK' and ref.get('has_errors') is False and isinstance(dd,dict),mid+': reference execution failed')
        values=[];idx=0;projected=True
        for k,lookup,ds in zip(self.keys,self.lookups,self.sizes):
            v=freeze(x[k]) if k in x else MISSING
            j=lookup.get(v);require(j is not None,mid+': value outside domain: '+k)
            idx=idx*ds+j;values.append(v)
            if k in self.fixed and v!=self.fixed[k]:projected=False
        b,bit=divmod(idx,8);require(not self.seen[b]&(1<<bit),mid+': duplicate input vector');self.seen[b]|=1<<bit
        dvals=[]
        for n in self.nodes:
            rec=dd.get(n['name']);require(isinstance(rec,dict) and rec.get('id')==n['id'] and rec.get('status')=='SUCCEEDED' and 'value' in rec,mid+': invalid decision record '+n['name'])
            dvals.append(freeze(rec['value']))
        require(dvals[self.terminal_index]==self.expected_outputs[int(self.grid[idx])],mid+': final output differs from prior golden grid at '+str(idx))
        self.buffer.append([self.enc(values[j]) for j in self.input_indices]+[self.enc(v) for v in dvals]);self.proj.append(projected)
        self.rows+=1;self.projected_rows+=int(projected)
    def batch(self):
        matrix=np.array(self.buffer,dtype=np.int32);projected=np.array(self.proj,dtype=bool);self.buffer=[];self.proj=[]
        return self.plan,tuple(self.book),matrix,projected
    def merge(self,result):
        rs,ns,dist=result
        for i in range(len(self.plan)):
            self.rule_stats[i]+=rs[i];self.node_stats[i]+=ns[i];self.dist[i].update(dist[i])
    def finish(self):
        require(self.rows==self.size and self.projected_rows==self.projected_size and self.executed_hash is not None,self.mid+': incomplete original or fixed-projected grid')
        rr=[];nn=[];scopes=('original','projected')
        for i,n in enumerate(self.plan):
            obs=self.intermediate[n['name']];expected=Counter({freeze(x['value']):x['count'] for x in json.loads(obs['output_distribution'])})
            require(obs['complete_success']=='True' and json.loads(obs['status_counts'])=={'SUCCEEDED':self.size} and expected==self.dist[i],self.mid+': observed decision distribution differs from prior audit: '+n['name'])
            nrec={'node_id':n['id'],'name':n['name'],'hit_policy':n['policy'],'unsupported':n['unsupported']}
            for j,scope in enumerate(scopes):
                ns=self.node_stats[i][:,j];nrec[scope]=dict(zip(('evaluated','unknown','invalid_hit_policy','output_mismatch','verified','no_hit'),map(int,ns)))
                require(nrec[scope]['evaluated']==(self.size if j==0 else self.projected_size),self.mid+': node coverage mismatch')
            # Fail closed even if a discrepancy only occurred outside projection.
            verified_all=nrec['original']['verified']==self.size and nrec['projected']['verified']==self.projected_size
            for k,r in enumerate(n['rules']):
                row={'node_id':n['id'],'rule_id':r['id'],'hit_policy':n['policy']}
                for j,scope in enumerate(scopes):
                    matched,selected,unknown,selection_unknown=map(int,self.rule_stats[i][k,:,j]);total=self.size if j==0 else self.projected_size
                    require(0<=selected<=matched<=total and matched+unknown<=total,self.mid+': impossible rule counts')
                    if not verified_all or unknown or selection_unknown:cls='UNKNOWN'
                    elif matched==0:cls='UNREACHABLE'
                    elif selected==0 and n['policy']=='FIRST':cls='SHADOWED'
                    elif selected>0:cls='REACHABLE'
                    else:cls='UNKNOWN'
                    row[scope]={'evaluated':total,'matched':matched,'selected':selected,'unknown_predicate':unknown,'unknown_selection':selection_unknown,'classification':cls}
                rr.append(row)
            nn.append(nrec)
        return {'model_id':self.mid,'source_sha256':self.xml_sha,'executed_sha256':self.executed_hash,'namespace_normalized':self.normalized,'package_signature':self.signature,'reference_index_sha256':self.index_sha,'golden_grid_sha256':self.refrec['grid_sha256'],'fixed_inputs':self.refrec['fixed_inputs'],'original_cases':self.size,'projected_cases':self.projected_size,'coverage':'COMPLETE_ORIGINAL_AND_FIXED_PROJECTED_GRIDS','final_outputs_verified_against_baseline':True,'intermediate_distributions_verified_against_baseline':True,'nodes':nn,'rules':rr}


def load_models(root,baseline,selection):
    sys.path.insert(0,str(root))
    import source_preparation,reference_input_behavior
    helpers={'xml_index':source_preparation.xml_index,'signature':reference_input_behavior.package_signature}
    regpath=root/'reference_input_behavior_registry.private.json';registry=read(regpath)
    require(sha(Path(baseline).read_bytes())==registry['archive_sha256'],'Baseline archive differs from RGSA input-behavior registry')
    pkgs={p.stem:p for p in (source_paths.prepared(root)/'packages').glob('*.json')}
    require(set(pkgs)==set(registry['models']),'Prepared model inventory differs from behavior registry')
    selected=set(selection) if selection else set(pkgs);require(selected<=set(pkgs),'Unknown model: '+str(selected-set(pkgs)))
    models={}
    with zipfile.ZipFile(baseline) as z:
        paths=[x for x in z.namelist() if x.endswith('/grid/manifest.json')];require(len(paths)==1,'Expected one baseline grid manifest')
        prefix=paths[0][:-len('grid/manifest.json')];man=json.loads(z.read(paths[0]));require(not man['unknown_models'],'Baseline contains unknown models')
        manifests={x['model_id'].removesuffix('.xml'):x for x in man['models']};require(set(manifests)==set(pkgs) and len(manifests)==len(man['models']),'Baseline model inventory mismatch')
        csvdata=z.read(prefix+'intermediate_decision_inventory.csv');require(sha(csvdata)==registry['intermediate_inventory_sha256'],'Baseline intermediate inventory hash mismatch')
        intermediates={m:{} for m in pkgs}
        for row in csv.DictReader(io.StringIO(csvdata.decode('utf-8'))):
            m=row['model_id'].removesuffix('.xml');require(m in pkgs and row['decision'] not in intermediates[m],'Invalid baseline intermediate inventory');intermediates[m][row['decision']]=row
        for mid in sorted(selected):
            pkg=read(pkgs[mid]);require(pkg['model_id']==mid,'Package filename/identity mismatch')
            refrec=registry['models'][mid];mf=manifests[mid];b=z.read(prefix+'grid/'+mf['key']+'.i32');require(sha(b)==refrec['grid_sha256'],'Baseline array hash mismatch: '+mid)
            grid=np.frombuffer(b,dtype='<i4');raw=(source_paths.prepared(root)/pkg['audit_only']['reference_model']['xml_path']).read_bytes()
            models[mid]=Model(pkg,raw,refrec,mf,grid,intermediates[mid],helpers)
    return models,registry,sha(regpath.read_bytes()),helpers


def preflight(models,registry):
    tests=Counter();unsupported=Counter();cells=0
    for m in models.values():
        for n in m.plan:
            unsupported.update(n['unsupported'])
            for r in n['rules']:
                tests.update(r['tests']);cells+=len(r['tests'])
    return {'policy':VERSION,'models':len(models),'nodes':sum(len(m.nodes) for m in models.values()),'rules':sum(len(n['rules']) for m in models.values() for n in m.plan),'unary_test_cells':cells,'distinct_compiled_tests':len(tests),'unsupported_test_cells':sum(v for k,v in tests.items() if k[0]=='unsupported'),'unsupported_tables':sum(bool(n['unsupported']) for m in models.values() for n in m.plan),'unsupported_reasons':dict(unsupported),'hit_policies':dict(Counter(n['policy'] for m in models.values() for n in m.plan)),'original_cases':sum(m.size for m in models.values()),'projected_cases':sum(m.projected_size for m in models.values()),'all_models_selected':len(models)==len(registry['models'])}


def preview_projection(root,models,results):
    import fixed_inputs
    rows=[]
    for mid,m in models.items():
        raw=(source_paths.prepared(root)/m.pkg['audit_only']['reference_model']['xml_path']).read_bytes();mapping,_,receipt=fixed_inputs.project(m.pkg,raw)
        candidates={(r['node_id'],r['rule_id']) for r in results[mid]['rules'] if r['projected']['classification']=='UNREACHABLE'}
        shadow={(r['node_id'],r['rule_id']) for r in results[mid]['rules'] if r['projected']['classification']=='SHADOWED'}
        nodes=mapping['audit_only']['reference_model']['index']['nodes'];remaining={(n['id'],r['id']) for n in nodes for r in n['rules']};empty=[]
        for n in nodes:
            if n['rules'] and all((n['id'],r['id']) in candidates for r in n['rules']):empty.append(n['id'])
        rows.append({'model_id':mid,'fixed_projection_nodes':len(nodes),'fixed_projection_rules':len(remaining),'additional_unreachable_rules':len(remaining&candidates),'additional_shadowed_rules_not_excluded':len(remaining&shadow),'rules_after_proposed_exclusion':len(remaining-candidates),'mapping_targets_before':len(nodes)+len(remaining)+1,'mapping_targets_after_rule_only_exclusion':len(nodes)+len(remaining-candidates)+1,'new_empty_node_ids':empty,'existing_empty_node_ids':[n['id'] for n in nodes if not n['rules']]})
    return rows


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('gold',type=Path,nargs='?',help='gold_exhaustive.jsonl.gz (not the compact audit archive)')
    p.add_argument('--rgsa',type=Path,required=True,help='RGSA v3.8.16 directory')
    p.add_argument('--baseline-audit',type=Path,required=True,help='reference_behavior_audit_v3.zip')
    p.add_argument('--out',type=Path,default=Path('rule_reachability_audit'))
    p.add_argument('--select',action='append',default=[],help='Exact model name without .xml (diagnostic subset only)')
    p.add_argument('--workers',type=int,default=4);p.add_argument('--batch-size',type=int,default=8192);p.add_argument('--progress-every',type=int,default=100000)
    p.add_argument('--inspect',action='store_true',help='Validate structure and baseline without reading raw scenarios')
    a=p.parse_args();require(a.workers>=1 and a.batch_size>=1,'Invalid worker/batch settings');root=a.rgsa.resolve()
    models,registry,regsha,_=load_models(root,a.baseline_audit,a.select);info=preflight(models,registry);print(json.dumps(info,ensure_ascii=False,indent=2),flush=True)
    if a.inspect:return
    require(a.gold is not None and a.gold.is_file(),'Original gold_exhaustive.jsonl.gz is required')
    a.out.mkdir(parents=True,exist_ok=True)
    # Prevent old success receipts being mistaken for a new completed run.
    require(not any(a.out.iterdir()),'Output directory must be empty; choose a fresh --out')
    write(a.out/'preflight.json',info)
    start=time.monotonic();total=0;last=None;queue=deque();pool=ProcessPoolExecutor(max_workers=a.workers) if a.workers>1 else None
    def drain():
        m,f=queue.popleft();m.merge(f.result())
    def flush(m):
        if not m.buffer:return
        args=m.batch()
        if pool:
            queue.append((m,pool.submit(analyze_batch,*args)))
            if len(queue)>=2*a.workers:drain()
        else:m.merge(analyze_batch(*args))
    try:
        opener=gzip.open if a.gold.name.endswith('.gz') else open
        with opener(a.gold,'rb') as f:
            for line in f:
                if not line.strip():continue
                total+=1;row=loads(line);name=row.get('model')
                require(isinstance(name,str) and name.endswith('.xml'),'Unexpected model identity in row '+str(total))
                mid=name[:-4];require(mid in registry['models'],'Unknown model in raw archive: '+mid)
                if mid in models:
                    m=models[mid]
                    if last is not None and last is not m:flush(last)
                    m.ingest(row);last=m
                    if len(m.buffer)>=a.batch_size:flush(m)
                if a.progress_every and total%a.progress_every==0:
                    print(f'Scanned {total:,} | selected {sum(m.rows for m in models.values()):,} | {total/max(time.monotonic()-start,.001):,.0f} rows/s | pending batches {len(queue)}',flush=True)
        for m in models.values():flush(m)
        while queue:drain()
    finally:
        if pool:pool.shutdown(wait=True,cancel_futures=True)
    require(total==registry['original_cases'],'Raw archive total differs from baseline')
    results={mid:m.finish() for mid,m in models.items()}
    preview=preview_projection(root,models,results)
    rules=[{'model_id':mid,**{k:v for k,v in r.items() if k not in ('original','projected')},**{scope+'_'+k:v for scope in ('original','projected') for k,v in r[scope].items()}} for mid,m in results.items() for r in m['rules']]
    nodes=[{'model_id':mid,**{k:v for k,v in n.items() if k not in ('original','projected')},**{scope+'_'+k:v for scope in ('original','projected') for k,v in n[scope].items()}} for mid,m in results.items() for n in m['nodes']]
    summary={**info,'scanned_rows':total,'completed_models':len(results),'original_classes':dict(Counter(r['original_classification'] for r in rules)),'projected_classes':dict(Counter(r['projected_classification'] for r in rules)),'nodes_with_replay_uncertainty':sum(n['original_verified']!=n['original_evaluated'] for n in nodes),'additional_unreachable_rules_after_fixed_projection':sum(x['additional_unreachable_rules'] for x in preview),'additional_shadowed_rules_not_excluded':sum(x['additional_shadowed_rules_not_excluded'] for x in preview),'mapping_targets_before':sum(x['mapping_targets_before'] for x in preview),'mapping_targets_after_rule_only_exclusion':sum(x['mapping_targets_after_rule_only_exclusion'] for x in preview),'new_empty_nodes':sum(len(x['new_empty_node_ids']) for x in preview),'elapsed_seconds':round(time.monotonic()-start,2)}
    payload={'policy':VERSION,'scope':'FINITE_TEST_GRID_WITH_FIXED_STTR_PROJECTION','method':'DETERMINISTIC_RECONSTRUCTION_NOT_DIRECT_DROOLS_RULE_TRACE','complete_all_models':info['all_models_selected'],'baseline_archive_sha256':registry['archive_sha256'],'input_behavior_registry_file_sha256':regsha,'audit_implementation_sha256':sha(Path(__file__).read_bytes()),'summary':summary,'models':results,'projection_preview':preview,'limitations':['No claim outside the finite tested representatives.','Reconstructed matches and selection, not direct engine rule-event tracing.','Every table output must replay exactly (COLLECT compared as a multiset; observed singleton scalar convention accepted).','Raw source hash and normalized executed hash are checked for consistency, but normalized executed bytes are not independently reconstructed.','Unverified tables are UNKNOWN and must not be excluded. SHADOWED rules are reported but not proposed for exclusion.','Private audit evidence only; never export rule IDs, counts, or intermediate decisions to formalization.']}
    csvwrite(a.out/'rules.csv',rules);csvwrite(a.out/'nodes.csv',nodes);csvwrite(a.out/'projection_preview.csv',preview);write(a.out/'summary.json',summary)
    # A subset report is never eligible for full-dataset projection.
    write(a.out/('rule_reachability_registry.private.json' if info['all_models_selected'] else 'rule_reachability_subset.private.json'),payload)
    print(json.dumps(summary,ensure_ascii=False,indent=2),flush=True)

if __name__=='__main__':main()
