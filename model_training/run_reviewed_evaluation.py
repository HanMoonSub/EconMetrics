"""Separate reviewed-candidate evaluation preparation and append-only forecasts.

No collection or real target reader is provided. Current pinned inputs cannot
support prospective forecasts: selection is absent and required months missing.
Do not patch their availability gates; prepare a new versioned input/candidate.
"""
import argparse
from collections import Counter
from contextlib import contextmanager
import fcntl
import hashlib
import json
from pathlib import Path

import joblib
import pandas as pd
from sklearn.ensemble import RandomForestRegressor

from reviewed_candidate import (VERSION, PLAN as MODEL_PLAN, LOCK as MODEL_LOCK,
    TRAIN_REPORT, load_candidate, verify_plan as verify_model_plan, verify_digests)
from reviewed_evaluation_core import stamp, positive, validate_request
from trade_snapshot_store import now_seoul, _json_bytes, _write_new
from versioned_model_data import safe_path, sha256, InputUnavailable

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL_ID = 'reviewed-evaluation-preparation-20261103-v1'
PROTOCOL = 'model_training/reviewed_evaluation_protocol_20261103.json'
REPORT = 'reports/reviewed_evaluation_20261103'
LOCK = REPORT + '/protocol_lock.json'
LOCAL = '.work/reviewed_evaluation_20261103'
BASE = ['area', 'floor', 'built_year']
CODE = ['model_training/run_reviewed_evaluation.py', 'model_training/reviewed_evaluation_core.py',
        'model_training/test_reviewed_evaluation.py', 'model_training/compare_public_features.py']


def write_new(root, name, value):
    path = safe_path(root, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_new(path, _json_bytes(value))


def record_plan(root=ROOT):
    root = Path(root).resolve()
    if any((root / name).exists() for name in [PROTOCOL, LOCK, LOCAL]):
        raise ValueError('Evaluation version already exists')
    plan, data = verify_model_plan(root)
    report = json.loads((root / TRAIN_REPORT).read_text())
    # The expected bundle hash comes from the independently reviewed report,
    # never from the observed joblib file.
    candidate, metadata = load_candidate(report['bundle_sha256'], root)
    names = set(plan['inputs_sha256']) | set(plan['protected_files_sha256'])
    names.update(CODE + [MODEL_PLAN, MODEL_LOCK, TRAIN_REPORT,
        'reports/reviewed_candidate_20261103/independent_checks.json',
        'reports/reviewed_candidate_20261103/reload_validation.json'])
    protocol = {'protocol_id': PROTOCOL_ID, 'recorded_at': now_seoul().isoformat(),
        'artifact_version': VERSION, 'candidate_bundle_sha256': metadata['bundle_sha256'],
        'consumer_binding': plan['consumer_binding'], 'data_files_sha256': plan['data_files_sha256'],
        'available_from_date': data.manifest['available_from_date'],
        'selection_at_plan_time': data.manifest['selection'],
        'region_code': '43113', 'reference': plan['reference'],
        'forecast_start_inclusive': '2026-11-04', 'forecast_end_exclusive': '2026-12-01',
        'horizon_days': 30, 'outcomes_not_before': '2027-01-30',
        'cohort': 'all_price_free_requests_registered_during_forecast_window_including_blocks',
        'forecast_time': 'real_current_Seoul_day_only_no_backdating',
        'comparator': 'pinned_existing_three_feature_model_same_requests_saved_before_labels',
        'target': 'single_independently_adjudicated_uncancelled_public_trade_matching_request_features_within_next_30_days',
        'target_linkage': 'explicit_source_position_not_aptSeq_unique_id; ambiguous_or_identical_rows_not_matched',
        'inclusion': 'original_review_checks_pass_and_own_history_at_least_3_and_one_unambiguous_outcome',
        'exclusion': 'retain_all_blocks_missing_cancelled_ambiguous_outcomes_in_coverage_denominator',
        'metrics': ['MAE_manwon', 'RMSE_manwon', 'R2_not_accuracy', 'within_10_percent', 'per_ID', 'coverage_and_exclusions'],
        'screen': {'minimum_matched_requests': 100, 'minimum_distinct_ids': 20,
                   'minimum_within_10_percent_rate': .8, 'minimum_relative_mae_reduction': .05},
        'screen_interpretation': 'new_request_cohort_engineering_thresholds_not_statistical_significance_or_automatic_adoption',
        'retrospective': {'enabled': False, 'october_access_allowed': False,
            'interpretation': 'Current snapshot cannot prove past publication. Prior scored July-September cannot become unseen tests. A separate diagnostic protocol and target access authorization are required.'},
        'real_target_access_enabled': False, 'synthetic_outcome_adapter_only': True,
        'real_target_access_blockers': ['pinned_dataset_has_no_selection_receipt',
            'required_reference_months_missing', 'no_eligible_presaved_forecasts',
            'real_source_completeness_and_outcome_linkage_adapter_not_reviewed'],
        'unblock_policy': 'new_protocol_input_and_candidate_versions_required; never_edit_this_lock_or_old_October_protocol',
        'automatic_activation': False, 'final_evaluation_complete': False,
        'external_timestamp_attestation': False, 'external_prior_target_access_verifiable': False,
        'one_attempt_per_request': True, 'sealed_before_outcomes': True,
        'protected_files_sha256': plan['protected_files_sha256'],
        'inputs_sha256': {name: sha256(safe_path(root, name)) for name in sorted(names)}}
    write_new(root, PROTOCOL, protocol)
    write_new(root, LOCK, {'protocol_sha256': sha256(root / PROTOCOL),
        'recorded_before_target_access': True, 'real_target_prices_accessed': False})
    return protocol


def verify_protocol(root=ROOT):
    root = Path(root).resolve()
    p = json.loads(safe_path(root, PROTOCOL).read_text())
    lock = json.loads(safe_path(root, LOCK).read_text())
    if (lock != {'protocol_sha256': sha256(root / PROTOCOL),
                 'recorded_before_target_access': True, 'real_target_prices_accessed': False}
            or p['protocol_id'] != PROTOCOL_ID or p['artifact_version'] != VERSION
            or p['real_target_access_enabled'] is not False or p['synthetic_outcome_adapter_only'] is not True
            or p['automatic_activation'] is not False or p['final_evaluation_complete'] is not False):
        raise ValueError('Evaluation protocol changed')
    verify_digests(root, p['inputs_sha256'])
    verify_digests(root, p['protected_files_sha256'])
    plan, _ = verify_model_plan(root)
    trained = json.loads((root / TRAIN_REPORT).read_text())
    if (p['candidate_bundle_sha256'] != trained['bundle_sha256']
            or p['consumer_binding'] != plan['consumer_binding']
            or p['data_files_sha256'] != plan['data_files_sha256']):
        raise ValueError('Model/input binding changed')
    return p


def models(root, protocol):
    candidate, _ = load_candidate(protocol['candidate_bundle_sha256'], root)
    # verify_protocol checks the pinned baseline bytes before deserialization.
    baseline = joblib.load(safe_path(root, 'backend/model.pkl'))
    if not isinstance(baseline, RandomForestRegressor) or list(baseline.feature_names_in_) != BASE:
        raise ValueError('Unexpected baseline schema')
    baseline.set_params(n_jobs=1)
    return candidate, baseline


def preflight(root=ROOT):
    root = Path(root).resolve()
    p = verify_protocol(root)
    candidate, _ = models(root, p)
    today = now_seoul().date().isoformat()
    counts, unknown, passed = Counter(), 0, 0
    for identifier, item in sorted(candidate.data.review.items.items()):
        checks = candidate.data.review.check({'region_code': p['region_code'], 'apartment_id': identifier,
            'as_of_date': today, 'area': 84., 'floor': 10, 'built_year': item['built_year']})
        counts.update(checks['blocking_reasons'])
        unknown += checks['own_trade_rows'] is None
        passed += checks['input_checks_passed']
    return {'protocol_id': PROTOCOL_ID, 'checked_at': now_seoul().isoformat(),
        'operation': 'readiness_only_without_target_access_or_predictions',
        'models_loadable': True, 'candidate_bundle_sha256': p['candidate_bundle_sha256'],
        'available_from_date': p['available_from_date'], 'selection_at_plan_time': p['selection_at_plan_time'],
        'apartment_requests_checked': len(candidate.data.review.items), 'input_checks_passed': passed,
        'unknown_history_count': unknown, 'blocking_reason_counts': dict(counts),
        'current_version_can_be_unblocked_by_waiting': False,
        'real_target_access_enabled': False, 'real_target_prices_accessed': False,
        'new_accuracy_metrics_computed': False, 'serving_enabled': False,
        'real_outcome_adapter_review_complete': False, 'final_evaluation_complete': False}


@contextmanager
def ledger_lock(root):
    folder = safe_path(root, LOCAL)
    folder.mkdir(parents=True, exist_ok=True)
    path = safe_path(root, LOCAL + '/mutation.lock')
    with path.open('a') as stream:
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        try:
            yield folder
        finally:
            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def record_forecast(request, root=ROOT):
    root = Path(root).resolve()
    p = verify_protocol(root)
    day = validate_request(request)
    started = now_seoul()
    if (day != started.date() or started < stamp(p['recorded_at'])
            or not p['forecast_start_inclusive'] <= day.isoformat() < p['forecast_end_exclusive']):
        raise ValueError('Only real current-day forecasts within the recorded window are allowed')
    event_id = hashlib.sha256(_json_bytes(request)).hexdigest()
    with ledger_lock(root) as folder:
        if (folder / 'seal.json').exists():
            raise ValueError('Cohort already sealed')
        event_folder = safe_path(root, LOCAL + '/events/' + event_id)
        event_folder.mkdir(parents=True, exist_ok=False)
        write_new(root, str((event_folder / 'attempt.json').relative_to(root)),
                  {'started_at': started.isoformat(), 'protocol_sha256': sha256(root / PROTOCOL)})
        candidate, baseline = models(root, p)
        candidate_price = baseline_price = None
        try:
            result = candidate.predict_research(request)
            if (result['artifact_version'] != VERSION or result['candidate_price_available'] is not False
                    or result['serving_approved'] is not False):
                raise ValueError('Unplanned model response')
            checks = result['input_checks']
            if not checks['input_checks_passed'] or checks['own_trade_rows'] is None or checks['own_trade_rows'] < 3:
                raise ValueError('Unsupported model result')
            candidate_price = positive(result['research_prediction_manwon'])
            baseline_price = positive(float(baseline.predict(pd.DataFrame([{k: request[k] for k in BASE}], columns=BASE))[0]))
        except InputUnavailable as error:
            checks = error.checks
            if checks['input_checks_passed'] or not checks['blocking_reasons']:
                raise ValueError('Invalid blocked request response')
        finished = now_seoul()
        if finished.date() != day or finished < started:
            raise ValueError('Clock changed during forecast')
        verify_protocol(root)
        event = {'event_id': event_id, 'protocol_sha256': sha256(root / PROTOCOL),
            'artifact_version': VERSION, 'consumer_binding': p['consumer_binding'],
            'request': request, 'recorded_at': finished.isoformat(), 'input_checks': checks,
            'candidate_manwon': candidate_price, 'baseline_manwon': baseline_price,
            'serving_enabled': False, 'target_prices_accessed': False,
            'attempt_sha256': sha256(event_folder / 'attempt.json')}
        write_new(root, str((event_folder / 'event.json').relative_to(root)), event)
    return {'recorded': True, 'forecast_available': candidate_price is not None,
            'blocking_reasons': checks['blocking_reasons'], 'serving_enabled': False}


def event_bindings(root):
    protocol = json.loads(safe_path(root, PROTOCOL).read_text())
    folder = safe_path(root, LOCAL + '/events')
    bindings = {}
    if folder.exists():
        for entry in sorted(folder.iterdir()):
            relative = str(entry.relative_to(root))
            safe_path(root, relative)
            if not entry.is_dir() or set(p.name for p in entry.iterdir()) != {'attempt.json', 'event.json'}:
                raise ValueError('Incomplete forecast attempt; cannot remove it from cohort')
            event = json.loads(safe_path(root, relative + '/event.json').read_text())
            attempt = json.loads(safe_path(root, relative + '/attempt.json').read_text())
            day = validate_request(event['request'])
            if (event['event_id'] != entry.name
                    or event['event_id'] != hashlib.sha256(_json_bytes(event['request'])).hexdigest()
                    or event['attempt_sha256'] != sha256(entry / 'attempt.json')
                    or event['protocol_sha256'] != sha256(root / PROTOCOL)
                    or attempt['protocol_sha256'] != event['protocol_sha256']
                    or event['artifact_version'] != protocol['artifact_version']
                    or event['consumer_binding'] != protocol['consumer_binding']
                    or not stamp(protocol['recorded_at']) <= stamp(attempt['started_at']) <= stamp(event['recorded_at'])
                    or stamp(attempt['started_at']).date() != day or stamp(event['recorded_at']).date() != day
                    or not protocol['forecast_start_inclusive'] <= day.isoformat() < protocol['forecast_end_exclusive']
                    or event['serving_enabled'] is not False or event['target_prices_accessed'] is not False):
                raise ValueError('Forecast event binding changed')
            checks = event['input_checks']
            if checks['input_checks_passed']:
                if checks['blocking_reasons'] or checks['own_trade_rows'] is None or checks['own_trade_rows'] < 3:
                    raise ValueError('Unsupported saved forecast')
                positive(event['candidate_manwon']); positive(event['baseline_manwon'])
            elif (not checks['blocking_reasons'] or event['candidate_manwon'] is not None
                  or event['baseline_manwon'] is not None):
                raise ValueError('Invalid blocked event')
            for name in ('attempt.json', 'event.json'):
                bindings[relative + '/' + name] = sha256(entry / name)
    return bindings


def seal_cohort(root=ROOT):
    root = Path(root).resolve()
    p = verify_protocol(root)
    now = now_seoul()
    if now.date().isoformat() < p['forecast_end_exclusive']:
        raise ValueError('Cannot seal before the forecast window ends')
    with ledger_lock(root):
        bindings = event_bindings(root)
        seal = {'protocol_id': PROTOCOL_ID, 'protocol_sha256': sha256(root / PROTOCOL),
            'sealed_at': now.isoformat(), 'event_count': len(bindings) // 2,
            'files_sha256': bindings, 'external_timestamp_attestation': False}
        write_new(root, LOCAL + '/seal.json', seal)
    return {'sealed': True, 'registered_requests': seal['event_count'], 'real_target_prices_accessed': False}


def verify_seal(root=ROOT):
    root = Path(root).resolve()
    p = verify_protocol(root)
    seal = json.loads(safe_path(root, LOCAL + '/seal.json').read_text())
    if (seal['protocol_id'] != p['protocol_id'] or seal['protocol_sha256'] != sha256(root / PROTOCOL)
            or seal['files_sha256'] != event_bindings(root)
            or seal['event_count'] != len(seal['files_sha256']) // 2
            or stamp(seal['sealed_at']).date().isoformat() < p['forecast_end_exclusive']):
        raise ValueError('Sealed cohort changed')
    return seal


def evaluate(root=ROOT):
    # There is deliberately no target path argument, file read, network call,
    # synthetic switch or force flag in the real command in this release.
    verify_protocol(root)
    raise ValueError('실제 목표 가격 접근 차단: 새 입력·후보·평가 버전과 원천/연결 검토가 필요합니다.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['record-plan', 'preflight', 'record-forecast', 'seal', 'evaluate'])
    parser.add_argument('--request-json', help='Local six-field price-free request JSON; no targets accepted')
    args = parser.parse_args()
    try:
        if args.command == 'record-plan':
            p = record_plan(); result = {'protocol_id': p['protocol_id'], 'real_target_access_enabled': False}
        elif args.command == 'preflight': result = preflight()
        elif args.command == 'record-forecast':
            result = record_forecast(json.loads(safe_path(ROOT, args.request_json).read_text()))
        elif args.command == 'seal': result = seal_cohort()
        else: result = evaluate()
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    except (ValueError, KeyError, OSError, TypeError, RuntimeError, ArithmeticError):
        parser.exit(1, '검토 후보 평가 작업 중단: 고정 계획·실제 조회일·자료 선택·누락 월을 확인하세요. 이 버전은 실제 목표 가격 접근을 허용하지 않습니다.\n')
