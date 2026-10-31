"""Verify a complete expanded public-trade snapshot and publish minimal columns.

Raw XML/CSV remains in the ignored collection folder. Existing trade snapshots
and serving models are never overwritten. No credentials or restricted inputs
are needed for this offline step.
"""
import argparse
from collections import Counter
from datetime import date
import hashlib
import json
from pathlib import Path

import pandas as pd

from collect_trade_data import month_range, parse_page
from compare_public_features import ROOT, read_rows, validate_trades
from preprocess_data import preprocess

PROTOCOL = 'model_training/history_experiment_protocol.json'
OUTPUT = 'data/processed/trades_expanded_20261031.csv'
REPORT = 'reports/history_expansion_20261031'
PUBLIC_COLUMNS = ['area', 'floor', 'built_year', 'price_manwon', 'contract_date',
                  'sggCd', 'umdCd', 'aptSeq', 'cdealType', 'cdealDay', 'source_month',
                  'collected_at', 'source_csv_row', 'identical_raw_row_flag']


def verify_collection(folder, protocol):
    folder = Path(folder)
    manifest = json.loads((folder / 'collection_manifest.json').read_text())
    if (manifest.get('complete') is not True or manifest.get('region_code') != protocol['region_code']
            or manifest.get('start_month') != protocol['collection_start_month']
            or manifest.get('end_month') != protocol['collection_end_month']
            or manifest.get('raw_csv') != 'apt_trade_heungdeok_raw.csv'):
        raise ValueError('A complete collection with the requested scope is required')
    months = month_range(protocol['collection_start_month'], protocol['collection_end_month'])
    summary = read_rows(folder / 'monthly_summary.csv')
    if [row['month'] for row in summary] != months or any(row['status'] != '성공' for row in summary):
        raise ValueError('Missing, duplicated or unsuccessful collection months')
    raw = read_rows(folder / manifest['raw_csv'])
    by_month = {month: [] for month in months}
    for row in raw:
        month = row['source_month']
        contract_month = f"{int(row['dealYear']):04d}{int(row['dealMonth']):02d}"
        if (month not in by_month or contract_month != month
                or row['sggCd'] != protocol['region_code'] or not row['collected_at']):
            raise ValueError('Trade scope/month/retrieval timestamp mismatch')
        by_month[month].append(row)
    page_hashes = {}
    for item in summary:
        month = item['month']
        expected = int(item['api_total'])
        if expected != int(item['collected_count']) or len(by_month[month]) != expected:
            raise ValueError('Monthly row counts disagree')
        xml_rows, seen = [], set()
        pages = sorted((folder / 'raw_xml').glob(month + '_page*.xml'),
                       key=lambda path: int(path.stem.split('_page')[1]))
        if not pages or [int(p.stem.split('_page')[1]) for p in pages] != list(range(1, len(pages) + 1)):
            raise ValueError('XML pages must be contiguous from page 1')
        for page in pages:
            content = page.read_bytes()
            total, rows = parse_page(content)
            fingerprint = json.dumps(rows, sort_keys=True, ensure_ascii=False)
            if total != expected or rows and fingerprint in seen:
                raise ValueError('Page total changed or the same page rows were repeated')
            seen.add(fingerprint); xml_rows.extend(rows)
            page_hashes[page.name] = hashlib.sha256(content).hexdigest()
        fields = sorted((set(raw[0]) if raw else set()).union(
            *(set(row) for row in xml_rows)) - {'source_month', 'collected_at'})
        def signature(row):
            return json.dumps({k: row.get(k, '') for k in fields},
                              sort_keys=True, ensure_ascii=False)
        if len(xml_rows) != expected or Counter(map(signature, xml_rows)) != Counter(map(signature, by_month[month])):
            raise ValueError('CSV rows disagree with validated source pages')
    if len(raw) != manifest['rows']:
        raise ValueError('Collection manifest row count mismatch')
    return manifest, summary, page_hashes


def prepare(folder, root=ROOT):
    root, folder = Path(root), Path(folder)
    protocol = json.loads((root / PROTOCOL).read_text())
    target, report = root / OUTPUT, root / REPORT
    if target.exists() or (report / 'collection_validation.json').exists():
        raise ValueError('Refuse to overwrite an existing expansion snapshot')
    manifest, summary, pages = verify_collection(folder, protocol)
    source = folder / manifest['raw_csv']
    clean_path = preprocess(source, folder / 'prepared')
    clean = read_rows(clean_path)
    minimal = [{name: row[name] for name in PUBLIC_COLUMNS} for row in clean]
    data = validate_trades(minimal, protocol)
    monthly_clean = data.groupby(data['contract_date'].dt.strftime('%Y%m')).size().to_dict()
    cancelled = read_rows(folder / 'prepared/apt_trade_heungdeok_cancelled.csv')
    monthly_cancelled = Counter(row['source_month'] for row in cancelled)
    for row in summary:
        if monthly_clean.get(row['month'], 0) + monthly_cancelled[row['month']] != int(row['collected_count']):
            raise ValueError('Clean/cancelled monthly accounting mismatch')
    # September is recent, provisional data; enforce an explicit retrieval cutoff.
    last_day = pd.Period(protocol['collection_end_month'], freq='M').end_time.date()
    retrieved_days = {date.fromisoformat(row['collected_at'][:10]) for row in minimal}
    if min((day - last_day).days for day in retrieved_days) < protocol['training_gap_days']:
        raise ValueError('Newest contract month has not reached the assumed reporting buffer')
    info = {'collection': manifest, 'source_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
            'xml_pages_sha256': pages, 'raw_rows': manifest['rows'], 'clean_rows': len(clean),
            'cancelled_rows': len(cancelled), 'duplicates_deleted': False,
            'monthly': [{**row, 'clean_rows': int(monthly_clean.get(row['month'], 0)),
                         'cancelled_rows': monthly_cancelled[row['month']]} for row in summary],
            'published_columns': PUBLIC_COLUMNS, 'restricted_inputs_read': False,
            'original_snapshots_overwritten': False, 'historical_label_vintages_verified': False,
            'newest_month_provisional': True, 'newest_month_used_for_model_selection': False}
    target.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(minimal, columns=PUBLIC_COLUMNS).to_csv(target, index=False, encoding='utf-8-sig')
    info['prepared_sha256'] = hashlib.sha256(target.read_bytes()).hexdigest()
    report.mkdir(parents=True, exist_ok=True)
    (report / 'collection_validation.json').write_text(json.dumps(info, ensure_ascii=False, indent=2) + '\n')
    print('Verified expanded public trades:', len(clean), '; cancelled:', len(cancelled))
    return info


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--collection', type=Path, default=ROOT / '.work/trade-history-20261031/collection')
    args = parser.parse_args()
    try:
        prepare(args.collection)
    except (ValueError, KeyError, OSError):
        raise SystemExit('Expanded dataset preparation stopped: complete validated source data is required; no source rows printed.') from None
