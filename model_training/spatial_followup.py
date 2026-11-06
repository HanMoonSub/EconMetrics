"""September reference sensitivity and a new, immutable spatial forward ledger."""
import argparse
from collections import Counter
from datetime import date, timedelta
import json
from pathlib import Path
import re

import joblib
import numpy as np
import pandas as pd

from asof_reference_features import asof_features
from compare_spatial_models import (ROOT, VARIANTS, attach_spatial, checked_metrics,
    common_support, load_spatial, predict_variants, verify_protected, write_private)
from frozen_candidate import feature_frame
from prepare_location_data import private_location_path
from prospective_study import (cohort, forecast_batch, group_key, score_events,
                               selected_reference, verify_forecasts)
from reviewed_candidate import load_candidate
from trade_snapshot_pipeline import verify_dataset, month_range
from trade_snapshot_store import now_seoul
from validate_spatial_models import (MODES, cluster_interval, past_road_queries,
                                     save_predictions, verify_plan)
from versioned_model_data import read_csv, safe_path, sha256

IMPLEMENTATION = 'model_training/spatial_followup.py'
FORWARD_MODELS = (*VARIANTS, 'current_model', 'legacy_three_input', 'past_unit_median')


def initial_models(p):
    path = Path(p['initial_study']) / 'candidates.joblib'
    if sha256(path) != p['initial_model_sha256']:
        raise ValueError('Initial candidate weights changed')
    artifact = joblib.load(path)
    if artifact['serving_approved'] is not False or set(artifact['models']) != set(VARIANTS):
        raise ValueError('Unexpected study artifact')
    return artifact


def september(folder, root=ROOT):
    p = verify_plan(folder, root)
    index, metadata = load_spatial(Path(p['spatial_csv']), Path(p['source_manifest']))
    output = private_location_path(folder / 'september-reference', metadata)
    output.mkdir(mode=0o700, exist_ok=False)
    artifact = initial_models(p); candidate, _ = load_candidate(p['current_model_sha256'], root)
    training, _ = candidate.data.offline_training_inputs()
    reference = candidate.data.frame(candidate.data._reference)
    targets = reference.loc[reference.contract_date.ge('2026-09-01')
                            & reference.contract_date.lt('2026-10-01')].reset_index(drop=True)
    held = {}
    for mode in MODES:
        query = past_road_queries(training, targets, artifact['protocol'], mode)
        features, _ = asof_features(training, query, artifact['protocol'], mode)
        held[mode] = attach_spatial(features, index)
    primary_mask = common_support(held['contract_lag'])
    old = pd.read_csv(Path(p['initial_study']) / 'predictions.csv',
                      dtype={'source_csv_row': str}, float_precision='round_trip')
    primary_predictions = predict_variants(artifact['models'], held['contract_lag'].loc[primary_mask])
    if (old.source_csv_row.tolist() != targets.loc[primary_mask, 'source_csv_row'].astype(str).tolist()
            or any(not np.array_equal(primary_predictions[name], old[name].to_numpy()) for name in VARIANTS)):
        raise ValueError('Original September predictions no longer reproduce')
    mask = primary_mask & common_support(held['monthly_mature'])
    actual = targets.loc[mask, 'price_manwon'].to_numpy()
    scores, intervals, frames = {}, {}, []
    for mode in MODES:
        predictions = predict_variants(artifact['models'], held[mode].loc[mask])
        scores[mode] = {name: checked_metrics(actual, values) for name, values in predictions.items()}
        intervals[mode] = {name: cluster_interval(actual, predictions['control'], predictions[name],
                          targets.loc[mask, 'aptSeq'], **{k:p['protocol']['bootstrap'][k] for k in ('repetitions','seed')})
                           for name in VARIANTS if name != 'control'}
        rows = targets.loc[mask, ['source_csv_row','aptSeq','contract_date','price_manwon']].copy()
        rows['reference_mode'] = mode
        for name, values in predictions.items(): rows[name] = values
        frames.append(rows)
    save_predictions(output / 'predictions.csv', pd.concat(frames, ignore_index=True))
    result = {'checked_at': now_seoul().isoformat(), 'common_target_rows': int(mask.sum()),
              'original_contract_lag_rows': int(primary_mask.sum()), 'scores': scores,
              'cluster_intervals': intervals, 'original_predictions_exactly_reproduced': True,
              'models_retrained': False, 'historical_facility_availability_verified': False,
              'unseen_final_test': False, 'future_targets_opened': False,
              'predictions_sha256': sha256(output / 'predictions.csv')}
    verify_plan(folder, root)
    write_private(output / 'validation.json', result)
    write_private(output / 'COMMITTED.json', {'validation_sha256': sha256(output / 'validation.json')})
    return result


def attach_forward_predictions(reference, events, items, protocol, models, index, day):
    """Keep every registered configuration, including spatial coverage failures."""
    queries, positions = [], []
    for pos, event in enumerate(events):
        if event['blocking_reasons']: continue
        request = event['request']; own = reference.loc[reference.aptSeq.eq(request['apartment_id'])]
        codes = set(own.public_road_code) - {''}
        queries.append({'source_csv_row': f'spatial-forward-{pos}', 'aptSeq': request['apartment_id'],
                        'sggCd': '43113', 'dong_code': items[request['apartment_id']]['dong_code'],
                        'public_road_code': next(iter(codes)) if len(codes) == 1 else '',
                        'contract_date': pd.Timestamp(day),
                        **{name:request[name] for name in ('area','floor','built_year')}})
        positions.append(pos)
    if not queries: return events
    features = attach_spatial(feature_frame(reference, pd.DataFrame(queries), protocol), index)
    mask = common_support(features)
    predictions = predict_variants(models, features.loc[mask]) if mask.any() else {}
    offset = 0
    for i, pos in enumerate(positions):
        event = events[pos]
        if not mask.iloc[i]:
            event['blocking_reasons'].append('spatial_features_unavailable_or_insufficient_history')
            event['predictions_manwon'] = None
            continue
        previous = event['predictions_manwon']
        event['predictions_manwon'] = {name: float(values[offset]) for name, values in predictions.items()}
        event['predictions_manwon'].update(current_model=previous['candidate'],
            legacy_three_input=previous['serving_baseline'], past_unit_median=previous['past_unit_median'])
        offset += 1
    return events


def record_forward(folder, root=ROOT):
    p = verify_plan(folder, root); started = now_seoul(); day = started.date()
    index, metadata = load_spatial(Path(p['spatial_csv']), Path(p['source_manifest']))
    if date.fromisoformat(metadata['snapshot_date']) > day:
        raise ValueError('Facilities were not observed before the forecast')
    output = private_location_path(folder / 'forward', metadata); output.mkdir(mode=0o700, exist_ok=False)
    previous_plan, previous_seal, previous_events = verify_forecasts(root)
    reference, policy, items = selected_reference(root, previous_plan)
    lower = (day - timedelta(days=365)).isoformat()
    reference = reference.loc[reference.contract_date.ge(lower) & reference.contract_date.lt('2026-10-01')].copy()
    requests = cohort(reference)
    target_end = day + timedelta(days=30)
    not_before = (pd.Timestamp(target_end).to_period('M').to_timestamp('M') + pd.Timedelta(days=31)).date()
    plan = {'study_id': 'school-bus-forward-' + day.strftime('%Y%m%d') + '-v1',
            'recorded_at': started.isoformat(), 'forecast_date': day.isoformat(),
            'target_start_inclusive': (day+timedelta(days=1)).isoformat(),
            'target_end_inclusive': target_end.isoformat(), 'outcomes_not_before': not_before.isoformat(),
            'reference_start_inclusive': lower, 'reference_end_exclusive': '2026-10-01',
            'latest_30_day_reference_complete': False,
            'validation_plan_sha256': sha256(folder / 'plan.json'),
            'implementation_sha256': sha256(root / IMPLEMENTATION),
            'initial_model_sha256': p['initial_model_sha256'], 'models': list(FORWARD_MODELS),
            'cohort': 'all_exact_ID_area_floor_year_groups_observed_at_least_twice_in_fixed_reference_window',
            'outcome_rule': 'one_exact_public_attribute_match; cancelled_duplicate_multiple_or_blocked_is_unscored',
            'minimum_matched_requests': 100, 'minimum_distinct_ids': 20,
            'minimum_within_10_rate': .8, 'minimum_mae_reduction_vs_each': .05,
            'original_forecasts_sha256': previous_seal['forecasts_sha256'],
            'snapshot_date': metadata['snapshot_date'], 'models_retrained': False,
            'automatic_adoption': False, 'live_serving_enabled': False,
            'external_timestamp_attestation': False, 'future_targets_opened': False}
    write_private(output / 'plan.json', plan)
    write_private(output / 'plan_lock.json', {'plan_sha256': sha256(output / 'plan.json'),
                                             'recorded_before_forecasts': True})
    artifact = initial_models(p); candidate, _ = load_candidate(p['current_model_sha256'], root)
    if sha256(root / 'backend/model.pkl') != previous_plan['inputs_sha256']['backend/model.pkl']:
        raise ValueError('Legacy baseline changed')
    baseline = joblib.load(root / 'backend/model.pkl'); baseline.set_params(n_jobs=1)
    events = forecast_batch(reference, requests, policy, items, candidate.bundle, baseline, day.isoformat())
    events = attach_forward_predictions(reference, events, items, artifact['protocol'], artifact['models'], index, day)
    finished = now_seoul()
    if finished.date() != day or finished < started: raise ValueError('Forecast day changed')
    for event in events: event['recorded_at'] = finished.isoformat()
    write_private(output / 'forecasts.json', events)
    verify_plan(folder, root)
    _, old_seal, old_events = verify_forecasts(root)
    if old_seal['forecasts_sha256'] != previous_seal['forecasts_sha256']:
        raise ValueError('Original forecast ledger changed')
    result = {'study_id': plan['study_id'], 'started_at': started.isoformat(), 'sealed_at': now_seoul().isoformat(),
              'forecast_date': day.isoformat(), 'target_start_inclusive': plan['target_start_inclusive'],
              'target_end_inclusive': plan['target_end_inclusive'], 'outcomes_not_before': plan['outcomes_not_before'],
              'registered_requests': len(events), 'registered_ids': len({e['request']['apartment_id'] for e in events}),
              'saved_forecasts': sum(e['predictions_manwon'] is not None for e in events),
              'blocked_requests': sum(e['predictions_manwon'] is None for e in events),
              'blocking_reason_counts': dict(Counter(r for e in events for r in e['blocking_reasons'])),
              'models': list(FORWARD_MODELS), 'reference_rows': len(reference),
              'plan_sha256': sha256(output / 'plan.json'), 'forecasts_sha256': sha256(output / 'forecasts.json'),
              'original_forecasts_preserved': len(old_events), 'accuracy_metrics': None,
              'future_targets_opened': False, 'models_retrained': False,
              'automatic_adoption': False, 'latest_30_day_reference_complete': False,
              'external_timestamp_attestation': False}
    write_private(output / 'seal.json', result)
    write_private(output / 'COMMITTED.json', {'seal_sha256': sha256(output / 'seal.json')})
    return result


def verify_forward(folder, root=ROOT):
    p = verify_plan(folder, root); output = folder / 'forward'
    plan = json.loads((output / 'plan.json').read_text()); seal = json.loads((output / 'seal.json').read_text())
    day = date.fromisoformat(plan['forecast_date'])
    if (json.loads((output / 'plan_lock.json').read_text()) != {
            'plan_sha256': sha256(output / 'plan.json'), 'recorded_before_forecasts': True}
            or json.loads((output / 'COMMITTED.json').read_text()) != {'seal_sha256': sha256(output / 'seal.json')}
            or seal['plan_sha256'] != sha256(output / 'plan.json')
            or seal['forecasts_sha256'] != sha256(output / 'forecasts.json')
            or plan['validation_plan_sha256'] != sha256(folder / 'plan.json')
            or plan['implementation_sha256'] != sha256(root / IMPLEMENTATION)
            or plan['initial_model_sha256'] != p['initial_model_sha256']
            or plan['models'] != list(FORWARD_MODELS)
            or plan['target_start_inclusive'] != (day+timedelta(days=1)).isoformat()
            or plan['target_end_inclusive'] != (day+timedelta(days=30)).isoformat()
            or date.fromisoformat(plan['snapshot_date']) > day
            or any(plan[k] is not False for k in ('models_retrained','automatic_adoption','live_serving_enabled',
                                                  'external_timestamp_attestation','future_targets_opened'))):
        raise ValueError('Forward ledger or plan changed')
    events = json.loads((output / 'forecasts.json').read_text())
    keys = [group_key(dict(e['request'], aptSeq=e['request']['apartment_id'], sggCd='43113')) for e in events]
    if len(keys) != len(set(keys)) or len(events) != seal['registered_requests']:
        raise ValueError('Repeated or missing forward cohort requests')
    for event in events:
        if (set(event['request']) != {'apartment_id','area','floor','built_year','past_configuration_rows','as_of_date'}
                or event['request']['past_configuration_rows'] < 2
                or event['request']['as_of_date'] != day.isoformat()
                or pd.Timestamp(event['recorded_at']).date() != day
                or not pd.Timestamp(plan['recorded_at']) <= pd.Timestamp(event['recorded_at']) <= pd.Timestamp(seal['sealed_at']) <= pd.Timestamp(now_seoul())):
            raise ValueError('Backdated or invalid forward event')
        if event['blocking_reasons']:
            if event['predictions_manwon'] is not None: raise ValueError('Blocked request has prices')
        elif (event['own_reference_rows'] < 3 or set(event['predictions_manwon']) != set(FORWARD_MODELS)
                or not all(np.isfinite(value) and value > 0 for value in event['predictions_manwon'].values())):
            raise ValueError('Incomplete or invalid forward comparison')
    if (sum(e['predictions_manwon'] is not None for e in events) != seal['saved_forecasts']
            or sum(e['predictions_manwon'] is None for e in events) != seal['blocked_requests']):
        raise ValueError('Forward status denominator differs from seal')
    return plan, seal, events


def score_forward(events, raw_rows, plan):
    """Reuse the established exact-match/cancellation/duplicate policy for each model."""
    results = {}; statuses = None; first = None
    for name in FORWARD_MODELS:
        projected = [{**event, 'predictions_manwon': {
            'candidate': event['predictions_manwon'][name],
            'serving_baseline': event['predictions_manwon']['control'],
            'past_unit_median': event['predictions_manwon']['past_unit_median']}
            if event['predictions_manwon'] is not None else None} for event in events]
        result = score_events(projected, raw_rows, plan)
        if statuses is not None and result['status_counts'] != statuses:
            raise ValueError('Model-specific outcome selection occurred')
        statuses, first = result['status_counts'], result
        results[name] = result['same_row_metrics']['candidate'] if result['same_row_metrics'] else None
    return {'registered_requests': len(events), 'status_counts': statuses,
            'matched_requests': first['matched_requests'], 'matched_ids': first['matched_ids'],
            'same_row_metrics': results, 'automatic_adoption': False, 'population_accuracy_claim': False}


def require_mature(plan):
    expected = (pd.Timestamp(plan['target_end_inclusive']).to_period('M').to_timestamp('M')
                + pd.Timedelta(days=31)).date()
    if plan['outcomes_not_before'] != expected.isoformat() or now_seoul().date() < expected:
        raise ValueError('Future source access is not yet allowed')


def evaluate_forward(folder, dataset_id, expected_manifest, root=ROOT):
    plan, seal, events = verify_forward(folder, root)
    require_mature(plan)  # Must precede any future dataset path or price read.
    if not re.fullmatch(r'[0-9a-f]{32}', dataset_id): raise ValueError('Invalid outcome dataset ID')
    source = safe_path(root, '.work/trade_snapshot_datasets/' + dataset_id)
    if sha256(source / 'manifest.json') != expected_manifest:
        raise ValueError('Outcome source digest is not pinned')
    metadata = json.loads((source / 'manifest.json').read_text())
    months = month_range(plan['target_start_inclusive'][:7].replace('-',''), plan['target_end_inclusive'][:7].replace('-',''))
    if ('202610' in months or [value['month'] for value in metadata['sources']] != months
            or metadata['selection'] is None
            or metadata['selection']['as_of'] <= plan['target_end_inclusive']
            or metadata['available_from_date'] > now_seoul().date().isoformat()):
        raise ValueError('Complete mature future months and post-horizon selection required')
    output = folder / 'forward/outcome-attempt'; output.mkdir(exist_ok=False)
    write_private(output / 'first_access.json', {'started_at': now_seoul().isoformat(),
        'dataset_id': dataset_id, 'outcome_manifest_sha256': expected_manifest,
        'forecast_seal_sha256': sha256(folder / 'forward/seal.json')})
    verify_dataset(root / '.work/trade_snapshots', source.parent, dataset_id, require_selection=True)
    flags = {}
    for name in ('apt_trade_heungdeok_clean.csv','apt_trade_heungdeok_cancelled.csv'):
        for row in read_csv(source / 'data' / name):
            if row['source_csv_row'] in flags: raise ValueError('Repeated source position')
            flags[row['source_csv_row']] = row['identical_raw_row_flag']
    raw = read_csv(source / 'raw.csv')
    if len(flags) != len(raw): raise ValueError('Incomplete future source accounting')
    for i, row in enumerate(raw, 2): row['identical_raw_row_flag'] = flags[str(i)]
    result = score_forward(events, raw, plan)
    result.update(study_id=plan['study_id'], evaluated_at=now_seoul().isoformat(),
                  real_future_outcomes=True, final_web_adoption=False)
    verify_forward(folder, root)
    write_private(output / 'evaluation.json', result)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['september','record-forward','verify-forward','evaluate-forward'])
    parser.add_argument('--folder', type=Path, required=True)
    parser.add_argument('--dataset-id'); parser.add_argument('--manifest-sha256')
    args = parser.parse_args()
    try:
        if args.command == 'september': result = september(args.folder)
        elif args.command == 'record-forward': result = record_forward(args.folder)
        elif args.command == 'verify-forward':
            _, result, _ = verify_forward(args.folder)
        else: result = evaluate_forward(args.folder, args.dataset_id, args.manifest_sha256)
        print(json.dumps(result, allow_nan=False))
    except (ValueError, OSError, KeyError, TypeError):
        parser.exit(1, 'Spatial follow-up stopped; private details withheld.\n')
