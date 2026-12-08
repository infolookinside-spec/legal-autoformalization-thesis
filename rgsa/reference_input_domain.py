"""Reference-domain-scoped interpretation, not a frontend admissibility gate.

Derive a stable vocabulary from the ORIGINAL DMN input declarations and direct
column predicates. Never use STTR option lists, law, test values or execution
results to add or remove a value class. Observed predicates do not certify a
closed string domain, frontend reachability, null admission or a behavioral
partition. Retain the existing independently proven fixed-input projection.
"""
import copy
import contracts.vocabulary as vocabulary
import contracts.grouping as grouping
import runtime

POLICY = 'REFERENCE_DOMAIN_SCOPED_V1'
ATTACHMENT = '_reference_input_domains'
RECEIPT = 'reference_input_domains.private.json'


def describe(pkg, item):
    # The legacy extractor returns a separate STTR comparison report. Do not
    # even supply STTR rules to it when constructing the authoritative scope.
    raw = {**item, 'rules': []}
    domain, _ = vocabulary.analyze(pkg, raw)
    observed = domain['extraction_status'] == 'OBSERVED_VOCABULARY'
    kind = domain['kind']
    substring = grouping.pure_substring_mode(pkg, raw, domain)
    keys = grouping.initial_group_keys(domain)
    if observed and substring:
        # A non-null no-match class is a predicate class, NOT an additional
        # literal, legal category, or proof that a questionnaire can emit it.
        keys.append(('NO_OBSERVED_SUBSTRING', None))
    if observed and kind == 'TYPED_STRING':
        keys.append(('TYPE_ONLY', kind))
    groups = [grouping.group_record(k, domain, raw, substring) for k in keys]
    if not observed:
        coverage = 'REVIEW_REQUIRED'
    elif kind == 'BOOLEAN':
        coverage = 'NON_NULL_BOOLEAN'
    elif substring:
        coverage = 'OVERLAPPING_SUBSTRING_CLASSES'
    elif kind == 'OPEN_CATEGORICAL':
        coverage = 'OPEN_EXACT_LITERAL_CLASSES'
    else:
        coverage = 'TYPE_ONLY'
    domain['reference_scope'] = {
        'policy': POLICY,
        'authority': 'ORIGINAL_DMN_INTERFACE',
        'coverage': coverage,
        'semantic_categories': [copy.deepcopy(g['category']) for g in groups],
        'closed_non_null_domain': kind == 'BOOLEAN' and observed,
        'null_admissibility': 'UNSPECIFIED',
        'missing_input_admissibility': 'UNSPECIFIED',
        'frontend_reachability': 'NOT_ASSERTED',
    }
    # The two categories below require no invented substantive meaning merely
    # because the type or direct predicates distinguish them.
    for g in groups:
        cat = g['category']
        if isinstance(cat, dict) and cat.get('kind') == 'NO_OBSERVED_SUBSTRING':
            g['definition'] = ('Non-null string containing none of the observed literals. '
                               'A structural class, not an additional literal or proven reachable answer.')
        elif isinstance(cat, dict) and cat.get('kind') == 'TYPE_ONLY':
            g['definition'] = ('Typed string; no independently declared categorical vocabulary. '
                               'Interpret the supplied fact, not arbitrary hypothetical text.')
    return {'domain': domain, 'groups': [{'category':g['category'], 'domain_meaning':g['definition'], 'documented_labels':[]} for g in groups]}


def inventory(pkg):
    return {i['name']: describe(pkg, i) for i in pkg['interface_source_metadata']['inputs']}


def attach(original, mapping, semantic):
    profiles = inventory(original)
    free = {i['name'] for i in mapping['interface_source_metadata']['inputs']}
    if free != {i['name'] for i in semantic['interface_source_metadata']['inputs']} or not free <= set(profiles):
        raise ValueError('Reference-domain interface binding changed')
    # Semantic package retains original decision predicates, unlike projected
    # mapping tables. Assert the exact same domain for every active input.
    active = {k:v for k,v in profiles.items() if k in free}
    if inventory(semantic) != active:
        raise ValueError('Reference-domain scope changed after projection')
    for pkg in (mapping, semantic):
        pkg[ATTACHMENT] = copy.deepcopy(active)
    return {'policy': POLICY, 'model_id': original['model_id'],
            'reference_sha256': original['audit_only']['reference_model']['sha256'],
            'profiles': active, 'profiles_sha256': runtime.digest(active)}


def for_input(pkg, item):
    profiles = pkg.get(ATTACHMENT)
    if profiles is not None:
        return copy.deepcopy(profiles[item['name']])
    return describe(pkg, item)


def align_groups(profile, source_groups):
    """STTR may annotate existing classes, never supply new ones."""
    labels = {runtime.canonical(g['category']):g['documented_labels'] for g in source_groups}
    groups = copy.deepcopy(profile['groups'])
    for g in groups:
        g['documented_labels'] = copy.deepcopy(labels.get(runtime.canonical(g['category']), []))
    return groups


def verify_evidence(pkg, inputs):
    # Re-derive from the original semantic index; do not trust attached domain
    # metadata or any generated prose as a source of restrictions.
    expected = inventory(pkg)
    if pkg.get(ATTACHMENT, expected) != expected:
        raise ValueError('Attached reference input domains differ from original model')
    if len(inputs) != len(expected) or {i['name'] for i in inputs} != set(expected):
        raise ValueError('Reference input domain inventory changed')
    for i in inputs:
        profile = expected[i['name']]
        if i['domain'] != profile['domain'] or [g['category'] for g in i['groups']] != [g['category'] for g in profile['groups']]:
            raise ValueError('Reference input domain/categories changed: '+i['name'])
