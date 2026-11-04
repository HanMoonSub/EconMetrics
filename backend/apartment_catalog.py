"""Public selection inventory and historical count lookup, without inference."""
from bisect import bisect_left
from collections import defaultdict
import csv
from datetime import date, timedelta
import hashlib
import json
from pathlib import Path
import re
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
CATALOG_FILE = ROOT / 'data/processed/apartment_catalog_reviewed_20261102.json'
MANIFEST_FILE = ROOT / 'reports/apartment_identity_review_20261102/catalog_validation.json'
TRADES_FILE = ROOT / 'data/processed/trades_expanded_20261031.csv'
START, END, POOL_END = date(2026, 5, 1), date(2026, 7, 1), date(2026, 4, 1)
ITEM_FIELDS = {'apartment_id', 'name', 'dong_name', 'dong_code', 'built_year',
               'selection_status', 'review_reasons', 'display_name', 'aliases', 'identity_review_status'}
VERSION = '20261102-reviewed'
IDENTITY_STATUSES = {'not_individually_reviewed', 'selection_group_reviewed', 'selection_group_reviewed_year_unavailable'}
REVIEW_REASONS = {'missing_identity_field', 'multiple_identity_values',
                  'shared_public_parcel', 'ambiguous_display_label'}


class ApartmentCatalog:
    def __init__(self, catalog_path=CATALOG_FILE, manifest_path=MANIFEST_FILE, trades_path=TRADES_FILE):
        catalog_raw, trades_raw = Path(catalog_path).read_bytes(), Path(trades_path).read_bytes()
        manifest = json.loads(Path(manifest_path).read_text())
        if (hashlib.sha256(catalog_raw).hexdigest() != manifest['catalog_sha256']
                or hashlib.sha256(trades_raw).hexdigest() != manifest['clean_source_sha256']):
            raise ValueError('Public inventory input hash mismatch')
        policy = manifest['reference_policy']
        if (policy['evaluation_start'] != START.isoformat() or policy['evaluation_end_exclusive'] != END.isoformat()
                or policy['pool_end_exclusive'] != POOL_END.isoformat()
                or policy['lookback_days'] != 365 or policy['minimum_age_days'] != 30):
            raise ValueError('Unsupported historical reference policy')
        catalog = json.loads(catalog_raw)
        if (catalog['schema_version'] != 2 or catalog['catalog_version'] != VERSION or catalog['region_code'] != '43113'
                or catalog['inventory_end_exclusive'] != END.isoformat()
                or catalog['source_snapshot_date'] != '2026-10-31'
                or catalog['physical_complex_identity_verified'] is not False):
            raise ValueError('Invalid inventory metadata')
        self.items, labels = {}, set()
        if not catalog['items']:
            raise ValueError('Empty inventory')
        for item in catalog['items']:
            identifier = item['apartment_id']
            if (set(item) != ITEM_FIELDS or not re.fullmatch(r'43113-\d+', identifier)
                    or identifier in self.items or not re.fullmatch(r'43113\d{5}', item['dong_code'])
                    or not isinstance(item['built_year'], int) or isinstance(item['built_year'], bool)
                    or not 1900 <= item['built_year'] <= 2026
                    or any(not isinstance(item[key], str) or not item[key].strip() or len(item[key]) > 200
                           for key in ['name', 'display_name', 'dong_name'])
                    or item['identity_review_status'] not in IDENTITY_STATUSES
                    or not isinstance(item['aliases'], list) or not item['aliases']
                    or any(not isinstance(alias, str) or not alias.strip() or len(alias) > 200 for alias in item['aliases'])
                    or len(set(item['aliases'])) != len(item['aliases'])
                    or item['selection_status'] not in {'selectable', 'review_required'}
                    or not isinstance(item['review_reasons'], list)
                    or any(reason not in REVIEW_REASONS for reason in item['review_reasons'])
                    or bool(item['review_reasons']) != (item['selection_status'] == 'review_required')):
                raise ValueError('Invalid or ambiguous inventory item')
            label = (item['dong_code'], item['display_name'], item['built_year'])
            if item['selection_status'] == 'selectable':
                if label in labels:
                    raise ValueError('Duplicate selectable display label')
                labels.add(label)
            self.items[identifier] = item
        if (len(self.items) != manifest['apartment_ids']
                or sum(i['selection_status'] == 'selectable' for i in self.items.values()) != manifest['selectable_ids']):
            raise ValueError('Inventory summary mismatch')
        reviewed = {key for key, item in self.items.items() if item['identity_review_status'] != 'not_individually_reviewed'}
        if reviewed != set(manifest['reviewed_ids']):
            raise ValueError('Reviewed identity set mismatch')
        missing_years = {key for key, item in self.items.items()
                         if item['identity_review_status'] == 'selection_group_reviewed_year_unavailable'}
        if missing_years != set(manifest['approval_year_unavailable_ids']):
            raise ValueError('Approval-year review status mismatch')
        self.dates = defaultdict(list)
        development_ids, source_ids = set(), set()
        # Read no numeric price/area targets; rows after June are not reference inputs.
        for row in csv.DictReader(trades_raw.decode('utf-8-sig').splitlines()):
            day = date.fromisoformat(row['contract_date'])
            if day >= END:
                continue
            identifier = row['aptSeq']
            if (day < date(2024, 1, 1) or identifier not in self.items or row['sggCd'] != '43113'
                    or row['sggCd'] + row['umdCd'] != self.items[identifier]['dong_code']
                    or int(row['built_year']) != self.items[identifier]['built_year']
                    or row['cdealType'] or row['cdealDay'] or not row['source_csv_row']
                    or row['source_csv_row'] in source_ids):
                raise ValueError('Public reference identity mismatch')
            development_ids.add(identifier); source_ids.add(row['source_csv_row'])
            if day < POOL_END:
                self.dates[identifier].append(day)
        if development_ids != set(self.items) or len(source_ids) != manifest['development_rows_checked']:
            raise ValueError('Incomplete development inventory')
        for days in self.dates.values():
            days.sort()

    def search(self, query='', limit=20, offset=0):
        query = ' '.join(unicodedata.normalize('NFC', query).split()).casefold()
        items = [item for item in self.items.values() if item['selection_status'] == 'selectable'
                 and query in (' '.join([item['dong_name'], item['name'], item['display_name'], *item['aliases']])).casefold()]
        items.sort(key=lambda item: (item['dong_name'], item['display_name'], item['built_year'], item['apartment_id']))
        # Return only selection fields, no held identity keys or parcel records.
        return {'region_code': '43113', 'catalog_version': VERSION,
                'source_snapshot_date': '2026-10-31', 'inventory_end_exclusive': END.isoformat(),
                'physical_complex_identity_verified': False, 'experimental_price_available': False,
                'total': len(items), 'limit': limit, 'offset': offset,
                'items': [{key: value for key, value in item.items() if key not in {'review_reasons', 'aliases'}}
                          for item in items[offset:offset + limit]]}

    def history_support(self, identifier, day):
        if identifier not in self.items:
            raise KeyError('Unknown apartment')
        if self.items[identifier]['selection_status'] != 'selectable':
            raise PermissionError('Apartment requires identity review')
        if not START <= day < END:
            raise ValueError('Unsupported historical date')
        start, end = day - timedelta(days=365), day - timedelta(days=30)
        days = self.dates.get(identifier, [])
        count = bisect_left(days, end) - bisect_left(days, start)
        status = 'history_available' if count >= 3 else 'no_recent_history' if count == 0 else 'limited_history'
        return {'apartment_id': identifier, 'region_code': '43113', 'as_of_date': day.isoformat(),
                'catalog_version': VERSION, 'mode': 'historical_reference_only',
                'source_snapshot_date': '2026-10-31', 'reference_start_inclusive': start.isoformat(),
                'reference_end_exclusive': end.isoformat(), 'reference_pool_end_exclusive': POOL_END.isoformat(),
                'own_trade_rows': count, 'history_status': status, 'same_complex_minimum_met': count >= 3,
                'historical_reporting_availability_verified': False,
                'experimental_price_available': False, 'serving_approved': False}
