"""Domain-aligned semantic interface construction (RGSA 3.4).

The model domain is exactly the v3.3 observed vocabulary. We preserve source
explanations in their original Dutch, group documented option meanings by
model categories, and log source evidence and all exclusions privately.
A category association is a lexical association of labels, not evidence of
frontend encoding, equivalence of reference behavior, or a reference output.
The reviewer must check semantic completeness and relevance before export.
"""
import hashlib
import json
import re
from collections import OrderedDict

import contract_v33 as old

POLICY = {
    **old.POLICY,
    'version': '3.4',
    'semantic_grouping': (
        'Model categories are fixed. Documented labels are grouped by their '
        'literal spelling if passed as-is; their actual frontend encoding is '
        'not asserted. Residual examples are not extra model values. Substring '
        'groups may overlap; a no-observed-substring group is not an extra '
        'literal or a behavioral equivalence claim. Never infer outputs from '
        'grouping. Source explanations may be in Dutch.'
    ),
}

EXPLANATION_TAGS = {'toelichting', 'langeToelichting', 'tekstVoorbehoud'}
OTHER_SEMANTIC_METADATA = {
    'bijlageType', 'documenttypeGeneriek', 'inputType', 'waarde', 'waardeVraag', 'context',
}
IMAGE = re.compile(r'!\[[^\]]*\]\([^\n]*?\)')
HEADING = re.compile(r'^\s*#{1,6}\s+[^\n]+', re.M)
NAV = re.compile(
    r'andere werkzaamheid kiezen|ga dan terug|kies de passende werkzaamheid|'
    r'controleer of u die al|zoek daar naar|heeft u die nog niet gekozen|'
    r'neem bij twijfel|contact opnemen|kunt u navragen|kunt u opzoeken|'
    r'vul hierna|vergunningcheck', re.I)
OUTCOME = re.compile(
    r'omgevingsvergunning|vergunningvrij|vergunning nodig|vergunningplicht|'
    r'toestemmingsvrij|niet van toepassing|conclusie', re.I)
# The recognized v3.3 direct predicate subset is checked again for pure
# substring usage before grouping a non-identical option by its matches.
CONTAINS_LITERAL = re.compile(r'contains\s*\(\s*\?\s*,\s*(' + old.STRING + r')\s*\)')


def normalized_space(text):
    return ' '.join(text.split())


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def clean(text):
    text = IMAGE.sub('', text or '')
    text = re.sub(r'\\([.()\-])', r'\1', text)
    text = HEADING.sub('', text)
    # Keep semantic anchor text, but not UI hyperlink mechanics. Original
    # links and images are retained in the private source trace.
    text = re.sub(r'\[([^\]]+)\]\((?:https?://)[^\n]*?\)', r'\1', text)
    return text.strip()


def walk(node, path=(), option=None):
    if not isinstance(node, dict):
        return
    if node.get('tag') == 'optie':
        option = next((c.get('text') for c in node.get('children', [])
                       if c.get('tag') == 'optieText'), None)
    tag = node.get('tag')
    if tag in EXPLANATION_TAGS | OTHER_SEMANTIC_METADATA and isinstance(node.get('text'), str):
        yield path, tag, option, node['text']
    for j, child in enumerate(node.get('children', [])):
        yield from walk(child, path + (j,), option)


def classified_fragments(raw, tag):
    """Keep whole semantic paragraphs, so conjunctions/qualifiers stay together.

    Outcome advice is quarantined, not declared irrelevant. For mixed prose,
    only clearly identifiable navigation sentences are separated. Review the
    original raw leaf, including anything omitted by these lexical heuristics.
    """
    text = clean(raw)
    for paragraph in re.split(r'\n\s*\n', text):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if tag == 'tekstVoorbehoud' or OUTCOME.search(paragraph):
            yield paragraph, 'PRIVATE_ADVISORY_OR_OUTCOME'
        elif NAV.search(paragraph):
            # A navigation paragraph with its lead-in question is one unit.
            if re.search(r'andere werkzaamheid kiezen|ga dan terug|kies de passende werkzaamheid', paragraph, re.I):
                yield paragraph, 'PRIVATE_NAVIGATION'
                continue
            for sentence in re.split(r'(?<=[.!?])\s+(?=[A-ZÉ‘“])', paragraph):
                if sentence:
                    yield sentence, 'PRIVATE_NAVIGATION' if NAV.search(sentence) else 'SEMANTIC_CANDIDATE'
        else:
            yield paragraph, 'SEMANTIC_CANDIDATE'


def direct_expressions(pkg, input_name):
    for node in pkg['audit_only']['reference_model']['index']['nodes']:
        for j, column in enumerate(node['columns']):
            if column['expression'] == input_name:
                for rule in node['rules']:
                    yield rule['when'][j]


def pure_substring_mode(pkg, i, domain):
    if (domain['kind'] != 'STRING_SUBSTRING_VOCABULARY'
            or domain['extraction_status'] != 'OBSERVED_VOCABULARY'):
        return False
    observed = set()
    for expr in direct_expressions(pkg, i['name']):
        if expr in ('-', 'null', 'not(null)', 'true', 'false'):
            continue
        all_tokens = re.findall(old.STRING, expr)
        contains_tokens = CONTAINS_LITERAL.findall(expr)
        if not all_tokens or sorted(all_tokens) != sorted(contains_tokens):
            return False
        observed.update(json.loads(token) for token in contains_tokens)
    return bool(observed) and observed == set(domain['explicit_values'])


def boolean_question(i):
    return any(r.get('administrative_type') == 'boolean' and r.get('question')
               for r in i['rules'])


def initial_group_keys(domain):
    kind = domain['kind']
    if kind == 'BOOLEAN':
        return [('BOOLEAN', v) for v in domain['values']]
    if kind in ('OPEN_CATEGORICAL', 'CLOSED_CATEGORICAL'):
        keys = [('EXACT', v) for v in domain['explicit_values']]
        if domain.get('residual_category') is not None:
            keys.append(('RESIDUAL', domain['residual_category']))
        return keys
    if kind == 'STRING_SUBSTRING_VOCABULARY':
        return [('SUBSTRING_LITERAL', v) for v in domain['explicit_values']]
    return []


def group_keys_for(domain, label, rule, substring_safe):
    """Return existing model groups or a typed/no-match semantic grouping.

    None/empty result means no safe assignment; an unmatched option is never
    silently put in OTHER for a substring, unknown or closed domain.
    """
    kind = domain['kind']
    if kind == 'BOOLEAN':
        if rule.get('administrative_type') == 'boolean':
            value = {'ja': True, 'nee': False, 'true': True, 'false': False}.get(label.casefold())
            return [('BOOLEAN', value)] if value is not None else []
        return []
    if kind == 'STRING_SUBSTRING_VOCABULARY':
        if substring_safe:
            matches = [('SUBSTRING_LITERAL', v) for v in domain['explicit_values'] if v in label]
            return matches or [('NO_OBSERVED_SUBSTRING', None)]
        # Mixed or unparsed reference predicates: preserve only exact lexical
        # matches, without claiming their behavior or a no-match class.
        return [('SUBSTRING_LITERAL', label)] if label in domain['explicit_values'] else []
    if kind in ('OPEN_CATEGORICAL', 'CLOSED_CATEGORICAL'):
        if label in domain['explicit_values']:
            return [('EXACT', label)]
        if (kind == 'OPEN_CATEGORICAL' and domain['extraction_status'] == 'OBSERVED_VOCABULARY'
                and domain.get('residual_category') is not None):
            return [('RESIDUAL', domain['residual_category'])]
        return []
    if kind == 'TYPED_STRING' and domain['extraction_status'] == 'OBSERVED_VOCABULARY':
        # There is no enumerated model vocabulary. These remain documented
        # examples of strings, not newly declared categories.
        return [('TYPE_ONLY', kind)]
    return []


def group_record(key, domain, i, substring_safe):
    kind, value = key
    if kind == 'BOOLEAN':
        if boolean_question(i):
            definition = ('Affirmative answer to the defined Boolean question.' if value
                          else 'Negative answer to the defined Boolean question.')
        else:
            definition = ('Boolean value; no additional independent polarity or workflow '
                          'semantics are asserted by this grouping.')
        category = value
    elif kind == 'EXACT':
        category, definition = value, 'Exact model value.'
    elif kind == 'RESIDUAL':
        category = value if value not in domain.get('explicit_values', []) else {'kind': 'RESIDUAL', 'label': value}
        definition = 'Non-null strings other than the explicit model values; examples are not exhaustive.'
    elif kind == 'SUBSTRING_LITERAL':
        category = {'kind': 'SUBSTRING_LITERAL', 'literal': value}
        definition = ('Labels containing this observed literal if passed verbatim; groups may overlap.'
                      if substring_safe else 'Observed literal vocabulary; no matching semantics asserted.')
    elif kind == 'NO_OBSERVED_SUBSTRING':
        category = {'kind': 'NO_OBSERVED_SUBSTRING'}
        definition = ('Documented labels containing none of the observed substrings if passed verbatim. '
                      'This is not an additional model literal or a behavioral equivalence claim.')
    elif kind == 'TYPE_ONLY':
        category = {'kind': 'TYPE_ONLY', 'type_ref': i['type_ref']}
        definition = 'Documented examples of the string type, not additional model categories.'
    else:
        raise ValueError(f'Unsupported semantic group: {kind}')
    return {'category': category, 'definition': definition, 'documented_examples': []}


# Source-bound concept normalization for the Dakkapel replay. The actual
# input propositions remain distinct; we only share the concept definition.
MONUMENT = (
    'Iets is een beschermd monument of archeologisch monument als de gemeente, de '
    'provincie of het Rijk het heeft aangewezen als gemeentelijk monument, provinciaal '
    'monument of rijksmonument. Als er een procedure tot aanwijzing als gemeentelijk, '
    'provinciaal of rijksmonument loopt, is er sprake van een voorbeschermd gemeentelijk '
    'monument, provinciaal monument of rijksmonument.'
)
MONUMENT_SOURCE_PHRASES = (
    'Iets is een beschermd monument of archeologisch monument als de gemeente, de provincie of het Rijk het heeft aangewezen als gemeentelijk monument, provinciaal monument of rijksmonument.',
    'Vul hier ook ‘ja’ in als er een procedure tot aanwijzing als gemeentelijk, provinciaal of rijksmonument loopt.',
    'Dan is er sprake van een zogenoemd ‘voorbeschermd’ gemeentelijk monument, provinciaal monument of rijksmonument.',
)
MONUMENT_NAMES = {
    'werkzaamheden naast vlakbij monument UR',
    'Bbl werkzaamheden op aan _in monument UR',
    'Bbl werkzaamheden uitvoeren op aan _of _in het monument UR',
}
DAKOPBOUW = (
    'Er is volgens de wet sprake van een dakopbouw als de voorkant direct op een gevel '
    'is doorgebouwd en de gevel vanaf de onderzijde doorloopt in het gevelvlak. Het is '
    'ook een dakopbouw als de bovenkant uitkomt boven de bestaande daknok. De daknok '
    'is het hoogste punt van een schuin dak.'
)
DAKOPBOUW_SOURCE_PHRASES = (
    'Is de voorkant direct op een gevel doorgebouwd?',
    'En loopt de gevel vanaf de onderzijde door in het gevelvlak?',
    'Dan is het volgens de wet een dakopbouw.',
    'Het is ook een dakopbouw, als de bovenkant uitkomt boven de bestaande daknok.',
    'De daknok is het hoogste punt van een schuin dak.',
)


def semantics(pkg, i, base):
    domain = base['domain']
    substring_safe = pure_substring_mode(pkg, i, domain)
    groups = OrderedDict((key, group_record(key, domain, i, substring_safe))
                         for key in initial_group_keys(domain))
    shared, trace = [], []
    examples = {}
    is_dakkapel = pkg['model_id'] == 'Outcome - Dakkapel'

    def record(text, disposition, rule, path, raw, keys=(), option=None, normalization=None):
        if disposition == 'SHARED' and text not in shared:
            shared.append(text)
        if disposition == 'OPTION':
            for key in keys:
                if key not in groups:
                    groups[key] = group_record(key, domain, i, substring_safe)
                ex = examples.setdefault((key, option), {'value': option, 'explanations': []})
                if text and text not in ex['explanations']:
                    ex['explanations'].append(text)
        row = {'source_id': 'STTR:' + rule['rule_id'], 'path': list(path),
               'source_sha256': digest(raw), 'source_text': raw, 'component': text,
               'disposition': disposition, 'option': option,
               'groups': [group_record(key, domain, i, substring_safe)['category'] for key in keys]}
        if normalization:
            row['normalization'] = normalization
        trace.append(row)

    for rule in i['rules']:
        if rule.get('question'):
            record('', 'DEFINITION_REVIEW_EVIDENCE', rule, ['question'], rule['question'])
        for op in rule.get('options', []):
            label = op.get('text')
            if not isinstance(label, str):
                continue
            keys = group_keys_for(domain, label, rule, substring_safe)
            record('', 'OPTION' if keys else 'UNRESOLVED_GROUP', rule,
                   ['options', op.get('id')], label, keys, label)
        for path, tag, option, raw in walk(rule.get('metadata', {})):
            if tag in OTHER_SEMANTIC_METADATA:
                # Preserve the documented attachment subject, not workflow
                # behavior or an inferred polarity of attachment/constant flags.
                if tag == 'bijlageType':
                    record('Attachment subject: ' + clean(raw), 'SHARED', rule, path, raw)
                else:
                    record('', 'PRIVATE_INTERFACE_METADATA', rule, path, raw)
                continue
            if IMAGE.search(raw):
                record('', 'IMAGE_NOT_INSPECTED', rule, path, raw, option=option)
            if HEADING.search(raw):
                record('', 'PRIVATE_PRESENTATION_HEADING', rule, path, raw, option=option)
            parts = list(classified_fragments(raw, tag))
            if not parts:
                record('', 'PRIVATE_PRESENTATION_OR_EMPTY', rule, path, raw, option=option)
            # Replace the complete two-paragraph monument explanation with a
            # neutral concept definition; original wording and source hash stay private.
            if (is_dakkapel and i['name'] in MONUMENT_NAMES and option is None
                    and normalized_space(clean(raw)) == normalized_space(' '.join(MONUMENT_SOURCE_PHRASES))):
                record(MONUMENT, 'SHARED', rule, path, raw,
                       normalization='Dakkapel source-bound concept restatement')
                continue
            for text, classification in parts:
                keys = group_keys_for(domain, option, rule, substring_safe) if option is not None else []
                if classification != 'SEMANTIC_CANDIDATE':
                    record(text, classification, rule, path, raw, keys, option)
                    continue
                normalization = None
                if (is_dakkapel and i['name'] == 'dakkapel _of iets anders UR' and option == 'Dakopbouw'
                        and normalized_space(text) == normalized_space(' '.join(DAKOPBOUW_SOURCE_PHRASES))):
                    text = DAKOPBOUW
                    normalization = 'Dakkapel source-bound conjunction-preserving restatement'
                disposition = ('OPTION' if keys else 'UNRESOLVED_GROUP') if option is not None else 'SHARED'
                record(text, disposition, rule, path, raw, keys, option, normalization)

    if is_dakkapel and i['name'] == 'Bbl werkzaamheden uitvoeren op aan _of _in het monument UR':
        peer = next(x for x in pkg['interface_source_metadata']['inputs']
                    if x['name'] == 'werkzaamheden naast vlakbij monument UR')['rules'][0]
        raw = peer['explanation']
        if normalized_space(clean(raw)) != normalized_space(' '.join(MONUMENT_SOURCE_PHRASES)):
            raise ValueError('Monument concept source changed; re-review required')
        record(MONUMENT, 'SHARED', peer, ['explanation'], raw,
               normalization='Shared documented monument concept; no transfer of the other input proposition')

    for (key, _), ex in examples.items():
        groups[key]['documented_examples'].append(ex)
    result = {**base, 'semantic_constraints': shared, 'value_definitions': list(groups.values())}
    return result, {'name': i['name'], 'source_trace': trace, 'pure_substring_mode': substring_safe,
                    'review_required': True}


def build(pkg, d):
    base = old.interface(pkg, d)
    mapped = {i['name']: i for i in d['io_specification']['inputs']}
    inputs, trace = [], []
    for i, b in zip(pkg['interface_source_metadata']['inputs'], base['inputs']):
        v, t = semantics(pkg, i, b)
        t['definition_source_refs'] = mapped[i['name']].get('source_refs', [])
        inputs.append(v)
        trace.append(t)
    return {**base, 'inputs': inputs, 'policy': POLICY}, {
        'model_id': pkg['model_id'], 'inputs': trace,
        'limitations': ('Candidate source excerpts and lexical grouping, not a proof of semantic '
                        'completeness or frontend encoding. Review original source leaves, omitted '
                        'advisory/navigation, uninspected images and ambiguous mappings.'),
    }


def interface(pkg, d):
    return build(pkg, d)[0]
