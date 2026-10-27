"""Validate raw trades, retain cancelled trades separately, and write clean CSV."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RAW = ROOT / 'model_training/data/apt_trade_heungdeok_raw.csv'
if not DEFAULT_RAW.is_file() and (ROOT / 'data/raw/apt_trade_heungdeok_raw.csv').is_file():
    DEFAULT_RAW = ROOT / 'data/raw/apt_trade_heungdeok_raw.csv'
REQUIRED = ['cdealType', 'cdealDay', 'excluUseAr', 'floor', 'buildYear',
            'dealAmount', 'dealYear', 'dealMonth', 'dealDay', 'sggCd']


def preprocess(source, output_dir, region='43113'):
    raw = pd.read_csv(source, dtype=str, keep_default_na=False)
    missing = sorted(set(REQUIRED) - set(raw.columns))
    if missing or raw.empty:
        raise ValueError(f'Raw input empty or missing required columns: {missing}')
    work = raw.copy()
    work['source_csv_row'] = range(2, len(work) + 2)
    work['identical_raw_row_flag'] = raw.duplicated(keep=False).astype(int)
    cancelled_mask = work['cdealType'].str.strip().ne('') | work['cdealDay'].str.strip().ne('')
    cancelled = work.loc[cancelled_mask].copy()
    clean = work.loc[~cancelled_mask].copy()
    clean['area'] = pd.to_numeric(clean['excluUseAr'], errors='coerce')
    clean['floor'] = pd.to_numeric(clean['floor'], errors='coerce')
    clean['built_year'] = pd.to_numeric(clean['buildYear'], errors='coerce')
    clean['price_manwon'] = pd.to_numeric(clean['dealAmount'].str.replace(',', '', regex=False).str.strip(), errors='coerce')
    clean['contract_date'] = pd.to_datetime(pd.DataFrame({
        'year': pd.to_numeric(clean['dealYear'], errors='coerce'),
        'month': pd.to_numeric(clean['dealMonth'], errors='coerce'),
        'day': pd.to_numeric(clean['dealDay'], errors='coerce'),
    }), errors='coerce')
    numeric = ['area', 'floor', 'built_year', 'price_manwon']
    invalid = (~np.isfinite(clean[numeric]).all(axis=1)
               | clean['contract_date'].isna() | clean['area'].le(0)
               | clean['price_manwon'].le(0) | clean['built_year'].le(0)
               | clean['built_year'].gt(clean['contract_date'].dt.year)
               | clean['sggCd'].str.strip().ne(region)
               | clean['floor'].mod(1).ne(0) | clean['built_year'].mod(1).ne(0))
    if invalid.any() or clean.empty:
        bad = clean.loc[invalid, 'source_csv_row'].tolist()
        raise ValueError(f'Invalid/empty clean data; inspect original CSV rows: {bad[:20]}')
    # Match the established clean CSV schema and keep all original rows/columns.
    columns = list(raw.columns) + numeric[0:1] + ['built_year', 'price_manwon', 'contract_date',
                                               'source_csv_row', 'identical_raw_row_flag']
    clean = clean[columns]
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / 'apt_trade_heungdeok_clean.csv'
    clean.to_csv(path, index=False, encoding='utf-8-sig', date_format='%Y-%m-%d')
    cancelled.to_csv(output_dir / 'apt_trade_heungdeok_cancelled.csv', index=False, encoding='utf-8-sig')
    summary = {'raw_rows': len(raw), 'cancelled_rows': len(cancelled), 'clean_rows': len(clean),
               'flagged_identical_clean_rows': int(clean['identical_raw_row_flag'].sum()),
               'duplicates_deleted': False, 'region_code': region}
    (output_dir / 'preprocessing_summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(summary, ensure_ascii=False))
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=DEFAULT_RAW)
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'model_training/results/model_v1_py/data')
    parser.add_argument('--region', default='43113')
    args = parser.parse_args()
    try:
        preprocess(args.source, args.output_dir, args.region)
    except ValueError as error:
        parser.exit(1, str(error) + '\n')


if __name__ == '__main__':
    main()
