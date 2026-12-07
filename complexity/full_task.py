#!/usr/bin/env python3
"""Measure substantive task text and correlations without LLM calls."""
import argparse
import collections
import statistics as st
import zipfile
from pathlib import Path

from legal_complexity import word_count
from metrics_io import CORPUS, groups, read_csv, read_model, require, write_csv

METRICS = 'STL ATL ITL TTL NDC CC RC AC NAC SNC IC VIC PIC ADC'.split()


def text_fields(interface, adaptations):
    """Yield the substantive text fields, in the original measurement order."""
    for adaptation in adaptations:
        yield 'ATL', adaptation['adaptation_id'], 'instruction', adaptation['instruction']
    for item in interface['inputs'] + [interface['output']]:
        name = item['name']
        yield 'ITL', name, 'definition', item['definition']
        for index, value in enumerate(item.get('value_definitions', [])):
            yield 'ITL', name, f'value_definitions[{index}].definition', value['definition']
        for index, constraint in enumerate(item.get('semantic_constraints', [])):
            yield 'ITL', name, f'semantic_constraints[{index}]', constraint


def measure_model(archive, base):
    model = base['model_id']
    interface = read_model(archive, model, 'interface_contract')
    adaptations = read_model(archive, model, 'reference_adaptations')['adaptations']
    legal = read_model(archive, model, 'legal_corpus')
    require(interface['model_id'] == model, f'Interface/model mismatch: {model}')

    row = {key: int(base[key]) for key in ('STL', 'NDC', 'CC', 'RC')}
    row.update(model_id=model, split=base['split'], ATL=0, ITL=0)
    fields = []
    for layer, item, field, text in text_fields(interface, adaptations):
        require(isinstance(text, str), f'Non-text field: {model}/{field}')
        words = word_count(text)
        row[layer] += words
        fields.append(dict(model_id=model, layer=layer, item=item,
                           field=field, words=words, text=text))

    row['TTL'] = row['STL'] + row['ATL'] + row['ITL']
    row['AC'] = len(adaptations)
    row['NAC'] = sum(a['type'] == 'NORMATIVE_ADAPTATION' for a in adaptations)
    row['SNC'] = sum(a['type'] == 'SYNTHETIC_NORM' for a in adaptations)
    require(row['NAC'] + row['SNC'] == row['AC'] == int(base['adaptation_count']),
            f'Adaptation count mismatch: {model}')

    inputs = interface['inputs']
    row['IC'] = len(inputs)
    row['VIC'] = sum(i['operational_semantics']['classification'] == 'VALUE_SENSITIVE'
                     for i in inputs)
    row['PIC'] = sum(i['operational_semantics']['classification'] == 'PRESENCE_ONLY_STATICALLY_PROVEN'
                     for i in inputs)
    require(row['VIC'] + row['PIC'] == row['IC'], f'Input classification mismatch: {model}')
    ids = {p['source_id'] for p in legal['provisions']}
    edges = {(a['adaptation_id'], sid) for a in adaptations for sid in a['source_ids']}
    row['ADC'] = sum(sid in ids for _, sid in edges)
    row['ADC_unmatched'] = len(edges) - row['ADC']
    return row, fields


def summarize(rows):
    descriptive, correlations = [], []
    for group, subset in groups(rows):
        require(bool(subset), f'Empty subset: {group}')
        for metric in METRICS:
            values = [row[metric] for row in subset]
            descriptive.append(dict(group=group, n=len(values), metric=metric,
                                    total=sum(values), min=min(values), median=st.median(values),
                                    mean=round(st.mean(values), 6), max=max(values)))
        for metric in METRICS:
            for other in METRICS:
                try:
                    r = st.correlation([x[metric] for x in subset], [x[other] for x in subset])
                except st.StatisticsError:
                    r = None
                correlations.append(dict(group=group, metric=metric, other=other,
                                         pearson_r=None if r is None else round(r, 9),
                                         r2=None if r is None else round(r*r, 9)))
    return descriptive, correlations


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--corpus', type=Path, default=CORPUS)
    parser.add_argument('--source-metrics', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    rows, fields = [], []
    with zipfile.ZipFile(args.corpus) as archive:
        for base in read_csv(args.source_metrics):
            row, counted = measure_model(archive, base)
            rows.append(row)
            fields.extend(counted)
    require(len(rows) == 81 and len({r['model_id'] for r in rows}) == 81, 'Expected 81 distinct models')
    descriptive, correlations = summarize(rows)
    for name, records in [('full_task_metrics.csv', rows), ('counted_fields.csv', fields),
                          ('descriptive.csv', descriptive), ('correlations.csv', correlations)]:
        write_csv(args.out / name, records)
    print('Totals', {m: sum(r[m] for r in rows) for m in METRICS},
          'unmatched ADC', sum(r['ADC_unmatched'] for r in rows))
    print('Subsets', collections.Counter(r['split'] for r in rows))


if __name__ == '__main__':
    main()
