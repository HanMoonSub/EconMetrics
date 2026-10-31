"""Compare training-pool-only past trade statistics on development dates.

July-September prices never enter model fitting, feature references or metrics.
No fitted model or per-trade derived table is written.
"""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

from compare_history_features import estimator
from compare_public_features import BASE, ROOT, TARGET, metrics, read_rows, screen, validate_trades, windows
from evaluate_frozen_candidate import stress_partitions
from past_trade_features import FEATURES, HistoryConfig, PastTradeIndex
from prepare_history_dataset import OUTPUT

PROTOCOL = 'model_training/past_trade_protocol_20261101.json'
REPORT = 'reports/past_trade_features_20261101'
INPUTS = {OUTPUT, 'model_training/history_experiment_protocol.json', 'model_training/holdout_evaluation_protocol.json'}


def validate_protocol(protocol):
    forbidden = ['score_reserved_rows', 'use_reserved_rows_as_reference',
                 'write_per_trade_features_or_predictions', 'serialize_models', 'change_serving_model']
    if (protocol['region_code'] != '43113' or any(protocol[key] for key in forbidden)
            or set(protocol['inputs_sha256']) != INPUTS
            or protocol['candidates'] != ['baseline', 'dong', 'history_anchor', 'history_forest']
            or protocol['development_end_exclusive'] != '2026-07-01'
            or protocol['stress']['evaluation_end_exclusive'] > protocol['development_end_exclusive']):
        raise ValueError('Only fixed development comparisons and public inputs are permitted')
    HistoryConfig(**protocol['history_features'])


def development_rows(rows, protocol):
    # Check dates before selecting, but do not inspect reserved targets.
    dates = pd.to_datetime([row['contract_date'] for row in rows], errors='raise')
    if pd.isna(dates).any():
        raise ValueError('Missing contract dates')
    selected = [row for row, day in zip(rows, dates) if day < pd.Timestamp(protocol['development_end_exclusive'])]
    data = validate_trades(selected, protocol)
    data['dong_code'] = data['sggCd'] + data['umdCd']
    return data, len(rows) - len(selected)


def history_estimator(parameters):
    features = ColumnTransformer([
        ('numeric', SimpleImputer(strategy='median', add_indicator=True, keep_empty_features=True), BASE + FEATURES),
        ('dong', OneHotEncoder(handle_unknown='ignore', sparse_output=False), ['dong_code'])], remainder='drop')
    return Pipeline([('features', features), ('forest', RandomForestRegressor(**parameters))])


def history_frames(train, evaluation, config):
    # The same training-only reference index serves both dataframes.
    index = PastTradeIndex(train, config)
    train_features = index.transform(train)
    eval_features = index.transform(evaluation)
    return pd.concat([train, train_features], axis=1), pd.concat([evaluation, eval_features], axis=1)


def predict(train, evaluation, candidate, parameters):
    if candidate in {'baseline', 'dong'}:
        model, columns = estimator(candidate, parameters)
        model.fit(train[columns], train[TARGET])
        result = model.predict(evaluation[columns])
    elif candidate == 'history_anchor':
        # This fallback is a parameter learned from training labels, never query labels.
        fallback = float(np.median(train[TARGET] / train['area']))
        unit = evaluation['hist_anchor_ppsm'].fillna(fallback)
        result = (evaluation['area'] * unit).to_numpy()
    elif candidate == 'history_forest':
        model = history_estimator(parameters)
        columns = BASE + FEATURES + ['dong_code']
        model.fit(train[columns], train[TARGET])
        result = model.predict(evaluation[columns])
    else:
        raise ValueError('Unknown past-trade candidate')
    if not np.isfinite(result).all() or np.any(result <= 0):
        raise ValueError('Invalid predictions')
    return result


def coverage(features):
    levels = features['hist_anchor_level']
    return {'rows': len(features), 'supported_complex_rows': int(levels.eq(3).sum()),
            'dong_fallback_rows': int(levels.eq(2).sum()), 'region_fallback_rows': int(levels.eq(1).sum()),
            'no_supported_history_rows': int(levels.eq(0).sum()),
            'any_complex_history_rows': int(features['hist_complex_count'].gt(0).sum())}


def pooled_results(pooled, folds):
    results = {}
    for name, values in pooled.items():
        actual, prediction, unseen = np.array(values['actual']), np.array(values['prediction']), np.array(values['unseen'])
        groups = {label: metrics(actual[mask], prediction[mask]) if mask.any() else None
                  for label, mask in [('seen_complex', ~unseen), ('unseen_complex', unseen)]}
        results[name] = {'pooled': metrics(actual, prediction), 'complex_groups': groups,
                         'folds': [{**fold['partition'], **fold['results'][name]} for fold in folds]}
    return results


def compare(data, protocol):
    config = HistoryConfig(**protocol['history_features'])
    pooled = {name: {'actual': [], 'prediction': [], 'unseen': []} for name in protocol['candidates']}
    folds = []
    for start, training, evaluation in windows(data, protocol):
        train, held = history_frames(training, evaluation, config)
        unseen = (~held['aptSeq'].isin(train['aptSeq'])).tolist()
        fold = {'partition': {'validation_start': start, 'train_rows': len(train),
                              'train_end': train['contract_date'].max().date().isoformat(),
                              'validation_end': held['contract_date'].max().date().isoformat()},
                'history_coverage': coverage(held), 'results': {}}
        for candidate, values in pooled.items():
            prediction = predict(train, held, candidate, protocol['forest'])
            fold['results'][candidate] = metrics(held[TARGET], prediction)
            values['actual'].extend(held[TARGET]); values['prediction'].extend(prediction); values['unseen'].extend(unseen)
        folds.append(fold)
        print('Development window completed:', start, flush=True)
    results = pooled_results(pooled, folds)
    screening = screen({'baseline': results[protocol['primary_comparator']],
                        **{name: results[name] for name in ['history_anchor', 'history_forest']}}, protocol)
    return {'results': results, 'windows': folds, 'against_dong_screening': screening}


def stress(data, protocol):
    config = HistoryConfig(**protocol['history_features'])
    pooled = {name: {'actual': [], 'prediction': [], 'unseen': []} for name in protocol['candidates']}
    folds, seen_ids, complex_ids = [], set(), set()
    for group, training, evaluation in stress_partitions(data, protocol['stress']):
        train, held = history_frames(training, evaluation, config)
        if held['hist_complex_count'].ne(0).any():
            raise ValueError('Held complex IDs leaked into the statistics reference pool')
        ids = set(held['source_csv_row'])
        if seen_ids & ids:
            raise ValueError('A stress row was evaluated twice')
        seen_ids.update(ids); complex_ids.update(held['aptSeq'])
        fold = {'partition': {'group': group, 'train_rows': len(train), 'rows': len(held),
                              'train_end': train['contract_date'].max().date().isoformat()},
                'history_coverage': coverage(held), 'complex_id_overlap': 0, 'results': {}}
        for candidate, values in pooled.items():
            prediction = predict(train, held, candidate, protocol['forest'])
            fold['results'][candidate] = metrics(held[TARGET], prediction)
            values['actual'].extend(held[TARGET]); values['prediction'].extend(prediction); values['unseen'].extend([True] * len(held))
        folds.append(fold)
        print('Identifier-disjoint stress group completed:', group, flush=True)
    expected = data[data['contract_date'].ge(protocol['stress']['evaluation_start'])
                    & data['contract_date'].lt(protocol['stress']['evaluation_end_exclusive'])]
    if seen_ids != set(expected['source_csv_row']):
        raise ValueError('Stress partitions did not cover every development row exactly once')
    return {'results': pooled_results(pooled, folds), 'groups': folds,
            'evaluation_complex_ids': len(complex_ids), 'held_complex_reference_rows': 0}


def verify_inputs(root, protocol):
    for name in INPUTS:
        if hashlib.sha256((Path(root) / name).read_bytes()).hexdigest() != protocol['inputs_sha256'][name]:
            raise ValueError('A fixed input changed')


def run(root=ROOT):
    root = Path(root); output = root / REPORT / 'validation.json'
    if output.exists():
        raise ValueError('Read the recorded experiment instead of overwriting its results')
    protocol = json.loads((root / PROTOCOL).read_text())
    validate_protocol(protocol); verify_inputs(root, protocol)
    protected = ['backend/model.pkl', 'backend/metadata.json',
                 'model_training/data/apt_trade_heungdeok_raw.csv', 'model_training/data/apt_trade_heungdeok_clean.csv']
    before = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in protected}
    data, reserved_count = development_rows(read_rows(root / OUTPUT), protocol)
    temporal = compare(data, protocol)
    group_stress = stress(data, protocol)
    verify_inputs(root, protocol)
    if before != {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in protected}:
        raise ValueError('Serving or source artifacts changed')
    report = {'protocol': protocol, 'protocol_sha256': hashlib.sha256((root / PROTOCOL).read_bytes()).hexdigest(),
              'sklearn_version': sklearn.__version__, 'development_rows': len(data),
              'reserved_rows_not_scored_or_used_as_history': reserved_count,
              'temporal': temporal, 'group_stress': group_stress,
              'restricted_inputs_read': False, 'serving_artifacts_unchanged': True,
              'existing_artifacts_sha256': before, 'model_files_written': False,
              'per_trade_features_or_predictions_written': False,
              'limits': ['Contract-date lag does not establish historical reporting/correction availability.',
                         'Development periods and grouping were inspected in prior experiments; not a new blind evaluation.',
                         'Fixed training reference pools exclude all evaluation labels, even when they become older during a window.',
                         'Apartment identifiers are not fully verified physical-complex identities.',
                         'Training-only learned imputation/fallback parameters are not historical observed statistics.',
                         'Past unit-price association is not a causal effect or an individual price guarantee.']}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    for name, value in temporal['results'].items():
        print(name, 'development MAE:', round(value['pooled']['mae_manwon'], 3),
              'within 10%:', round(value['pooled']['within_10_percent_rate'] * 100, 2))
    return report


if __name__ == '__main__':
    argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        run()
    except (ValueError, KeyError, OSError):
        raise SystemExit('Past-trade comparison stopped: check fixed inputs or read the existing report; no source rows printed.') from None
