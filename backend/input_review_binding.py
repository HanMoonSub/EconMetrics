"""Load the explicitly reviewed, selected source version for the non-price API."""
from datetime import date, datetime, timedelta
import hashlib
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from backend.model_input_contract import CONTRACT, PreparedInputReview

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BINDING = ROOT / 'backend/input_review_binding_20261104.json'
BINDING_ID = 'selected-input-review-20261104-v1'
FIELDS = {'binding_id', 'contract_id', 'dataset_id', 'dataset_manifest_sha256',
    'inventory_sha256', 'selection_receipt_id', 'selection_receipt_sha256',
    'selection_as_of_date', 'available_from_date', 'source_months', 'price_available'}


def now_seoul():
    return datetime.now(ZoneInfo('Asia/Seoul'))


def local_file(root, relative):
    root = Path(root).resolve(); relative = Path(relative)
    if relative.is_absolute() or '..' in relative.parts:
        raise ValueError('Unsafe input binding path')
    path = root
    for part in relative.parts:
        path = path / part
        if path.is_symlink(): raise ValueError('Linked input binding source')
    if not path.resolve().is_relative_to(root): raise ValueError('Input binding escaped root')
    return path


def checked_json(root, name, expected_sha256=None):
    raw = local_file(root, name).read_bytes()
    if expected_sha256 is not None and hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError('Pinned selected input digest mismatch')
    return json.loads(raw)


def load_selected_review(binding_path=DEFAULT_BINDING, root=ROOT):
    declared_root = Path(root).absolute()
    root = declared_root.resolve(); path = Path(binding_path)
    if path.is_absolute():
        # macOS exposes the same temporary directory under /var and /private/var.
        # Normalize the root alias without resolving away a linked source file.
        try: path = path.relative_to(declared_root)
        except ValueError: path = path.relative_to(root)
    binding = checked_json(root, path)
    if (set(binding) != FIELDS or binding['binding_id'] != BINDING_ID
            or binding['contract_id'] != CONTRACT or binding['price_available'] is not False
            or not re.fullmatch(r'[0-9a-f]{32}', binding['dataset_id'])
            or not re.fullmatch(r'[0-9a-f]{32}', binding['selection_receipt_id'])
            or any(not re.fullmatch(r'[0-9a-f]{64}', binding[key]) for key in FIELDS if key.endswith('sha256'))):
        raise ValueError('Invalid selected review binding')
    day = date.fromisoformat(binding['selection_as_of_date'])
    available = date.fromisoformat(binding['available_from_date'])
    if (day.isoformat() != binding['selection_as_of_date'] or available.isoformat() != binding['available_from_date']
            or available > day or day > now_seoul().date()):
        raise ValueError('Unavailable or future selected source')
    expected_months = [f'{year}{month:02d}' for year in (2024, 2025, 2026)
                       for month in range(1, 13) if year < 2026 or month <= 9]
    if binding['source_months'] != expected_months:
        raise ValueError('Incomplete or reserved source months in binding')
    dataset = '.work/trade_snapshot_datasets/' + binding['dataset_id']
    inventory = '.work/model_input_review/' + binding['dataset_id']
    receipt_name = '.work/trade_snapshots/selection_receipts/' + binding['selection_receipt_id'] + '.json'
    prepared = checked_json(root, dataset + '/manifest.json', binding['dataset_manifest_sha256'])
    record = checked_json(root, inventory + '/inventory.json', binding['inventory_sha256'])
    receipt = checked_json(root, receipt_name, binding['selection_receipt_sha256'])
    selection = {'receipt_id': binding['selection_receipt_id'], 'as_of': day.isoformat(),
                 'receipt_sha256': binding['selection_receipt_sha256']}
    recorded = datetime.fromisoformat(receipt['recorded_at'])
    if (recorded.utcoffset() != timedelta(hours=9) or recorded.date() != day or recorded > now_seoul()
            or receipt['requested_as_of_date'] != day.isoformat() or receipt['receipt_id'] != binding['selection_receipt_id']
            or receipt['model_prediction_performed'] is not False
            or receipt['first_publication_time_proven'] is not False
            or receipt['whole_month_version_replacement'] is not True
            or prepared['dataset_id'] != binding['dataset_id'] or record['dataset_id'] != binding['dataset_id']
            or prepared['usage'] != 'selection_bound_prepared_data'
            or prepared['selection'] != selection or record['selection'] != selection
            or prepared['sources'] != receipt['selected']
            or [source['month'] for source in prepared['sources']] != expected_months
            or record['source_months'] != expected_months
            or any(source['available_from_date'] > day.isoformat() for source in prepared['sources'])
            or prepared['available_from_date'] != binding['available_from_date']
            or record['available_from_date'] != binding['available_from_date']):
        raise ValueError('Selected source, receipt or review differs')
    if (checked_json(root, dataset + '/COMMITTED.json') != {
            'dataset_id': binding['dataset_id'], 'manifest_sha256': binding['dataset_manifest_sha256']}
            or checked_json(root, inventory + '/COMMITTED.json') != {'inventory_sha256': binding['inventory_sha256']}):
        raise ValueError('Incomplete selected source/review')
    # The existing verifier checks all original XML pages, CSV provenance,
    # quarantine rules and catalog before any request can use the selected review.
    review = PreparedInputReview(local_file(root, inventory), root)
    if review.record != record: raise ValueError('Selected review changed while loading')
    checked_json(root, dataset + '/manifest.json', binding['dataset_manifest_sha256'])
    checked_json(root, inventory + '/inventory.json', binding['inventory_sha256'])
    checked_json(root, receipt_name, binding['selection_receipt_sha256'])
    return review, {'binding_id': binding['binding_id'], 'dataset_id': binding['dataset_id'],
        'selection_as_of_date': binding['selection_as_of_date'], 'available_from_date': binding['available_from_date'],
        'source_start_month': expected_months[0], 'source_end_month': expected_months[-1],
        'source_month_count': len(expected_months)}
