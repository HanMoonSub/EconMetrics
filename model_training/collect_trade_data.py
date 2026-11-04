"""Collect apartment trades from the API or replay previously saved XML pages."""
import argparse
from datetime import datetime
import getpass
import json
import os
from pathlib import Path
import re
import time
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
URL = 'https://apis.data.go.kr/1613000/RTMSDataSvcAptTradeDev/getRTMSDataSvcAptTradeDev'


class ApiAccessDenied(RuntimeError):
    """Stop the entire batch when the service rejects authentication/access."""


def parse_page(content):
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        raise ValueError('Invalid XML response') from None
    code = root.findtext('.//resultCode')
    if code not in ('000', '00', '0'):
        raise ValueError(f'API result code: {code or "missing"}')
    total = root.findtext('.//totalCount')
    if total is None or not total.isdigit():
        raise ValueError('Missing/invalid totalCount')
    rows = [{child.tag: (child.text or '').strip() for child in item}
            for item in root.findall('.//items/item')]
    return int(total), rows


def month_range(start, end):
    if not all(re.fullmatch(r'\d{6}', value) for value in (start, end)):
        raise ValueError('Months must use YYYYMM')
    first = datetime.strptime(start, '%Y%m')
    last = datetime.strptime(end, '%Y%m')
    if first > last:
        raise ValueError('Start month must not follow end month')
    return pd.period_range(first, last, freq='M').strftime('%Y%m').tolist()


def collect(start, end, output_dir, region='43113', xml_dir=None, key=None,
            collected_at=None, interval=0.3):
    months = month_range(start, end)
    output_dir = Path(output_dir)
    raw_dir = output_dir / 'raw_xml'
    raw_dir.mkdir(parents=True, exist_ok=True)
    if not xml_dir and not key:
        raise ValueError('An API key is required for online collection')
    # Unknown historical retrieval time stays blank when replaying stored XML.
    if collected_at is None:
        collected_at = '' if xml_dir else datetime.now(ZoneInfo('Asia/Seoul')).isoformat()
    all_rows, summary = [], []
    access_denied = False
    session = requests.Session()
    try:
        for month in months:
            month_rows, expected, page = [], None, 1
            try:
                while True:
                    if xml_dir:
                        content = (Path(xml_dir) / f'{month}_page{page}.xml').read_bytes()
                    else:
                        params = {'serviceKey': requests.utils.unquote(key), 'LAWD_CD': region,
                                  'DEAL_YMD': month, 'pageNo': page, 'numOfRows': 1000}
                        for attempt in range(3):
                            try:
                                response = session.get(URL, params=params, timeout=30)
                                if response.status_code in (401, 403):
                                    raise ApiAccessDenied(f'API access denied (HTTP {response.status_code})')
                                if response.status_code != 200:
                                    raise RuntimeError(f'HTTP {response.status_code}')
                                content = response.content
                                break
                            except ApiAccessDenied:
                                raise
                            except (requests.RequestException, RuntimeError):
                                if attempt == 2:
                                    raise RuntimeError('Request failed after 3 attempts') from None
                                time.sleep(2)
                        time.sleep(interval)
                    total, rows = parse_page(content)
                    if expected is None:
                        expected = total
                    elif total != expected:
                        raise ValueError('totalCount changed during pagination')
                    # Keep only validated XML, and never persist a key echoed by a server.
                    if key:
                        for secret in {key, requests.utils.unquote(key)}:
                            content = content.replace(secret.encode(), b'[REDACTED]')
                    (raw_dir / f'{month}_page{page}.xml').write_bytes(content)
                    month_rows.extend(rows)
                    if len(month_rows) >= expected:
                        break
                    if not rows:
                        raise ValueError('Pagination ended before totalCount')
                    page += 1
                if len(month_rows) != expected:
                    raise ValueError('Collected count differs from totalCount')
                for row in month_rows:
                    row.update(source_month=month, collected_at=collected_at)
                all_rows.extend(month_rows)
                summary.append({'month': month, 'api_total': expected,
                                'collected_count': len(month_rows), 'status': '성공', 'error': ''})
                print(f'{month}: {len(month_rows):,} rows', flush=True)
            except (OSError, ValueError, RuntimeError) as error:
                summary.append({'month': month, 'api_total': expected,
                                'collected_count': len(month_rows), 'status': '실패',
                                'error': str(error).replace(key, '[REDACTED]') if key else str(error)})
                if isinstance(error, ApiAccessDenied):
                    access_denied = True
                    break
    finally:
        session.close()
    success = all(row['status'] == '성공' for row in summary)
    filename = 'apt_trade_heungdeok_raw.csv' if success else 'apt_trade_heungdeok_partial.csv'
    data = pd.DataFrame(all_rows)
    # Preserve the source notebook's column order.
    if not data.empty:
        data = data.reindex(columns=sorted(set(data.columns) - {'source_month', 'collected_at'})
                            + ['source_month', 'collected_at'])
    data.to_csv(output_dir / filename, index=False, encoding='utf-8-sig')
    pd.DataFrame(summary).to_csv(output_dir / 'monthly_summary.csv', index=False, encoding='utf-8-sig')
    manifest = {'mode': 'stored_xml' if xml_dir else 'api', 'region_code': region,
                'start_month': start, 'end_month': end, 'complete': success,
                'rows': len(data), 'raw_csv': filename,
                'access_denied': access_denied,
                'attempted_months': len(summary), 'requested_months': len(months),
                'generated_at': datetime.now(ZoneInfo('Asia/Seoul')).isoformat()}
    (output_dir / 'collection_manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
    if not success:
        if access_denied:
            raise RuntimeError('API access denied; stopped without requesting further months. Check service approval and credentials.')
        raise RuntimeError(f'Incomplete collection; inspect {output_dir / "monthly_summary.csv"}')
    return output_dir / filename


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start', default='202509')
    parser.add_argument('--end', default='202608')
    parser.add_argument('--region', default='43113')
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'model_training/data/collections' / datetime.now(ZoneInfo('Asia/Seoul')).strftime('%Y%m%d_%H%M%S'))
    parser.add_argument('--xml-dir', type=Path, help='Replay existing XML without an API request')
    parser.add_argument('--collected-at', help='Known original retrieval time; optional for XML replay')
    args = parser.parse_args()
    key = None if args.xml_dir else (os.environ.get('MOLIT_SERVICE_KEY') or getpass.getpass('API key (hidden): ').strip())
    try:
        path = collect(args.start, args.end, args.output_dir, args.region, args.xml_dir, key, args.collected_at)
    except KeyboardInterrupt:
        parser.exit(130, 'Collection cancelled; no complete dataset was reported.\n')
    except (ValueError, RuntimeError) as error:
        parser.exit(1, str(error) + '\n')
    print(f'Saved: {path}')


if __name__ == '__main__':
    main()
