"""One real-day, frozen-September-reference forward study; never a live API.

Existing model, live guards and October evaluation remain immutable. A new
study explicitly caps references before October, records forecasts now, and
only later scores complete, selected future-month snapshots. No HTTP or key.
"""
import argparse
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import sys

import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.model_input_contract import rules
from compare_public_features import BASE, metrics
from frozen_candidate import feature_frame, predict_prepared
from reviewed_candidate import load_candidate
from reviewed_evaluation_core import positive, stamp
from trade_snapshot_pipeline import month_range, verify_dataset
from trade_snapshot_store import _json_bytes, _write_new, now_seoul
from versioned_model_data import ModelDataBundle, csv_bytes, partition, read_csv, safe_path, sha256

PLAN = 'model_training/prospective_study_plan_20261104.json'
REPORT = 'reports/prospective_study_20261104'
LOCAL = '.work/prospective_study_20261104'
STUDY = 'forward-frozen-september-20261104-v1'
CAP = '2026-10-01'
MODELS = ('candidate', 'serving_baseline', 'past_unit_median')
IMPLEMENTATION = ['model_training/prospective_study.py', 'model_training/test_prospective_study.py']


def write(root, name, value):
    path = safe_path(root, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_new(path, _json_bytes(value))


def check_hashes(root, bindings):
    for name, expected in bindings.items():
        if sha256(safe_path(root, name)) != expected:
            raise ValueError('Pinned study dependency changed')


def group_key(row):
    """Exact public attributes, NOT a unique home or transaction identifier."""
    area = Decimal(str(row['area']))
    floor, year = Decimal(str(row['floor'])), Decimal(str(row['built_year']))
    if (not all(v.is_finite() for v in (area, floor, year)) or area <= 0
            or floor % 1 or year % 1 or row['sggCd'] != '43113'):
        raise ValueError('Invalid cohort/outcome attributes')
    return row['aptSeq'], format(area.normalize(), 'f'), int(floor), int(year)


def cohort(reference):
    """Every exact configuration observed >=2 times in the fixed past window.

    Selection never sees future outcomes. Unsupported groups stay as blocks.
    """
    counts = Counter(group_key(row) for row in reference.to_dict('records'))
    return [{'apartment_id': key[0], 'area': float(key[1]), 'floor': key[2],
             'built_year': key[3], 'past_configuration_rows': count}
            for key, count in sorted(counts.items()) if count >= 2]


def record_plan(root=ROOT):
    root = Path(root).resolve()
    if (root / PLAN).exists() or (root / LOCAL).exists():
        raise ValueError('Use a new version; study already planned or attempted')
    trained_path = 'reports/reviewed_candidate_20261103/training_validation.json'
    trained = json.loads((root / trained_path).read_text())
    # Original validated loader checks source, quarantine, runtime and weights.
    candidate, _ = load_candidate(trained['bundle_sha256'], root)
    binding_path = 'backend/input_review_binding_20261104.json'
    binding = json.loads((root / binding_path).read_text())
    today = now_seoul().date()
    if (today.isoformat() != '2026-11-04' or binding['selection_as_of_date'] != today.isoformat()
            or binding['source_months'] != month_range('202401', '202609')):
        raise ValueError('This version requires the real November 4 selection')
    source_manifest = '.work/trade_snapshot_datasets/' + binding['dataset_id'] + '/manifest.json'
    receipt = '.work/trade_snapshots/selection_receipts/' + binding['selection_receipt_id'] + '.json'
    check_hashes(root, {source_manifest: binding['dataset_manifest_sha256'],
                        receipt: binding['selection_receipt_sha256']})
    source_metadata = json.loads((root / source_manifest).read_text())
    if [s['month'] for s in source_metadata['sources']] != binding['source_months']:
        raise ValueError('Source month inventory differs before opening XML')
    selected = verify_dataset(root / '.work/trade_snapshots', root / '.work/trade_snapshot_datasets',
                              binding['dataset_id'], require_selection=True)
    receipt_data = json.loads((root / receipt).read_text())
    if (selected['selection']['receipt_id'] != binding['selection_receipt_id']
            or selected['selection']['as_of'] != today.isoformat()
            or stamp(receipt_data['recorded_at']).date() != today
            or selected['available_from_date'] > today.isoformat()):
        raise ValueError('Actual selected snapshot required')
    protected = json.loads((root / 'model_training/selected_reference_plan_20261103.json').read_text())['protected_files_sha256']
    names = set(candidate.plan['inputs_sha256']) | set(protected) | set(IMPLEMENTATION)
    names.update([trained_path, binding_path, source_manifest, receipt,
                  'model_training/reviewed_candidate_plan_20261103.json',
                  'model_training/selected_reference_plan_20261103.json'])
    p = {'study_id': STUDY, 'recorded_at': now_seoul().isoformat(), 'forecast_date': today.isoformat(),
         'horizon_days': 30, 'target_start_inclusive': (today + timedelta(days=1)).isoformat(),
         'target_end_inclusive': (today + timedelta(days=30)).isoformat(),
         'source_binding': binding, 'model_version': trained['artifact_version'],
         'model_sha256': trained['bundle_sha256'], 'model_data_files_sha256': candidate.plan['data_files_sha256'],
         'reference_policy_id': 'explicit-september-cap-forward-study-v1',
         'reference_start_inclusive': (today - timedelta(days=365)).isoformat(),
         'reference_end_exclusive': CAP, 'latest_reference_month': '202609',
         'latest_30_day_reference_complete': False, 'minimum_own_rows': 3,
         'cohort': 'all_exact_ID_area_floor_year_groups_observed_at_least_twice_in_fixed_reference_window',
         'minimum_configuration_rows': 2, 'unknown_home_or_transaction_identity': True,
         'outcome_rule': 'one_exact_public_attribute_match_in_next_30_days; cancelled_duplicate_or_multiple_is_unscored',
         'comparators': list(MODELS[1:]), 'minimum_matched_requests': 100,
         'minimum_distinct_ids': 20, 'minimum_within_10_rate': 0.8, 'minimum_mae_reduction_vs_each': 0.05,
         'models_retrained': False, 'live_serving_enabled': False, 'final_evaluation_complete': False,
         'october_access_allowed': False, 'historical_publication_times_proven': False,
         'external_timestamp_attestation': False, 'automatic_adoption': False,
         'protected_files_sha256': protected,
         'inputs_sha256': {name: sha256(safe_path(root, name)) for name in sorted(names)}}
    check_hashes(root, protected)
    write(root, PLAN, p)
    write(root, REPORT + '/plan_lock.json', {'plan_sha256': sha256(root / PLAN), 'recorded_before_forecasts': True})
    return p


def verify_plan(root=ROOT):
    p = json.loads(safe_path(root, PLAN).read_text())
    lock = json.loads(safe_path(root, REPORT + '/plan_lock.json').read_text())
    day = date.fromisoformat(p['forecast_date'])
    if (lock != {'plan_sha256': sha256(root / PLAN), 'recorded_before_forecasts': True}
            or p['study_id'] != STUDY or p['reference_end_exclusive'] != CAP
            or p['reference_start_inclusive'] != (day - timedelta(days=365)).isoformat()
            or p['target_start_inclusive'] != (day + timedelta(days=1)).isoformat()
            or p['target_end_inclusive'] != (day + timedelta(days=30)).isoformat()
            or p['horizon_days'] != 30 or p['minimum_own_rows'] != 3
            or p['minimum_configuration_rows'] != 2 or p['comparators'] != list(MODELS[1:])
            or any(p[k] is not False for k in ('models_retrained', 'live_serving_enabled',
                'final_evaluation_complete', 'october_access_allowed', 'automatic_adoption',
                'latest_30_day_reference_complete')) or stamp(p['recorded_at']) > now_seoul()):
        raise ValueError('Study plan or real time changed')
    check_hashes(root, {**p['inputs_sha256'], **p['protected_files_sha256']})
    return p


def selected_reference(root, p):
    binding = p['source_binding']
    folder = safe_path(root, '.work/trade_snapshot_datasets/' + binding['dataset_id'])
    meta = json.loads((folder / 'manifest.json').read_text())
    # Check month inventory before verification may open source XML.
    if [s['month'] for s in meta['sources']] != month_range('202401', '202609'):
        raise ValueError('Only original allowed pre-October source months accepted')
    verify_dataset(root / '.work/trade_snapshots', folder.parent, binding['dataset_id'], require_selection=True)
    policy, items = rules(root)
    _, reference, _ = partition(read_csv(folder / 'data/apt_trade_heungdeok_clean.csv'), policy, items)
    # SAME reviewed rows as the old input contract, now with real selection
    # evidence and a separate forward reference cap. Never attach unknown rows.
    if hashlib.sha256(csv_bytes(reference)).hexdigest() != p['model_data_files_sha256']['reference.csv']:
        raise ValueError('Selected source differs from pinned model reference rows')
    frame = ModelDataBundle.frame(reference)
    frame = frame.loc[frame.contract_date.ge(p['reference_start_inclusive']) & frame.contract_date.lt(CAP)].copy()
    return frame, policy, items


def forecast_batch(reference, requests, policy, items, bundle, baseline, day):
    counts = reference.groupby('aptSeq').size().to_dict()
    queries, positions, events = [], [], []
    for request in requests:
        item = items.get(request['apartment_id']); reasons = []
        if (item is None or item['selection_status'] != 'selectable'
                or request['apartment_id'] in policy['scope']['known_conflict_ids']):
            reasons.append('identity_review_required')
        if item and request['built_year'] != item['built_year']:
            reasons.append('reported_year_mismatch')
        for name, bounds in policy['scope']['feature_bounds'].items():
            if not bounds['min'] <= request[name] <= bounds['max']:
                reasons.append('outside_supported_range')
        own = reference.loc[reference.aptSeq.eq(request['apartment_id'])]
        if counts.get(request['apartment_id'], 0) < 3:
            reasons.append('insufficient_own_history')
        event = {'request': dict(request, as_of_date=day), 'blocking_reasons': reasons,
                 'own_reference_rows': len(own), 'predictions_manwon': None}
        events.append(event)
        if reasons: continue
        codes = set(own.public_road_code) - {''}
        queries.append({'source_csv_row': 'forward-request-' + str(len(events)),
            'contract_date': pd.Timestamp(day), 'aptSeq': request['apartment_id'], 'sggCd': '43113',
            'dong_code': item['dong_code'], 'public_road_code': next(iter(codes)) if len(codes) == 1 else '',
            **{k: request[k] for k in BASE}})
        positions.append(len(events) - 1)
    if queries:
        query = pd.DataFrame(queries)
        features = feature_frame(reference, query, bundle['protocol'])
        if features.hist_complex_count.lt(3).any():
            raise ValueError('Insufficient own references reached model')
        prices = predict_prepared(bundle, features)
        base_prices = baseline.predict(query[BASE])
        medians = features.hist_complex_ppsm_median.to_numpy() * query.area.to_numpy()
        for i, pos in enumerate(positions):
            events[pos]['predictions_manwon'] = {k: positive(float(v[i]))
                for k, v in zip(MODELS, (prices, base_prices, medians))}
    return events


def record_forecasts(root=ROOT):
    root = Path(root).resolve(); p = verify_plan(root)
    started = now_seoul()
    if started.date().isoformat() != p['forecast_date']:
        raise ValueError('Never backdate or replay a forecast day')
    folder = safe_path(root, LOCAL)
    folder.mkdir(parents=True, exist_ok=False)
    write(root, LOCAL + '/attempt.json', {'started_at': started.isoformat(), 'plan_sha256': sha256(root / PLAN)})
    reference, policy, items = selected_reference(root, p)
    candidate, _ = load_candidate(p['model_sha256'], root)
    # The baseline hash was externally pinned before deserialization.
    check_hashes(root, {'backend/model.pkl': p['inputs_sha256']['backend/model.pkl']})
    baseline = joblib.load(root / 'backend/model.pkl')
    events = forecast_batch(reference, cohort(reference), policy, items, candidate.bundle, baseline, p['forecast_date'])
    finished = now_seoul()
    if finished.date() != started.date() or finished < started:
        raise ValueError('Clock crossed a day or moved backwards')
    verify_plan(root)
    for e in events:
        e['recorded_at'] = finished.isoformat()
    write(root, LOCAL + '/forecasts.json', events)
    counts = Counter(reason for e in events for reason in e['blocking_reasons'])
    summary = {'study_id': STUDY, 'started_at': started.isoformat(), 'sealed_at': now_seoul().isoformat(),
        'plan_sha256': sha256(root / PLAN), 'attempt_sha256': sha256(folder / 'attempt.json'),
        'forecasts_sha256': sha256(folder / 'forecasts.json'),
        'forecast_date': p['forecast_date'], 'target_start_inclusive': p['target_start_inclusive'],
        'target_end_inclusive': p['target_end_inclusive'], 'reference_rows': len(reference),
        'registered_requests': len(events), 'registered_ids': len({e['request']['apartment_id'] for e in events}),
        'saved_forecasts': sum(e['predictions_manwon'] is not None for e in events),
        'blocked_requests': sum(e['predictions_manwon'] is None for e in events),
        'blocking_reason_counts': dict(counts), 'forecast_models': list(MODELS),
        'latest_reference_month': '202609', 'latest_30_day_reference_complete': False,
        'accuracy_metrics': None, 'future_targets_accessed': False, 'october_targets_accessed': False,
        'models_retrained': False, 'live_serving_enabled': False, 'final_evaluation_complete': False,
        'external_timestamp_attestation': False, 'protected_files_checked': len(p['protected_files_sha256'])}
    if not events: raise ValueError('Empty study cohort')
    write(root, LOCAL + '/seal.json', summary)
    write(root, LOCAL + '/COMMITTED.json', {'seal_sha256': sha256(folder / 'seal.json')})
    write(root, REPORT + '/forecast_validation.json', summary)
    return summary


def verify_forecasts(root=ROOT):
    root = Path(root).resolve(); p = verify_plan(root)
    folder = safe_path(root, LOCAL)
    seal = json.loads((folder / 'seal.json').read_text())
    marker = json.loads((folder / 'COMMITTED.json').read_text())
    if (marker != {'seal_sha256': sha256(folder / 'seal.json')}
            or seal != json.loads((root / REPORT / 'forecast_validation.json').read_text())
            or seal['plan_sha256'] != sha256(root / PLAN)
            or seal['attempt_sha256'] != sha256(folder / 'attempt.json')
            or seal['forecasts_sha256'] != sha256(folder / 'forecasts.json')):
        raise ValueError('Forecasts changed or incomplete')
    events = json.loads((folder / 'forecasts.json').read_text())
    attempt = json.loads((folder / 'attempt.json').read_text())
    if (attempt['plan_sha256'] != seal['plan_sha256'] or attempt['started_at'] != seal['started_at']
            or not stamp(p['recorded_at']) <= stamp(seal['started_at']) <= stamp(seal['sealed_at']) <= now_seoul()
            or len(events) != seal['registered_requests']):
        raise ValueError('Invalid forecast sequence')
    seen = set()
    for e in events:
        r = e['request']
        if set(r) != {'apartment_id', 'area', 'floor', 'built_year', 'past_configuration_rows', 'as_of_date'}:
            raise ValueError('Unexpected request fields including possible target')
        key = group_key(dict(r, aptSeq=r['apartment_id'], sggCd='43113'))
        if (key in seen or r['as_of_date'] != p['forecast_date'] or r['past_configuration_rows'] < 2
                or not stamp(seal['started_at']) <= stamp(e['recorded_at']) <= stamp(seal['sealed_at'])
                or stamp(e['recorded_at']).date().isoformat() != p['forecast_date']):
            raise ValueError('Repeated, backdated or invalid cohort request')
        seen.add(key)
        if e['blocking_reasons']:
            if e['predictions_manwon'] is not None: raise ValueError('Blocked event has price')
        elif e['own_reference_rows'] < 3 or set(e['predictions_manwon']) != set(MODELS):
            raise ValueError('Unsupported saved prediction')
        else:
            for value in e['predictions_manwon'].values(): positive(value)
    return p, seal, events


def score_events(events, raw_rows, p):
    """Pure linkage/scoring; no models. Each request gets exactly one status.

    Multiple public matches, cancellations and identical rows are NOT silently
    resolved to a convenient price. Source completeness is the caller's job.
    """
    by_key = defaultdict(list)
    for row in raw_rows:
        contract = date(int(row['dealYear']), int(row['dealMonth']), int(row['dealDay'])).isoformat()
        if not p['target_start_inclusive'] <= contract <= p['target_end_inclusive']: continue
        key = group_key({'aptSeq': row['aptSeq'], 'sggCd': row['sggCd'], 'area': row['excluUseAr'],
                         'floor': row['floor'], 'built_year': row['buildYear']})
        by_key[key].append(row)
    statuses, ids, actual = Counter(), [], []
    predictions = {k: [] for k in MODELS}
    for e in events:
        r = e['request']; key = group_key(dict(r, aptSeq=r['apartment_id'], sggCd='43113'))
        matches = by_key[key]
        if e['blocking_reasons']: status = 'blocked'
        elif not matches: status = 'unmatched'
        elif len(matches) != 1: status = 'ambiguous'
        elif matches[0].get('cdealType', '').strip() or matches[0].get('cdealDay', '').strip(): status = 'cancelled'
        elif str(matches[0]['identical_raw_row_flag']) != '0': status = 'duplicate_review_required'
        else:
            status = 'matched'
            actual.append(positive(float(Decimal(matches[0]['dealAmount'].replace(',', '').strip()))))
            ids.append(r['apartment_id'])
            for k in MODELS: predictions[k].append(e['predictions_manwon'][k])
        statuses[status] += 1
    results = {k: metrics(actual, predictions[k]) for k in MODELS} if actual else None
    if results:
        for k in MODELS:
            results[k]['mape_percent'] = float(np.mean(np.abs(np.array(predictions[k]) - actual) / actual) * 100)
    per_id = []
    for identifier in sorted(set(ids)):
        ix = [i for i, v in enumerate(ids) if v == identifier]
        per_id.append({'apartment_id': identifier, 'metrics': {k: metrics([actual[i] for i in ix],
            [predictions[k][i] for i in ix]) for k in MODELS}})
    reductions = {k: 1 - results['candidate']['mae_manwon'] / results[k]['mae_manwon']
        if results and results[k]['mae_manwon'] > 0 else None for k in MODELS[1:]}
    checks = {'matched_rows': len(actual) >= p['minimum_matched_requests'],
        'distinct_ids': len(set(ids)) >= p['minimum_distinct_ids'],
        'within_10': bool(results and results['candidate']['within_10_percent_rate'] >= p['minimum_within_10_rate']),
        'beats_both_baselines': all(v is not None and v >= p['minimum_mae_reduction_vs_each'] for v in reductions.values())}
    return {'registered_requests': len(events), 'status_counts': dict(statuses), 'matched_requests': len(actual),
        'matched_ids': len(set(ids)), 'matched_fraction_of_registered': len(actual) / len(events) if events else None,
        'same_row_metrics': results, 'per_id': per_id, 'relative_mae_reduction': reductions,
        'engineering_screen_checks': checks, 'meets_engineering_screen': all(checks.values()),
        'automatic_adoption': False, 'population_accuracy_claim': False}


def evaluate(dataset_id, expected_manifest_sha256, root=ROOT):
    root = Path(root).resolve(); p, seal, events = verify_forecasts(root)
    # Reject early access BEFORE opening even the provided outcome directory.
    if now_seoul().date().isoformat() <= p['target_end_inclusive']:
        raise ValueError('Forecast horizon is still open; no outcome data opened')
    folder = safe_path(root, '.work/trade_snapshot_datasets/' + dataset_id)
    if sha256(folder / 'manifest.json') != expected_manifest_sha256:
        raise ValueError('Outcome dataset must be externally pinned')
    metadata = json.loads((folder / 'manifest.json').read_text())
    months = month_range(p['target_start_inclusive'][:7].replace('-', ''), p['target_end_inclusive'][:7].replace('-', ''))
    if ('202610' in months or [s['month'] for s in metadata['sources']] != months
            or metadata['selection'] is None or metadata['selection']['as_of'] <= p['target_end_inclusive']):
        raise ValueError('Complete future months and post-horizon selection required')
    # Reserve the attempt and pin the FIRST real source before any XML/price
    # access. Failures remain on disk; do not retry with a different outcome set.
    access_folder = safe_path(root, LOCAL + '/outcome_attempt')
    access_folder.mkdir(exist_ok=False)
    write(root, LOCAL + '/outcome_attempt/first_access.json', {
        'started_at': now_seoul().isoformat(), 'dataset_id': dataset_id,
        'outcome_manifest_sha256': expected_manifest_sha256,
        'forecast_seal_sha256': sha256(root / LOCAL / 'seal.json')})
    verify_dataset(root / '.work/trade_snapshots', folder.parent, dataset_id, require_selection=True)
    # raw.csv contains all cancelled rows; preprocessing duplicate decisions
    # are recovered from both partitions, without dropping any occurrence.
    flags = {}
    for name in ('apt_trade_heungdeok_clean.csv', 'apt_trade_heungdeok_cancelled.csv'):
        for row in read_csv(folder / 'data' / name):
            if row['source_csv_row'] in flags: raise ValueError('Repeated source position')
            flags[row['source_csv_row']] = row['identical_raw_row_flag']
    raw = read_csv(folder / 'raw.csv')
    if len(flags) != len(raw): raise ValueError('Incomplete outcome accounting')
    for i, row in enumerate(raw, start=2): row['identical_raw_row_flag'] = flags[str(i)]
    result = score_events(events, raw, p)
    result.update(study_id=STUDY, forecast_seal_sha256=sha256(root / LOCAL / 'seal.json'),
        outcome_manifest_sha256=expected_manifest_sha256, evaluated_at=now_seoul().isoformat(),
        real_future_outcomes=True, final_evaluation_complete=False, live_serving_enabled=False)
    verify_forecasts(root)
    write(root, LOCAL + '/outcome_attempt/evaluation.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['plan', 'record', 'verify', 'evaluate'])
    parser.add_argument('--dataset')
    parser.add_argument('--manifest-sha256')
    args = parser.parse_args()
    try:
        if args.command == 'plan':
            p = record_plan(); result = {'study_id': p['study_id'], 'plan_recorded': True}
        elif args.command == 'record': result = record_forecasts()
        elif args.command == 'verify':
            _, result, _ = verify_forecasts()
        else:
            if not args.dataset or not args.manifest_sha256: raise ValueError('Pinned dataset required')
            result = evaluate(args.dataset, args.manifest_sha256)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, KeyError, OSError, TypeError, ArithmeticError, RuntimeError):
        parser.exit(1, '사전 예측 연구 중단: 날짜·버전·선택·무결성·자료 조건을 확인하세요. 원본·개별 예측은 출력하지 않습니다.\n')


if __name__ == '__main__':
    main()
