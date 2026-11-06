"""Verify a completed private spatial study without fitting or activating models."""
import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from asof_reference_features import asof_features
from compare_spatial_models import (ROOT, VARIANTS, WARM_NUMERIC, attach_spatial,
    checked_metrics, common_support, load_spatial, verify_protected)
from diagnose_reviewed_candidate import price_free_queries
from frozen_candidate import predict_prepared
from past_trade_features import PastTradeIndex, HistoryConfig
from prepare_location_data import private_location_path
from prospective_study import verify_forecasts
from reviewed_candidate import load_candidate
from trade_snapshot_store import now_seoul
from versioned_model_data import sha256


def audit(folder, spatial_csv, source_manifest, root=ROOT):
    index, metadata = load_spatial(spatial_csv, source_manifest)
    folder = private_location_path(folder, metadata)
    plan_path, result_path = folder / 'plan.json', folder / 'validation.json'
    plan, result = json.loads(plan_path.read_text()), json.loads(result_path.read_text())
    marker = json.loads((folder / 'COMMITTED.json').read_text())
    if (marker != {'validation_sha256': sha256(result_path)}
            or sha256(plan_path) != result['plan_sha256']
            or sha256(folder / 'candidates.joblib') != result['model_sha256']
            or sha256(spatial_csv) != plan['input_sha256']['spatial_csv']
            or sha256(source_manifest) != plan['input_sha256']['source_manifest']
            or sha256(root / 'model_training/compare_spatial_models.py') != plan['input_sha256']['implementation']
            or result['historical_availability_verified'] is not False
            or result['serving_changed'] is not False):
        raise ValueError('Study files or interpretation flags changed')
    verify_protected(root, plan['protected_files_sha256'])
    candidate, _ = load_candidate(plan['input_sha256']['candidate'], root)
    training, history = candidate.data.offline_training_inputs()
    reference = candidate.data.frame(candidate.data._reference)
    targets = reference.loc[reference.contract_date.ge('2026-09-01')].reset_index(drop=True)
    queries = price_free_queries(training, targets, candidate.plan['model'], 'contract_lag')
    features, _ = asof_features(history, queries, candidate.plan['model'], 'contract_lag')
    features = attach_spatial(features, index)
    mask = common_support(features)
    expected = targets.loc[mask]
    details = pd.read_csv(folder / 'predictions.csv', dtype={'source_csv_row': str},
                          float_precision='round_trip')
    if (details.source_csv_row.tolist() != expected.source_csv_row.astype(str).tolist()
            or details.aptSeq.tolist() != expected.aptSeq.tolist()
            or not np.array_equal(details.price_manwon, expected.price_manwon)
            or len(details) != result['common_target_rows']):
        raise ValueError('Saved target membership, price or order differs from verified input')
    # Training support needs only the own-history index, not model fitting.
    train_support = pd.concat([training, PastTradeIndex(history, HistoryConfig(
        **candidate.plan['model']['history_features'])).transform(training)], axis=1)
    train_support = attach_spatial(train_support, index)
    common_train_rows = int(common_support(train_support).sum())
    if common_train_rows != result['common_training_rows']:
        raise ValueError('Common training denominator differs')
    artifact = joblib.load(folder / 'candidates.joblib')
    if artifact['serving_approved'] is not False or set(artifact['models']) != set(VARIANTS):
        raise ValueError('Unexpected candidate scope')
    held = features.loc[mask].copy()
    held['model_anchor_ppsm'] = held.hist_complex_ppsm_median
    held['model_has_own_history'] = 1
    anchor = (held.area * held.hist_complex_ppsm_median).to_numpy()
    checked_trees = 0
    for name, extra in VARIANTS.items():
        item = artifact['models'][name]; pipeline = item['model']
        if item['numeric'] != WARM_NUMERIC + extra:
            raise ValueError('Candidate feature family differs from planned ablation')
        forest = pipeline['forest']
        if (len(forest.estimators_) != plan['forest']['n_estimators']
                or forest.min_samples_leaf != plan['forest']['min_samples_leaf']
                or any(len(samples) != common_train_rows for samples in forest.estimators_samples_)):
            raise ValueError('Tree configuration or fitted training sample count differs')
        checked_trees += len(forest.estimators_)
        prediction = pipeline.predict(held[item['numeric'] + ['dong_code']]) * anchor
        if not np.array_equal(prediction, details[name].to_numpy()):
            raise ValueError('Direct stored pipeline reconstruction differs')
    current = predict_prepared(candidate.bundle, features.loc[mask])
    if not np.array_equal(current, details.saved_current_model.to_numpy()):
        raise ValueError('Saved current-model comparator differs')
    for name in [*VARIANTS, 'saved_current_model']:
        if checked_metrics(details.price_manwon, details[name]) != result['scores'][name]:
            raise ValueError('Independent metric reconstruction differs')
    _, seal, events = verify_forecasts(root)
    verify_protected(root, plan['protected_files_sha256'])
    return {'study_id': result['study_id'], 'checked_at': now_seoul().isoformat(),
            'all_comparisons_match': True, 'paired_targets_checked': len(details),
            'common_training_rows_checked': common_train_rows,
            'fitted_tree_sample_counts_checked': checked_trees,
            'direct_pipeline_predictions_checked': len(details) * len(VARIANTS),
            'current_model_predictions_checked': len(details),
            'protected_files_checked': len(plan['protected_files_sha256']),
            'existing_forward_forecasts_preserved': len(events),
            'forward_forecast_count_matches_seal': len(events) == seal['registered_requests'],
            'models_fitted_during_audit': False, 'future_targets_opened': False,
            'historical_availability_verified': False, 'serving_changed': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('folder', 'spatial-csv', 'source-manifest'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(audit(args.folder, args.spatial_csv, args.source_manifest), allow_nan=False))
    except (ValueError, OSError, KeyError, TypeError):
        parser.exit(1, 'Spatial audit stopped; private details withheld.\n')
