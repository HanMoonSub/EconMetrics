"""Paired fixed/update reference diagnostics; not a model-selection search."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path

import numpy as np

from asof_reference_features import available_on, available_pool, asof_features
from candidate_scope_policy import file_digest
from compare_context_features import development_data
from compare_public_features import ROOT, TARGET, metrics, read_rows, windows
from compare_segmented_models import attach_roads
from frozen_candidate import feature_frame, fit_split, predict_prepared
from prepare_history_dataset import OUTPUT
from prepare_public_road_attributes import ROAD_FILE

PROTOCOL = 'model_training/reference_update_protocol_20261103.json'
FOLDER = 'reports/reference_updates_20261103'
MODES = ('lag_fixed', 'lag_updated', 'monthly_fixed', 'monthly_updated')
PRIOR = 'reports/context_comparison_20261103/validation.json'


def verify(root, protocol):
    root = Path(root)
    if (root / 'outputs/final_evaluation_20261103/target_access.json').exists():
        raise ValueError('Target access already started')
    lock = json.loads((root / FOLDER / 'protocol_lock.json').read_text())
    if file_digest(root / PROTOCOL) != lock['protocol_sha256']:
        raise ValueError('Reference study protocol changed')
    original = json.loads((root / 'model_training/context_feature_protocol_20261103.json').read_text())
    for key in ('region_code', 'development_start', 'development_end_exclusive', 'reserved_end_exclusive',
                'validation_windows', 'training_gap_days', 'history_features', 'peer_features',
                'minimum_warm_training_rows', 'forest', 'excluded_identity_ids'):
        if protocol[key] != original[key]: raise ValueError('Model/data controls changed')
    if (protocol['modes'] != list(MODES) or protocol['workers'] != 3
            or protocol['monthly_collection_delay_days'] != 30 or protocol['intraday_safety_days'] != 1
            or any(protocol[k] for k in ('serialize_models', 'change_serving_model', 'select_new_candidate', 'score_reserved_rows'))):
        raise ValueError('Only the pinned reference-policy diagnostic is allowed')
    for name, expected in protocol['inputs_sha256'].items():
        if file_digest(root / name) != expected: raise ValueError('Pinned source/code changed')


def paired_group(actual, fixed, updated, common):
    return {'rows': int(common.sum()),
            'fixed': metrics(actual[common], fixed[common]) if common.any() else None,
            'updated': metrics(actual[common], updated[common]) if common.any() else None}


def run_fold(start, training, evaluation, reference, protocol):
    # Caller gives each worker its own frames and independently seeded models.
    actual = evaluation[TARGET].to_numpy()
    query = evaluation.drop(columns=TARGET)
    fit_lag = feature_frame(training, training, protocol)
    lag_bundle, _ = fit_split(fit_lag, protocol)
    lag_fixed = feature_frame(training, query, protocol)
    lag_updated, lag_trace = asof_features(reference, query, protocol, 'contract_lag')
    mature_training = available_pool(training, start, 'monthly_mature')
    mature_features, _ = asof_features(mature_training, mature_training, protocol, 'monthly_mature')
    monthly_bundle, _ = fit_split(mature_features, protocol)
    monthly_fixed = feature_frame(mature_training, query, protocol)
    monthly_updated, monthly_trace = asof_features(reference, query, protocol, 'monthly_mature')
    frames = {'lag_fixed': lag_fixed, 'lag_updated': lag_updated,
              'monthly_fixed': monthly_fixed, 'monthly_updated': monthly_updated}
    predictions = {name: predict_prepared(lag_bundle if name.startswith('lag_') else monthly_bundle, frames[name]) for name in MODES}
    if any(len(values) != len(actual) for values in predictions.values()):
        raise ValueError('Reference mode dropped a validation row')
    common = {prefix: frames[prefix + '_fixed']['hist_complex_count'].ge(3).to_numpy()
                       & frames[prefix + '_updated']['hist_complex_count'].ge(3).to_numpy()
              for prefix in ('lag', 'monthly')}
    partition = {'validation_start': start, 'validation_rows': len(query),
                 'lag_training_rows': len(training), 'monthly_training_rows': len(mature_training),
                 'lag_train_end': training['contract_date'].max().date().isoformat(),
                 'monthly_train_end': mature_training['contract_date'].max().date().isoformat(),
                 'monthly_max_assumed_label_availability': available_on(mature_training, 'monthly_mature').max().date().isoformat(),
                 'lag_training_row_set_sha256': hashlib.sha256('\n'.join(sorted(training['source_csv_row'])).encode()).hexdigest(),
                 'monthly_training_row_set_sha256': hashlib.sha256('\n'.join(sorted(mature_training['source_csv_row'])).encode()).hexdigest()}
    result = {'partition': partition, 'results': {name: metrics(actual, values) for name, values in predictions.items()},
              'in_sample_training': {
                  'contract_lag': metrics(training[TARGET], predict_prepared(lag_bundle, fit_lag.drop(columns=TARGET))),
                  'monthly_mature': metrics(mature_training[TARGET], predict_prepared(monthly_bundle, mature_features.drop(columns=TARGET)))},
              'supported_rows': {name: int(frame['hist_complex_count'].ge(3).sum()) for name, frame in frames.items()},
              'reference_age_median_days': {name: float(frame['hist_complex_days_since_last'].median()) for name, frame in frames.items()},
              'reference_age_observed_queries': {name: int(frame['hist_complex_days_since_last'].notna().sum()) for name, frame in frames.items()},
              'same_supported_rows': {prefix: paired_group(actual, predictions[prefix + '_fixed'], predictions[prefix + '_updated'], mask)
                                      for prefix, mask in common.items()},
              'assumed_availability_trace': {'contract_lag': lag_trace, 'monthly_mature': monthly_trace}}
    return result, actual, predictions, common, evaluation['aptSeq'].to_numpy(), set(evaluation['source_csv_row'])


def run(root=ROOT):
    root = Path(root); target = root / FOLDER / 'validation.json'
    if target.exists(): raise ValueError('Read the recorded diagnostic; no overwrite')
    protocol = json.loads((root / PROTOCOL).read_text()); verify(root, protocol)
    protected = {name: file_digest(root / name) for name in protocol['protected_files']}
    source = read_rows(root / OUTPUT)
    data, reserved, excluded = development_data(source, protocol)
    data = attach_roads(data, read_rows(root / ROAD_FILE), [row['source_csv_row'] for row in source])
    partitions = list(windows(data, protocol))
    prior = json.loads((root / PRIOR).read_text())['temporal']['results']['split_residual']
    pooled = {'actual': [], 'ids': [], **{name: [] for name in MODES}, 'lag_common': [], 'monthly_common': []}
    folds, evaluated = [], set()
    with ThreadPoolExecutor(max_workers=protocol['workers']) as executor:
        # Copy before submission so workers never share mutable pandas frames.
        tasks = [executor.submit(run_fold, start, train.copy(deep=True), held.copy(deep=True), data.copy(deep=True), protocol)
                 for start, train, held in partitions]
        for index, task in enumerate(tasks):
            fold, actual, predictions, common, ids, source_ids = task.result()
            expected = prior['folds'][index]; baseline = fold['results']['lag_fixed']
            if (baseline['rows'] != expected['rows'] or baseline['within_10_percent_count'] != expected['within_10_percent_count']
                    or abs(baseline['mae_manwon'] - expected['mae_manwon']) > 1e-9):
                raise ValueError('Old fixed-reference baseline was not reproduced')
            if evaluated & source_ids: raise ValueError('Evaluation row repeated')
            evaluated.update(source_ids); folds.append(fold)
            pooled['actual'].extend(actual); pooled['ids'].extend(ids)
            for name in MODES: pooled[name].extend(predictions[name])
            for prefix in ('lag', 'monthly'): pooled[prefix + '_common'].extend(common[prefix])
            print('Completed paired reference window', fold['partition']['validation_start'], flush=True)
    actual = np.asarray(pooled['actual']); ids = np.asarray(pooled['ids'])
    results = {name: {'pooled': metrics(actual, pooled[name]),
                      'per_id': [{'apartment_id': identifier, **metrics(actual[ids == identifier], np.asarray(pooled[name])[ids == identifier])}
                                 for identifier in sorted(set(ids))]} for name in MODES}
    comparisons = {}
    for prefix in ('lag', 'monthly'):
        a, b = prefix + '_fixed', prefix + '_updated'; mask = np.asarray(pooled[prefix + '_common'])
        comparisons[prefix] = {'relative_pooled_mae_reduction': 1 - results[b]['pooled']['mae_manwon'] / results[a]['pooled']['mae_manwon'],
                              'lower_mae_windows': sum(f['results'][b]['mae_manwon'] < f['results'][a]['mae_manwon'] for f in folds),
                              'common_supported': paired_group(actual, np.asarray(pooled[a]), np.asarray(pooled[b]), mask)}
    verify(root, protocol)
    if protected != {name: file_digest(root / name) for name in protected}: raise ValueError('Protected model/policy changed')
    report = {'protocol_sha256': file_digest(root / PROTOCOL), 'development_rows': len(data),
              'validation_rows': len(evaluated), 'identity_conflict_rows_excluded': excluded,
              'july_september_rows_not_fitted_referenced_or_scored': reserved,
              'results': results, 'within_assumption_comparisons': comparisons, 'folds': folds,
              'evaluation_row_set_sha256': hashlib.sha256('\n'.join(sorted(evaluated)).encode()).hexdigest(),
              'all_fixed_lag_baseline_windows_reproduced': True, 'protected_files_sha256': protected,
              'protected_files_unchanged': True, 'model_files_written': False,
              'per_trade_features_or_predictions_written': False, 'october_targets_read': False,
              'restricted_inputs_read': False, 'historical_publication_or_revision_vintages_verified': False,
              'candidate_selected_or_promoted': False, 'overfitting_ruled_out': False,
              'limits': ['Only hypothetical availability schedules, not actual historical first-release/revision evidence.',
                         'Earlier evaluation prices can enter later queries only after their specified assumed availability date.',
                         'Training labels and train features obey monthly availability in both monthly modes.',
                         'Within-assumption pairs share model weights and evaluation rows; cross-assumption models differ.',
                         'Already-inspected development dates; no new blind future result or causal effect.',
                         'Monthly acquisition occurs at its assumed earliest date here; real manual delays may be longer.',
                         'No model/policy/deployment change follows automatically from these scores.']}
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    for name in MODES:
        m = results[name]['pooled']; print(name, 'MAE', round(m['mae_manwon'], 3), 'within10', round(100*m['within_10_percent_rate'], 2))
    return report


if __name__ == '__main__':
    try: run()
    except (ValueError, KeyError, OSError):
        raise SystemExit('Reference diagnostic stopped; verify pinned inputs or read recorded results. Source rows withheld.') from None
