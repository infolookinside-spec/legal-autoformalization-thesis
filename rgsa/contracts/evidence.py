"""Corpus-grounded semantic constructor; no reference graph in its request."""

import contracts.vocabulary as c33
import contracts.grouping as c34
import compact_legal

def prepare(pkg,corpus):
    inputs=[]
    for i in pkg['interface_source_metadata']['inputs']:
        domain=c33.analyze(pkg,i)[0]
        b={'name':i['name'],'type_ref':i['type_ref'],'definition':'','domain':domain}
        grouped,trace=c34.semantics(pkg,i,b)
        # Only original STTR text/option evidence, not mapped definitions or reference rules.
        evidence=[]
        for n,row in enumerate(trace['source_trace']):
            evidence.append({'id':f'S{n+1}','text':row['source_text'],'option':row['option'],'groups':row['groups'],'kind':row['disposition']})
        groups=[{'category':g['category'],'domain_meaning':g['definition'],'documented_labels':[e['value'] for e in g['documented_examples']]} for g in grouped['value_definitions']]
        inputs.append({**{k:b[k] for k in ('name','type_ref','domain')},'groups':groups,'sttr_evidence':evidence})
    return {'model_id':pkg['model_id'],'legal_corpus':compact_legal.public_compact(corpus),'inputs':inputs,'output':{**pkg['interface_source_metadata']['output'],'external_contract':c33.output_contract(pkg)}}
