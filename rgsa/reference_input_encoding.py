"""Deterministic external input representation; no scenario or output evidence.
The interface vocabulary comes from the original DMN's direct input columns;
STTR selection mode is administrative metadata, not frontend serialization.
"""
import contracts.vocabulary as vocabulary
import contracts.grouping as grouping
import runtime

ATTACHMENT='_reference_input_encoding'
POLICY='REFERENCE_INPUT_ENCODING_V1'

def evidence_id(name):
    return 'INPUT_ENCODING_'+runtime.digest(name)[:16]

def profile(pkg, item):
    domain, report=vocabulary.analyze(pkg,item)
    observed=domain['extraction_status']=='OBSERVED_VOCABULARY'
    kind=domain['kind']
    if observed and kind=='STRING_SUBSTRING_VOCABULARY' and grouping.pure_substring_mode(pkg,item,domain):
        matching='SUBSTRING_LITERAL_VOCABULARY'
    elif observed and kind in ('OPEN_CATEGORICAL','CLOSED_CATEGORICAL'):
        matching='EXACT_LITERAL_VOCABULARY'
    elif kind=='STRING_SUBSTRING_VOCABULARY':
        matching='OBSERVED_VOCABULARY_ONLY'
    else:
        matching='TYPE_ONLY'
    return {'policy':POLICY,'representation':item['type_ref'].split(':')[-1],
            'matching':matching,'explicit_literals':list(domain.get('explicit_values',[])),
            'direct_vocabulary_status':domain['extraction_status'],
            'sttr_selection_modes':report['sttr_selection_types'],
            'frontend_serialization':'NOT_ESTABLISHED',
            'compound_string_matching':'MULTIPLE_LITERAL_MATCHES_POSSIBLE' if matching=='SUBSTRING_LITERAL_VOCABULARY' else 'NOT_ESTABLISHED',
            'compound_string_coverage':'NOT_CERTIFIED',
            'scope':'OBSERVED_DIRECT_INPUT_COLUMN_VOCABULARY',
            'evidence_origin':'REFERENCE_DMN_INTERFACE_AND_STTR_METADATA',
            'reference_exposure':'L2'}

def inventory(pkg):
    return {i['name']:profile(pkg,i) for i in pkg['interface_source_metadata']['inputs']}

def resolvable(p):
    """Evidence for representation/matching only, not for legal concept meaning,
    actual frontend serialization, or behavioral completeness of compound strings.
    """
    return bool(p and p.get('policy')==POLICY and p.get('representation')=='string'
                and p.get('direct_vocabulary_status')=='OBSERVED_VOCABULARY'
                and p.get('matching') in ('SUBSTRING_LITERAL_VOCABULARY','EXACT_LITERAL_VOCABULARY')
                and p.get('explicit_literals'))
