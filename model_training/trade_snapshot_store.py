"""Local, prospective MOLIT snapshot versions; no model activation or backdating."""
from collections import Counter
from datetime import date, datetime, timedelta
import calendar
import hashlib
import json
import math
from pathlib import Path
import re
import uuid
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

import requests

SOURCE = 'https://apis.data.go.kr/1613000/RTMSDataSvcAptTradeDev/getRTMSDataSvcAptTradeDev'
REGION = '43113'
POLICY = 'observed-complete-snapshot-next-local-day-v1'
PAGE_SIZE = 1000
MAX_ROWS = 100000
RESERVED_MONTH = '202610'
SEOUL = ZoneInfo('Asia/Seoul')


def now_seoul():
    return datetime.now(SEOUL)


def _stamp(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None or stamp.utcoffset() != timedelta(hours=9):
        raise ValueError('A timezone-aware Seoul timestamp is required')
    return stamp


def _month_end(month):
    if not isinstance(month, str) or not re.fullmatch(r'[0-9]{6}', month):
        raise ValueError('Use YYYYMM')
    year, number = int(month[:4]), int(month[4:])
    return date(year, number, calendar.monthrange(year, number)[1])


def preflight_month(month):
    last = _month_end(month)
    if month == RESERVED_MONTH:
        raise ValueError('October targets must use the frozen final-evaluation tool')
    if now_seoul().date() < last + timedelta(days=30):
        raise ValueError('Contract month has not reached the assumed month-end +30-day buffer')


def _json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2,
                       allow_nan=False) + '\n').encode('utf-8')


def _digest(content):
    return hashlib.sha256(content).hexdigest()


def _write_new(path, content):
    # A hard link publishes the complete file atomically, refusing overwrite.
    import os
    path = Path(path)
    temporary = path.with_name('.' + uuid.uuid4().hex + '.tmp')
    try:
        with temporary.open('xb') as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _read(folder, name):
    path = Path(folder) / name
    if path.is_symlink() or not path.is_file():
        raise ValueError('Snapshot file missing or linked')
    return path.read_bytes()


def _folder(store, version):
    if not re.fullmatch(r'[0-9a-f]{32}', version):
        raise ValueError('Invalid snapshot version')
    store = Path(store)
    folder = store / 'versions' / version
    if store.is_symlink() or (store / 'versions').is_symlink() or folder.is_symlink():
        raise ValueError('Snapshot folder must not be linked')
    return folder


def _parse_page(content, month, page):
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        raise ValueError('Malformed XML response') from None
    if root.findtext('.//resultCode') not in ('000', '00', '0'):
        raise ValueError('Unsuccessful API result')
    total_text = root.findtext('.//totalCount', '')
    if not re.fullmatch(r'[0-9]+', total_text):
        raise ValueError('Invalid API total')
    total = int(total_text)
    if total > MAX_ROWS or root.findtext('.//pageNo') != str(page) or root.findtext('.//numOfRows') != str(PAGE_SIZE):
        raise ValueError('API scope, page or size mismatch')
    rows = []
    for item in root.findall('.//items/item'):
        row = {child.tag: (child.text or '').strip() for child in item}
        if len(row) != len(item):
            raise ValueError('Duplicate field in API row')
        contract = date(int(row['dealYear']), int(row['dealMonth']), int(row['dealDay']))
        if contract.strftime('%Y%m') != month or row['sggCd'] != REGION:
            raise ValueError('Trade month or region mismatch')
        rows.append(row)
    expected = min(PAGE_SIZE, max(0, total - PAGE_SIZE * (page - 1)))
    if len(rows) != expected:
        raise ValueError('Incomplete or unexpected page rows')
    return total, rows


def _counter(rows):
    return Counter(json.dumps(row, ensure_ascii=False, sort_keys=True,
                              separators=(',', ':')) for row in rows)


def collect_month(store, month, key):
    """Issue fresh requests, and commit only a complete validated monthly version.

    The local clock records observation, not the authority's first publication.
    Do not pass historical retrieval dates or replay XML through this function.
    """
    preflight_month(month)  # Before key use, directory creation or HTTP.
    if not key or not key.strip():
        raise ValueError('Missing API key')
    secret = requests.utils.unquote(key.strip())
    version = uuid.uuid4().hex
    folder = _folder(store, version)
    folder.mkdir(parents=True, exist_ok=False)
    started = now_seoul()
    _write_new(folder / 'attempt.json', _json_bytes({
        'snapshot_id': version, 'month': month, 'started_at': started.isoformat(),
        'source_url': SOURCE, 'region_code': REGION,
    }))
    pages, seen, total, page = [], set(), None, 1
    previous_end = started
    session = requests.Session()
    try:
        while True:
            request_started = now_seoul()
            response = session.get(SOURCE, params={
                'serviceKey': secret, 'LAWD_CD': REGION, 'DEAL_YMD': month,
                'pageNo': page, 'numOfRows': PAGE_SIZE,
            }, timeout=30)
            received = now_seoul()
            if response.status_code != 200:
                raise ValueError('API HTTP request unsuccessful')
            content = response.content
            if any(value.encode() in content for value in {key, key.strip(), secret}):
                raise ValueError('Response echoed a credential; not stored')
            current_total, rows = _parse_page(content, month, page)
            signature = _digest(_json_bytes(rows))
            if (total is not None and total != current_total
                    or rows and signature in seen
                    or not previous_end <= request_started <= received):
                raise ValueError('Unstable pagination or local clock')
            total = current_total
            seen.add(signature)
            name = f'page{page:04d}.xml'
            _write_new(folder / name, content)
            pages.append({'file': name, 'page': page, 'rows': len(rows),
                          'request_started_at': request_started.isoformat(),
                          'received_at': received.isoformat(),
                          'sha256': _digest(content)})
            previous_end = received
            if page >= max(1, math.ceil(total / PAGE_SIZE)):
                break
            page += 1
        completed = now_seoul()
        if completed < previous_end:
            raise ValueError('Local clock moved backwards')
        manifest = {
            'schema_version': 1, 'snapshot_id': version, 'source_url': SOURCE,
            'region_code': REGION, 'month': month, 'page_size': PAGE_SIZE,
            'raw_rows': total, 'pages': pages, 'collection_started_at': started.isoformat(),
            'collection_completed_at': completed.isoformat(),
            'available_from_date': (completed.date() + timedelta(days=1)).isoformat(),
            'availability_policy': POLICY, 'record_kind': 'prospective_local_request_log',
            'first_publication_time_proven': False, 'reporting_complete_proven': False,
            'cross_page_atomic_source_version_proven': False,
            'automatic_model_activation': False,
            'attempt_sha256': _digest(_read(folder, 'attempt.json')),
        }
        # Validate contents before making this version eligible for selection.
        _verify_contents(folder, manifest)
        # Validation itself may cross midnight. Availability follows the day
        # validation finished, not merely the last HTTP response's day.
        validated = now_seoul()
        if validated < completed:
            raise ValueError('Local clock moved backwards during validation')
        manifest['collection_completed_at'] = validated.isoformat()
        manifest['available_from_date'] = (validated.date() + timedelta(days=1)).isoformat()
        _write_new(folder / 'manifest.json', _json_bytes(manifest))
        _write_new(folder / 'COMMITTED.json', _json_bytes({
            'snapshot_id': version, 'manifest_sha256': _digest(_read(folder, 'manifest.json')),
        }))
        return {'snapshot_id': version, 'month': month, 'raw_rows': total,
                'available_from_date': manifest['available_from_date'],
                'automatic_model_activation': False}
    except Exception:
        # No exception text, URL parameters, source rows or credentials persisted.
        _write_new(folder / 'FAILED.json', _json_bytes({'state': 'not_selectable'}))
        raise RuntimeError('Snapshot collection failed; uncommitted attempt retained locally') from None
    finally:
        session.close()


def _validate_metadata(manifest):
    month = manifest['month']
    preflight_last = _month_end(month) + timedelta(days=30)
    started = _stamp(manifest['collection_started_at'])
    completed = _stamp(manifest['collection_completed_at'])
    if (manifest['schema_version'] != 1 or manifest['source_url'] != SOURCE
            or manifest['region_code'] != REGION or month == RESERVED_MONTH
            or manifest['availability_policy'] != POLICY or manifest['page_size'] != PAGE_SIZE
            or manifest['record_kind'] != 'prospective_local_request_log'
            or manifest['first_publication_time_proven'] is not False
            or manifest['reporting_complete_proven'] is not False
            or manifest['cross_page_atomic_source_version_proven'] is not False
            or manifest['automatic_model_activation'] is not False
            or started.date() < preflight_last or completed < started
            or completed > now_seoul()
            or manifest['available_from_date'] != (completed.date() + timedelta(days=1)).isoformat()):
        raise ValueError('Invalid snapshot policy, clock or evidence claims')
    total = manifest['raw_rows']
    if type(total) is not int or not 0 <= total <= MAX_ROWS:
        raise ValueError('Invalid manifest row count')
    pages = manifest['pages']
    if len(pages) != max(1, math.ceil(total / PAGE_SIZE)):
        raise ValueError('Missing or surplus pages')
    return started, completed, total, pages


def _verify_contents(folder, manifest):
    started, completed, total, pages = _validate_metadata(manifest)
    attempt_bytes = _read(folder, 'attempt.json')
    attempt = json.loads(attempt_bytes)
    if (_digest(attempt_bytes) != manifest['attempt_sha256'] or attempt != {
            'snapshot_id': manifest['snapshot_id'], 'month': manifest['month'],
            'started_at': manifest['collection_started_at'], 'source_url': SOURCE,
            'region_code': REGION}):
        raise ValueError('Attempt record differs from committed collection')
    rows, seen, previous_end = [], set(), started
    for index, entry in enumerate(pages, 1):
        if entry['file'] != f'page{index:04d}.xml' or entry['page'] != index:
            raise ValueError('Noncontiguous page sequence')
        content = _read(folder, entry['file'])
        request_started, received = _stamp(entry['request_started_at']), _stamp(entry['received_at'])
        actual_total, items = _parse_page(content, manifest['month'], index)
        signature = _digest(_json_bytes(items))
        if (_digest(content) != entry['sha256'] or actual_total != total
                or len(items) != entry['rows'] or items and signature in seen
                or not previous_end <= request_started <= received <= completed):
            raise ValueError('Source hash, row count, page or timestamp mismatch')
        seen.add(signature)
        rows.extend(items)
        previous_end = received
    expected = {item['file'] for item in pages} | {'attempt.json', 'manifest.json', 'COMMITTED.json'}
    if set(path.name for path in folder.iterdir()) - expected:
        raise ValueError('Unexpected file in snapshot')
    return rows


def _load_manifest(store, version):
    folder = _folder(store, version)
    marker = json.loads(_read(folder, 'COMMITTED.json'))
    content = _read(folder, 'manifest.json')
    manifest = json.loads(content)
    if (marker != {'snapshot_id': version, 'manifest_sha256': _digest(content)}
            or manifest['snapshot_id'] != version):
        raise ValueError('Snapshot version or manifest hash mismatch')
    _validate_metadata(manifest)
    return manifest


def verify_snapshot(store, version):
    manifest = _load_manifest(store, version)
    rows = _verify_contents(_folder(store, version), manifest)
    return manifest, rows


def select_versions(store, as_of, months):
    """Select one whole version per month, with an immutable local usage receipt."""
    query = date.fromisoformat(as_of)
    if query.isoformat() != as_of or query > now_seoul().date():
        raise ValueError('Use a canonical date no later than today')
    if not months or len(months) != len(set(months)):
        raise ValueError('Supply distinct requested months')
    for month in months:
        _month_end(month)
        if month == RESERVED_MONTH:
            raise ValueError('October targets remain reserved')
    chosen = {}
    versions_dir = Path(store) / 'versions'
    if versions_dir.is_symlink():
        raise ValueError('Snapshot versions directory must not be linked')
    for folder in sorted(versions_dir.iterdir()) if versions_dir.exists() else []:
        if folder.is_symlink():
            raise ValueError('Linked snapshot folder')
        if not (folder / 'COMMITTED.json').exists():
            continue  # In-progress and failed attempts are never eligible.
        manifest = _load_manifest(store, folder.name)
        month = manifest['month']
        if month not in months or manifest['available_from_date'] > as_of:
            continue
        verify_snapshot(store, folder.name)
        old = chosen.get(month)
        if old and _stamp(manifest['collection_completed_at']) == _stamp(old['collection_completed_at']):
            raise ValueError('Ambiguous versions with identical completion times')
        if old is None or _stamp(manifest['collection_completed_at']) > _stamp(old['collection_completed_at']):
            chosen[month] = manifest
    if set(chosen) != set(months):
        raise ValueError('At least one requested month has no available complete snapshot')
    selected = [{'month': month, 'snapshot_id': chosen[month]['snapshot_id'],
                 'manifest_sha256': _digest(_read(_folder(store, chosen[month]['snapshot_id']), 'manifest.json')),
                 'available_from_date': chosen[month]['available_from_date'],
                 'raw_rows': chosen[month]['raw_rows']} for month in sorted(months)]
    receipt = {'receipt_id': uuid.uuid4().hex, 'requested_as_of_date': as_of,
               'recorded_at': now_seoul().isoformat(), 'availability_policy': POLICY,
               'whole_month_version_replacement': True, 'selected': selected,
               'model_prediction_performed': False, 'first_publication_time_proven': False}
    folder = Path(store) / 'selection_receipts'
    if Path(store).is_symlink() or folder.is_symlink():
        raise ValueError('Receipt folder must not be linked')
    folder.mkdir(parents=True, exist_ok=True)
    _write_new(folder / (receipt['receipt_id'] + '.json'), _json_bytes(receipt))
    return receipt


def compare_versions(store, before, after):
    left, left_rows = verify_snapshot(store, before)
    right, right_rows = verify_snapshot(store, after)
    if left['month'] != right['month'] or _stamp(left['collection_completed_at']) >= _stamp(right['collection_completed_at']):
        raise ValueError('Compare chronological versions of the same month')
    old, new = _counter(left_rows), _counter(right_rows)
    return {'month': left['month'], 'before': before, 'after': after,
            'before_raw_rows': len(left_rows), 'after_raw_rows': len(right_rows),
            'added_row_occurrences': sum((new - old).values()),
            'removed_row_occurrences': sum((old - new).values()),
            'identical_row_occurrences_retained': sum((old & new).values()),
            'duplicate_rows_deleted': False, 'corrections_linked_to_individual_transactions': False}


def load_selection(store, receipt_id):
    """Reopen exactly the pinned versions, never silently substitute newer data.

    This supplies source rows for a future consumer, not a prediction or an
    assertion that an existing model has consumed the receipt.
    """
    if not re.fullmatch(r'[0-9a-f]{32}', receipt_id):
        raise ValueError('Invalid selection receipt')
    folder = Path(store) / 'selection_receipts'
    if Path(store).is_symlink() or folder.is_symlink():
        raise ValueError('Linked receipt store')
    receipt = json.loads(_read(folder, receipt_id + '.json'))
    requested = date.fromisoformat(receipt['requested_as_of_date'])
    recorded = _stamp(receipt['recorded_at'])
    if (receipt['receipt_id'] != receipt_id or receipt['availability_policy'] != POLICY
            or receipt['whole_month_version_replacement'] is not True
            or receipt['model_prediction_performed'] is not False
            or receipt['first_publication_time_proven'] is not False
            or requested > recorded.date() or recorded > now_seoul()
            or not receipt['selected']):
        raise ValueError('Invalid receipt policy or time')
    data = {}
    for entry in receipt['selected']:
        manifest = _load_manifest(store, entry['snapshot_id'])
        if (entry['month'] in data or manifest['month'] != entry['month']
                or manifest['available_from_date'] > requested.isoformat()
                or entry['available_from_date'] != manifest['available_from_date']
                or entry['raw_rows'] != manifest['raw_rows']
                or entry['manifest_sha256'] != _digest(_read(_folder(store, entry['snapshot_id']), 'manifest.json'))):
            raise ValueError('Receipt source binding or availability mismatch')
        _, data[entry['month']] = verify_snapshot(store, entry['snapshot_id'])
    return receipt, data
