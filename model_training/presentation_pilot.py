"""Preregistered, PROVISIONAL Nov 5-8 check for the Nov 11 presentation.

Separate protocol: observes an incomplete November snapshot on Nov 10-11.
Never changes monthly maturity guards, October policy, saved forecasts or fit.
No automatic adoption or final/population accuracy claim is allowed.
"""
import argparse
from collections import Counter
import getpass
import json
import os
from pathlib import Path

import requests

import prospective_study as study
import trade_snapshot_store as snapshots
from versioned_model_data import safe_path, sha256

ROOT = study.ROOT
PLAN = 'model_training/presentation_pilot_plan_20261104.json'
REPORT = 'reports/presentation_pilot_20261104'
LOCAL = '.work/presentation_pilot_20261104'
ID = 'presentation-provisional-november-20261104-v1'


def record_plan(root=ROOT):
    root = Path(root).resolve()
    if snapshots.now_seoul().date().isoformat() >= '2026-11-05':
        raise ValueError('Pilot must be registered before any target day')
    p, _, _ = study.verify_forecasts(root)
    names = [study.PLAN, study.REPORT + '/plan_lock.json', study.REPORT + '/forecast_validation.json',
        study.LOCAL + '/seal.json', study.LOCAL + '/forecasts.json',
        'model_training/prospective_study.py', 'model_training/trade_snapshot_store.py',
        'model_training/presentation_pilot.py', 'model_training/test_presentation_pilot.py']
    plan = {'pilot_id': ID, 'recorded_at': snapshots.now_seoul().isoformat(), 'deadline': '2026-11-11',
        'target_start_inclusive': '2026-11-05', 'target_end_inclusive': '2026-11-08',
        'observation_start_inclusive': '2026-11-10', 'observation_end_inclusive': '2026-11-11',
        'source_month': '202611', 'region_code': '43113', 'source_url': snapshots.SOURCE,
        'analysis': 'secondary_preregistered_subset_of_unchanged_30_day_point_forecasts',
        'snapshot_status': 'provisional_incomplete_reporting_and_revisions',
        'registered_requests': 895, 'criteria': {k: p[k] for k in ['minimum_matched_requests',
            'minimum_distinct_ids', 'minimum_within_10_rate', 'minimum_mae_reduction_vs_each']},
        'future_performance_guaranteed': False, 'monthly_guard_changed': False,
        'october_access_allowed': False, 'model_adoption_allowed': False,
        'automatic_collection': False, 'inputs_sha256': {n: sha256(safe_path(root, n)) for n in names}}
    study.write(root, PLAN, plan)
    study.write(root, REPORT + '/plan_lock.json', {'plan_sha256': sha256(root / PLAN)})
    return plan


def context(root):
    plan = json.loads(safe_path(root, PLAN).read_text())
    lock = json.loads(safe_path(root, REPORT + '/plan_lock.json').read_text())
    if (lock != {'plan_sha256': sha256(root / PLAN)} or plan['pilot_id'] != ID
            or plan['source_month'] != '202611' or plan['source_url'] != snapshots.SOURCE
            or plan['region_code'] != '43113' or plan['target_start_inclusive'] != '2026-11-05'
            or plan['target_end_inclusive'] != '2026-11-08'
            or plan['observation_start_inclusive'] != '2026-11-10'
            or plan['observation_end_inclusive'] != '2026-11-11'
            or any(plan[k] is not False for k in ('future_performance_guaranteed', 'monthly_guard_changed',
                'october_access_allowed', 'model_adoption_allowed', 'automatic_collection'))):
        raise ValueError('Pilot protocol changed')
    study.check_hashes(root, plan['inputs_sha256'])
    p, seal, events = study.verify_forecasts(root)
    if (len(events) != plan['registered_requests'] or not p['target_start_inclusive'] <= plan['target_start_inclusive']
            <= plan['target_end_inclusive'] <= p['target_end_inclusive']):
        raise ValueError('Pilot is not a subset of the sealed forward forecasts')
    return plan, p, events


def status(root=ROOT):
    plan, _, events = context(root)
    day = snapshots.now_seoul().date().isoformat()
    return {'pilot_id': ID, 'checked_at': snapshots.now_seoul().isoformat(), 'deadline': plan['deadline'],
        'target_start_inclusive': plan['target_start_inclusive'], 'target_end_inclusive': plan['target_end_inclusive'],
        'observation_start_inclusive': plan['observation_start_inclusive'],
        'observation_end_inclusive': plan['observation_end_inclusive'], 'registered_requests': len(events),
        'collection_allowed_now': plan['observation_start_inclusive'] <= day <= plan['observation_end_inclusive'],
        'result_exists': (root / LOCAL / 'result.json').exists(), 'provisional': True,
        'accuracy_metrics': None, 'model_adoption_allowed': False, 'automatic_collection': False}


def score(rows, p, events, plan):
    # Copy for explicitly declared secondary analysis; never edit the locked
    # original protocol or reinterpret these as newly generated 4-day forecasts.
    analysis = dict(p, target_start_inclusive=plan['target_start_inclusive'], target_end_inclusive=plan['target_end_inclusive'])
    signatures = Counter(json.dumps(r, sort_keys=True, ensure_ascii=False) for r in rows)
    marked = [dict(r, identical_raw_row_flag=str(int(signatures[json.dumps(r, sort_keys=True, ensure_ascii=False)] > 1))) for r in rows]
    result = study.score_events(events, marked, analysis)
    result.update(pilot_id=ID, provisional=True, report_completeness_proven=False,
        final_evaluation_complete=False, model_adoption_allowed=False,
        interpretation='Secondary 4-day subset, reporting incomplete; zero/small matched samples cannot establish future accuracy.')
    return result


def collect_and_score(root=ROOT, credential_provider=None):
    root = Path(root).resolve(); plan, p, events = context(root)
    day = snapshots.now_seoul().date().isoformat()
    if not plan['observation_start_inclusive'] <= day <= plan['observation_end_inclusive']:
        raise ValueError('Only the preregistered real observation dates are allowed')
    if (root / LOCAL).exists(): raise ValueError('One actual observation attempt only; retain failures')
    provider = credential_provider or (lambda: os.environ.get('MOLIT_SERVICE_KEY') or
        getpass.getpass('국토교통부 API 인증키(숨김 입력): ').strip())
    key = provider()
    if not key or not key.strip(): raise ValueError('Credential required')
    secret = requests.utils.unquote(key.strip())
    folder = safe_path(root, LOCAL); folder.mkdir(parents=True, exist_ok=False)
    started = snapshots.now_seoul()
    study.write(root, LOCAL + '/first_access.json', {'started_at': started.isoformat(),
        'pilot_plan_sha256': sha256(root / PLAN), 'forecast_seal_sha256': sha256(root / study.LOCAL / 'seal.json'),
        'source_url': snapshots.SOURCE, 'source_month': '202611', 'provisional': True})
    rows, pages, previous_signatures, total, page = [], [], set(), None, 1
    session = requests.Session()
    try:
        while True:
            requested = snapshots.now_seoul()
            response = session.get(snapshots.SOURCE, params={'serviceKey': secret, 'LAWD_CD': '43113',
                'DEAL_YMD': '202611', 'pageNo': page, 'numOfRows': snapshots.PAGE_SIZE}, timeout=30)
            received = snapshots.now_seoul()
            if response.status_code != 200 or not started <= requested <= received:
                raise ValueError('HTTP or local sequence failure')
            content = response.content
            if any(v.encode() in content for v in {key, key.strip(), secret}): raise ValueError('Credential echoed')
            count, batch = snapshots._parse_page(content, '202611', page)
            if any(f"{int(r['dealYear']):04d}-{int(r['dealMonth']):02d}-{int(r['dealDay']):02d}" > day for r in batch):
                raise ValueError('Source contains a contract after actual observation day')
            signature = snapshots._digest(snapshots._json_bytes(batch))
            if (total is not None and count != total or batch and signature in previous_signatures
                    or received.date().isoformat() != day):
                raise ValueError('Unstable pages or observation date')
            total = count; previous_signatures.add(signature)
            name = f'page{page:04d}.xml'
            snapshots._write_new(folder / name, content)
            pages.append({'file': name, 'sha256': sha256(folder / name), 'rows': len(batch),
                'requested_at': requested.isoformat(), 'received_at': received.isoformat()})
            rows.extend(batch)
            if len(rows) == total: break
            page += 1
        if len(rows) != total: raise ValueError('Source accounting mismatch')
        context(root)
        source = {'pilot_id': ID, 'raw_rows': len(rows), 'pages': pages,
            'completed_at': snapshots.now_seoul().isoformat(), 'provisional': True,
            'first_publication_times_proven': False, 'reporting_complete': False}
        study.write(root, LOCAL + '/source_manifest.json', source)
        result = score(rows, p, events, plan)
        result.update(observed_at=source['completed_at'], source_manifest_sha256=sha256(folder / 'source_manifest.json'))
        study.write(root, LOCAL + '/result.json', result)
        return result
    except Exception:
        study.write(root, LOCAL + '/FAILED.json', {'failed_at': snapshots.now_seoul().isoformat(),
            'individual_errors_redacted': True, 'automatic_retry_allowed': False})
        raise RuntimeError('Provisional observation failed; sources retained; no automatic retry') from None
    finally: session.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['plan', 'status', 'observe'])
    args = parser.parse_args()
    try:
        result = {'plan': record_plan, 'status': status, 'observe': collect_and_score}[args.command]()
        if args.command == 'plan': result = {'pilot_id': ID, 'plan_recorded': True}
        if args.command == 'observe':
            result = {k: result[k] for k in ('pilot_id', 'provisional', 'registered_requests', 'matched_requests',
                'matched_ids', 'matched_fraction_of_registered', 'status_counts', 'same_row_metrics',
                'engineering_screen_checks', 'model_adoption_allowed')}
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, ArithmeticError):
        parser.exit(1, '발표 예비 평가 중단: 관측일·원천·고정 기록을 확인하세요. 인증키/개별 가격은 출력하지 않습니다.\n')


if __name__ == '__main__': main()
