"""Compare public dong/rate features only after a complete history expansion.

Uses fixed rolling development windows. Keeps July-September out of model
selection and never writes a fitted model or replaces serving artifacts.
"""
import argparse
from datetime import date, timedelta
from decimal import Decimal
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestRegressor
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

from compare_public_features import BASE, ROOT, TARGET, metrics, read_rows, screen, validate_trades, windows
from prepare_history_dataset import OUTPUT, PROTOCOL, REPORT

RATES = 'data/external/macro_expanded_20261031/bok_rate_events.csv'
RATE = 'base_rate_pct'


def join_rates(data, events):
    if not events:
        raise ValueError('Missing rate history')
    seen = set()
    for event in events:
        changed = date.fromisoformat(event['change_date'])
        available = date.fromisoformat(event['available_from'])
        value = Decimal(event['value_pct'])
        if (available != changed + timedelta(days=1) or changed in seen
                or not value.is_finite() or not 0 <= value <= 50):
            raise ValueError('Invalid rate history')
        seen.add(changed)
    result = data.copy()
    values, available_dates = [], []
    for day in data['contract_date'].dt.date:
        prior = [event for event in events if date.fromisoformat(event['available_from']) <= day]
        if not prior:
            raise ValueError('Rate history needs an anchor before the first trade')
        chosen = max(prior, key=lambda event: event['change_date'])
        values.append(float(chosen['value_pct'])); available_dates.append(chosen['available_from'])
    result[RATE] = values
    result['rate_available_from'] = pd.to_datetime(available_dates)
    if result['rate_available_from'].gt(result['contract_date']).any():
        raise ValueError('Future rate attached to a trade')
    return result


def estimator(candidate, parameters):
    if candidate not in {'baseline', 'dong', 'rate', 'dong_rate'}:
        raise ValueError('Unknown expanded-history candidate')
    numeric = BASE + ([RATE] if candidate in {'rate', 'dong_rate'} else [])
    categorical = ['dong_code'] if candidate in {'dong', 'dong_rate'} else []
    transformers = [('numeric', 'passthrough', numeric)]
    if categorical:
        transformers.append(('dong', OneHotEncoder(handle_unknown='ignore', sparse_output=False), categorical))
    model = Pipeline([('features', ColumnTransformer(transformers, remainder='drop')),
                      ('forest', RandomForestRegressor(**parameters))])
    return model, numeric + categorical


def compare(data, events, protocol):
    if protocol['serialize_models'] or protocol['score_reserved_rows'] or protocol['change_serving_model']:
        raise ValueError('Expanded development comparison cannot deploy models or score reserved data')
    if protocol['training_gap_days'] < 0:
        raise ValueError('Training gap cannot be negative')
    reserved = data['contract_date'].ge(protocol['development_end_exclusive'])
    development = join_rates(data[~reserved].copy(), events)
    if development[RATE].nunique() < 2:
        raise ValueError('Expanded training history still has no rate variation')
    development['dong_code'] = development['sggCd'] + development['umdCd']
    results = {}
    for candidate in protocol['candidates']:
        actual, predicted, unseen, fold_results = [], [], [], []
        for start, train, validation in windows(development, protocol):
            if train[RATE].nunique() < 2:
                raise ValueError('Each training window must contain multiple rate levels')
            model, columns = estimator(candidate, protocol['forest'])
            model.fit(train[columns], train[TARGET])
            prediction = model.predict(validation[columns])
            unseen_mask = ~validation['aptSeq'].isin(train['aptSeq'])
            fold_results.append({'validation_start': start,
                                 'train_start': train['contract_date'].min().date().isoformat(),
                                 'train_end': train['contract_date'].max().date().isoformat(),
                                 'train_rows': len(train),
                                 'train_rate_levels': sorted(train[RATE].unique().tolist()),
                                 'validation_end': validation['contract_date'].max().date().isoformat(),
                                 'unseen_complex_rows': int(unseen_mask.sum()),
                                 **metrics(validation[TARGET], prediction)})
            actual.extend(validation[TARGET]); predicted.extend(prediction); unseen.extend(unseen_mask)
        actual, predicted, unseen = np.array(actual), np.array(predicted), np.array(unseen)
        groups = {name: metrics(actual[mask], predicted[mask]) if mask.any() else None
                  for name, mask in [('seen_complex', ~unseen), ('unseen_complex', unseen)]}
        results[candidate] = {'features': columns, 'folds': fold_results,
                              'pooled': metrics(actual, predicted), 'complex_groups': groups}
    return {'development_rows': len(development), 'reserved_rows_not_scored': int(reserved.sum()),
            'development_rate_levels': sorted(development[RATE].unique().tolist()),
            'results': results, 'screening': screen(results, protocol),
            'incremental_rate_screening': screen({'baseline': results['dong'],
                                                   'dong_rate': results['dong_rate']}, protocol)}


def run(root=ROOT):
    root = Path(root)
    protocol = json.loads((root / PROTOCOL).read_text())
    prepared = root / OUTPUT
    info = json.loads((root / REPORT / 'collection_validation.json').read_text())
    if (info['collection']['complete'] is not True
            or info['collection']['start_month'] != protocol['collection_start_month']
            or info['collection']['end_month'] != protocol['collection_end_month']
            or info['collection']['region_code'] != protocol['region_code']
            or hashlib.sha256(prepared.read_bytes()).hexdigest() != info['prepared_sha256']):
        raise ValueError('Complete verified history and matching hash required')
    names = ['backend/model.pkl', 'backend/metadata.json']
    before = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in names}
    data = validate_trades(read_rows(prepared), protocol)
    comparison = compare(data, read_rows(root / RATES), protocol)
    if before != {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in names}:
        raise ValueError('Serving files changed')
    comparison.update(protocol=protocol, sklearn_version=sklearn.__version__,
        inputs_sha256={name: hashlib.sha256((root / name).read_bytes()).hexdigest()
                       for name in [OUTPUT, RATES, PROTOCOL]}, serving_artifacts_sha256=before,
        serving_artifacts_unchanged=True, restricted_inputs_read=False,
        model_files_written=False, per_trade_predictions_written=False,
        limits=['Development comparison, not causal identification or deployment approval.',
                'Thirty-day reporting buffer does not establish historical label/correction availability.',
                'July/August previously evaluated; September remains unscored and provisional.',
                'Repeated trades and calendar/rate correlation limit independence and interpretation.'])
    (root / REPORT / 'model_comparison.json').write_text(json.dumps(comparison, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    for name, result in comparison['results'].items():
        print(name, 'development MAE:', round(result['pooled']['mae_manwon'], 3))
    return comparison


if __name__ == '__main__':
    argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        run()
    except (ValueError, KeyError, OSError):
        raise SystemExit('Expanded comparison stopped: complete verified history is required; no model or result has been fabricated.') from None
