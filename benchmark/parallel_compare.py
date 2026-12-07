#!/usr/bin/env python3
"""Bounded-memory, multi-process differential validation of Graus Drools gold JSONL.

Streams plain .jsonl and .jsonl.gz, distributes bounded batches across processes,
compares *every* decision through the existing compare_reference.compare_row,
retains all aggregate status counts and up to --max-examples detailed discrepancy
records in a separate JSONL. Never builds a giant list or full JSON report in RAM.
"""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, wait, FIRST_COMPLETED
import gzip
import json
from pathlib import Path
import sys
import time

from compare_reference import read_corpus, compare_row

_CORPUS = None
_CACHE = None

def init_worker(corpus):
    global _CORPUS, _CACHE
    _CORPUS = corpus
    _CACHE = {}

def get_model(name):
    if name not in _CACHE:
        _CACHE[name] = read_corpus(_CORPUS, {name})[name]
    return _CACHE[name]

def jsonl_open(path):
    path = str(path)
    return gzip.open(path, 'rt', encoding='utf-8') if path.endswith('.gz') else open(path, 'r', encoding='utf-8')

def worker_batch(rows, max_examples):
    counts = Counter()
    decisions = Counter()
    top = Counter()
    normalized = 0
    examples = []
    models = Counter()
    for row in rows:
        name = row.get('model')
        models[name] += 1
        try:
            record = compare_row(row, *get_model(name))
        except Exception as e:
            record = {'model': name, 'case_id': row.get('case_id'),
                      'status': 'COMPARATOR_ERROR', 'error_type': type(e).__name__, 'error': str(e)}
        counts[record['status']] += 1
        for d in record.get('decisions', []):
            decisions[d['status']] += 1
            normalized += int(bool(d.get('normalization_applied', False)))
        if record.get('top_comparison'):
            top[record['top_comparison']['status']] += 1
        if record['status'] != 'MATCH' and len(examples) < max_examples:
            # Preserve full details of earliest mismatches in the batch.
            examples.append(record)
    return {'cases': dict(counts), 'decisions': dict(decisions),
            'top': dict(top), 'normalized': normalized, 'examples': examples,
            'models': dict(models)}

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--corpus-zip', type=Path, required=True)
    p.add_argument('--gold', type=Path, required=True, help='Drools reference .jsonl or .jsonl.gz')
    p.add_argument('--out', type=Path, default=Path('parallel_summary.json'))
    p.add_argument('--mismatches', type=Path, default=None, help='Detailed mismatch examples (JSONL)')
    p.add_argument('--workers', type=int, default=16)
    p.add_argument('--batch-size', type=int, default=250)
    p.add_argument('--max-pending', type=int, default=0, help='Max batches in flight; default 2*workers')
    p.add_argument('--max-examples-per-batch', type=int, default=10)
    p.add_argument('--max-examples', type=int, default=1000, help='Overall cap for saved mismatch examples')
    p.add_argument('--limit', type=int, default=0, help='Only first N rows (benchmark)')
    p.add_argument('--progress-every', type=int, default=10000)
    args = p.parse_args()
    if args.workers < 1 or args.batch_size < 1 or args.limit < 0 or args.max_examples < 0:
        p.error('workers and batch-size >= 1; limit and max-examples >= 0')
    for path in (args.corpus_zip, args.gold):
        if not path.is_file(): p.error('Missing file: '+str(path))
    max_pending = args.max_pending or args.workers * 2
    if max_pending < 1:p.error('max-pending must be >= 1')
    mismatches_path = args.mismatches or args.out.with_suffix('.mismatches.jsonl')
    args.out.parent.mkdir(parents=True, exist_ok=True)
    mismatches_path.parent.mkdir(parents=True, exist_ok=True)

    case_counts, decision_counts, top_counts, model_counts = Counter(), Counter(), Counter(), Counter()
    normalization_count = 0
    processed, submitted, examples_saved = 0, 0, 0
    t0 = time.monotonic()
    next_progress = args.progress_every if args.progress_every else None

    def absorb(result, fh):
        nonlocal normalization_count, processed, examples_saved, next_progress
        case_counts.update(result['cases'])
        decision_counts.update(result['decisions'])
        top_counts.update(result['top'])
        model_counts.update(result['models'])
        normalization_count += result['normalized']
        processed += sum(result['cases'].values())
        for record in result['examples']:
            if examples_saved >= args.max_examples: break
            fh.write(json.dumps(record, ensure_ascii=False, separators=(',', ':'))+'\n')
            examples_saved += 1
        if next_progress is not None and processed >= next_progress:
            elapsed = time.monotonic() - t0
            print(f'{processed:,} cases | {processed/max(elapsed,.001):,.0f} cases/s | mismatches {processed-case_counts["MATCH"]:,}',
                  file=sys.stderr, flush=True)
            next_progress = processed + args.progress_every

    with ProcessPoolExecutor(max_workers=args.workers, initializer=init_worker,
                             initargs=(str(args.corpus_zip.resolve()),)) as pool, \
            jsonl_open(args.gold) as source, \
            mismatches_path.open('w', encoding='utf-8') as mismatch_out:
        pending = set()
        batch = []
        n_read = 0
        for line in source:
            if not line.strip(): continue
            row = json.loads(line)
            batch.append(row)
            n_read += 1
            if len(batch) >= args.batch_size:
                pending.add(pool.submit(worker_batch, batch, args.max_examples_per_batch))
                submitted += len(batch)
                batch = []
                if len(pending) >= max_pending:
                    done, pending = wait(pending, return_when=FIRST_COMPLETED)
                    for future in done:
                        absorb(future.result(), mismatch_out)
            if args.limit and n_read >= args.limit: break
        if batch:
            pending.add(pool.submit(worker_batch, batch, args.max_examples_per_batch))
            submitted += len(batch)
        while pending:
            done, pending = wait(pending, return_when=FIRST_COMPLETED)
            for future in done: absorb(future.result(), mismatch_out)

    elapsed = time.monotonic()-t0
    summary = {
        'cases': processed, 'cases_status': dict(case_counts),
        'decisions_status': dict(decision_counts),
        'top_decisions_status': dict(top_counts),
        'collect_singleton_normalizations': normalization_count,
        'valid_reference_cases': processed - case_counts['INVALID_REFERENCE'] - case_counts['SOURCE_HASH_MISMATCH'],
        'models': len(model_counts), 'model_case_counts': dict(sorted(model_counts.items())),
        'workers': args.workers, 'batch_size': args.batch_size,
        'elapsed_seconds': round(elapsed,3), 'cases_per_second': round(processed / max(elapsed, 0.001), 2),
        'mismatch_examples_saved': examples_saved,
        'mismatch_examples_file': str(mismatches_path),
        'mismatch_examples_truncated': processed - case_counts['MATCH'] > examples_saved,
        'normalization_scope': 'reference COLLECT without aggregation; scalar -> singleton list only',
        'collect_list_equality': 'multiset (duplicate-preserving)',
        'source': str(args.gold)
    }
    args.out.write_text(json.dumps(summary, ensure_ascii=False, indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in summary.items() if k!='model_case_counts'}, ensure_ascii=False,indent=2))
    if case_counts['MATCH'] != processed: return 2
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
