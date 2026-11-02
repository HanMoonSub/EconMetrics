"""Post-hoc support diagnosis of the fixed split candidate on development only.

No hyperparameter search, model serialization, or reserved-period scoring.
Reconstructs only the two selected paths; asserts archived aggregate equality.
"""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn

from compare_public_features import ROOT, TARGET, metrics, read_rows, windows
from compare_past_trade_features import development_rows
from compare_segmented_models import PROTOCOL as MODEL_PROTOCOL, attach_roads, validate_protocol as validate_model, verify_inputs
from past_trade_features import DAY
from prediction_support import HISTORY_GROUPS, PEER_SCOPES, describe_support
from prepare_history_dataset import OUTPUT
from prepare_public_road_attributes import ROAD_FILE
from segmented_trade_models import COLD_NUMERIC, WARM_NUMERIC, fit_ratio, frames, with_anchors

PROTOCOL = 'model_training/support_diagnostic_protocol_20261102.json'
REPORT = 'reports/history_support_20261102'
PRIOR_REPORT = 'reports/segmented_model_20261102/validation.json'


def validate_protocol(diagnostic, model):
    validate_model(model)
    if (diagnostic['candidate'] != 'split_residual'
            or diagnostic['history_groups'] != list(HISTORY_GROUPS)
            or diagnostic['history_threshold'] != 3
            or model['history_features']['minimum_complex_trades'] != 3
            or any(diagnostic[key] for key in ['tune_models', 'select_new_candidate', 'score_reserved_rows',
                'use_reserved_rows_as_reference', 'serialize_models', 'write_per_trade_rows', 'change_serving_model'])
            or diagnostic['analysis_period_end_exclusive'] != '2026-07-01'):
        raise ValueError('Only fixed development support diagnosis is permitted')


def fixed_split_prediction(train, held, protocol):
    """Exactly the split_residual path; omit unrelated comparison model fits."""
    fallback = float(np.median(train[TARGET] / train['area']))
    warm_train, cold_train, training_mask = with_anchors(train, fallback, 3)
    warm_held, cold_held, evaluation_mask = with_anchors(held, fallback, 3)
    cold = fit_ratio(cold_train, (cold_train['area'] * cold_train['model_anchor_ppsm']).to_numpy(),
                     COLD_NUMERIC, protocol['forest'])
    prediction = (cold.predict(cold_held[COLD_NUMERIC + ['dong_code']])
                  * (cold_held['area'] * cold_held['model_anchor_ppsm']).to_numpy())
    warm_fitted = int(training_mask.sum()) >= protocol['minimum_warm_training_rows']
    if warm_fitted:
        selected = warm_train.loc[training_mask]
        warm = fit_ratio(selected, (selected['area'] * selected['model_anchor_ppsm']).to_numpy(),
                         WARM_NUMERIC, protocol['forest'])
        if evaluation_mask.any():
            selected = warm_held.loc[evaluation_mask]
            prediction[evaluation_mask] = (warm.predict(selected[WARM_NUMERIC + ['dong_code']])
                * (selected['area'] * selected['model_anchor_ppsm']).to_numpy())
    if not np.isfinite(prediction).all() or np.any(prediction <= 0):
        raise ValueError('Invalid reconstructed predictions')
    return prediction, warm_fitted


def independent_counts(training, held, protocol):
    """Full-array oracle: no PastTradeIndex/cache/searchsorted or query prices."""
    dates = training['contract_date'].astype('int64').to_numpy()
    identifiers = training['aptSeq'].to_numpy()
    config = protocol['history_features']
    return np.array([int(((identifiers == row.aptSeq)
        & (dates >= row.contract_date.value - config['lookback_days'] * DAY)
        & (dates < row.contract_date.value - config['minimum_age_days'] * DAY)).sum())
        for row in held[['contract_date', 'aptSeq']].itertuples(index=False)])


def group_summary(actual, prediction, ids, unseen, mask):
    count = int(mask.sum())
    return {'rows': count, 'apartment_ids': int(len(set(ids[mask]))),
            'unseen_in_model_training_rows': int(unseen[mask].sum()),
            'metrics': metrics(actual[mask], prediction[mask]) if count else None}


def summarize(values):
    actual, prediction = np.asarray(values['actual']), np.asarray(values['prediction'])
    ids, groups = np.asarray(values['ids']), np.asarray(values['groups'])
    unseen, levels = np.asarray(values['unseen'], dtype=bool), np.asarray(values['levels'])
    result = {'pooled': metrics(actual, prediction), 'history_groups': {}, 'peer_scopes': {}}
    for name in HISTORY_GROUPS:
        mask = groups == name
        result['history_groups'][name] = {**group_summary(actual, prediction, ids, unseen, mask),
            'peer_scopes': {scope: group_summary(actual, prediction, ids, unseen, mask & (levels == level))
                            for level, scope in PEER_SCOPES.items()}}
    for level, scope in PEER_SCOPES.items():
        result['peer_scopes'][scope] = group_summary(actual, prediction, ids, unseen, levels == level)
    result['zero_history_training_presence'] = {label: group_summary(actual, prediction, ids, unseen,
        (groups == 'zero') & (unseen == absent))
        for label, absent in [('seen_in_training', False), ('unseen_in_training', True)]}
    if sum(part['rows'] for part in result['history_groups'].values()) != len(actual):
        raise ValueError('History groups must partition the evaluation set')
    return result


def assert_same_metrics(current, archived):
    if set(current) != set(archived):
        raise ValueError('Archived metric schema changed')
    for key in current:
        if not np.isclose(current[key], archived[key], rtol=1e-12, atol=1e-9):
            raise ValueError('Fixed candidate did not reproduce archived metrics')


def run(root=ROOT):
    root = Path(root)
    output = root / REPORT / 'validation.json'
    if output.exists():
        raise ValueError('Read the recorded diagnosis; results cannot be overwritten')
    diagnostic = json.loads((root / PROTOCOL).read_text())
    model = json.loads((root / MODEL_PROTOCOL).read_text())
    validate_protocol(diagnostic, model)
    def verify_pins():
        for name, digest in diagnostic['inputs_sha256'].items():
            if hashlib.sha256((root / name).read_bytes()).hexdigest() != digest:
                raise ValueError('Pinned diagnostic input changed')
        verify_inputs(root, model)
    verify_pins()
    previous = json.loads((root / PRIOR_REPORT).read_text())
    protected = previous['existing_artifacts_sha256']
    def verify_protected():
        if any(hashlib.sha256((root / name).read_bytes()).hexdigest() != digest
               for name, digest in protected.items()):
            raise ValueError('Protected baseline artifacts changed')
    verify_protected()
    source = read_rows(root / OUTPUT)
    data, excluded = development_rows(source, model)
    data = attach_roads(data, read_rows(root / ROAD_FILE), [row['source_csv_row'] for row in source])
    keys = ['actual', 'prediction', 'ids', 'groups', 'unseen', 'levels']
    pooled = {key: [] for key in keys}
    folds, seen_rows, checked = [], set(), 0
    for position, (start, training, evaluation) in enumerate(windows(data, model)):
        train, held = frames(training, evaluation, model)
        counts = independent_counts(training, held, model)
        if not np.array_equal(counts, held['hist_complex_count'].to_numpy()):
            raise ValueError('Independent own-history count oracle disagrees')
        checked += len(held)
        if seen_rows & set(held['source_csv_row']):
            raise ValueError('Repeated evaluation row')
        seen_rows.update(held['source_csv_row'])
        descriptors = [describe_support(int(count), int(level))
                       for count, level in zip(counts, held['peer_anchor_level'])]
        prediction, warm_fitted = fixed_split_prediction(train, held, model)
        values = {'actual': held[TARGET].tolist(), 'prediction': prediction.tolist(),
                  'ids': held['aptSeq'].tolist(), 'groups': [d['history_group'] for d in descriptors],
                  'unseen': (~held['aptSeq'].isin(train['aptSeq'])).tolist(),
                  'levels': held['peer_anchor_level'].tolist()}
        summary = summarize(values)
        old_fold = previous['temporal']['results']['split_residual']['folds'][position]
        if old_fold['validation_start'] != start:
            raise ValueError('Archived fold ordering changed')
        assert_same_metrics(summary['pooled'], {key: old_fold[key] for key in summary['pooled']})
        folds.append({'validation_start': start, 'training_rows': len(train),
                      'warm_model_fitted': warm_fitted, **summary})
        for key in keys:
            pooled[key].extend(values[key])
        print('Diagnosed fixed candidate:', start, flush=True)
    summary = summarize(pooled)
    archived = previous['temporal']['results']['split_residual']
    assert_same_metrics(summary['pooled'], archived['pooled'])
    assert_same_metrics(summary['history_groups']['three_or_more']['metrics'],
                        archived['history_groups']['supported_history'])
    limited = np.array(pooled['groups']) != 'three_or_more'
    assert_same_metrics(metrics(np.array(pooled['actual'])[limited], np.array(pooled['prediction'])[limited]),
                        archived['history_groups']['unsupported_history'])
    verify_pins(); verify_protected()
    report = {'protocol': diagnostic,
              'protocol_sha256': hashlib.sha256((root / PROTOCOL).read_bytes()).hexdigest(),
              'sklearn_version': sklearn.__version__, 'development_rows': len(data),
              'reserved_rows_not_scored_or_referenced': excluded, 'temporal': summary, 'folds': folds,
              'checks': {'independent_history_counts_checked': checked,
                         'independent_history_count_mismatches': 0,
                         'archived_pooled_and_nine_fold_metrics_reproduced': True,
                         'archived_supported_and_unsupported_metrics_reproduced': True,
                         'protected_artifacts_unchanged': True},
              'serving_model_unchanged': True, 'restricted_inputs_read': False,
              'model_files_written': False, 'per_trade_features_or_predictions_written': False,
              'interpretation': 'Post-hoc development diagnosis, not a new model comparison or future accuracy estimate.'}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    for name, group in summary['history_groups'].items():
        print(name, group['rows'], group['metrics'], flush=True)
    return report


if __name__ == '__main__':
    argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        run()
    except (ValueError, KeyError, OSError):
        raise SystemExit('Support diagnosis stopped: verify pinned inputs or read the recorded report; no source rows printed.') from None
