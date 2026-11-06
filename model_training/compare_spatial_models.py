"""Compare school/bus additions in a separate, local snapshot sensitivity study.

Current facility snapshots cannot establish historical forecast performance.
Existing serving weights, prospective forecasts and evaluation plans are read-only.
Actual inputs, fitted models and detailed results stay outside the checkout.
"""
import argparse
import json
import os
from pathlib import Path
import re

import joblib
import numpy as np
import pandas as pd

from build_spatial_features import FEATURES as SPATIAL_FEATURES
from compare_public_features import TARGET, metrics
from diagnose_reviewed_candidate import price_free_queries
from asof_reference_features import asof_features
from frozen_candidate import feature_frame, predict_prepared
from prepare_location_data import private_location_path, verify_local_processing
from reviewed_candidate import load_candidate
from segmented_trade_models import WARM_NUMERIC, fit_ratio, with_anchors
from trade_snapshot_store import now_seoul
from versioned_model_data import sha256

ROOT = Path(__file__).resolve().parents[1]
STUDY = 'school-bus-snapshot-sensitivity-20261106-v1'
MODE = 'current_snapshot_sensitivity'
JOIN = ['sggCd', 'aptSeq', 'built_year']
SCHOOL = [name for name in SPATIAL_FEATURES if not name.startswith('loc_bus_')]
BUS = [name for name in SPATIAL_FEATURES if name.startswith('loc_bus_')]
VARIANTS = {'control': [], 'school': SCHOOL, 'bus': BUS, 'school_bus': list(SPATIAL_FEATURES)}
MANIFEST_FIELDS = {'study_mode', 'snapshot_date', 'spatial_csv_sha256', 'source_urls',
                   'historical_availability_verified', 'local_research_training_allowed'}


def readiness(spatial_csv=None, source_manifest=None):
    blockers = []
    if spatial_csv is None or not Path(spatial_csv).is_file():
        blockers.append('spatial_feature_file_missing')
    if source_manifest is None or not Path(source_manifest).is_file():
        blockers.append('spatial_source_manifest_missing')
    if not blockers:
        try:
            load_spatial(spatial_csv, source_manifest)
        except (ValueError, OSError, KeyError, TypeError):
            blockers.append('spatial_source_validation_failed')
    return {'study_id': STUDY, 'ready': not blockers, 'blockers': blockers,
            'model_fitted': False, 'performance_computed': False, 'serving_changed': False}


def load_spatial(path, manifest_path):
    """Read only a reviewed private input; do not infer permission from a filename."""
    metadata = json.loads(Path(manifest_path).read_text())
    verify_local_processing(metadata)
    path = private_location_path(Path(path), metadata)
    private_location_path(Path(manifest_path), metadata)
    if (not MANIFEST_FIELDS.issubset(metadata)
            or metadata['study_mode'] != MODE
            or metadata['historical_availability_verified'] is not False
            or metadata['local_research_training_allowed'] is not True
            or not isinstance(metadata['source_urls'], list)
            or len(metadata['source_urls']) < 2
            or any(not isinstance(url, str) or not url.startswith('https://')
                   for url in metadata['source_urls'])
            or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', str(metadata['snapshot_date']))
            or pd.Timestamp(metadata['snapshot_date']).date() > now_seoul().date()
            or sha256(path) != metadata['spatial_csv_sha256']):
        raise ValueError('Spatial source review, snapshot date or digest mismatch')
    rows = pd.read_csv(path, dtype=str, keep_default_na=False, encoding='utf-8-sig')
    return spatial_index(rows), metadata


def spatial_index(rows):
    """Build a unique ID/year mapping; ambiguous locations must not be averaged."""
    required = JOIN + list(SPATIAL_FEATURES)
    if rows.empty or not set(required).issubset(rows):
        raise ValueError('Spatial input schema is incomplete')
    values = rows[required].copy()
    if (values.sggCd.ne('43113').any()
            or not values.aptSeq.str.fullmatch(r'43113-\d+').all()):
        raise ValueError('Spatial identity or region mismatch')
    years = pd.to_numeric(values.built_year, errors='raise')
    if (not np.isfinite(years).all() or years.mod(1).ne(0).any()
            or years.lt(1900).any() or years.gt(now_seoul().year).any()):
        raise ValueError('Invalid reported building year')
    values['built_year'] = years.astype('int64')
    blank = values[list(SPATIAL_FEATURES)].eq('') | values[list(SPATIAL_FEATURES)].isna()
    if (blank.any(axis=1) & ~blank.all(axis=1)).any():
        raise ValueError('Partially missing spatial row cannot be treated as zero')
    values = values.loc[~blank.all(axis=1)].copy()
    if values.empty:
        raise ValueError('No complete school/bus observations')
    for name in SPATIAL_FEATURES:
        values[name] = pd.to_numeric(values[name], errors='raise')
    if not np.isfinite(values[list(SPATIAL_FEATURES)]).all().all() or (
            values[list(SPATIAL_FEATURES)] < 0).any().any():
        raise ValueError('Spatial measurements must be finite and nonnegative')
    for kind in ('elem', 'middle', 'high', 'bus'):
        distance, small, large = [values[f'loc_{kind}_{suffix}'] for suffix in
                                  ('nearest_straight_m', 'count_500m', 'count_1000m')]
        if (small.mod(1).ne(0).any() or large.mod(1).ne(0).any() or (small > large).any()
                or ((small > 0) & (distance > 500.001)).any()
                or ((large > 0) & (distance > 1000.001)).any()
                or ((small == 0) & (distance < 499.999)).any()
                or ((large == 0) & (distance < 999.999)).any()):
            raise ValueError('Inconsistent facility distance or radius count')
    grouped = values.groupby(JOIN, sort=False)
    conflicts = grouped[list(SPATIAL_FEATURES)].nunique().gt(1).any(axis=1)
    conflict_keys = set(conflicts.index[conflicts])
    admitted = ~values[JOIN].apply(tuple, axis=1).isin(conflict_keys)
    result = values.loc[admitted].drop_duplicates(JOIN).reset_index(drop=True)
    if result.empty:
        raise ValueError('No unambiguous spatial identities remain')
    result.attrs['source_summary'] = {'source_rows': len(rows), 'complete_rows': len(values),
        'missing_spatial_rows': int(blank.all(axis=1).sum()),
        'ambiguous_apartment_years_excluded': len(conflict_keys), 'mapped_apartment_years': len(result)}
    return result


def attach_spatial(frame, index):
    if set(SPATIAL_FEATURES) & set(frame):
        raise ValueError('Spatial columns already present')
    result = frame.merge(index, how='left', on=JOIN, validate='many_to_one', sort=False)
    if len(result) != len(frame) or result.source_csv_row.tolist() != frame.source_csv_row.tolist():
        raise ValueError('Spatial join changed row order or cardinality')
    result.index = frame.index
    return result


def common_support(frame, minimum=3):
    return (frame.hist_complex_count.ge(minimum) & frame.hist_complex_ppsm_median.gt(0)
            & frame[list(SPATIAL_FEATURES)].notna().all(axis=1))


def fit_variants(frame, parameters, minimum_rows):
    if not common_support(frame).all() or len(frame) < minimum_rows:
        raise ValueError('Insufficient common training support')
    warm, _, _ = with_anchors(frame, 1.0, 3)
    anchor = (warm.area * warm.model_anchor_ppsm).to_numpy()
    models = {}
    for name, extra in VARIANTS.items():
        numeric = WARM_NUMERIC + extra
        models[name] = {'numeric': numeric,
                        'model': fit_ratio(warm, anchor, numeric, parameters)}
    return models


def predict_variants(models, queries):
    if TARGET in queries or not common_support(queries).all() or queries.empty:
        raise ValueError('Predictions require supported, price-free queries')
    warm, _, _ = with_anchors(queries, 1.0, 3)
    anchor = (warm.area * warm.model_anchor_ppsm).to_numpy()
    result = {}
    for name, bundle in models.items():
        prediction = bundle['model'].predict(warm[bundle['numeric'] + ['dong_code']]) * anchor
        if prediction.shape != (len(queries),) or not np.isfinite(prediction).all() or (prediction <= 0).any():
            raise ValueError('Invalid spatial candidate price')
        result[name] = prediction
    return result


def checked_metrics(actual, prediction):
    actual, prediction = np.asarray(actual, float), np.asarray(prediction, float)
    result = metrics(actual, prediction)
    errors = prediction - actual
    if (not np.isclose(result['mae_manwon'], sum(abs(errors)) / len(actual))
            or not np.isclose(result['rmse_manwon'], (sum(errors ** 2) / len(actual)) ** .5)
            or result['within_10_percent_count'] != sum(abs(errors) / actual <= .1)):
        raise ValueError('Independent metric calculation disagrees')
    return result


def write_private(path, value):
    with Path(path).open('x', encoding='utf-8') as handle:
        os.chmod(path, 0o600)
        json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write('\n')


def protected_files(root):
    plan = json.loads((root / 'model_training/reviewed_diagnostic_plan_20261103.json').read_text())
    protected = plan['protected_files_sha256'].copy()
    for name in ('backend/trial.py', 'backend/trial_policy_20261104.json',
                 'model_training/prospective_study_plan_20261104.json'):
        path = root / name
        if path.is_file():
            protected[name] = sha256(path)
    verify_protected(root, protected)
    return protected


def verify_protected(root, protected):
    if any(sha256(root / name) != expected for name, expected in protected.items()):
        raise ValueError('Protected model, source or evaluation file changed')


def run(spatial_csv, source_manifest, output, root=ROOT):
    root = Path(root).resolve()
    state = readiness(spatial_csv, source_manifest)
    if not state['ready']:
        raise ValueError('Required private spatial inputs are missing')
    index, metadata = load_spatial(spatial_csv, source_manifest)
    output = private_location_path(Path(output), metadata)
    output.mkdir(mode=0o700, exist_ok=False)
    protected = protected_files(root)
    p = json.loads((root / 'model_training/reviewed_candidate_plan_20261103.json').read_text())
    report = json.loads((root / 'reports/reviewed_candidate_20261103/training_validation.json').read_text())
    bound = {'spatial_csv': sha256(Path(spatial_csv)), 'source_manifest': sha256(Path(source_manifest)),
             'implementation': sha256(Path(__file__)), 'candidate': report['bundle_sha256']}
    plan = {'study_id': STUDY, 'recorded_at': now_seoul().isoformat(), 'mode': MODE,
            'snapshot_date': metadata['snapshot_date'], 'input_sha256': bound,
            'training_end_exclusive': '2026-09-01', 'target_start_inclusive': '2026-09-01',
            'target_end_exclusive': '2026-10-01', 'reference_mode': 'contract_lag',
            'forest': p['model']['forest'], 'variants': VARIANTS,
            'minimum_common_training_rows': 30, 'paired_training_and_target_rows': True,
            'snapshot_join': JOIN, 'historical_availability_verified': False,
            'unseen_final_test': False, 'causal_effect_estimated': False,
            'automatic_selection_or_activation': False, 'serving_changed': False,
            'october_targets_allowed': False, 'protected_files_sha256': protected}
    write_private(output / 'plan.json', plan)
    candidate, _ = load_candidate(report['bundle_sha256'], root)
    training, history = candidate.data.offline_training_inputs()
    reference = candidate.data.frame(candidate.data._reference)
    if (not training.contract_date.lt('2026-09-01').all()
            or not reference.contract_date.lt('2026-10-01').all()):
        raise ValueError('Training or target partition exceeds the study scope')
    targets = reference.loc[reference.contract_date.ge('2026-09-01')].reset_index(drop=True)
    if set(training.source_csv_row) & set(targets.source_csv_row):
        raise ValueError('Training and target identities overlap')
    prepared = feature_frame(history, training.drop(columns=TARGET), p['model'])
    prepared[TARGET] = training[TARGET].to_numpy()
    prepared = attach_spatial(prepared, index)
    queries = price_free_queries(training, targets, p['model'], 'contract_lag')
    held, _ = asof_features(training, queries, p['model'], 'contract_lag')
    held = attach_spatial(held, index)
    train_mask, target_mask = common_support(prepared), common_support(held)
    train = prepared.loc[train_mask].copy()
    test = held.loc[target_mask].copy()
    if test.empty:
        raise ValueError('No common supported September targets')
    models = fit_variants(train, p['model']['forest'], plan['minimum_common_training_rows'])
    predictions = predict_variants(models, test)
    predictions['saved_current_model'] = predict_prepared(candidate.bundle, test)
    actual = targets.loc[target_mask, TARGET].to_numpy()
    scores = {name: checked_metrics(actual, values) for name, values in predictions.items()}
    base = scores['control']['mae_manwon']
    comparisons = {name: {'relative_mae_reduction_vs_control':
                         1 - score['mae_manwon'] / base if base > 0 else None,
                         'within_10_percentage_point_change':
                         100 * (score['within_10_percent_rate'] - scores['control']['within_10_percent_rate'])}
                   for name, score in scores.items() if name in VARIANTS and name != 'control'}
    # The private artifact is an offline warm-path study, not an API-compatible model.
    artifact = {'format': 'spatial-warm-ratio-study-v1', 'study_id': STUDY,
                'models': models, 'protocol': p['model'], 'serving_approved': False,
                'historical_availability_verified': False, 'input_sha256': bound}
    model_path = output / 'candidates.joblib'
    with model_path.open('xb') as stream:
        os.chmod(model_path, 0o600)
        joblib.dump(artifact, stream, compress=3)
    reloaded = predict_variants(joblib.load(model_path)['models'], test)
    if any(not np.array_equal(predictions[name], reloaded[name]) for name in VARIANTS):
        raise ValueError('Reloaded candidate predictions changed')
    details = targets.loc[target_mask, ['source_csv_row', 'aptSeq', 'contract_date', TARGET]].copy()
    for name, values in predictions.items():
        details[name] = values
    with (output / 'predictions.csv').open('x', encoding='utf-8') as stream:
        os.chmod(stream.name, 0o600)
        details.to_csv(stream, index=False)
    verify_protected(root, protected)
    if (sha256(Path(spatial_csv)) != bound['spatial_csv']
            or sha256(Path(source_manifest)) != bound['source_manifest']
            or sha256(Path(__file__)) != bound['implementation']):
        raise ValueError('Study inputs changed during execution')
    result = {'study_id': STUDY, 'completed_at': now_seoul().isoformat(), 'mode': MODE,
              'training_rows_before_spatial_filter': len(training),
              'common_training_rows': len(train), 'admitted_september_rows': len(targets),
              'common_target_rows': len(test), 'excluded_target_rows': len(targets) - len(test),
              'spatial_source_summary': index.attrs['source_summary'],
              'scores': scores, 'comparisons': comparisons, 'model_fitted': True,
              'performance_computed': True, 'serialization_exact_match': True,
              'model_sha256': sha256(model_path), 'plan_sha256': sha256(output / 'plan.json'),
              'historical_availability_verified': False, 'unseen_final_test': False,
              'causal_effect_estimated': False, 'automatic_selection_or_activation': False,
              'serving_changed': False, 'october_targets_read': False,
              'interpretation': 'Paired retrospective current-snapshot sensitivity on covered IDs only; '
                                'not historical live, future, causal or region-wide validation.'}
    write_private(output / 'validation.json', result)
    write_private(output / 'COMMITTED.json', {'validation_sha256': sha256(output / 'validation.json')})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['check', 'run'])
    parser.add_argument('--spatial-csv', type=Path)
    parser.add_argument('--source-manifest', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.command == 'check':
        result = readiness(args.spatial_csv, args.source_manifest)
        print(json.dumps(result))
        return 0 if result['ready'] else 2
    if args.output is None:
        parser.error('run requires --output inside the reviewed private data root')
    try:
        result = run(args.spatial_csv, args.source_manifest, args.output)
    except (ValueError, OSError, KeyError, TypeError):
        parser.exit(1, 'Spatial comparison stopped; check private input provenance and study scope.\n')
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
