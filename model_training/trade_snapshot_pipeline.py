"""Batch public snapshots and prepare version-bound local datasets without fitting."""
from collections import Counter
from contextlib import redirect_stdout
from datetime import date
from decimal import Decimal
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import time
import uuid

from preprocess_data import preprocess
import trade_snapshot_store as snapshots

ROOT = Path(__file__).resolve().parents[1]
IMPLEMENTATION = ['model_training/trade_snapshot_pipeline.py',
                  'model_training/trade_snapshot_store.py', 'model_training/preprocess_data.py']
DATA_FILES = ['raw.csv', 'data/apt_trade_heungdeok_clean.csv',
              'data/apt_trade_heungdeok_cancelled.csv', 'data/preprocessing_summary.json']
META = {'source_month', 'collected_at', 'snapshot_id'}
DERIVED = {'area', 'built_year', 'price_manwon', 'contract_date',
           'source_csv_row', 'identical_raw_row_flag'}


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def month_range(start, end):
    snapshots._month_end(start); snapshots._month_end(end)
    if start > end:
        raise ValueError('Reversed month range')
    months, current = [], start
    while current <= end:
        months.append(current)
        if len(months) > 60:
            raise ValueError('Batch is limited to 60 months')
        year, month = int(current[:4]), int(current[4:])
        current = f'{year + (month == 12):04d}{month % 12 + 1:02d}'
    for month in months:
        snapshots.preflight_month(month)
    return months


def plan_batch(store, start, end):
    """Preflight the whole range before any credentials or HTTP are requested."""
    months = month_range(start, end)
    reusable = {}
    folder = Path(store) / 'versions'
    if Path(store).is_symlink() or folder.is_symlink():
        raise ValueError('Linked snapshot store')
    for version in sorted(folder.iterdir()) if folder.exists() else []:
        if version.is_symlink():
            raise ValueError('Linked snapshot version')
        if not (version / 'COMMITTED.json').exists():
            continue
        manifest = snapshots._load_manifest(store, version.name)
        month = manifest['month']
        completed = snapshots._stamp(manifest['collection_completed_at'])
        if month not in months or completed.date() != snapshots.now_seoul().date():
            continue
        snapshots.verify_snapshot(store, version.name)
        previous = reusable.get(month)
        if previous and completed == snapshots._stamp(previous['collection_completed_at']):
            raise ValueError('Ambiguous same-day versions')
        if previous is None or completed > snapshots._stamp(previous['collection_completed_at']):
            reusable[month] = manifest
    return {'months': months, 'reused': {month: entry['snapshot_id'] for month, entry in reusable.items()},
            'to_collect': [month for month in months if month not in reusable]}


def collect_batch(store, start, end, key=None):
    plan = plan_batch(store, start, end)
    if plan['to_collect'] and not key:
        raise ValueError('Missing API key')
    batch_id = uuid.uuid4().hex
    folder = Path(store) / 'batch_runs' / batch_id
    if folder.parent.is_symlink():
        raise ValueError('Linked batch folder')
    folder.mkdir(parents=True, exist_ok=False)
    snapshots._write_new(folder / 'attempt.json', snapshots._json_bytes({
        'batch_id': batch_id, 'started_at': snapshots.now_seoul().isoformat(),
        'months': plan['months'], 'region_code': snapshots.REGION,
    }))
    entries = []
    try:
        for month in plan['months']:
            reused = month in plan['reused']
            version = plan['reused'].get(month)
            if not reused:
                version = snapshots.collect_month(store, month, key)['snapshot_id']
                time.sleep(0.3)
            manifest, _ = snapshots.verify_snapshot(store, version)
            entries.append({'month': month, 'snapshot_id': version,
                            'manifest_sha256': digest(snapshots._folder(store, version) / 'manifest.json'),
                            'raw_rows': manifest['raw_rows'], 'reused_same_day_version': reused,
                            'available_from_date': manifest['available_from_date']})
            print(json.dumps({'month': month, 'raw_rows': manifest['raw_rows'], 'reused': reused}), flush=True)
        result = {'batch_id': batch_id, 'complete': True, 'region_code': snapshots.REGION,
                  'months': plan['months'], 'versions': entries,
                  'completed_at': snapshots.now_seoul().isoformat(),
                  'new_months_collected': sum(not item['reused_same_day_version'] for item in entries),
                  'raw_rows': sum(item['raw_rows'] for item in entries),
                  'automatic_model_activation': False}
        snapshots._write_new(folder / 'manifest.json', snapshots._json_bytes(result))
        snapshots._write_new(folder / 'COMMITTED.json', snapshots._json_bytes({
            'batch_id': batch_id, 'manifest_sha256': digest(folder / 'manifest.json')}))
        return result
    except Exception:
        snapshots._write_new(folder / 'FAILED.json', snapshots._json_bytes({
            'complete': False, 'completed_months': entries, 'model_fitted': False}))
        raise RuntimeError('Batch incomplete; validated months retained; no dataset activation') from None


def load_batch(store, batch_id):
    if not re.fullmatch(r'[0-9a-f]{32}', batch_id):
        raise ValueError('Invalid batch ID')
    folder = Path(store) / 'batch_runs' / batch_id
    if folder.is_symlink() or folder.parent.is_symlink() or Path(store).is_symlink():
        raise ValueError('Linked batch folder')
    manifest = json.loads(snapshots._read(folder, 'manifest.json'))
    marker = json.loads(snapshots._read(folder, 'COMMITTED.json'))
    if (marker != {'batch_id': batch_id, 'manifest_sha256': digest(folder / 'manifest.json')}
            or manifest['batch_id'] != batch_id or manifest['complete'] is not True
            or manifest['region_code'] != snapshots.REGION
            or manifest['automatic_model_activation'] is not False
            or [item['month'] for item in manifest['versions']] != manifest['months']):
        raise ValueError('Invalid batch completion or scope')
    for item in manifest['versions']:
        source, _ = snapshots.verify_snapshot(store, item['snapshot_id'])
        if (source['month'] != item['month'] or source['raw_rows'] != item['raw_rows']
                or source['available_from_date'] != item['available_from_date']
                or digest(snapshots._folder(store, item['snapshot_id']) / 'manifest.json') != item['manifest_sha256']):
            raise ValueError('Batch source changed')
    if (len(set(manifest['months'])) != len(manifest['months'])
            or sum(item['raw_rows'] for item in manifest['versions']) != manifest['raw_rows']):
        raise ValueError('Batch months or accounting mismatch')
    return manifest


def _sources(store, versions):
    if not versions or len(versions) != len(set(versions)):
        raise ValueError('Supply distinct source versions')
    records = [snapshots.verify_snapshot(store, version) for version in versions]
    records.sort(key=lambda item: item[0]['month'])
    months = [manifest['month'] for manifest, _ in records]
    if len(months) != len(set(months)):
        raise ValueError('Exactly one version per contract month is required')
    rows, bindings = [], []
    for manifest, source_rows in records:
        if any(set(row) & (META | DERIVED) for row in source_rows):
            raise ValueError('Unexpected source fields collide with dataset metadata')
        bindings.append({'month': manifest['month'], 'snapshot_id': manifest['snapshot_id'],
                         'manifest_sha256': digest(snapshots._folder(store, manifest['snapshot_id']) / 'manifest.json'),
                         'raw_rows': len(source_rows), 'available_from_date': manifest['available_from_date']})
        rows.extend({**row, 'source_month': manifest['month'], 'snapshot_id': manifest['snapshot_id'],
                     'collected_at': manifest['collection_completed_at']} for row in source_rows)
    return bindings, rows


def _csv_bytes(rows):
    fields = sorted(set().union(*(row.keys() for row in rows)))
    stream = io.StringIO(newline='')
    writer = csv.DictWriter(stream, fieldnames=fields)
    writer.writeheader(); writer.writerows(rows)
    return stream.getvalue().encode('utf-8-sig')


def _read_csv(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def _verify_rows(folder, expected):
    raw = _read_csv(folder / 'raw.csv')
    if not expected or len(raw) != len(expected):
        raise ValueError('No usable raw source rows or row count mismatch')
    fields = set().union(*(row.keys() for row in expected))
    if any(row != {name: source.get(name, '') for name in fields} for row, source in zip(raw, expected)):
        raise ValueError('Raw CSV differs from pinned sources')
    signatures = [json.dumps(row, sort_keys=True) for row in raw]
    counts = Counter(signatures)
    wanted_clean, wanted_cancelled = [], []
    for index, row in enumerate(raw):
        target = wanted_cancelled if row.get('cdealType', '').strip() or row.get('cdealDay', '').strip() else wanted_clean
        target.append((index + 2, int(counts[signatures[index]] > 1), row))
    clean = _read_csv(folder / DATA_FILES[1]); cancelled = _read_csv(folder / DATA_FILES[2])
    for actual, wanted, is_clean in [(clean, wanted_clean, True), (cancelled, wanted_cancelled, False)]:
        if len(actual) != len(wanted):
            raise ValueError('Clean/cancelled accounting differs from source')
        for row, (source_line, duplicate, source) in zip(actual, wanted):
            if (int(row['source_csv_row']) != source_line
                    or int(row['identical_raw_row_flag']) != duplicate
                    or any(row[key] != value for key, value in source.items() if key != 'floor' or not is_clean)
                    or is_clean and Decimal(row['floor']) != Decimal(source['floor'])):
                raise ValueError('Transformed row lost source lineage or duplicate flag')
    for row, (_, _, source) in zip(clean, wanted_clean):
        contract = date(int(source['dealYear']), int(source['dealMonth']), int(source['dealDay']))
        values = [(row['area'], source['excluUseAr']), (row['floor'], source['floor']),
                  (row['built_year'], source['buildYear']),
                  (row['price_manwon'], source['dealAmount'].replace(',', '').strip())]
        if (row['contract_date'] != contract.isoformat() or source['sggCd'] != snapshots.REGION
                or contract.strftime('%Y%m') != source['source_month']
                or any(not Decimal(a).is_finite() or Decimal(a) != Decimal(b) for a, b in values)
                or Decimal(row['area']) <= 0 or Decimal(row['price_manwon']) <= 0
                or not 0 < Decimal(row['built_year']) <= contract.year
                or Decimal(row['built_year']) % 1 or Decimal(row['floor']) % 1):
            raise ValueError('Invalid prepared numeric value or date')
    summary = json.loads((folder / DATA_FILES[3]).read_text())
    expected_summary = {'raw_rows': len(raw), 'cancelled_rows': len(cancelled), 'clean_rows': len(clean),
                        'flagged_identical_clean_rows': sum(item[1] for item in wanted_clean),
                        'duplicates_deleted': False, 'region_code': snapshots.REGION}
    if summary != expected_summary:
        raise ValueError('Preprocessing summary mismatch')
    return summary


def prepare_dataset(store, datasets, versions=None, receipt_id=None):
    """Prepare immediately; as-of use additionally requires a valid selection receipt."""
    if bool(versions) == bool(receipt_id):
        raise ValueError('Choose explicit versions or a selection receipt')
    receipt_binding = None
    if receipt_id:
        receipt, _ = snapshots.load_selection(store, receipt_id)
        versions = [item['snapshot_id'] for item in receipt['selected']]
        receipt_binding = {'receipt_id': receipt_id, 'as_of': receipt['requested_as_of_date'],
                           'receipt_sha256': digest(Path(store) / 'selection_receipts' / (receipt_id + '.json'))}
    bindings, rows = _sources(store, versions)
    if not rows:
        raise ValueError('No raw rows available for preprocessing')
    datasets = Path(datasets)
    if datasets.is_symlink():
        raise ValueError('Linked dataset root')
    dataset_id = uuid.uuid4().hex
    folder = datasets / dataset_id
    folder.mkdir(parents=True, exist_ok=False)
    try:
        snapshots._write_new(folder / 'raw.csv', _csv_bytes(rows))
        with redirect_stdout(io.StringIO()):
            preprocess(folder / 'raw.csv', folder / 'data')
        summary = _verify_rows(folder, rows)
        manifest = {'dataset_id': dataset_id, 'schema_version': 1, 'sources': bindings,
                    'selection': receipt_binding, 'prepared_at': snapshots.now_seoul().isoformat(),
                    'usage': 'selection_bound_prepared_data' if receipt_binding else 'preparation_only_unselected',
                    'available_from_date': max(item['available_from_date'] for item in bindings),
                    'accounting': summary, 'model_fitted': False, 'model_activated': False,
                    'first_publication_times_proven': False,
                    'files_sha256': {name: digest(folder / name) for name in DATA_FILES},
                    'implementation_sha256': {name: digest(ROOT / name) for name in IMPLEMENTATION}}
        # Recheck immutable sources and the receipt after preprocessing.
        if _sources(store, versions)[0] != bindings:
            raise ValueError('Source changed during dataset preparation')
        if receipt_id:
            snapshots.load_selection(store, receipt_id)
            if digest(Path(store) / 'selection_receipts' / (receipt_id + '.json')) != receipt_binding['receipt_sha256']:
                raise ValueError('Selection changed during preparation')
        snapshots._write_new(folder / 'manifest.json', snapshots._json_bytes(manifest))
        snapshots._write_new(folder / 'COMMITTED.json', snapshots._json_bytes({
            'dataset_id': dataset_id, 'manifest_sha256': digest(folder / 'manifest.json')}))
        return manifest
    except Exception:
        snapshots._write_new(folder / 'FAILED.json', snapshots._json_bytes({'state': 'not_usable'}))
        raise RuntimeError('Dataset preparation failed; no committed dataset or model activation') from None


def verify_dataset(store, datasets, dataset_id, require_selection=False):
    if not re.fullmatch(r'[0-9a-f]{32}', dataset_id):
        raise ValueError('Invalid dataset ID')
    folder = Path(datasets) / dataset_id
    if folder.is_symlink() or Path(datasets).is_symlink() or (folder / 'data').is_symlink():
        raise ValueError('Linked prepared dataset')
    manifest = json.loads(snapshots._read(folder, 'manifest.json'))
    marker = json.loads(snapshots._read(folder, 'COMMITTED.json'))
    if (marker != {'dataset_id': dataset_id, 'manifest_sha256': digest(folder / 'manifest.json')}
            or manifest['dataset_id'] != dataset_id or manifest['schema_version'] != 1
            or manifest['model_fitted'] is not False or manifest['model_activated'] is not False
            or manifest['first_publication_times_proven'] is not False
            or snapshots._stamp(manifest['prepared_at']) > snapshots.now_seoul()
            or set(manifest['files_sha256']) != set(DATA_FILES)
            or manifest['implementation_sha256'] != {name: digest(ROOT / name) for name in IMPLEMENTATION}):
        raise ValueError('Prepared dataset binding or implementation mismatch')
    for name in DATA_FILES:
        if hashlib.sha256(snapshots._read(folder, name)).hexdigest() != manifest['files_sha256'][name]:
            raise ValueError('Prepared file changed')
    expected_files = set(DATA_FILES) | {'manifest.json', 'COMMITTED.json'}
    if {str(path.relative_to(folder)) for path in folder.rglob('*') if path.is_file()} != expected_files:
        raise ValueError('Unexpected file in prepared dataset')
    bindings, rows = _sources(store, [item['snapshot_id'] for item in manifest['sources']])
    if (bindings != manifest['sources'] or manifest['accounting'] != _verify_rows(folder, rows)
            or manifest['available_from_date'] != max(item['available_from_date'] for item in bindings)):
        raise ValueError('Prepared accounting or source mismatch')
    selection = manifest['selection']
    if selection:
        receipt, _ = snapshots.load_selection(store, selection['receipt_id'])
        if (digest(Path(store) / 'selection_receipts' / (selection['receipt_id'] + '.json')) != selection['receipt_sha256']
                or receipt['requested_as_of_date'] != selection['as_of']
                or receipt['selected'] != bindings or manifest['usage'] != 'selection_bound_prepared_data'):
            raise ValueError('Prepared selection binding mismatch')
    elif require_selection or manifest['usage'] != 'preparation_only_unselected':
        raise ValueError('An unselected preparation cannot be used as an as-of dataset')
    return manifest
