"""Development-only comparison of history-conditioned and peer residual models."""
import argparse
import hashlib
import json
from pathlib import Path
import re

import numpy as np
import pandas as pd
import sklearn

from compare_public_features import ROOT, TARGET, metrics, read_rows, screen, windows
from compare_past_trade_features import development_rows, pooled_results
from evaluate_frozen_candidate import stress_partitions
from prepare_history_dataset import OUTPUT
from prepare_public_road_attributes import ROAD_COLUMNS, ROAD_FILE, MANIFEST
from segmented_trade_models import frames, predict_bundle

PROTOCOL = 'model_training/segmented_protocol_20261102.json'
REPORT = 'reports/segmented_model_20261102'
INPUTS = {OUTPUT, ROAD_FILE, MANIFEST, 'model_training/past_trade_protocol_20261101.json'}


def validate_protocol(protocol):
    if (protocol['region_code'] != '43113' or protocol['development_end_exclusive'] != '2026-07-01'
            or protocol['candidates'] != ['history_forest', 'peer_ratio', 'residual_all', 'split_residual']
            or set(protocol['inputs_sha256']) != INPUTS
            or any(protocol[k] for k in ['score_reserved_rows', 'use_reserved_rows_as_reference',
                    'write_per_trade_features_or_predictions', 'serialize_models', 'change_serving_model'])
            or protocol['stress']['evaluation_end_exclusive'] > protocol['development_end_exclusive']
            or protocol['minimum_warm_training_rows'] < 1):
        raise ValueError('Only the frozen development experiment is permitted')


def attach_roads(data, attributes, all_source_ids):
    if not attributes or any(set(row) != set(ROAD_COLUMNS) for row in attributes):
        raise ValueError('Unexpected public road-attribute schema')
    ids = [row['source_csv_row'] for row in attributes]
    if len(ids) != len(set(ids)) or set(ids) != set(all_source_ids):
        raise ValueError('Road attributes must cover the exact source row set once')
    for row in attributes:
        code, provided = row['public_road_code'], row['public_road_code_provided']
        if not ((provided == '1' and re.fullmatch(r'\d{12}', code)) or (provided == '0' and code == '')):
            raise ValueError('Invalid road presence/code pair')
    return data.merge(pd.DataFrame(attributes), on='source_csv_row', how='left', validate='one_to_one', sort=False)


def partition_iterator(data, protocol, stress_mode):
    if stress_mode:
        for group, train, held in stress_partitions(data, protocol['stress']):
            yield {'group': group}, train, held
    else:
        for start, train, held in windows(data, protocol):
            yield {'validation_start': start}, train, held


def evaluate(data, protocol, stress_mode=False):
    pooled = {name: {'actual': [], 'prediction': [], 'unseen': [], 'has_history': []}
              for name in protocol['candidates']}
    folds, row_ids, complex_ids = [], set(), set()
    minimum = protocol['history_features']['minimum_complex_trades']
    for label, training, evaluation in partition_iterator(data, protocol, stress_mode):
        train, held = frames(training, evaluation, protocol)
        if stress_mode and (held['hist_complex_count'].ne(0).any()
                            or set(train['aptSeq']) & set(held['aptSeq'])):
            raise ValueError('Held apartment IDs entered model/reference training')
        ids = set(held['source_csv_row'])
        if row_ids & ids: raise ValueError('An evaluation row was scored twice')
        row_ids.update(ids); complex_ids.update(held['aptSeq'])
        predictions, routing = predict_bundle(train, held, protocol)
        fold = {'partition': {**label, 'train_rows': len(train),
                             'train_end': train['contract_date'].max().date().isoformat(),
                             'validation_end': held['contract_date'].max().date().isoformat()},
                'routing': routing, 'peer_anchor_coverage': {
                    str(level): int(held['peer_anchor_level'].eq(level).sum()) for level in range(5)},
                'missing_public_road_rows': int(held['peer_road_code_missing'].sum()), 'results': {}}
        for name, prediction in predictions.items():
            fold['results'][name] = metrics(held[TARGET], prediction)
            values = pooled[name]
            values['actual'].extend(held[TARGET]); values['prediction'].extend(prediction)
            values['unseen'].extend(~held['aptSeq'].isin(train['aptSeq']))
            values['has_history'].extend(held['hist_complex_count'].ge(minimum))
        folds.append(fold)
        print('Completed', 'stress' if stress_mode else 'temporal', label, flush=True)
    results = pooled_results(pooled, folds)
    for name, values in pooled.items():
        actual, prediction, warm = np.array(values['actual']), np.array(values['prediction']), np.array(values['has_history'])
        results[name]['history_groups'] = {key: metrics(actual[mask], prediction[mask]) if mask.any() else None
            for key, mask in [('supported_history', warm), ('unsupported_history', ~warm)]}
    if stress_mode:
        expected = data[data['contract_date'].ge(protocol['stress']['evaluation_start'])
                        & data['contract_date'].lt(protocol['stress']['evaluation_end_exclusive'])]
        if row_ids != set(expected['source_csv_row']): raise ValueError('Stress coverage mismatch')
    return {'results': results, 'partitions': folds, 'evaluation_complex_ids': len(complex_ids)}


def verify_inputs(root, protocol):
    for name in INPUTS:
        if hashlib.sha256((Path(root) / name).read_bytes()).hexdigest() != protocol['inputs_sha256'][name]:
            raise ValueError('A pinned input changed')


def run(root=ROOT):
    root = Path(root); output = root / REPORT / 'validation.json'
    if output.exists(): raise ValueError('The experiment already has a recorded result')
    protocol = json.loads((root / PROTOCOL).read_text())
    validate_protocol(protocol); verify_inputs(root, protocol)
    protected = ['backend/model.pkl', 'backend/metadata.json',
                 'model_training/data/apt_trade_heungdeok_raw.csv', 'model_training/data/apt_trade_heungdeok_clean.csv']
    before = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in protected}
    source = read_rows(root / OUTPUT)
    data, excluded = development_rows(source, protocol)
    data = attach_roads(data, read_rows(root / ROAD_FILE), [row['source_csv_row'] for row in source])
    temporal = evaluate(data, protocol)
    group = evaluate(data, protocol, stress_mode=True)
    screening = screen({'baseline': temporal['results'][protocol['primary_comparator']],
                        **{k: v for k, v in temporal['results'].items() if k != protocol['primary_comparator']}}, protocol)
    verify_inputs(root, protocol)
    if before != {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in protected}:
        raise ValueError('Protected artifacts changed')
    report = {'protocol': protocol, 'protocol_sha256': hashlib.sha256((root / PROTOCOL).read_bytes()).hexdigest(),
              'sklearn_version': sklearn.__version__, 'development_rows': len(data),
              'reserved_rows_not_scored_or_referenced': excluded,
              'temporal': temporal, 'group_stress': group, 'screening': screening,
              'existing_artifacts_sha256': before, 'serving_model_unchanged': True,
              'restricted_inputs_read': False, 'model_files_written': False,
              'per_trade_features_or_predictions_written': False,
              'limits': ['Previously inspected development periods; no new blind future result.',
                         'Contract-date buffers do not establish historical reporting/revision availability.',
                         'Public road codes are not coordinates or verified historical road locations.',
                         'Similarity thresholds and support counts are fixed heuristics, not confidence levels.',
                         'Apartment IDs may not uniquely identify physical complexes.',
                         'Learned global fallbacks are model parameters, not observed historical prices.']}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    for name, result in temporal['results'].items():
        print(name, 'development MAE:', round(result['pooled']['mae_manwon'], 3),
              'within 10%:', round(result['pooled']['within_10_percent_rate'] * 100, 2))
    return report


if __name__ == '__main__':
    argparse.ArgumentParser(description=__doc__).parse_args()
    try: run()
    except (ValueError, KeyError, OSError):
        raise SystemExit('Segmented comparison stopped: verify fixed inputs or read the recorded result; no source rows printed.') from None
