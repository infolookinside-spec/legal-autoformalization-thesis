#!/usr/bin/env python3
"""Measure source-only complexity and reconstruct observable normative dependencies."""
import argparse
import subprocess
import sys
from pathlib import Path

import legal_complexity as lc
import ndc
from metrics_io import CORPUS, INPUTS, ROOT, read_csv, require


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--corpus', type=Path, default=CORPUS)
    parser.add_argument('--model-split', type=Path, default=INPUTS / 'model_split.csv')
    parser.add_argument('--sources', type=Path, default=ROOT / 'sources')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)

    corpora = ndc.readzip(args.corpus)
    split = {row['model_id']: row for row in read_csv(args.model_split)}
    require(len(corpora) == len(split) == 81 and
            {c['model_id'] for c in corpora} == set(split), 'Corpus/split mismatch')
    rows, occurrences = [], []
    for corpus in corpora:
        model = corpus['model_id']
        row, spans = lc.measure_model(model, corpus['provisions'], {},
                                      'EXPORTED_LEGAL_CORPUS_OPERATOR_SUPPLIED')
        row.update({key: split[model][key] for key in ('subset', 'split')})
        row['adaptation_count'] = int(split[model]['adaptation_count'])
        rows.append(row)
        occurrences.extend(spans)

    ndc.csvout(out / 'complexity_metrics.csv', rows)
    ndc.csvout(out / 'complexity_occurrences.csv', occurrences)
    subprocess.run([
        sys.executable, str(Path(__file__).with_name('ndc.py')),
        '--corpus', str(args.corpus), '--complexity', str(out / 'complexity_metrics.csv'),
        '--sources', str(args.sources), '--out', str(out),
    ], check=True)
    print('Completed source metrics:', out)


if __name__ == '__main__':
    main()
