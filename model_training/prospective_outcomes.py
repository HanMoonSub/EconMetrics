"""Manual future-source collection -> selection -> pinned forward-study scoring.

No scheduler, date override, model fitting, forecast rewrite or October access.
Status only reads source metadata; real actions require original maturity rules.
"""
import argparse
import calendar
from datetime import date, timedelta
import getpass
import json
import os
from pathlib import Path

import prospective_study as study
import trade_snapshot_store as snapshots
import trade_snapshot_pipeline as pipeline
from versioned_model_data import safe_path, sha256

ROOT = study.ROOT
PLAN = 'model_training/prospective_outcomes_plan_20261104.json'
REPORT = 'reports/prospective_outcomes_20261104'
LOCAL = '.work/prospective_outcomes_20261104'
IMPL = ['model_training/prospective_outcomes.py', 'model_training/test_prospective_outcomes.py']


def target_months(p):
    first = date.fromisoformat(p['target_start_inclusive']).replace(day=1)
    last = date.fromisoformat(p['target_end_inclusive']).replace(day=1)
    months = []
    while first <= last:
        months.append(first.strftime('%Y%m'))
        first = date(first.year + (first.month == 12), first.month % 12 + 1, 1)
    if months != ['202611', '202612']:
        raise ValueError('This workflow is only for the sealed November/December study')
    return months


def record_plan(root=ROOT):
    root = Path(root).resolve()
    if (root / PLAN).exists(): raise ValueError('Workflow already recorded; never overwrite')
    p, _, _ = study.verify_forecasts(root)
    months = target_months(p)
    names = IMPL + [study.PLAN, study.REPORT + '/plan_lock.json',
        study.REPORT + '/forecast_validation.json', study.LOCAL + '/seal.json',
        study.LOCAL + '/forecasts.json', 'model_training/prospective_study.py',
        'model_training/trade_snapshot_store.py', 'model_training/trade_snapshot_pipeline.py',
        'model_training/preprocess_data.py']
    plan = {'workflow_id': 'sealed-forward-outcome-workflow-20261104-v1',
        'recorded_at': snapshots.now_seoul().isoformat(), 'study_id': study.STUDY,
        'target_months': months, 'source': snapshots.SOURCE, 'region_code': '43113',
        'maturity_policy': snapshots.POLICY, 'collection_month_end_buffer_days': 30,
        'selection_available_next_day': True, 'clock_override_allowed': False,
        'automatic_collection': False, 'forecast_or_model_mutation': False,
        'future_targets_accessed_at_recording': False,
        'inputs_sha256': {name: sha256(safe_path(root, name)) for name in names}}
    study.write(root, PLAN, plan)
    study.write(root, REPORT + '/plan_lock.json', {'plan_sha256': sha256(root / PLAN)})
    return plan


def context(root):
    root = Path(root).resolve()
    plan = json.loads(safe_path(root, PLAN).read_text())
    lock = json.loads(safe_path(root, REPORT + '/plan_lock.json').read_text())
    if (lock != {'plan_sha256': sha256(root / PLAN)} or plan['study_id'] != study.STUDY
            or plan['target_months'] != ['202611', '202612']
            or plan['collection_month_end_buffer_days'] != 30
            or plan['maturity_policy'] != snapshots.POLICY
            or plan['source'] != snapshots.SOURCE or plan['region_code'] != '43113'
            or any(plan[k] is not False for k in ('clock_override_allowed',
                'automatic_collection', 'forecast_or_model_mutation', 'future_targets_accessed_at_recording'))):
        raise ValueError('Workflow binding or guards changed')
    study.check_hashes(root, plan['inputs_sha256'])
    p, seal, events = study.verify_forecasts(root)
    if target_months(p) != plan['target_months']: raise ValueError('Target months differ')
    return p, seal, events


def readiness(root=ROOT):
    root = Path(root).resolve(); p, seal, _ = context(root)
    today = snapshots.now_seoul().date()
    dates = {}
    for month in target_months(p):
        year, number = int(month[:4]), int(month[4:])
        last = date(year, number, calendar.monthrange(year, number)[1])
        dates[month] = (last + timedelta(days=30)).isoformat()
    eligible = {month: [] for month in dates}
    unavailable = {month: 0 for month in dates}
    versions = safe_path(root, '.work/trade_snapshots/versions')
    # No verification/row read here. Snapshot completeness is checked later by
    # the actual selection/preparation path. Never open any XML for status.
    for folder in sorted(versions.iterdir()) if versions.exists() else []:
        if folder.is_symlink(): raise ValueError('Linked snapshot folder')
        if not (folder / 'COMMITTED.json').exists(): continue
        manifest = json.loads((folder / 'manifest.json').read_text())
        month = manifest['month']
        if month not in eligible: continue
        if manifest['available_from_date'] <= today.isoformat():
            eligible[month].append(manifest['snapshot_id'])
        else: unavailable[month] += 1
    outcome_attempt = (root / study.LOCAL / 'outcome_attempt').exists()
    return {'workflow_id': 'sealed-forward-outcome-workflow-20261104-v1',
        'checked_at': snapshots.now_seoul().isoformat(), 'forecast_date': p['forecast_date'],
        'target_start_inclusive': p['target_start_inclusive'], 'target_end_inclusive': p['target_end_inclusive'],
        'registered_requests': seal['registered_requests'], 'registered_ids': seal['registered_ids'],
        'target_months': list(dates), 'collection_not_before_by_month': dates,
        'collection_allowed_now': today.isoformat() > p['target_end_inclusive'] and all(today.isoformat() >= d for d in dates.values()),
        'available_source_versions_by_month': {m: len(v) for m, v in eligible.items()},
        'not_yet_available_source_versions_by_month': unavailable,
        'source_versions_available_for_all_months': all(eligible.values()),
        'selected_outcome_binding_exists': (root / LOCAL / 'dataset_binding.json').exists(),
        'outcome_attempt_exists': outcome_attempt,
        'actual_evaluation_exists': (root / study.LOCAL / 'outcome_attempt/evaluation.json').exists(),
        'status_opened_future_xml_or_prices': False, 'accuracy_metrics': None,
        'automatic_collection': False}


def require_mature(root):
    p, seal, _ = context(root)
    if snapshots.now_seoul().date().isoformat() <= p['target_end_inclusive']:
        raise ValueError('Future horizon not closed; no credential/source access')
    for month in target_months(p): snapshots.preflight_month(month)
    return p, seal


def collect(root=ROOT, credential_provider=None):
    root = Path(root).resolve(); p, _ = require_mature(root)
    if (root / study.LOCAL / 'outcome_attempt').exists(): raise ValueError('Outcome attempt already fixed')
    if (root / LOCAL / 'dataset_binding.json').exists(): raise ValueError('Outcome source already bound')
    months = target_months(p)
    store = safe_path(root, '.work/trade_snapshots')
    proposal = pipeline.plan_batch(store, months[0], months[-1])
    key = None
    if proposal['to_collect']:
        provider = credential_provider or (lambda: os.environ.get('MOLIT_SERVICE_KEY') or
            getpass.getpass('국토교통부 API 인증키(숨김 입력): ').strip())
        key = provider()
        if not key: raise ValueError('API credential required')
    local = safe_path(root, LOCAL); local.mkdir(parents=True, exist_ok=True)
    first = local / 'first_collection_access.json'
    if not first.exists():
        study.write(root, LOCAL + '/first_collection_access.json', {
            'started_at': snapshots.now_seoul().isoformat(), 'months': months,
            'workflow_plan_sha256': sha256(root / PLAN),
            'forecast_seal_sha256': sha256(root / study.LOCAL / 'seal.json')})
    # Existing batch collector retains partial/failed attempts. It only permits
    # whole-month versions and never mutates the frozen forecasts or models.
    result = pipeline.collect_batch(store, months[0], months[-1], key)
    study.write(root, LOCAL + '/collection_' + result['batch_id'] + '.json', result)
    return {'collected_months': months, 'batch_id': result['batch_id'],
        'raw_rows': result['raw_rows'], 'use_requires_next_day_selection': True}


def prepare(root=ROOT):
    root = Path(root).resolve(); p, _ = require_mature(root)
    # One binding only; an incomplete attempt is preserved and cannot be
    # silently replaced by another selection after seeing outcome prices.
    destination = safe_path(root, LOCAL + '/preparation_attempt')
    if (root / study.LOCAL / 'outcome_attempt').exists(): raise ValueError('Outcome already attempted')
    # Eligibility check is metadata-only and leaves no attempt when merely
    # waiting for next-day availability. Selection then verifies full sources.
    if not readiness(root)['source_versions_available_for_all_months']:
        raise ValueError('All complete future-month versions must be available')
    destination.mkdir(parents=True, exist_ok=False)
    study.write(root, LOCAL + '/preparation_attempt/started.json', {
        'started_at': snapshots.now_seoul().isoformat(), 'workflow_plan_sha256': sha256(root / PLAN)})
    store = root / '.work/trade_snapshots'
    receipt = snapshots.select_versions(store, snapshots.now_seoul().date().isoformat(), target_months(p))
    result = pipeline.prepare_dataset(store, root / '.work/trade_snapshot_datasets', receipt_id=receipt['receipt_id'])
    manifest = '.work/trade_snapshot_datasets/' + result['dataset_id'] + '/manifest.json'
    binding = {'dataset_id': result['dataset_id'], 'manifest_sha256': sha256(root / manifest),
        'receipt_id': receipt['receipt_id'], 'prepared_at': result['prepared_at'],
        'workflow_plan_sha256': sha256(root / PLAN), 'target_months': target_months(p),
        'accounting': result['accounting']}
    study.write(root, LOCAL + '/dataset_binding.json', binding)
    return binding


def evaluate(root=ROOT):
    root = Path(root).resolve(); require_mature(root)
    binding = json.loads(safe_path(root, LOCAL + '/dataset_binding.json').read_text())
    if binding['workflow_plan_sha256'] != sha256(root / PLAN): raise ValueError('Outcome binding changed')
    result = study.evaluate(binding['dataset_id'], binding['manifest_sha256'], root)
    # Individual source positions and prices remain local. The original scorer
    # reports only paired aggregate/per-ID metrics, never individual outcomes.
    return {k: result[k] for k in ('study_id', 'registered_requests', 'status_counts',
        'matched_requests', 'matched_ids', 'matched_fraction_of_registered',
        'same_row_metrics', 'engineering_screen_checks', 'meets_engineering_screen', 'automatic_adoption')}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['plan', 'status', 'collect', 'prepare', 'evaluate'])
    args = parser.parse_args()
    try:
        functions = {'plan': record_plan, 'status': readiness, 'collect': collect,
                     'prepare': prepare, 'evaluate': evaluate}
        result = functions[args.command]()
        if args.command == 'plan': result = {'workflow_id': result['workflow_id'], 'plan_recorded': True}
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, ArithmeticError):
        parser.exit(1, '미래 거래 처리 중단: 기간·가용일·전체 원천·고정 기록을 확인하세요. 인증키나 개별 가격은 출력하지 않습니다.\n')


if __name__ == '__main__':
    main()
