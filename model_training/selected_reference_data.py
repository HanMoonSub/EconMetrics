"""Build a NEW reference-only contract from actually selected public snapshots.

No HTTP, credentials, model fitting/loading or target collection. This contract
does not authorize attaching new reference data to any existing model weights.
"""
import argparse
from collections import Counter
import copy
from datetime import date, timedelta
from decimal import Decimal
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.model_input_contract import classify_row, rules
from reviewed_evaluation_core import validate_request
from trade_snapshot_pipeline import prepare_dataset, verify_dataset
import trade_snapshot_store as snapshots
from versioned_model_data import (COLUMNS, ModelDataBundle, InputUnavailable,
    csv_bytes, read_csv, safe_path, sha256)

CONTRACT = 'selected-public-reference-only-v1'
PLAN = 'model_training/selected_reference_plan_20261103.json'
REPORT = 'reports/selected_reference_20261103'
LOCK = REPORT + '/plan_lock.json'
OUTPUT = '.work/selected_reference_data'
IMPL = ['model_training/selected_reference_data.py', 'model_training/test_selected_reference_data.py']


def now_seoul():
    return snapshots.now_seoul()


def write_new(root, name, value):
    path = safe_path(root, name); path.parent.mkdir(parents=True, exist_ok=True)
    snapshots._write_new(path, snapshots._json_bytes(value))


def record_plan(root=ROOT):
    from run_reviewed_evaluation import verify_protocol, PROTOCOL, LOCK as EVAL_LOCK
    root = Path(root).resolve()
    if any((root / name).exists() for name in (PLAN, LOCK)):
        raise ValueError('Use a new plan version; never overwrite')
    evaluation = verify_protocol(root)
    scope, _ = rules(root)
    protected = dict(evaluation['protected_files_sha256'])
    for name in ['outputs/reviewed_candidate_20261103/' + part for part in ['candidate.joblib', 'metadata.json', 'COMMITTED.json']] + [
            PROTOCOL, EVAL_LOCK, 'reports/reviewed_evaluation_20261103/validation.json',
            'reports/reviewed_evaluation_20261103/preflight.json']:
        protected[name] = sha256(safe_path(root, name))
    trained = json.loads((root / 'reports/reviewed_candidate_20261103/training_validation.json').read_text())
    if protected['outputs/reviewed_candidate_20261103/candidate.joblib'] != trained['bundle_sha256']:
        raise ValueError('Prior reviewed candidate differs from trusted report')
    names = set(evaluation['inputs_sha256']) | set(protected)
    names.update(IMPL + [PROTOCOL, EVAL_LOCK])
    plan = {'plan_id': 'selected-reference-preparation-20261103-v1',
        'recorded_at': now_seoul().isoformat(), 'contract_id': CONTRACT,
        'scope_policy_id': scope['policy_id'], 'lookback_days': 365, 'minimum_age_days': 30,
        'minimum_own_rows': 3, 'selection_rule': 'actual_current_Seoul_day_only',
        'reserved_months': ['202610'], 'quarantine': 'all_identical_occurrences_and_all_identity_or_scope_blocks',
        'source': 'complete_whole_month_snapshots_with_current_day_selection_receipt',
        'output': 'reference_only_no_training_inputs_or_weights',
        'existing_candidate_compatible': False, 'training_performed': False,
        'serving_enabled': False, 'real_target_access_enabled': False,
        'old_bundles_mutated': False, 'historical_publication_times_proven': False,
        'new_candidate_and_evaluation_binding_required': True,
        'protected_files_sha256': protected,
        'inputs_sha256': {name: sha256(safe_path(root, name)) for name in sorted(names)}}
    write_new(root, PLAN, plan)
    write_new(root, LOCK, {'plan_sha256': sha256(root / PLAN), 'recorded_before_selected_build': True})
    return plan


def verify_plan(root=ROOT):
    root = Path(root).resolve()
    plan = json.loads(safe_path(root, PLAN).read_text())
    lock = json.loads(safe_path(root, LOCK).read_text())
    if (lock != {'plan_sha256': sha256(root / PLAN), 'recorded_before_selected_build': True}
            or plan['contract_id'] != CONTRACT or plan['reserved_months'] != ['202610']
            or plan['lookback_days'] != 365 or plan['minimum_age_days'] != 30
            or plan['minimum_own_rows'] != 3 or plan['existing_candidate_compatible'] is not False
            or plan['training_performed'] is not False or plan['serving_enabled'] is not False
            or plan['real_target_access_enabled'] is not False or plan['old_bundles_mutated'] is not False
            or snapshots._stamp(plan['recorded_at']) > now_seoul()):
        raise ValueError('Selected reference preparation plan changed')
    for name, expected in {**plan['inputs_sha256'], **plan['protected_files_sha256']}.items():
        if sha256(safe_path(root, name)) != expected:
            raise ValueError('Pinned implementation or prior artifact changed')
    policy, _ = rules(root)
    if plan['scope_policy_id'] != policy['policy_id']:
        raise ValueError('Unexpected scope policy')
    return plan


def window(day, plan):
    lower = day - timedelta(days=plan['lookback_days'])
    upper = day - timedelta(days=plan['minimum_age_days'])
    # Calendar enumeration only, so readiness can REPORT reserved/unmatured
    # months. The existing collection and selection guards remain unchanged.
    first, last = lower.replace(day=1), (upper - timedelta(days=1)).replace(day=1)
    months = []
    while first <= last:
        months.append(first.strftime('%Y%m'))
        first = date(first.year + (first.month == 12), first.month % 12 + 1, 1)
    return lower.isoformat(), upper.isoformat(), months


def preflight(root=ROOT):
    """Read source metadata and allowed reference months only; writes nothing."""
    root = Path(root).resolve(); plan = verify_plan(root)
    today = now_seoul().date()
    lower, upper, months = window(today, plan)
    status = {month: {'available_versions': [], 'not_yet_available_versions': 0} for month in months}
    folder = safe_path(root, '.work/trade_snapshots/versions')
    incomplete = 0
    for entry in sorted(folder.iterdir()) if folder.exists() else []:
        safe_path(root, str(entry.relative_to(root)))
        if not re.fullmatch(r'[0-9a-f]{32}', entry.name) or not entry.is_dir():
            raise ValueError('Unexpected snapshot path')
        if not (entry / 'COMMITTED.json').exists():
            incomplete += 1; continue
        manifest = json.loads(safe_path(root, str((entry / 'manifest.json').relative_to(root))).read_text())
        month = manifest['month']
        # Never open reserved-month pages, even if an unknown folder appears.
        if month in plan['reserved_months'] or month not in status:
            continue
        verified, _ = snapshots.verify_snapshot(folder.parent, entry.name)
        if verified['available_from_date'] > today.isoformat():
            status[month]['not_yet_available_versions'] += 1
        else:
            status[month]['available_versions'].append({'snapshot_id': entry.name,
                'completed_at': verified['collection_completed_at']})
    missing, unavailable, ambiguous, reserved = [], [], [], []
    for month, info in status.items():
        if month in plan['reserved_months']:
            reserved.append(month)
        elif not info['available_versions']:
            (unavailable if info['not_yet_available_versions'] else missing).append(month)
        else:
            latest = max(snapshots._stamp(v['completed_at']) for v in info['available_versions'])
            if sum(snapshots._stamp(v['completed_at']) == latest for v in info['available_versions']) > 1:
                ambiguous.append(month)
    return {'contract_id': CONTRACT, 'checked_at': now_seoul().isoformat(), 'as_of_date': today.isoformat(),
        'reference_start_inclusive': lower, 'reference_end_exclusive': upper, 'required_months': months,
        'reserved_months_blocking': reserved, 'missing_months': missing,
        'not_yet_available_months': unavailable, 'ambiguous_latest_months': ambiguous,
        'selectable_months': [m for m in months if m not in reserved + missing + unavailable + ambiguous],
        'incomplete_snapshot_attempts_ignored': incomplete,
        'ready_to_select_and_build': not (reserved or missing or unavailable or ambiguous),
        'selection_receipt_created': False, 'new_reference_bundle_created': False,
        'models_called': False, 'training_performed': False, 'target_prices_accessed': False,
        'existing_candidate_compatible': False, 'serving_enabled': False}


def reviewed_rows(rows, policy, items, lower, upper):
    """Review ALL rows; retain originals and quarantine EVERY duplicate occurrence."""
    from prepare_public_road_attributes import road_code
    # New reference-only contract has its own observed window, while reusing
    # identity/bounds rules. The original frozen policy is never edited.
    policy = copy.deepcopy(policy)
    policy['reference'].update(start_inclusive=lower, pool_end_exclusive=upper)
    admitted, decisions, reasons, outside = [], [], Counter(), 0
    seen = set()
    for row in rows:
        if row['source_csv_row'] in seen: raise ValueError('Repeated source position')
        seen.add(row['source_csv_row'])
        day = date.fromisoformat(row['contract_date'])
        if day.isoformat() != row['contract_date'] or day.strftime('%Y%m') != row['source_month']:
            raise ValueError('Invalid source date/month')
        # Whole-month boundary rows remain accounted for, without serving as
        # reference outside [as_of-365, as_of-30).
        if not lower <= day.isoformat() < upper:
            outside += 1
            decisions.append({'source_csv_row': row['source_csv_row'], 'decision': 'outside_reference_window', 'reasons': []})
            continue
        blocked = classify_row(row, policy, items)
        for key in ('floor', 'built_year'):
            if Decimal(row[key]) != int(Decimal(row[key])):
                blocked.append('nonintegral_' + key)
        blocked = sorted(set(blocked)); reasons.update(blocked)
        decisions.append({'source_csv_row': row['source_csv_row'],
            'decision': 'quarantined' if blocked else 'admitted', 'reasons': blocked})
        if blocked: continue
        value = {key: row[key] for key in COLUMNS if key not in ('dong_code', 'public_road_code')}
        value['dong_code'] = row['sggCd'] + row['umdCd']; value['public_road_code'] = road_code(row)
        admitted.append(value)
    counts = Counter(row['aptSeq'] for row in admitted)
    summary = {'clean_rows_reviewed': len(rows), 'reference_rows': len(admitted), 'outside_window_rows': outside,
        'quarantined_window_rows': len(rows) - len(admitted) - outside, 'reason_counts': dict(sorted(reasons.items())),
        'reference_apartment_ids': len(counts), 'ids_with_at_least_3_rows': sum(n >= 3 for n in counts.values()),
        'provided_public_road_rows': sum(bool(r['public_road_code']) for r in admitted),
        'missing_public_road_rows': sum(not r['public_road_code'] for r in admitted),
        'source_rows_deleted': 0, 'duplicate_groups_collapsed': 0}
    return admitted, decisions, summary


def selected_context(root, dataset_id, expected_source_sha256, require_current=True):
    root = Path(root).resolve(); plan = verify_plan(root)
    if not re.fullmatch(r'[0-9a-f]{32}', dataset_id): raise ValueError('Invalid dataset ID')
    folder = safe_path(root, '.work/trade_snapshot_datasets/' + dataset_id)
    if sha256(safe_path(root, str((folder / 'manifest.json').relative_to(root)))) != expected_source_sha256:
        raise ValueError('Externally pinned selected source manifest required')
    # Metadata precheck BEFORE source verification can open XML/price files.
    metadata = json.loads((folder / 'manifest.json').read_text())
    selection = metadata['selection']
    if selection is None: raise ValueError('Actually selected source required')
    day = date.fromisoformat(selection['as_of'])
    lower, upper, months = window(day, plan)
    if (set(months) & set(plan['reserved_months'])
            or [s['month'] for s in metadata['sources']] != months
            or metadata['available_from_date'] > day.isoformat()
            or (require_current and day != now_seoul().date())):
        raise ValueError('Reserved/missing months, availability or selection day mismatch')
    manifest = verify_dataset(root / '.work/trade_snapshots', folder.parent, dataset_id, require_selection=True)
    receipt_path = safe_path(root, '.work/trade_snapshots/selection_receipts/' + selection['receipt_id'] + '.json')
    receipt = json.loads(receipt_path.read_text())
    if (snapshots._stamp(receipt['recorded_at']).date() != day
            or snapshots._stamp(receipt['recorded_at']) < snapshots._stamp(plan['recorded_at'])):
        raise ValueError('Selection must have been recorded on its actual day after plan')
    policy, items = rules(root)
    references, decisions, summary = reviewed_rows(read_csv(folder / 'data/apt_trade_heungdeok_clean.csv'), policy, items, lower, upper)
    names = [str(p.relative_to(root)) for p in folder.rglob('*') if p.is_file()] + [str(receipt_path.relative_to(root)), PLAN, LOCK]
    return manifest, references, decisions, summary, {name: sha256(safe_path(root, name)) for name in sorted(names)}


def build_selected(dataset_id, expected_source_sha256, root=ROOT):
    root = Path(root).resolve()
    manifest, refs, decisions, summary, bindings = selected_context(root, dataset_id, expected_source_sha256)
    if not refs: raise ValueError('No admitted reference rows')
    output = safe_path(root, OUTPUT + '/' + dataset_id)
    output.mkdir(parents=True, exist_ok=False)
    snapshots._write_new(output / 'reference.csv', csv_bytes(refs))
    write_new(root, str((output / 'row_review.json').relative_to(root)), decisions)
    value = {'contract_id': CONTRACT, 'input_version': 'selected-reference-' + dataset_id,
        'dataset_id': dataset_id, 'built_at': now_seoul().isoformat(), 'selection': manifest['selection'],
        'available_from_date': manifest['available_from_date'], 'summary': summary,
        'source_manifest_sha256': expected_source_sha256, 'inputs_sha256': bindings,
        'files_sha256': {name: sha256(output / name) for name in ['reference.csv', 'row_review.json']},
        'reference_start_inclusive': window(date.fromisoformat(manifest['selection']['as_of']), verify_plan(root))[0],
        'reference_end_exclusive': window(date.fromisoformat(manifest['selection']['as_of']), verify_plan(root))[1],
        'training_inputs_included': False, 'existing_candidate_compatible': False,
        'serving_enabled': False, 'model_fitted': False, 'historical_publication_times_proven': False}
    selected_context(root, dataset_id, expected_source_sha256)  # Recheck sources and clock before commit.
    if bindings != {name: sha256(safe_path(root, name)) for name in bindings}:
        raise ValueError('Source changed during selected build')
    if now_seoul().date().isoformat() != manifest['selection']['as_of']:
        raise ValueError('Actual day changed before commit')
    write_new(root, str((output / 'manifest.json').relative_to(root)), value)
    write_new(root, str((output / 'COMMITTED.json').relative_to(root)), {'manifest_sha256': sha256(output / 'manifest.json')})
    return {'contract_id': CONTRACT, 'input_version': value['input_version'],
        'manifest_sha256': sha256(output / 'manifest.json'), 'summary': summary,
        'serving_enabled': False, 'existing_candidate_compatible': False}


def select_prepare(root=ROOT):
    root = Path(root).resolve(); check = preflight(root)
    if not check['ready_to_select_and_build']:
        raise InputUnavailable(check)
    receipt = snapshots.select_versions(root / '.work/trade_snapshots', check['as_of_date'], check['required_months'])
    result = prepare_dataset(root / '.work/trade_snapshots', root / '.work/trade_snapshot_datasets', receipt_id=receipt['receipt_id'])
    return {'dataset_id': result['dataset_id'], 'source_manifest_sha256': sha256(root / '.work/trade_snapshot_datasets' / result['dataset_id'] / 'manifest.json'),
        'selection_receipt_id': receipt['receipt_id'], 'model_fitted': False, 'serving_enabled': False,
        'next_step': 'review_this_selected_dataset_and_pin_its_manifest_hash_before_build_selected'}


class SelectedReferenceBundle:
    def __init__(self, dataset_id, expected, root=ROOT):
        self.root = Path(root).resolve()
        if not re.fullmatch(r'[0-9a-f]{32}', dataset_id): raise ValueError('Invalid dataset ID')
        folder = safe_path(self.root, OUTPUT + '/' + dataset_id)
        path = safe_path(self.root, OUTPUT + '/' + dataset_id + '/manifest.json')
        self.manifest = json.loads(path.read_text()); m = self.manifest
        if (set(expected) != {'contract_id', 'input_version', 'manifest_sha256'} or expected != {
                'contract_id': CONTRACT, 'input_version': 'selected-reference-' + dataset_id, 'manifest_sha256': sha256(path)}
                or json.loads(safe_path(self.root, OUTPUT + '/' + dataset_id + '/COMMITTED.json').read_text()) != {'manifest_sha256': expected['manifest_sha256']}
                or m['contract_id'] != CONTRACT or m['input_version'] != expected['input_version'] or m['dataset_id'] != dataset_id
                or m['training_inputs_included'] is not False or m['existing_candidate_compatible'] is not False
                or m['serving_enabled'] is not False or m['model_fitted'] is not False):
            raise ValueError('Unpinned or incompatible selected reference bundle')
        source, refs, decisions, summary, bindings = selected_context(self.root, dataset_id, m['source_manifest_sha256'], require_current=False)
        lower, upper, _ = window(date.fromisoformat(source['selection']['as_of']), verify_plan(self.root))
        if (m['selection'] != source['selection'] or m['summary'] != summary or m['inputs_sha256'] != bindings
                or m['available_from_date'] != source['available_from_date']
                or m['reference_start_inclusive'] != lower or m['reference_end_exclusive'] != upper
                or snapshots._stamp(m['built_at']).date().isoformat() != source['selection']['as_of']
                or not snapshots._stamp(source['prepared_at']) <= snapshots._stamp(m['built_at']) <= now_seoul()
                or m['historical_publication_times_proven'] is not False
                or set(m['files_sha256']) != {'reference.csv', 'row_review.json'}):
            raise ValueError('Selected input source binding changed')
        if set(p.name for p in folder.iterdir()) != {'manifest.json', 'COMMITTED.json', 'reference.csv', 'row_review.json'}:
            raise ValueError('Unexpected selected bundle file')
        for name in m['files_sha256']:
            file = safe_path(self.root, OUTPUT + '/' + dataset_id + '/' + name)
            if sha256(file) != m['files_sha256'][name]: raise ValueError('Selected file changed')
        if ((folder / 'reference.csv').read_bytes() != csv_bytes(refs)
                or json.loads((folder / 'row_review.json').read_text()) != decisions):
            raise ValueError('Selected rows differ from independently re-reviewed source')
        self.policy, self.items = rules(self.root)
        self.rows = refs

    def reference_for(self, request):
        day = validate_request(request)
        reasons = []
        if day != now_seoul().date(): reasons.append('not_actual_current_day')
        if request['as_of_date'] != self.manifest['selection']['as_of']: reasons.append('selection_date_mismatch')
        item = self.items.get(request['apartment_id'])
        if item is None: reasons.append('unknown_apartment')
        else:
            if item['selection_status'] != 'selectable': reasons.append('identity_review_required')
            if request['built_year'] != item['built_year']: reasons.append('reported_year_mismatch')
        if request['apartment_id'] in self.policy['scope']['known_conflict_ids']: reasons.append('known_identity_source_conflict')
        for key, bounds in self.policy['scope']['feature_bounds'].items():
            if not bounds['min'] <= request[key] <= bounds['max']: reasons.append('outside_training_' + key)
        if request['built_year'] > day.year: reasons.append('built_year_after_request_date')
        count = None if reasons else sum(row['aptSeq'] == request['apartment_id'] for row in self.rows)
        if count is not None and count < 3: reasons.append('insufficient_own_history')
        checks = {'contract_id': CONTRACT, 'input_checks_passed': not reasons, 'blocking_reasons': sorted(set(reasons)),
            'own_trade_rows': count, 'minimum_own_rows': 3, 'serving_enabled': False,
            'existing_candidate_compatible': False, 'new_candidate_and_evaluation_binding_required': True}
        if reasons: raise InputUnavailable(checks)
        return ModelDataBundle.frame(self.rows), checks


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['record-plan', 'preflight', 'select-prepare', 'build-selected'])
    parser.add_argument('--dataset'); parser.add_argument('--source-manifest-sha256')
    args = parser.parse_args()
    try:
        if args.command == 'record-plan':
            result = record_plan(); result = {'plan_id': result['plan_id'], 'serving_enabled': False}
        elif args.command == 'preflight': result = preflight()
        elif args.command == 'select-prepare': result = select_prepare()
        else: result = build_selected(args.dataset, args.source_manifest_sha256)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, ArithmeticError):
        parser.exit(1, '선택 참조 자료 준비 중단: 실제 날짜·선택 영수증·필수 월·고정 해시를 확인하세요. 기존 자료와 모델은 변경하지 않습니다.\n')
