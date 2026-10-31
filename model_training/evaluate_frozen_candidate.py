"""Score a preselected model on reserved dates and identifier-disjoint groups.

Never chooses another candidate, writes per-trade predictions, serializes fitted
models, or changes serving artifacts. The frozen protocol pins all public inputs.
"""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn

from compare_history_features import RATES, estimator, join_rates
from compare_public_features import ROOT, TARGET, metrics, read_rows, validate_trades
from prepare_history_dataset import OUTPUT

PROTOCOL = 'model_training/holdout_evaluation_protocol.json'
HISTORY_PROTOCOL = 'model_training/history_experiment_protocol.json'
SELECTION = 'reports/history_expansion_20261031/model_comparison.json'
REPORT = 'reports/holdout_evaluation_20261031'
INPUTS = {OUTPUT, RATES, HISTORY_PROTOCOL, SELECTION}


def validate_protocol(protocol):
    if (protocol['region_code'] != '43113' or protocol['selected_candidate'] != 'dong_rate'
            or protocol['controls'] != ['baseline', 'dong']
            or set(protocol['inputs_sha256']) != INPUTS
            or protocol['selection_source'] != SELECTION
            or any(protocol[name] for name in
                   ['serialize_models', 'write_per_trade_predictions', 'change_serving_model'])):
        raise ValueError('Only the frozen candidate, controls and public input paths are permitted')
    temporal, stress = protocol['temporal'], protocol['group_stress']
    for spec in [temporal, stress]:
        if (spec['training_gap_days'] < 0
                or not pd.Timestamp(spec['train_start']) < pd.Timestamp(spec['evaluation_start'])
                < pd.Timestamp(spec['evaluation_end_exclusive'])):
            raise ValueError('Invalid evaluation dates or training gap')
    if (not isinstance(stress['groups'], int) or stress['groups'] < 2
            or stress['group_key'] != 'aptSeq' or not stress['seed']
            or stress['evaluation_end_exclusive'] > temporal['evaluation_start']
            or temporal['fresh_month'] in temporal['previously_evaluated_months']
            or not temporal['evaluation_start'][:7] <= temporal['fresh_month']
            < temporal['evaluation_end_exclusive'][:7]):
        raise ValueError('Invalid group partition or fresh evaluation month')


def verify_inputs(root, protocol):
    for name in INPUTS:
        if hashlib.sha256((Path(root) / name).read_bytes()).hexdigest() != protocol['inputs_sha256'][name]:
            raise ValueError('An input changed after the evaluation protocol was frozen')


def group_number(complex_id, seed, groups):
    payload = (seed + '|' + str(complex_id)).encode('utf-8')
    return int.from_bytes(hashlib.sha256(payload).digest(), 'big') % groups


def temporal_partition(data, spec):
    start = pd.Timestamp(spec['evaluation_start'])
    cutoff = start - pd.Timedelta(days=spec['training_gap_days'])
    train = data[data['contract_date'].ge(spec['train_start']) & data['contract_date'].lt(cutoff)].copy()
    evaluation = data[data['contract_date'].ge(start)
                      & data['contract_date'].lt(spec['evaluation_end_exclusive'])].copy()
    if train.empty or evaluation.empty or train['contract_date'].max() >= cutoff:
        raise ValueError('Empty or overlapping temporal evaluation')
    if set(train['source_csv_row']) & set(evaluation['source_csv_row']):
        raise ValueError('A source row entered both training and evaluation')
    return train, evaluation


def stress_partitions(data, spec):
    train, evaluation = temporal_partition(data, spec)
    train_group = train['aptSeq'].map(lambda value: group_number(value, spec['seed'], spec['groups']))
    eval_group = evaluation['aptSeq'].map(lambda value: group_number(value, spec['seed'], spec['groups']))
    for group in range(spec['groups']):
        training = train[train_group.ne(group)].copy()
        held = evaluation[eval_group.eq(group)].copy()
        if training.empty or held.empty or set(training['aptSeq']) & set(held['aptSeq']):
            raise ValueError('Empty group or apartment identifier leakage')
        yield group, training, held


def fit_predictions(train, evaluation, candidate, parameters):
    model, columns = estimator(candidate, parameters)
    model.fit(train[columns], train[TARGET])
    return model.predict(evaluation[columns])


def partition_details(train, evaluation):
    return {'train_rows': len(train), 'train_start': train['contract_date'].min().date().isoformat(),
            'train_end': train['contract_date'].max().date().isoformat(),
            'train_complex_ids': int(train['aptSeq'].nunique()),
            'evaluation_rows': len(evaluation),
            'evaluation_complex_ids': int(evaluation['aptSeq'].nunique()),
            'evaluation_start': evaluation['contract_date'].min().date().isoformat(),
            'evaluation_end': evaluation['contract_date'].max().date().isoformat(),
            'unknown_dong_rows': int((~evaluation['dong_code'].isin(train['dong_code'])).sum())}


def grouped_metrics(actual, prediction, unseen):
    actual, prediction, unseen = np.asarray(actual), np.asarray(prediction), np.asarray(unseen)
    return {name: metrics(actual[mask], prediction[mask]) if mask.any() else None
            for name, mask in [('seen_complex', ~unseen), ('unseen_complex', unseen)]}


def temporal_evaluation(data, protocol):
    train, evaluation = temporal_partition(data, protocol['temporal'])
    months = evaluation['contract_date'].dt.strftime('%Y-%m')
    unseen = (~evaluation['aptSeq'].isin(train['aptSeq'])).to_numpy()
    results = {}
    for candidate in protocol['controls'] + [protocol['selected_candidate']]:
        prediction = fit_predictions(train, evaluation, candidate, protocol['forest'])
        results[candidate] = {'overall': metrics(evaluation[TARGET], prediction),
            'months': {month: metrics(evaluation.loc[mask, TARGET], prediction[mask.to_numpy()])
                       for month in sorted(months.unique()) for mask in [months.eq(month)]},
            'complex_groups': grouped_metrics(evaluation[TARGET], prediction, unseen)}
    return {'partition': partition_details(train, evaluation),
            'unseen_complex_rows': int(unseen.sum()),
            'fresh_month': protocol['temporal']['fresh_month'],
            'results': results}


def stress_evaluation(data, protocol):
    pooled = {name: {'actual': [], 'prediction': []}
              for name in protocol['controls'] + [protocol['selected_candidate']]}
    evaluated_ids, complex_ids, folds = set(), set(), []
    for group, train, evaluation in stress_partitions(data, protocol['group_stress']):
        ids = set(evaluation['source_csv_row'])
        if ids & evaluated_ids:
            raise ValueError('Group evaluation rows were scored twice')
        evaluated_ids.update(ids); complex_ids.update(evaluation['aptSeq'])
        fold = {'group': group, **partition_details(train, evaluation), 'complex_id_overlap': 0, 'results': {}}
        for candidate in pooled:
            prediction = fit_predictions(train, evaluation, candidate, protocol['forest'])
            fold['results'][candidate] = metrics(evaluation[TARGET], prediction)
            pooled[candidate]['actual'].extend(evaluation[TARGET])
            pooled[candidate]['prediction'].extend(prediction)
        folds.append(fold)
    _, full_evaluation = temporal_partition(data, protocol['group_stress'])
    if evaluated_ids != set(full_evaluation['source_csv_row']):
        raise ValueError('Group partitions did not cover the entire stress period exactly once')
    results = {candidate: metrics(values['actual'], values['prediction'])
               for candidate, values in pooled.items()}
    return {'evaluation_rows': len(evaluated_ids), 'evaluation_complex_ids': len(complex_ids),
            'all_evaluation_ids_absent_from_their_training_fold': True,
            'each_evaluation_row_scored_once': True, 'folds': folds, 'results': results}


def relative_check(candidate, control, rule):
    base = control['mae_manwon']
    reduction = 1 - candidate['mae_manwon'] / base if base > 0 else None
    coverage = candidate['within_10_percent_rate'] >= control['within_10_percent_rate']
    return {'relative_mae_reduction': reduction, 'no_lower_within_10_percent_rate': coverage,
            'passes_pooled_relative_check': bool(reduction is not None
                and reduction >= rule['minimum_relative_mae_reduction']
                and (coverage or not rule['require_no_lower_within_10_percent_rate']))}


def comparison_checks(temporal, stress, protocol):
    selected = protocol['selected_candidate']; rule = protocol['comparison_rule']
    results = {}
    for control in protocol['controls']:
        temporal_check = relative_check(temporal['results'][selected]['overall'],
                                        temporal['results'][control]['overall'], rule)
        temporal_check['lower_mae_in_each_month'] = all(
            row['mae_manwon'] < temporal['results'][control]['months'][month]['mae_manwon']
            for month, row in temporal['results'][selected]['months'].items())
        temporal_check['passes_relative_check'] = temporal_check['passes_pooled_relative_check'] and (
            temporal_check['lower_mae_in_each_month'] or not rule['require_lower_mae_in_each_temporal_month'])
        results['temporal_against_' + control] = temporal_check
        results['stress_against_' + control] = relative_check(stress['results'][selected], stress['results'][control], rule)
    return results


def run(root=ROOT):
    root = Path(root); output = root / REPORT / 'validation.json'
    if output.exists():
        raise ValueError('This frozen evaluation was already scored; read its report instead of repeatedly testing')
    protocol = json.loads((root / PROTOCOL).read_text())
    validate_protocol(protocol); verify_inputs(root, protocol)
    history = json.loads((root / HISTORY_PROTOCOL).read_text())
    selection = json.loads((root / SELECTION).read_text())
    if (protocol['forest'] != history['forest']
            or not selection['screening']['dong_rate']['advance_for_further_research']
            or not selection['incremental_rate_screening']['dong_rate']['advance_for_further_research']):
        raise ValueError('The candidate or parameters disagree with the recorded development selection')
    protected = ['backend/model.pkl', 'backend/metadata.json',
                 'model_training/data/apt_trade_heungdeok_raw.csv', 'model_training/data/apt_trade_heungdeok_clean.csv']
    before = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in protected}
    data = validate_trades(read_rows(root / OUTPUT), history)
    data = join_rates(data, read_rows(root / RATES))
    data['dong_code'] = data['sggCd'] + data['umdCd']
    temporal = temporal_evaluation(data, protocol)
    stress = stress_evaluation(data, protocol)
    if before != {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in protected}:
        raise ValueError('Existing serving or source artifacts changed')
    verify_inputs(root, protocol)
    report = {'protocol': protocol,
        'protocol_sha256': hashlib.sha256((root / PROTOCOL).read_bytes()).hexdigest(),
        'sklearn_version': sklearn.__version__, 'temporal': temporal, 'group_stress': stress,
        'relative_checks': comparison_checks(temporal, stress, protocol),
        'selected_candidate_unchanged': True, 'selection_or_tuning_after_holdout': False,
        'model_files_written': False, 'per_trade_predictions_written': False,
        'restricted_inputs_read': False, 'existing_artifacts_unchanged': True,
        'existing_artifacts_sha256': before,
        'limits': ['July/August was previously evaluated; September is newly scored but provisional.',
                   'Group stress uses previously inspected development dates and public apartment IDs, not verified physical-complex identities.',
                   'Training gaps do not establish historical label or revision availability.',
                   'Rates are known at each contract date, not known in advance at the start of the forecast period.',
                   'Relative checks alone do not establish acceptable absolute error, causal effects or deployment readiness.']}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    for name, value in temporal['results'].items():
        print(name, 'reserved MAE:', round(value['overall']['mae_manwon'], 3),
              'within 10%:', round(value['overall']['within_10_percent_rate'] * 100, 2))
    print('Stress evaluation rows:', stress['evaluation_rows'], '; complex IDs:', stress['evaluation_complex_ids'])
    return report


if __name__ == '__main__':
    argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        run()
    except (ValueError, KeyError, OSError):
        raise SystemExit('Frozen evaluation stopped: check the pinned inputs/protocol or read the existing report; no source rows printed.') from None
