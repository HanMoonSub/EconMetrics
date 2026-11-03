"""Bounded complexity-control study on previously inspected development dates.

Three fixed configurations, nine existing temporal folds. No July-September
target use, October access, artifact overwrite, or automatic model promotion.
"""
from concurrent.futures import ThreadPoolExecutor
import copy
import hashlib
import json
from pathlib import Path

import numpy as np

from candidate_scope_policy import file_digest
from compare_context_features import development_data
from compare_public_features import ROOT, TARGET, metrics, read_rows, windows
from compare_segmented_models import attach_roads
from frozen_candidate import feature_frame, fit_split, predict_prepared
from prepare_history_dataset import OUTPUT as TRADES
from prepare_public_road_attributes import ROAD_FILE
from train_frozen_candidate import complexity

PROTOCOL = 'model_training/regularization_protocol_20261103.json'
FOLDER = 'reports/regularization_20261103'
PRIOR = 'reports/context_comparison_20261103/validation.json'
CONFIGS = {'baseline': {'max_depth': None, 'min_samples_leaf': 5},
           'moderate': {'max_depth': 16, 'min_samples_leaf': 10},
           'strong': {'max_depth': 12, 'min_samples_leaf': 20}}
RULE = {'minimum_mean_supported_gap_reduction': .2, 'maximum_pooled_mae_ratio': 1.,
        'require_no_lower_within_10_rate': True, 'maximum_supported_mae_ratio': 1.,
        'minimum_noninferior_windows': 6, 'noninferior_window_mae_ratio': 1.01,
        'maximum_worst_window_mae_ratio': 1.02}


def verify(root, protocol):
    root = Path(root)
    if (root / 'outputs/final_evaluation_20261103/target_access.json').exists():
        raise ValueError('Target period access has begun; do not select against that period')
    lock = json.loads((root / FOLDER / 'protocol_lock.json').read_text())
    if lock['protocol_sha256'] != file_digest(root / PROTOCOL):
        raise ValueError('Regularization protocol changed')
    if (protocol['configurations'] != CONFIGS or protocol['selection_rule'] != RULE
            or protocol['execution_workers'] != 3
            or any(protocol[key] for key in ('score_reserved_rows', 'serialize_models', 'change_serving_model', 'october_targets_allowed'))):
        raise ValueError('Only the fixed bounded study is permitted')
    original = json.loads((root / 'model_training/context_feature_protocol_20261103.json').read_text())
    for key in ('validation_windows', 'development_start', 'development_end_exclusive', 'reserved_end_exclusive',
                'region_code', 'training_gap_days', 'history_features', 'peer_features',
                'minimum_warm_training_rows', 'forest', 'excluded_identity_ids'):
        if protocol[key] != original[key]:
            raise ValueError('Paired baseline/data settings changed')
    for name, expected in protocol['inputs_sha256'].items():
        if file_digest(root / name) != expected:
            raise ValueError('Pinned study source or implementation changed')


def fit_one(name, train, held, protocol):
    parameters = {key: copy.deepcopy(protocol[key]) for key in
                  ('forest', 'history_features', 'peer_features', 'minimum_warm_training_rows')}
    parameters['forest'].update(CONFIGS[name])
    bundle, _ = fit_split(train, parameters)
    train_prediction = predict_prepared(bundle, train.drop(columns=TARGET))
    validation_prediction = predict_prepared(bundle, held)
    return {'train_prediction': train_prediction, 'validation_prediction': validation_prediction,
            'complexity': complexity(bundle)}


def fit_candidates(train, held, protocol, workers=3):
    # Each worker owns deep copies; model RNGs are independently fixed. No
    # mutable pandas frame or fitted model is shared between worker tasks.
    with ThreadPoolExecutor(max_workers=workers) as pool:
        tasks = {name: pool.submit(fit_one, name, train.copy(deep=True), held.copy(deep=True), protocol)
                 for name in CONFIGS}
        return {name: tasks[name].result() for name in CONFIGS}


def choose(results, rule=RULE):
    base = results['baseline']; decisions = {}
    if not base['folds'] or any(len(results[name]['folds']) != len(base['folds']) for name in CONFIGS):
        raise ValueError('Matched nonempty fold lists required')
    baseline_gap = float(np.mean([max(0., f['supported_validation_mae'] - f['supported_train_mae']) for f in base['folds']]))
    for name in CONFIGS:
        if name == 'baseline': continue
        value = results[name]
        gap = float(np.mean([max(0., f['supported_validation_mae'] - f['supported_train_mae']) for f in value['folds']]))
        reduction = 1 - gap / baseline_gap if baseline_gap > 0 else None
        noninferior = sum(f['validation']['mae_manwon'] <= b['validation']['mae_manwon'] * rule['noninferior_window_mae_ratio']
                         for f, b in zip(value['folds'], base['folds']))
        checks = {
            'pooled_validation_mae_preserved': value['pooled']['mae_manwon'] <= base['pooled']['mae_manwon'] * rule['maximum_pooled_mae_ratio'],
            'pooled_within_10_preserved': value['pooled']['within_10_percent_rate'] >= base['pooled']['within_10_percent_rate'],
            'supported_validation_mae_preserved': value['supported']['mae_manwon'] <= base['supported']['mae_manwon'] * rule['maximum_supported_mae_ratio'],
            'gap_reduced': reduction is not None and reduction >= rule['minimum_mean_supported_gap_reduction'],
            'enough_noninferior_windows': noninferior >= rule['minimum_noninferior_windows'],
            'worst_window_preserved': max(f['validation']['mae_manwon'] for f in value['folds']) <=
                max(f['validation']['mae_manwon'] for f in base['folds']) * rule['maximum_worst_window_mae_ratio']}
        decisions[name] = {'checks': checks, 'qualifies_for_further_research': all(checks.values()),
                           'mean_supported_positive_mae_gap': gap,
                           'mean_supported_gap_reduction': reduction, 'noninferior_windows': noninferior}
    passing = [name for name in decisions if decisions[name]['qualifies_for_further_research']]
    selected = min(passing, key=lambda name: (results[name]['pooled']['mae_manwon'], list(CONFIGS).index(name))) if passing else 'baseline'
    return {'selected_for_further_research': selected, 'candidate_checks': decisions,
            'baseline_mean_supported_positive_mae_gap': baseline_gap,
            'serving_model_changed': False, 'overfitting_ruled_out': False}


def run(root=ROOT):
    root = Path(root); target = root / FOLDER / 'validation.json'
    if target.exists(): raise ValueError('Read the recorded study; do not extend the search or overwrite it')
    protocol = json.loads((root / PROTOCOL).read_text()); verify(root, protocol)
    protected = {name: file_digest(root / name) for name in protocol['protected_files']}
    rows = read_rows(root / TRADES)
    data, reserved, excluded = development_data(rows, protocol)
    data = attach_roads(data, read_rows(root / ROAD_FILE), [r['source_csv_row'] for r in rows])
    prior = json.loads((root / PRIOR).read_text())['temporal']['results']['split_residual']
    folds, pooled, row_ids = [], {name: {'actual': [], 'prediction': [], 'supported': [], 'ids': []} for name in CONFIGS}, set()
    for index, (start, training, evaluation) in enumerate(windows(data, protocol)):
        train = feature_frame(training, training, protocol)
        held = feature_frame(training, evaluation.drop(columns=TARGET), protocol)
        fitted = fit_candidates(train, held, protocol)
        train_mask = train['hist_complex_count'].ge(3).to_numpy()
        held_mask = held['hist_complex_count'].ge(3).to_numpy()
        actual = evaluation[TARGET].to_numpy()
        ids = set(evaluation['source_csv_row'])
        if ids & row_ids: raise ValueError('Evaluation row repeated')
        row_ids.update(ids)
        fold = {'validation_start': start, 'training_rows': len(train), 'validation_rows': len(held), 'models': {}}
        for name in CONFIGS:
            output = fitted[name]; prediction = output['validation_prediction']
            train_metrics = metrics(training[TARGET], output['train_prediction'])
            validation = metrics(actual, prediction)
            if name == 'baseline':
                expected = prior['folds'][index]
                if (validation['rows'] != expected['rows'] or validation['within_10_percent_count'] != expected['within_10_percent_count']
                        or abs(validation['mae_manwon'] - expected['mae_manwon']) > 1e-9):
                    raise ValueError('Paired baseline failed to reproduce prior window')
            warm_train = metrics(training[TARGET].to_numpy()[train_mask], output['train_prediction'][train_mask])
            warm_held = metrics(actual[held_mask], prediction[held_mask])
            fold['models'][name] = {'training': train_metrics, 'validation': validation,
                'supported_training': warm_train, 'supported_validation': warm_held,
                'supported_train_mae': warm_train['mae_manwon'], 'supported_validation_mae': warm_held['mae_manwon'],
                'complexity': output['complexity']}
            value = pooled[name]
            value['actual'].extend(actual); value['prediction'].extend(prediction)
            value['supported'].extend(held_mask); value['ids'].extend(evaluation['aptSeq'])
        folds.append(fold)
        print('Completed fixed regularization window', start, flush=True)
    expected = data[data['contract_date'].ge(protocol['validation_windows'][0][0])]
    if row_ids != set(expected['source_csv_row']): raise ValueError('Development coverage mismatch')
    results = {}
    for name, values in pooled.items():
        actual = np.asarray(values['actual']); prediction = np.asarray(values['prediction']); mask = np.asarray(values['supported'])
        identifiers = np.asarray(values['ids'])
        results[name] = {'pooled': metrics(actual, prediction), 'supported': metrics(actual[mask], prediction[mask]),
                         'unsupported': metrics(actual[~mask], prediction[~mask]),
                         'folds': [{'validation_start': f['validation_start'], **f['models'][name]} for f in folds],
                         'per_id': [{'apartment_id': identifier, **metrics(actual[identifiers == identifier], prediction[identifiers == identifier])}
                                    for identifier in sorted(set(identifiers))]}
    decision = choose(results, protocol['selection_rule'])
    verify(root, protocol)
    if protected != {name: file_digest(root / name) for name in protected}: raise ValueError('Protected artifact changed')
    report = {'protocol_sha256': file_digest(root / PROTOCOL), 'development_rows': len(data),
              'validation_rows': len(row_ids), 'identity_conflict_rows_excluded': excluded,
              'july_september_rows_not_fitted_referenced_or_scored': reserved,
              'results': results, 'decision': decision, 'all_prior_baseline_windows_reproduced': True,
              'evaluation_row_set_sha256': hashlib.sha256('\n'.join(sorted(row_ids)).encode()).hexdigest(),
              'protected_files_sha256': protected, 'protected_files_unchanged': True,
              'model_files_written': False, 'per_trade_features_or_predictions_written': False,
              'october_targets_read': False, 'restricted_inputs_read': False,
              'limits': ['Previously inspected development dates; not an unseen final evaluation.',
                         'Training error is in-sample and training cohorts overlap across windows; no independent training sample-count claim.',
                         'Time and composition shift can contribute to generalization gaps.',
                         'Lower gaps caused only by worse training fit do not qualify without preserved validation performance.',
                         'Two preregistered regularization bundles, no independent attribution to one parameter.',
                         'Scope/support thresholds and reporting-vintage limitations are unchanged.',
                         'Passing a descriptive engineering screen cannot rule out overfitting or enable deployment.']}
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    for name, value in results.items():
        print(name, 'MAE', round(value['pooled']['mae_manwon'], 3), 'within10', round(100 * value['pooled']['within_10_percent_rate'], 2))
    print('Selected for further research:', decision['selected_for_further_research'])
    return report


if __name__ == '__main__':
    try: run()
    except (ValueError, KeyError, OSError):
        raise SystemExit('Bounded regularization study stopped; verify pinned inputs or read the recorded result. Source rows withheld.') from None
