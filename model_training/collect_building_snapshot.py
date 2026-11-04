"""Collect parcel-scoped building registers; keep credentials out of files/logs.

python3 model_training/collect_building_snapshot.py
Uses MOLIT_SERVICE_KEY or a hidden prompt. No matching/training is performed.
"""
import argparse
import csv
from datetime import datetime
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
BASE_URL = 'https://apis.data.go.kr/1613000/BldRgstHubService'
OPERATIONS = ('getBrTitleInfo', 'getBrRecapTitleInfo', 'getBrBasisOulnInfo')
PARAMS = ('sigunguCd', 'bjdongCd', 'platGbCd', 'bun', 'ji')


def parse_page(text):
    """HTTP 200 alone is never sufficient: validate body and pagination."""
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        try:
            root = ET.fromstring(text)
        except ET.ParseError:
            raise ValueError('Invalid JSON/XML response') from None
        code = root.findtext('.//resultCode') or root.findtext('.//returnReasonCode')
        if code not in ('00', '0'):
            raise ValueError('API error code: ' + str(code or 'missing'))
        body = {'totalCount': root.findtext('.//totalCount'),
                'pageNo': root.findtext('.//pageNo'),
                'numOfRows': root.findtext('.//numOfRows')}
        items = [{child.tag: (child.text or '').strip() for child in item}
                 for item in root.findall('.//items/item')]
    else:
        if not isinstance(payload, dict):
            raise ValueError('Unexpected JSON root')
        response = payload.get('response', {})
        if not isinstance(response, dict):
            raise ValueError('Unexpected response wrapper')
        header = response.get('header', {})
        if str(header.get('resultCode')) not in ('00', '0'):
            raise ValueError('API error code: ' + str(header.get('resultCode', 'missing')))
        body = response.get('body', {})
        container = body.get('items')
        if not container:
            items = []
        elif isinstance(container, dict):
            items = container.get('item') or []
        else:
            raise ValueError('Unexpected items wrapper')
        if isinstance(items, dict):
            items = [items]
    if not isinstance(items, list) or any(not isinstance(row, dict) for row in items):
        raise ValueError('Unexpected item records')
    if not re.fullmatch(r'\d+', str(body.get('totalCount', ''))):
        raise ValueError('Missing/invalid totalCount')
    total = int(body['totalCount'])
    if len(items) > total or (total == 0 and items):
        raise ValueError('Count disagrees with items')
    return body, items


def validate_identity(rows, params):
    for row in rows:
        for field in PARAMS:
            value = str(row.get(field, '')).strip()
            if not value or not value.isdigit() or int(value) != int(params[field]):
                raise ValueError('Returned parcel differs from request: ' + field)
        if not str(row.get('mgmBldrgstPk', '')).strip():
            raise ValueError('Building register primary key missing')


def request(operation, params, key, context):
    query = urllib.parse.urlencode({**params, 'serviceKey': urllib.parse.unquote(key)})
    try:
        req = urllib.request.Request(BASE_URL + '/' + operation + '?' + query,
                                     headers={'User-Agent': 'EconMetrics research/1.0'})
        with urllib.request.urlopen(req, context=context, timeout=25) as response:
            text = response.read().decode('utf-8-sig')
    except urllib.error.HTTPError as error:
        raise RuntimeError('HTTP ' + str(error.code)) from None
    except urllib.error.URLError as error:
        raise RuntimeError('Network error: ' + type(error.reason).__name__) from None
    for secret in {key, urllib.parse.unquote(key), urllib.parse.quote(key, safe='')}:
        if secret:
            text = text.replace(secret, '[REDACTED]')
    body, items = parse_page(text)
    return text, body, items


def collect_parcel(target, operation, output, fetch, interval=0.5):
    params = {field: target[field] for field in PARAMS}
    folder = output / 'responses' / target['id'] / operation
    folder.mkdir(parents=True, exist_ok=True)
    rows, files, expected, page = [], [], None, 1
    while True:
        path = folder / f'page{page}.json'
        body, items, text = None, None, None
        if path.exists():
            try:
                text = path.read_text()
                body, items = parse_page(text)
                validate_identity(items, params)
                if int(body.get('pageNo', 0)) != page or int(body.get('numOfRows', 0)) != 100:
                    raise ValueError('Cached page mismatch')
            except (ValueError, TypeError):
                body = None
        if body is None:
            text, body, items = fetch(operation, {**params, 'numOfRows': 100, 'pageNo': page, '_type': 'json'})
            validate_identity(items, params)
            if int(body.get('pageNo', 0)) != page or int(body.get('numOfRows', 0)) != 100:
                raise ValueError('Returned pagination differs from request')
            path.write_text(text)
            time.sleep(interval)
        total = int(body['totalCount'])
        if expected is not None and total != expected:
            raise ValueError('totalCount changed across pages')
        expected = total
        rows.extend(items)
        files.append({'path': str(path.relative_to(output)),
                      'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})
        if len(rows) == expected:
            break
        if not items or len(rows) > expected:
            raise ValueError('Incomplete/inconsistent pagination')
        page += 1
    keys = [str(row['mgmBldrgstPk']) for row in rows]
    if len(keys) != len(set(keys)):
        raise ValueError('Duplicate building register keys across pages')
    return rows, files


def collect(targets_path, output, key, operations=OPERATIONS, interval=0.5, retries=1):
    document = json.loads(targets_path.read_text())
    targets = document['targets']
    identifiers = [target['id'] for target in targets]
    if not targets or len(identifiers) != len(set(identifiers)):
        raise ValueError('Empty/duplicate targets')
    for target in targets:
        if not re.fullmatch('[a-z0-9_]+', target['id']):
            raise ValueError('Invalid target ID')
        for field, size in [('sigunguCd', 5), ('bjdongCd', 5), ('bun', 4), ('ji', 4), ('platGbCd', 1)]:
            if not re.fullmatch(r'\d{' + str(size) + '}', target[field]):
                raise ValueError('Invalid parcel parameter: ' + field)
        if target['platGbCd'] not in ('0', '1', '2'):
            raise ValueError('Invalid parcel type')
    if not key or set(operations) - set(OPERATIONS):
        raise ValueError('Key or supported operations missing')
    context = ssl.create_default_context(cafile='/etc/ssl/cert.pem' if Path('/etc/ssl/cert.pem').exists() else None)
    def fetch(operation, params):
        for attempt in range(retries + 1):
            try:
                return request(operation, params, key, context)
            except (RuntimeError, ValueError):
                if attempt == retries:
                    raise
                time.sleep(1 + attempt)
    output.mkdir(parents=True, exist_ok=True)
    results, records = [], []
    for target in targets:
        for operation in operations:
            record = {'target_id': target['id'], 'name': target['name'], 'operation': operation,
                      'query': {field: target[field] for field in PARAMS}}
            try:
                rows, files = collect_parcel(target, operation, output, fetch, interval)
                record.update(status='complete_nonempty' if rows else 'complete_empty', rows=len(rows), files=files)
                records.extend({'query_target': target['id'], 'query_operation': operation, **row} for row in rows)
            except (ValueError, RuntimeError, OSError, TypeError) as error:
                # Never retain a credential-bearing network exception or URL.
                message = str(error)
                for secret in {key, urllib.parse.unquote(key), urllib.parse.quote(key, safe='')}:
                    if secret:
                        message = message.replace(secret, '[REDACTED]')
                record.update(status='failed', rows=None, error=message)
            results.append(record)
            print(target['id'], operation, record['status'], record.get('rows'), flush=True)
    manifest = {'retrieved_at': datetime.now(ZoneInfo('Asia/Seoul')).isoformat(),
                'endpoint': BASE_URL, 'targets_sha256': hashlib.sha256(targets_path.read_bytes()).hexdigest(),
                'target_parcels': len(targets), 'requested_operations': list(operations),
                'complete_requests': sum(r['status'].startswith('complete_') for r in results),
                'failed_requests': sum(r['status'] == 'failed' for r in results),
                'complete': all(r['status'].startswith('complete_') for r in results),
                'empty_is_not_absence_proof': True, 'key_persisted': False, 'results': results}
    name = 'registers.csv' if manifest['complete'] else 'registers_partial.csv'
    manifest['csv_file'] = name
    (output / 'collection_manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
    fields = ['query_target', 'query_operation'] + sorted(set().union(*(row.keys() for row in records)) - {'query_target', 'query_operation'})
    # A partial collection is explicitly named partial rather than complete.
    with (output / name).open('w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(records)
    print('Saved collection manifest; complete=' + str(manifest['complete']), flush=True)
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--targets', type=Path, default=ROOT / 'data/reviews/building_review_targets_20261027.json')
    parser.add_argument('--output', type=Path, default=ROOT / 'data/external/building_review_20261027')
    parser.add_argument('--interval', type=float, default=0.5)
    parser.add_argument('--retries', type=int, default=1)
    parser.add_argument('--operations', nargs='+', choices=OPERATIONS, default=list(OPERATIONS),
                        help='Choose register types; title and recap suffice for parcel/building comparison')
    args = parser.parse_args()
    if args.interval < 0 or args.retries < 0:
        parser.error('interval and retries must be nonnegative')
    key = os.environ.get('MOLIT_SERVICE_KEY') or getpass.getpass('Public data API key (hidden): ')
    try:
        result = collect(args.targets, args.output, key, operations=tuple(args.operations),
                         interval=args.interval, retries=args.retries)
    except (ValueError, OSError) as error:
        parser.exit(1, type(error).__name__ + ': invalid collection configuration\n')
    key = None
    if not result['complete']:
        raise SystemExit(1)
