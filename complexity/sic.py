#!/usr/bin/env python3
"""Reproduce the three candidate semantic integration complexity measures."""
import argparse
import collections
import hashlib
import json
import statistics as st
import zipfile
from pathlib import Path

from metrics_io import CORPUS, groups, read_csv, read_model, require, write_csv


def ranks(values):
    """Average ranks for tied observations."""
    order = sorted(range(len(values)), key=values.__getitem__)
    result = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i + 1
        while j < len(order) and values[order[j]] == values[order[i]]:
            j += 1
        for k in order[i:j]:
            result[k] = (i + 1 + j) / 2
        i = j
    return result


def quantile(values, p):
    ordered = sorted(values)
    i = p * (len(ordered) - 1)
    k = int(i)
    return ordered[k] + (i-k) * (ordered[min(k+1, len(ordered)-1)] - ordered[k])


def measure_model(archive, base):
    model = base['model_id']
    adaptations = read_model(archive, model, 'reference_adaptations')['adaptations']
    law = {x['source_id']: x for x in read_model(archive, model, 'legal_corpus')['provisions']}
    require(len({a['adaptation_id'] for a in adaptations}) == len(adaptations),
            f'Duplicate adaptation ID: {model}')
    row = {key: int(base[key]) for key in ('STL', 'ATL', 'ITL', 'TTL', 'NDC', 'NAC', 'SNC', 'ADC')}
    row = {'model_id': model, 'split': base['split'], **row}
    require(row['TTL'] == row['STL'] + row['ATL'] + row['ITL'], f'TTL mismatch: {model}')
    require(row['NAC'] == sum(a['type'] == 'NORMATIVE_ADAPTATION' for a in adaptations)
            and row['SNC'] == sum(a['type'] == 'SYNTHETIC_NORM' for a in adaptations)
            and len(adaptations) == row['NAC'] + row['SNC'], f'Adaptation count mismatch: {model}')
    counts, edges = [], []
    for adaptation in adaptations:
        source_ids = sorted(set(adaptation['source_ids']))
        require(all(sid in law for sid in source_ids), f'Unmatched legislative anchor: {model}')
        counts.append(dict(model_id=model, adaptation_id=adaptation['adaptation_id'],
                           type=adaptation['type'], source_count=len(source_ids),
                           instruction=adaptation['instruction']))
        for sid in source_ids:
            edges.append(dict(model_id=model, adaptation_id=adaptation['adaptation_id'],
                              type=adaptation['type'], source_id=sid,
                              source_kind=law[sid]['kind'], source_text=law[sid]['text']))
    require(row['ADC'] == len(edges), f'Adaptation link count mismatch: {model}')
    row.update(SIC1=row['NDC'] + row['NAC'],
               SIC2=row['NDC'] + row['NAC'] + row['SNC'],
               SIC3=row['NDC'] + row['ADC'] + row['SNC'])
    return row, counts, edges


def summarize(rows):
    stats, correlations = [], []
    for group, subset in groups(rows):
        for metric in ('TTL', 'NDC', 'SIC1', 'SIC2', 'SIC3'):
            values = [r[metric] for r in subset]
            stats.append(dict(group=group, n=len(values), metric=metric, total=sum(values),
                              min=min(values), q1=quantile(values, .25), median=st.median(values),
                              mean=st.mean(values), q3=quantile(values, .75), max=max(values),
                              sample_sd=st.stdev(values)))
            if metric != 'TTL':
                ttl = [r['TTL'] for r in subset]
                pearson = st.correlation(ttl, values)
                spearman = st.correlation(ranks(ttl), ranks(values))
                correlations.append(dict(group=group, n=len(values), metric=metric, other='TTL',
                                         pearson_r=pearson, spearman_rho=spearman, r2=pearson**2))
    return stats, correlations


def histograms(rows, field):
    return {kind: dict(sorted(collections.Counter(row[field] for row in rows
                                                  if row['type'] == kind).items()))
            for kind in sorted({row['type'] for row in rows})}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--metrics', type=Path, required=True)
    parser.add_argument('--corpus', type=Path, default=CORPUS)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    raw = read_csv(args.metrics)
    require(len(raw) == 81 and len({r['model_id'] for r in raw}) == 81, 'Expected 81 distinct models')
    rows, audit, edges = [], [], []
    with zipfile.ZipFile(args.corpus) as archive:
        require(len([n for n in archive.namelist() if n.endswith('/reference_adaptations.json')]) == len(raw),
                'Corpus/model count mismatch')
        for base in raw:
            row, counts, links = measure_model(archive, base)
            rows.append(row)
            audit.extend(counts)
            edges.extend(links)
    stats, correlations = summarize(rows)
    for name, records in [('sic_model_metrics.csv', rows), ('sic_descriptive.csv', stats),
                          ('sic_correlations.csv', correlations), ('adaptation_source_counts.csv', audit),
                          ('adaptation_source_edges.csv', edges)]:
        write_csv(args.out / name, records)
    summary = {
        'inputs_sha256': {k: hashlib.sha256(v.read_bytes()).hexdigest()
                          for k, v in [('metrics', args.metrics), ('corpus', args.corpus)]},
        'models': len(rows), 'adaptations': len(audit), 'edges': len(edges),
        'source_count_histogram': histograms(audit, 'source_count'),
        'source_kind_histogram': histograms(edges, 'source_kind'),
    }
    (args.out / 'audit_summary.json').write_text(json.dumps(summary, indent=2, sort_keys=True) + '\n')


if __name__ == '__main__':
    main()
