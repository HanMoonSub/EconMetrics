"""Measure the saved reviewed model on already available September data.

Retrospective diagnostics only: never a historical live forecast or unseen final
test. Existing inference gates, weights and October protocol remain unchanged.
"""
import argparse
from collections import Counter
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor

from asof_reference_features import asof_features, available_pool
from compare_public_features import BASE, TARGET, metrics
from frozen_candidate import feature_frame, predict_prepared
from reviewed_candidate import load_candidate, verify_digests
from trade_snapshot_store import now_seoul, _json_bytes, _write_new
from versioned_model_data import read_csv, safe_path, sha256

ROOT = Path(__file__).resolve().parents[1]
PLAN = 'model_training/reviewed_diagnostic_plan_20261103.json'
REPORT = 'reports/reviewed_diagnostic_20261103'
OUTPUT = 'outputs/reviewed_diagnostic_20261103'
VERSION = 'reviewed-september-retrospective-20261103-v1'
MODES = ['contract_lag', 'monthly_mature']


def write_new(root, name, value):
    path = safe_path(root, name); path.parent.mkdir(parents=True, exist_ok=True)
    _write_new(path, _json_bytes(value))


def record_plan(root=ROOT):
    from selected_reference_data import verify_plan as prior_plan, PLAN as PRIOR_PLAN, LOCK as PRIOR_LOCK
    root = Path(root).resolve()
    if any((root / name).exists() for name in [PLAN, REPORT, OUTPUT]):
        raise ValueError('Diagnostic already recorded; do not overwrite or retune')
    prior = prior_plan(root)
    trained = json.loads((root / 'reports/reviewed_candidate_20261103/training_validation.json').read_text())
    model_plan = json.loads((root / 'model_training/reviewed_candidate_plan_20261103.json').read_text())
    names = set(prior['inputs_sha256']) | set(prior['protected_files_sha256'])
    names.update([PRIOR_PLAN, PRIOR_LOCK, 'model_training/diagnose_reviewed_candidate.py',
        'model_training/test_reviewed_diagnostic.py', 'model_training/asof_reference_features.py'])
    plan = {'diagnostic_id': VERSION, 'recorded_at': now_seoul().isoformat(),
        'kind': 'retrospective_previously_available_snapshot_diagnostic_not_final_evaluation',
        'target_start_inclusive': '2026-09-01', 'target_end_exclusive': '2026-10-01',
        'training_end_exclusive': '2026-09-01', 'dataset_id': model_plan['dataset_id'],
        'artifact_version': trained['artifact_version'], 'candidate_bundle_sha256': trained['bundle_sha256'],
        'consumer_binding': trained['consumer_binding'], 'data_files_sha256': trained['data_files_sha256'],
        'comparators': ['unchanged_serving_three_feature_model', 'three_feature_RF_fit_on_identical_reviewed_training_rows'],
        'controlled_baseline_forest': model_plan['model']['forest'], 'reference_modes': MODES,
        'query_road': 'unique_nonempty_code_in_eligible_past_own_history_else_missing',
        'eligibility': 'reviewed_reference_admission_and_at_least_three_own_past_rows_with_valid_anchor',
        'quarantine': 'retain_originals_exclude_all_flagged_occurrences_and_identity_conflicts',
        'report': 'same_row_MAE_RMSE_R2_within_10_coverage_support_segments_and_in_sample_gap',
        'training_metrics': 'in_sample_with_original_training_features_not_a_generalization_score',
        'candidate_retraining': False, 'existing_models_changed': False,
        'actual_snapshot_available_from': '2026-11-04', 'historical_publication_times_proven': False,
        'previously_scored_periods_are_not_unseen_tests': True,
        'one_diagnostic_attempt': True, 'automatic_selection_or_activation': False,
        'october_targets_allowed': False, 'serving_enabled': False, 'final_evaluation_complete': False,
        'protected_files_sha256': prior['protected_files_sha256'],
        'inputs_sha256': {name: sha256(safe_path(root, name)) for name in sorted(names)}}
    write_new(root, PLAN, plan)
    write_new(root, REPORT + '/plan_lock.json', {'plan_sha256': sha256(root / PLAN),
        'recorded_before_diagnostic_run': True, 'october_targets_read': False})
    return plan


def verify_plan(root):
    root = Path(root).resolve(); p = json.loads((root / PLAN).read_text())
    if (json.loads((root / REPORT / 'plan_lock.json').read_text()) != {
            'plan_sha256': sha256(root / PLAN), 'recorded_before_diagnostic_run': True, 'october_targets_read': False}
            or p['diagnostic_id'] != VERSION or p['reference_modes'] != MODES
            or p['target_start_inclusive'] != '2026-09-01' or p['target_end_exclusive'] != '2026-10-01'
            or p['training_end_exclusive'] != '2026-09-01' or p['candidate_retraining'] is not False
            or p['october_targets_allowed'] is not False or p['serving_enabled'] is not False):
        raise ValueError('Retrospective diagnostic plan changed')
    verify_digests(root, p['inputs_sha256']); verify_digests(root, p['protected_files_sha256'])
    return p


def price_free_queries(training, targets, protocol, mode):
    if (not training.contract_date.lt('2026-09-01').all()
            or not targets.contract_date.ge('2026-09-01').all()
            or not targets.contract_date.lt('2026-10-01').all()
            or set(training.source_csv_row) & set(targets.source_csv_row)):
        raise ValueError('Training/September scope overlap')
    queries = targets.drop(columns=TARGET).copy()
    for index, row in queries.iterrows():
        pool = available_pool(training, row.contract_date, mode)
        lower = row.contract_date - pd.Timedelta(days=protocol['history_features']['lookback_days'])
        upper = row.contract_date - pd.Timedelta(days=protocol['history_features']['minimum_age_days'])
        own = pool.loc[pool.aptSeq.eq(row.aptSeq) & pool.contract_date.ge(lower) & pool.contract_date.lt(upper)]
        codes = set(own.public_road_code) - {''}
        queries.loc[index, 'public_road_code'] = next(iter(codes)) if len(codes) == 1 else ''
    if TARGET in queries: raise ValueError('Target leaked into query')
    return queries


def paired_metrics(actual, predictions, mask):
    indices = np.flatnonzero(np.asarray(mask, dtype=bool))
    return {name: metrics(np.asarray(actual)[indices], np.asarray(values)[indices])
            for name, values in predictions.items()} if len(indices) else None


def summarize(actual, predictions, features, ids):
    own = features.hist_complex_count.to_numpy()
    supported = (own >= 3) & features.hist_complex_ppsm_median.gt(0).to_numpy()
    all_metrics = paired_metrics(actual, predictions, np.ones(len(actual), dtype=bool))
    eligible = paired_metrics(actual, predictions, supported)
    segments = {}
    for label, mask in [('own_0', own == 0), ('own_1', own == 1), ('own_2', own == 2), ('own_3_or_more', supported),
            ('area_up_to_60', features.area.to_numpy() <= 60),
            ('area_60_to_85', (features.area.to_numpy() > 60) & (features.area.to_numpy() <= 85)),
            ('area_over_85', features.area.to_numpy() > 85)]:
        segments[label] = {'rows': int(mask.sum()), 'metrics': paired_metrics(actual, predictions, mask)}
    per_id = []
    for identifier in sorted(set(ids)):
        mask = np.asarray(ids) == identifier
        per_id.append({'apartment_id': identifier, 'rows': int(mask.sum()),
                       'metrics': paired_metrics(actual, predictions, mask)})
    gains = {}
    for name in ('serving_baseline', 'same_training_baseline'):
        base = eligible[name]['mae_manwon'] if eligible else 0
        gains[name] = 1 - eligible['reviewed_candidate']['mae_manwon'] / base if base > 0 else None
    return {'rows': len(actual), 'supported_rows': int(supported.sum()),
        'unsupported_rows': int((~supported).sum()), 'distinct_supported_ids': len(set(np.asarray(ids)[supported])),
        'supported_fraction': float(supported.mean()) if len(actual) else None,
        'all_admitted_rows_diagnostic_only': all_metrics, 'paired_supported_rows': eligible,
        'relative_supported_mae_reduction': gains, 'segments': segments}, per_id


def run(root=ROOT):
    root = Path(root).resolve(); p = verify_plan(root)
    output = safe_path(root, OUTPUT); output.mkdir(parents=True, exist_ok=False)
    write_new(root, OUTPUT + '/attempt.json', {'started_at': now_seoul().isoformat(),
        'plan_sha256': sha256(root / PLAN), 'state': 'started_keep_on_failure'})
    candidate, _ = load_candidate(p['candidate_bundle_sha256'], root)
    training, history = candidate.data.offline_training_inputs()
    # Offline access is explicit: no mock clock, no modified selection, and no
    # call to the live predict_research/reference_for entry points.
    references = candidate.data.frame(candidate.data._reference)
    targets = references.loc[references.contract_date.ge(p['target_start_inclusive'])
        & references.contract_date.lt(p['target_end_exclusive'])].reset_index(drop=True)
    if len(targets) != 270 or not training.equals(history):
        raise ValueError('Pinned reviewed partition changed')
    source_folder = safe_path(root, '.work/trade_snapshot_datasets/' + p['dataset_id'])
    clean = read_csv(source_folder / 'data/apt_trade_heungdeok_clean.csv')
    september = [r for r in clean if p['target_start_inclusive'] <= r['contract_date'] < p['target_end_exclusive']]
    admission = {r['source_csv_row'] for r in candidate.data._reference}
    quarantined = [r for r in september if r['source_csv_row'] not in admission]
    baseline = joblib.load(safe_path(root, 'backend/model.pkl'))
    if not isinstance(baseline, RandomForestRegressor) or list(baseline.feature_names_in_) != BASE:
        raise ValueError('Serving comparator schema changed')
    baseline.set_params(n_jobs=1)
    controlled = RandomForestRegressor(**p['controlled_baseline_forest'])
    controlled.fit(training[BASE], training[TARGET])
    baseline_predictions = {'serving_baseline': baseline.predict(targets[BASE]),
        'same_training_baseline': controlled.predict(targets[BASE])}
    modes, local = {}, {}
    for mode in MODES:
        queries = price_free_queries(training, targets, candidate.plan['model'], mode)
        features, trace = asof_features(training, queries, candidate.plan['model'], mode)
        predictions = {**baseline_predictions, 'reviewed_candidate': predict_prepared(candidate.bundle, features)}
        if any(np.asarray(value).shape != (len(targets),) or not np.isfinite(value).all() or (value <= 0).any()
               for value in predictions.values()): raise ValueError('Invalid paired predictions')
        summary, per_id = summarize(targets[TARGET].to_numpy(), predictions, features, targets.aptSeq.to_numpy())
        summary['reference_trace'] = trace
        modes[mode] = summary; local[mode] = per_id
        # All detailed row-level evidence stays local, outside Git publication.
        details = targets[['source_csv_row', 'aptSeq', 'contract_date', TARGET]].copy()
        for name, values in predictions.items(): details[name] = values
        details['own_trade_rows'] = features.hist_complex_count
        details.to_csv(output / (mode + '_predictions.csv'), index=False)
    train_features = feature_frame(history, training.drop(columns=TARGET), candidate.plan['model'])
    training_predictions = {'reviewed_candidate': predict_prepared(candidate.bundle, train_features),
        'serving_baseline': baseline.predict(training[BASE]), 'same_training_baseline': controlled.predict(training[BASE])}
    train_summary, _ = summarize(training[TARGET].to_numpy(), training_predictions, train_features, training.aptSeq.to_numpy())
    write_new(root, OUTPUT + '/per_id_results.json', local)
    verify_plan(root)
    report = {'diagnostic_id': VERSION, 'completed_at': now_seoul().isoformat(),
        'kind': p['kind'], 'candidate_bundle_sha256': p['candidate_bundle_sha256'],
        'training_rows': len(training), 'september_clean_rows': len(september),
        'september_admitted_rows': len(targets), 'september_quarantined_rows': len(quarantined),
        'quarantined_identical_flag_rows': sum(r['identical_raw_row_flag'] == '1' for r in quarantined),
        'reference_rows_used': len(training), 'september_rows_used_as_feature_references': 0,
        'same_training_baseline_fitted_in_memory_only': True, 'candidate_retrained': False,
        'modes': modes, 'training_in_sample_diagnostic': train_summary,
        'scope': 'Price-free retrospective feature calculation; all-admitted cold-route results are diagnostic only, not serving scope.',
        'no_historical_live_forecast_claim': True, 'historical_publication_times_proven': False,
        'unseen_final_test': False, 'automatic_selection_or_activation': False,
        'october_targets_read': False, 'serving_enabled': False, 'final_evaluation_complete': False,
        'protected_files_sha256': p['protected_files_sha256'], 'plan_sha256': sha256(root / PLAN)}
    write_new(root, REPORT + '/validation.json', report)
    write_new(root, OUTPUT + '/COMMITTED.json', {'report_sha256': sha256(root / REPORT / 'validation.json')})
    print(json.dumps({'september_admitted_rows': len(targets), 'modes': {name: {
        'supported_rows': value['supported_rows'], 'paired_supported_rows': value['paired_supported_rows']}
        for name, value in modes.items()}}, ensure_ascii=False))
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['record-plan', 'run']); args = parser.parse_args()
    try:
        if args.command == 'record-plan':
            plan = record_plan(); print(json.dumps({'diagnostic_id': plan['diagnostic_id']}))
        else: run()
    except (ValueError, KeyError, OSError, RuntimeError, ArithmeticError):
        parser.exit(1, '모델 진단 중단: 고정 모델·9월 자료 범위·계획·참조 조건을 확인하세요. 기존 파일은 덮어쓰지 않습니다.\n')
