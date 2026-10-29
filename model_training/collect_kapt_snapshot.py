"""Download a resumable K-APT basic-information snapshot. Never stores the API key.

python3 model_training/collect_kapt_snapshot.py --date 20261026
Prompts for a hidden key, or reads MOLIT_SERVICE_KEY from the environment.
"""
import argparse
from datetime import datetime
import getpass
import json
import os
from pathlib import Path
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
OPERATIONS = {
    'list': ('AptListService4', 'getSigunguAptList4'),
    'basis': ('AptBasisInfoServiceV5', 'getAphusBassInfoV5'),
}
PUBLIC_OMITTED_FIELDS = ('kaptTel', 'kaptFax', 'kaptUrl')


def public_basis_response(text):
    """Keep prediction/identity fields, omit unnecessary management contacts."""
    payload = json.loads(text)
    item = payload.get('response', {}).get('body', {}).get('item')
    if isinstance(item, dict):
        for field in PUBLIC_OMITTED_FIELDS:
            item.pop(field, None)
    return json.dumps(payload, ensure_ascii=False, separators=(',', ':'))


def unpack(text):
    payload = json.loads(text)
    response = payload.get('response', {})
    header = response.get('header', {})
    if str(header.get('resultCode')) not in ('00', '0'):
        error = payload.get('OpenAPI_ServiceResponse', {}).get('cmmMsgHeader', header)
        raise ValueError('API error: ' + json.dumps(error, ensure_ascii=False))
    return response.get('body', {})


def request(kind, params, key, context):
    service, operation = OPERATIONS[kind]
    query = urllib.parse.urlencode({**params, 'serviceKey': urllib.parse.unquote(key)})
    url = f'https://apis.data.go.kr/1613000/{service}/{operation}?{query}'
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'EconMetrics research/1.0'})
        with urllib.request.urlopen(req, context=context, timeout=30) as response:
            text = response.read().decode('utf-8-sig')
        # Raw response files may not contain a key, even if a gateway echoes it.
        text = text.replace(key, '[REDACTED]').replace(urllib.parse.unquote(key), '[REDACTED]')
        if kind == 'basis':
            text = public_basis_response(text)
        return text, unpack(text)
    except urllib.error.HTTPError as error:
        raise RuntimeError(f'HTTP {error.code}') from None
    except urllib.error.URLError as error:
        # Avoid an exception message containing a complete credential-bearing URL.
        raise RuntimeError('Network connection failed: ' + type(error.reason).__name__) from None


def collect(date, region, interval, retries):
    if len(date) != 8 or not date.isdigit():
        raise ValueError('date must be YYYYMMDD')
    key = os.environ.get('MOLIT_SERVICE_KEY') or getpass.getpass('Public data API key (hidden): ')
    if not key:
        raise ValueError('No API key supplied')
    # macOS framework Python may lack a default CA bundle; use the system bundle.
    ca_file = '/etc/ssl/cert.pem' if Path('/etc/ssl/cert.pem').exists() else None
    context = ssl.create_default_context(cafile=ca_file)
    target = ROOT / 'data' / 'external' / ('kapt_' + date)
    (target / 'basis').mkdir(parents=True, exist_ok=True)
    records, page = [], 1
    while True:
        destination = target / f'list_page{page}.json'
        body = None
        if destination.exists():
            try:
                body = unpack(destination.read_text())
            except (ValueError, KeyError):
                pass
        if body is None:
            text, body = request('list', {'sigunguCode': region, 'numOfRows': 1000, 'pageNo': page}, key, context)
            destination.write_text(text, encoding='utf-8')
            time.sleep(interval)
        items = body.get('items') or []
        if not isinstance(items, list):
            raise ValueError('Unexpected list response structure')
        records.extend(items)
        if len(records) >= int(body['totalCount']):
            break
        if not items:
            raise ValueError('Pagination ended before totalCount')
        page += 1
    if len(records) != int(body['totalCount']) or len({r['kaptCode'] for r in records}) != len(records):
        raise ValueError('List completeness/uniqueness check failed')
    failures, successes, cached, consecutive_failures = [], 0, 0, 0
    for index, row in enumerate(records, start=1):
        code = row['kaptCode']
        destination = target / 'basis' / (code + '.json')
        if destination.exists():
            try:
                text = public_basis_response(destination.read_text())
                if unpack(text)['item']['kaptCode'] == code:
                    destination.write_text(text, encoding='utf-8')
                    successes += 1
                    cached += 1
                    continue
            except (ValueError, KeyError, TypeError):
                pass
        for attempt in range(retries + 1):
            try:
                text, body = request('basis', {'kaptCode': code}, key, context)
                if body.get('item', {}).get('kaptCode') != code:
                    raise ValueError('Missing item or mismatched code')
                destination.write_text(text, encoding='utf-8')
                successes += 1
                consecutive_failures = 0
                break
            except (ValueError, RuntimeError) as error:
                reason = str(error).replace(key, '[REDACTED]')
                if attempt == retries:
                    failures.append({'kaptCode': code, 'reason': reason})
                    consecutive_failures += 1
                else:
                    time.sleep(2 ** attempt)
            finally:
                time.sleep(interval)
        print(f'{index}/{len(records)} checked; {successes} valid; {len(failures)} failed', flush=True)
        if consecutive_failures >= 5:
            print('Repeated service errors; stopped. Successful downloads are preserved.', flush=True)
            break
    valid_files = 0
    for row in records:
        path = target / 'basis' / (row['kaptCode'] + '.json')
        try:
            if unpack(path.read_text())['item']['kaptCode'] == row['kaptCode']:
                valid_files += 1
        except (OSError, ValueError, KeyError, TypeError):
            pass
    manifest = {
        'retrieved_at': datetime.now().astimezone().isoformat(), 'region_code': region,
        'expected_complexes': len(records), 'valid_complexes': valid_files,
        'reused_valid_files': cached, 'request_failures': failures,
        'failed_or_unchecked': len(records) - valid_files,
        'key_persisted': False, 'operations': OPERATIONS,
        'public_omitted_fields': list(PUBLIC_OMITTED_FIELDS),
    }
    (target / 'collection_manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
    key = None
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--date', default=datetime.now().strftime('%Y%m%d'))
    parser.add_argument('--region', default='43113')
    parser.add_argument('--interval', type=float, default=0.5)
    parser.add_argument('--retries', type=int, default=2)
    args = parser.parse_args()
    if args.interval < 0 or args.retries < 0:
        parser.error('interval and retries must be nonnegative')
    collect(args.date, args.region, args.interval, args.retries)
