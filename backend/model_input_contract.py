"""Review prepared source inputs without loading a candidate or returning prices."""
from bisect import bisect_left
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
import csv
import hashlib
import json
import math
from pathlib import Path
import re
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = 'prepared-model-input-review-v1'
DEFAULT_REVIEW_DIR = ROOT / '.work/model_input_review/827efab95f1a472294cc4cfb40ae664e'
POLICY = 'model_training/candidate_scope_policy_20261102.json'
LOCK = 'reports/model_scope_policy_20261102/freeze_manifest.json'
CATALOG = 'data/processed/apartment_catalog_reviewed_20261102.json'


def today_seoul():
    return datetime.now(ZoneInfo('Asia/Seoul')).date()


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def rules(root=ROOT):
    root = Path(root)
    policy = json.loads((root / POLICY).read_text())
    lock = json.loads((root / LOCK).read_text())
    if (sha256(root / POLICY) != lock['policy_sha256']
            or sha256(root / CATALOG) != policy['inputs_sha256'][CATALOG]
            or policy['state'] != 'research_only' or policy['region_code'] != '43113'
            or policy['candidate_prices_enabled'] is not False):
        raise ValueError('Frozen scope or catalog changed')
    catalog = json.loads((root / CATALOG).read_text())
    items = {item['apartment_id']: item for item in catalog['items']}
    if len(items) != len(catalog['items']):
        raise ValueError('Repeated catalog ID')
    return policy, items


def classify_row(row, policy, items):
    """Conservative input-review quarantine; never changes the frozen fit policy."""
    reasons = []
    identifier = row['aptSeq']; item = items.get(identifier)
    if row['sggCd'] != policy['region_code']:
        reasons.append('outside_region')
    if identifier in policy['scope']['known_conflict_ids']:
        reasons.append('known_identity_source_conflict')
    if item is None:
        reasons.append('unknown_apartment')
    else:
        if item['selection_status'] != 'selectable':
            reasons.append('identity_review_required')
        if row['sggCd'] + row['umdCd'] != item['dong_code']:
            reasons.append('catalog_dong_mismatch')
        if Decimal(row['built_year']) != item['built_year']:
            reasons.append('reported_year_mismatch')
    day = date.fromisoformat(row['contract_date'])
    if (day.isoformat() != row['contract_date'] or day.strftime('%Y%m') != row['source_month']
            or not policy['reference']['start_inclusive'] <= day.isoformat() < policy['reference']['pool_end_exclusive']):
        reasons.append('outside_reference_source_period')
    if row.get('cdealType', '').strip() or row.get('cdealDay', '').strip():
        reasons.append('cancelled_row_in_clean_source')
    flag = row['identical_raw_row_flag']
    if flag not in ('0', '1'):
        raise ValueError('Invalid duplicate flag')
    if flag == '1':
        reasons.append('identical_rows_require_review')
    for field, bounds in policy['scope']['feature_bounds'].items():
        value = Decimal(row[field])
        if not value.is_finite() or not Decimal(str(bounds['min'])) <= value <= Decimal(str(bounds['max'])):
            reasons.append('outside_training_' + field)
    return sorted(set(reasons))


def review_rows(rows, policy, items):
    counts, reference, decisions = Counter(), [], []
    seen_lines = set()
    for row in rows:
        line = row['source_csv_row']
        if line in seen_lines:
            raise ValueError('Repeated source line')
        seen_lines.add(line)
        reasons = classify_row(row, policy, items)
        counts.update(reasons)
        decisions.append({'source_csv_row': line, 'apartment_id': row['aptSeq'],
                          'contract_date': row['contract_date'], 'blocking_reasons': reasons})
        if not reasons:
            reference.append({'apartment_id': row['aptSeq'], 'contract_date': row['contract_date']})
    return {'clean_rows': len(rows), 'admitted_reference_rows': len(reference),
            'quarantined_rows': len(rows) - len(reference), 'reason_counts': dict(sorted(counts.items()))}, reference, decisions


class PreparedInputReview:
    def __init__(self, folder=DEFAULT_REVIEW_DIR, root=ROOT):
        root, folder = Path(root).resolve(), Path(folder)
        if folder.is_symlink():
            raise ValueError('Linked input-review folder')
        self.policy, self.items = rules(root)
        marker = json.loads((folder / 'COMMITTED.json').read_text())
        self.record = json.loads((folder / 'inventory.json').read_text())
        record = self.record
        if (marker != {'inventory_sha256': sha256(folder / 'inventory.json')}
                or record['contract_id'] != CONTRACT or record['price_available'] is not False
                or record['model_fitted'] is not False or record['model_activated'] is not False
                or record['policy_id'] != self.policy['policy_id']
                or not re.fullmatch(r'[0-9a-f]{32}', record['dataset_id'])):
            raise ValueError('Invalid input-review record')
        required = {POLICY, LOCK, CATALOG, 'backend/model_input_contract.py',
                    'model_training/review_prepared_model_inputs.py'}
        dataset = '.work/trade_snapshot_datasets/' + record['dataset_id']
        required |= {dataset + '/' + name for name in ['manifest.json', 'COMMITTED.json', 'raw.csv',
                     'data/apt_trade_heungdeok_clean.csv', 'data/apt_trade_heungdeok_cancelled.csv',
                     'data/preprocessing_summary.json']}
        prepared = json.loads((root / dataset / 'manifest.json').read_text())
        required |= set(prepared['implementation_sha256'])
        for source in prepared['sources']:
            if not re.fullmatch(r'[0-9a-f]{32}', source['snapshot_id']):
                raise ValueError('Invalid source version')
            prefix = '.work/trade_snapshots/versions/' + source['snapshot_id']
            source_manifest = json.loads((root / prefix / 'manifest.json').read_text())
            required |= {prefix + '/' + name for name in ['manifest.json', 'COMMITTED.json', 'attempt.json']}
            for page in source_manifest['pages']:
                if not re.fullmatch(r'page[0-9]{4}\.xml', page['file']):
                    raise ValueError('Invalid source page')
                required.add(prefix + '/' + page['file'])
        if prepared['selection']:
            receipt_id = prepared['selection']['receipt_id']
            if not re.fullmatch(r'[0-9a-f]{32}', receipt_id):
                raise ValueError('Invalid selection ID')
            required.add('.work/trade_snapshots/selection_receipts/' + receipt_id + '.json')
        if not required <= set(record['inputs_sha256']):
            raise ValueError('Missing input-review binding')
        for name, expected in record['inputs_sha256'].items():
            path = root / name
            if (Path(name).is_absolute() or '..' in Path(name).parts or path.is_symlink()
                    or not path.resolve().is_relative_to(root) or sha256(path) != expected):
                raise ValueError('Input-review source or implementation changed')
        if (record['available_from_date'] != prepared['available_from_date']
                or record['source_months'] != [item['month'] for item in prepared['sources']]
                or record['selection'] != prepared['selection']):
            raise ValueError('Prepared availability or selection differs')
        if prepared['selection']:
            path = root / '.work/trade_snapshots/selection_receipts' / (receipt_id + '.json')
            receipt = json.loads(path.read_text())
            if (sha256(path) != prepared['selection']['receipt_sha256']
                    or receipt['requested_as_of_date'] != prepared['selection']['as_of']
                    or receipt['selected'] != prepared['sources']):
                raise ValueError('Prepared selection receipt differs')
        with (root / dataset / 'data/apt_trade_heungdeok_clean.csv').open(encoding='utf-8-sig', newline='') as stream:
            summary, reference, _ = review_rows(list(csv.DictReader(stream)), self.policy, self.items)
        if record['summary'] != summary or record['reference_dates'] != reference:
            raise ValueError('Input-review summary or dates differ from source')
        self.dates = defaultdict(list)
        for row in reference:
            self.dates[row['apartment_id']].append(date.fromisoformat(row['contract_date']))
        for days in self.dates.values():
            days.sort()

    def check(self, request):
        if set(request) != {'region_code', 'apartment_id', 'as_of_date', 'area', 'floor', 'built_year'}:
            raise ValueError('Only request features are accepted')
        if not isinstance(request['as_of_date'], str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', request['as_of_date']):
            raise ValueError('Canonical date required')
        day = date.fromisoformat(request['as_of_date'])
        if day > today_seoul():
            raise ValueError('Future date unsupported')
        reasons, warnings = [], []
        if request['region_code'] != self.policy['region_code']:
            reasons.append('outside_region')
        item = self.items.get(request['apartment_id'])
        if item is None:
            reasons.append('unknown_apartment')
        else:
            if item['selection_status'] != 'selectable':
                reasons.append('identity_review_required')
            if request['apartment_id'] in self.policy['scope']['known_conflict_ids']:
                reasons.append('known_identity_source_conflict')
            if request['built_year'] != item['built_year']:
                reasons.append('reported_year_mismatch')
            if item['identity_review_status'] == 'selection_group_reviewed_year_unavailable':
                warnings.append('approval_year_unverified_keep_reported_year')
            elif item['identity_review_status'] == 'not_individually_reviewed':
                warnings.append('physical_identity_not_individually_verified')
        for field, bounds in self.policy['scope']['feature_bounds'].items():
            value = request[field]
            if (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
                    or field != 'area' and not isinstance(value, int)):
                reasons.append('invalid_' + field)
            elif not bounds['min'] <= value <= bounds['max']:
                reasons.append('outside_training_' + field)
        if isinstance(request['built_year'], int) and request['built_year'] > day.year:
            reasons.append('built_year_after_request_date')
        lower = day - timedelta(days=self.policy['reference']['lookback_days'])
        upper = day - timedelta(days=self.policy['reference']['minimum_age_days'])
        first, last = lower.strftime('%Y%m'), (upper - timedelta(days=1)).strftime('%Y%m')
        required_months, month = [], first
        while month <= last:
            required_months.append(month)
            year, number = int(month[:4]), int(month[4:])
            month = f'{year + (number == 12):04d}{number % 12 + 1:02d}'
        missing = sorted(set(required_months) - set(self.record['source_months']))
        if missing:
            reasons.append('reference_months_missing')
        if day.isoformat() < self.record['available_from_date']:
            reasons.append('snapshot_unavailable_on_requested_date')
        selection = self.record['selection']
        if selection is None:
            reasons.append('dataset_selection_pending')
        elif selection['as_of'] != day.isoformat():
            reasons.append('selection_date_mismatch')
        count = None
        if not reasons:
            days = self.dates[request['apartment_id']]
            count = bisect_left(days, upper) - bisect_left(days, lower)
            if count < self.policy['reference']['minimum_own_rows']:
                reasons.append('insufficient_own_history')
        if self.record['summary']['quarantined_rows']:
            warnings.append('quarantined_source_rows_excluded')
        return {'contract_id': CONTRACT, 'mode': 'input_review_only',
                'dataset_id': self.record['dataset_id'], 'available_from_date': self.record['available_from_date'],
                'input_checks_passed': not reasons, 'blocking_reasons': sorted(set(reasons)),
                'warnings': sorted(set(warnings)), 'missing_reference_months': missing,
                'reference_start_inclusive': lower.isoformat(), 'reference_end_exclusive': upper.isoformat(),
                'own_trade_rows': count, 'minimum_own_rows': self.policy['reference']['minimum_own_rows'],
                'candidate_price_available': False, 'serving_approved': False,
                'serving_block_reasons': ['new_period_evaluation_pending', 'candidate_not_integrated'],
                'historical_publication_times_proven': False}
