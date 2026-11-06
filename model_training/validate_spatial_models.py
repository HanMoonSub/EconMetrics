"""Fixed-window spatial ablations, conservative references and clustered uncertainty."""
import argparse
import json
import os
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from asof_reference_features import asof_features, available_pool
from compare_spatial_models import (ROOT, VARIANTS, attach_spatial, checked_metrics,
    common_support, fit_variants, load_spatial, predict_variants, protected_files,
    verify_protected, write_private)
from frozen_candidate import feature_frame, runtime
from prepare_location_data import private_location_path
from prospective_study import verify_forecasts
from reviewed_candidate import load_candidate
from trade_snapshot_store import now_seoul
from versioned_model_data import sha256

PROTOCOL = 'model_training/spatial_validation_protocol_20261106.json'
IMPLEMENTATION = 'model_training/validate_spatial_models.py'
MODES = ('contract_lag', 'monthly_mature')


def validate_protocol(protocol):
    previous = None
    for start, end in protocol['windows']:
        a, b = pd.Timestamp(start), pd.Timestamp(end)
        if (a >= b or b > pd.Timestamp('2026-07-01')
                or a < pd.Timestamp('2025-01-01') or previous is not None and a < previous):
            raise ValueError('Overlapping or protected validation windows')
        previous = b
    if (len(protocol['windows']) != 3 or protocol['training_gap_days'] != 30
            or protocol['reference_modes'] != list(MODES)
            or protocol['historical_facility_availability_verified'] is not False
            or protocol['automatic_web_activation'] is not False
            or protocol['october_or_future_targets_allowed'] is not False):
        raise ValueError('Unexpected validation scope')


def price_free_window_queries(training, targets, start, end, model, mode):
    cutoff = pd.Timestamp(start) - pd.Timedelta(days=30)
    if (training.empty or targets.empty or not training.contract_date.lt(cutoff).all()
            or not targets.contract_date.ge(start).all() or not targets.contract_date.lt(end).all()
            or pd.Timestamp(end) > pd.Timestamp('2026-07-01')
            or set(training.source_csv_row) & set(targets.source_csv_row)):
        raise ValueError('Invalid chronological partition or protected target period')
    return past_road_queries(training, targets, model, mode)


def past_road_queries(training, targets, model, mode):
    queries = targets.drop(columns='price_manwon').copy()
    cache = {}
    for i, row in queries.iterrows():
        key = (row.aptSeq, row.contract_date)
        if key not in cache:
            pool = available_pool(training, row.contract_date, mode)
            own = pool.loc[pool.aptSeq.eq(row.aptSeq)
                & pool.contract_date.ge(row.contract_date - pd.Timedelta(days=model['history_features']['lookback_days']))
                & pool.contract_date.lt(row.contract_date - pd.Timedelta(days=model['history_features']['minimum_age_days']))]
            codes = set(own.public_road_code) - {''}
            cache[key] = next(iter(codes)) if len(codes) == 1 else ''
        queries.loc[i, 'public_road_code'] = cache[key]
    return queries


def cluster_interval(actual, control, candidate, ids, repetitions=2000, seed=42):
    """Resample whole apartment IDs, retaining transaction weights within a draw."""
    actual, control, candidate = [np.asarray(v, float) for v in (actual, control, candidate)]
    ids = np.asarray(ids)
    if (not len(actual) or not (actual.shape == control.shape == candidate.shape == ids.shape)
            or not all(np.isfinite(v).all() for v in (actual, control, candidate))
            or (actual <= 0).any() or repetitions < 100):
        raise ValueError('Invalid paired cluster interval input')
    keys = np.unique(ids)
    if len(keys) < 5:
        return {'clusters': len(keys), 'interval': None, 'reason': 'fewer_than_five_clusters'}
    totals = []
    for key in keys:
        mask = ids == key
        base_error, next_error = abs(control[mask] - actual[mask]), abs(candidate[mask] - actual[mask])
        totals.append([mask.sum(), base_error.sum(), next_error.sum(),
                       (base_error / actual[mask] <= .1).sum(), (next_error / actual[mask] <= .1).sum()])
    totals = np.asarray(totals, float)
    draws = np.random.default_rng(seed).integers(0, len(keys), size=(repetitions, len(keys)))
    sums = totals[draws].sum(axis=1)
    delta = (sums[:, 1] - sums[:, 2]) / sums[:, 0]
    hit_delta = 100 * (sums[:, 4] - sums[:, 3]) / sums[:, 0]
    return {'clusters': len(keys), 'repetitions': repetitions, 'seed': seed,
            'interval': {'mae_improvement_manwon_95': [float(v) for v in np.quantile(delta, [.025, .975])],
                         'within_10_percentage_point_change_95': [float(v) for v in np.quantile(hit_delta, [.025, .975])]},
            'interpretation': 'Conditional paired uncertainty on observed IDs; not future or causal assurance.'}


def record_plan(folder, spatial_csv, source_manifest, initial_study, root=ROOT):
    _, metadata = load_spatial(spatial_csv, source_manifest)
    folder = private_location_path(folder, metadata)
    initial_study = private_location_path(initial_study, metadata)
    protocol = json.loads((root / PROTOCOL).read_text()); validate_protocol(protocol)
    candidate_report = json.loads((root / 'reports/reviewed_candidate_20261103/training_validation.json').read_text())
    original = json.loads((initial_study / 'validation.json').read_text())
    if (json.loads((initial_study / 'COMMITTED.json').read_text())
            != {'validation_sha256': sha256(initial_study / 'validation.json')}
            or sha256(initial_study / 'candidates.joblib') != original['model_sha256']):
        raise ValueError('Initial spatial study is incomplete')
    _, seal, events = verify_forecasts(root)
    names = [PROTOCOL, IMPLEMENTATION, 'model_training/compare_spatial_models.py',
             'model_training/asof_reference_features.py', 'model_training/frozen_candidate.py',
             'model_training/segmented_trade_models.py']
    protected = protected_files(root)
    folder.mkdir(mode=0o700, exist_ok=False)
    plan = {'study_id': protocol['study_id'], 'recorded_at': now_seoul().isoformat(),
            'protocol': protocol, 'runtime': runtime(),
            'spatial_csv': str(spatial_csv), 'source_manifest': str(source_manifest),
            'spatial_csv_sha256': sha256(spatial_csv), 'source_manifest_sha256': sha256(source_manifest),
            'initial_study': str(initial_study), 'initial_model_sha256': original['model_sha256'],
            'current_model_sha256': candidate_report['bundle_sha256'],
            'code_sha256': {name: sha256(root / name) for name in names},
            'protected_files_sha256': protected, 'original_forecasts': len(events),
            'original_forecasts_sha256': seal['forecasts_sha256'],
            'historical_facility_availability_verified': False,
            'automatic_web_activation': False, 'future_targets_opened': False}
    write_private(folder / 'plan.json', plan)
    write_private(folder / 'plan_lock.json', {'plan_sha256': sha256(folder / 'plan.json'),
                                             'recorded_before_fitting_or_scoring': True})
    return plan


def verify_plan(folder, root=ROOT):
    p = json.loads((folder / 'plan.json').read_text())
    if (json.loads((folder / 'plan_lock.json').read_text()) != {
            'plan_sha256': sha256(folder / 'plan.json'), 'recorded_before_fitting_or_scoring': True}
            or p['runtime'] != runtime()
            or sha256(Path(p['spatial_csv'])) != p['spatial_csv_sha256']
            or sha256(Path(p['source_manifest'])) != p['source_manifest_sha256']
            or any(sha256(root / name) != value for name, value in p['code_sha256'].items())):
        raise ValueError('Validation plan or dependencies changed')
    validate_protocol(p['protocol']); verify_protected(root, p['protected_files_sha256'])
    return p


def progress(folder, stage):
    path = folder / 'progress.json'
    path.write_text(json.dumps({'stage': stage, 'updated_at': now_seoul().isoformat()}))
    path.chmod(0o600)


def save_predictions(path, frame):
    with path.open('x', encoding='utf-8') as stream:
        os.chmod(path, 0o600); frame.to_csv(stream, index=False)


def run_fold(folder, number, root=ROOT):
    p = verify_plan(folder, root); protocol = p['protocol']
    if number not in range(len(protocol['windows'])):
        raise ValueError('Unknown validation fold')
    index, metadata = load_spatial(Path(p['spatial_csv']), Path(p['source_manifest']))
    output = private_location_path(folder / f'fold-{number}', metadata)
    output.mkdir(mode=0o700, exist_ok=False); progress(output, 'loading_verified_data')
    candidate, _ = load_candidate(p['current_model_sha256'], root)
    data, _ = candidate.data.offline_training_inputs()
    start, end = protocol['windows'][number]; cutoff = pd.Timestamp(start) - pd.Timedelta(days=30)
    training = data.loc[data.contract_date.lt(cutoff)].reset_index(drop=True)
    targets = data.loc[data.contract_date.ge(start) & data.contract_date.lt(end)].reset_index(drop=True)
    progress(output, 'building_training_features')
    train = feature_frame(training, training.drop(columns='price_manwon'), candidate.plan['model'])
    train['price_manwon'] = training.price_manwon.to_numpy(); train = attach_spatial(train, index)
    train = train.loc[common_support(train)].copy()
    held = {}
    for mode in MODES:
        queries = price_free_window_queries(training, targets, start, end, candidate.plan['model'], mode)
        frame, _ = asof_features(training, queries, candidate.plan['model'], mode)
        held[mode] = attach_spatial(frame, index)
    mask = common_support(held[MODES[0]]) & common_support(held[MODES[1]])
    if not mask.any(): raise ValueError('No paired targets across reference modes')
    progress(output, 'fitting_four_models')
    models = fit_variants(train, protocol['forest'], protocol['minimum_training_rows'])
    progress(output, 'scoring_and_serializing')
    train_predictions = predict_variants(models, train.drop(columns='price_manwon'))
    train_scores = {name: checked_metrics(train.price_manwon, value) for name, value in train_predictions.items()}
    scores, details = {}, []
    for mode in MODES:
        predictions = predict_variants(models, held[mode].loc[mask])
        scores[mode] = {name: checked_metrics(targets.loc[mask, 'price_manwon'], value)
                        for name, value in predictions.items()}
        part = targets.loc[mask, ['source_csv_row', 'aptSeq', 'contract_date', 'area', 'price_manwon']].copy()
        part['reference_mode'] = mode
        for name, value in predictions.items(): part[name] = value
        details.append(part)
    model_path = output / 'models.joblib'
    with model_path.open('xb') as stream:
        os.chmod(model_path, 0o600); joblib.dump(models, stream, compress=3)
    reloaded = joblib.load(model_path)
    for mode, part in zip(MODES, details):
        again = predict_variants(reloaded, held[mode].loc[mask])
        if any(not np.array_equal(again[name], part[name].to_numpy()) for name in VARIANTS):
            raise ValueError('Fold serialization changed predictions')
    save_predictions(output / 'predictions.csv', pd.concat(details, ignore_index=True))
    verify_plan(folder, root)
    result = {'fold': number, 'start_inclusive': start, 'end_exclusive': end,
              'training_end_exclusive': cutoff.date().isoformat(),
              'raw_training_rows': len(training), 'common_training_rows': len(train),
              'raw_target_rows': len(targets), 'common_target_rows': int(mask.sum()),
              'excluded_target_rows': int((~mask).sum()), 'target_ids': int(targets.loc[mask, 'aptSeq'].nunique()),
              'scores': scores, 'in_sample_scores': train_scores,
              'model_sha256': sha256(model_path), 'predictions_sha256': sha256(output / 'predictions.csv'),
              'serialization_exact_match': True, 'future_targets_opened': False}
    write_private(output / 'validation.json', result)
    write_private(output / 'COMMITTED.json', {'validation_sha256': sha256(output / 'validation.json')})
    progress(output, 'complete')
    return result


def screen_candidate(pooled, intervals, folds, name, rules):
    primary, conservative = pooled['contract_lag'], pooled['monthly_mature']
    base = primary['control']['mae_manwon']
    relative = 1 - primary[name]['mae_manwon'] / base if base > 0 else 0
    interval = intervals['contract_lag'][name]['interval']
    checks = {'minimum_pooled_mae_reduction': relative >= rules['minimum_pooled_mae_reduction'],
              'every_window_lower_mae': all(f['scores']['contract_lag'][name]['mae_manwon']
                                           < f['scores']['contract_lag']['control']['mae_manwon'] for f in folds),
              'both_modes_no_lower_within_10': all(pooled[m][name]['within_10_percent_rate']
                                                >= pooled[m]['control']['within_10_percent_rate'] for m in MODES),
              'positive_cluster_interval': interval is not None and interval['mae_improvement_manwon_95'][0] > 0,
              'conservative_pooled_improvement': conservative[name]['mae_manwon'] < conservative['control']['mae_manwon']}
    return {'checks': checks, 'retrospective_screen_passed': all(checks.values()),
            'web_activation_approved': False}


def summarize(folder, root=ROOT):
    p = verify_plan(folder, root); folds, frames = [], []
    for number in range(len(p['protocol']['windows'])):
        path = folder / f'fold-{number}'
        result = json.loads((path / 'validation.json').read_text())
        if (json.loads((path / 'COMMITTED.json').read_text()) != {'validation_sha256': sha256(path / 'validation.json')}
                or sha256(path / 'predictions.csv') != result['predictions_sha256']
                or sha256(path / 'models.joblib') != result['model_sha256']):
            raise ValueError('Fold incomplete or modified')
        folds.append(result)
        frame = pd.read_csv(path / 'predictions.csv', dtype={'source_csv_row': str}, float_precision='round_trip')
        frames.append(frame)
    all_rows = pd.concat(frames, ignore_index=True)
    pooled, intervals, segments = {}, {}, {}
    for mode in MODES:
        rows = all_rows.loc[all_rows.reference_mode.eq(mode)]
        if rows.source_csv_row.duplicated().any(): raise ValueError('Overlapping validation targets')
        pooled[mode] = {name: checked_metrics(rows.price_manwon, rows[name]) for name in VARIANTS}
        intervals[mode] = {name: cluster_interval(rows.price_manwon, rows.control, rows[name], rows.aptSeq,
            repetitions=p['protocol']['bootstrap']['repetitions'], seed=p['protocol']['bootstrap']['seed'])
            for name in VARIANTS if name != 'control'}
        segments[mode] = {}
        for label, mask in [('up_to_60', rows.area.le(60)), ('60_to_85', rows.area.gt(60) & rows.area.le(85)),
                            ('over_85', rows.area.gt(85))]:
            part = rows.loc[mask]
            segments[mode][label] = {'rows': len(part), 'scores': {
                name: checked_metrics(part.price_manwon, part[name]) for name in VARIANTS}
                if len(part) >= p['protocol']['minimum_segment_rows'] else None}
    _, seal, old_events = verify_forecasts(root)
    if seal['forecasts_sha256'] != p['original_forecasts_sha256']: raise ValueError('Original forecasts changed')
    result = {'study_id': p['study_id'], 'completed_at': now_seoul().isoformat(),
              'folds': folds, 'pooled': pooled, 'cluster_intervals': intervals, 'area_segments': segments,
              'screen': {name: screen_candidate(pooled, intervals, folds, name, p['protocol']['screen'])
                         for name in VARIANTS if name != 'control'},
              'existing_forward_forecasts_preserved': len(old_events), 'plan_sha256': sha256(folder / 'plan.json'),
              'historical_facility_availability_verified': False, 'unseen_final_test': False,
              'web_activation_approved': False, 'future_targets_opened': False}
    write_private(folder / 'validation.json', result)
    write_private(folder / 'COMMITTED.json', {'validation_sha256': sha256(folder / 'validation.json')})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['plan', 'fold', 'summarize'])
    parser.add_argument('--folder', type=Path, required=True)
    parser.add_argument('--spatial-csv', type=Path)
    parser.add_argument('--source-manifest', type=Path)
    parser.add_argument('--initial-study', type=Path)
    parser.add_argument('--fold', type=int)
    args = parser.parse_args()
    try:
        if args.command == 'plan':
            result = record_plan(args.folder, args.spatial_csv, args.source_manifest, args.initial_study)
            result = {'study_id': result['study_id'], 'plan_recorded': True}
        elif args.command == 'fold': result = run_fold(args.folder, args.fold)
        else: result = summarize(args.folder)
        print(json.dumps(result, allow_nan=False))
    except (ValueError, OSError, KeyError, TypeError):
        parser.exit(1, 'Spatial validation stopped; private details withheld.\n')


if __name__ == '__main__':
    main()
