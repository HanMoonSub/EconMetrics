"""Extract only reported public road codes from the original MOLIT snapshot.

No navigation coordinates, building numbers, address geocoder or private spatial
inputs are used. Match each clean source row to the verified raw record first.
"""
import argparse
import csv
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re

from compare_public_features import ROOT, read_rows
from prepare_history_dataset import OUTPUT

ROAD_FILE = 'data/processed/trade_road_attributes_20261102.csv'
MANIFEST = 'reports/segmented_model_20261102/road_source_validation.json'
COLLECTION = 'reports/history_expansion_20261031/collection_validation.json'
ROAD_COLUMNS = ['source_csv_row', 'public_road_code', 'public_road_code_provided']


def road_code(row):
    municipality, code = row.get('roadNmSggCd', '').strip(), row.get('roadNmCd', '').strip()
    if not municipality or not code:
        return ''
    if (not re.fullmatch(r'\d{5}', municipality) or not re.fullmatch(r'\d{1,7}', code)
            or int(municipality) == 0 or int(code) == 0):
        raise ValueError('Invalid reported road-code components')
    return municipality + code.zfill(7)


def extract(clean, raw):
    if not clean or len({r['source_csv_row'] for r in clean}) != len(clean):
        raise ValueError('Missing or duplicated clean source IDs')
    result = []
    for row in clean:
        index = int(row['source_csv_row']) - 2
        if index < 0 or index >= len(raw):
            raise ValueError('Source row lies outside the raw snapshot')
        original = raw[index]
        day = f"{int(original['dealYear']):04d}-{int(original['dealMonth']):02d}-{int(original['dealDay']):02d}"
        if (day != row['contract_date'] or original['sggCd'] != '43113'
                or any(original[key] != row[key] for key in ['sggCd', 'umdCd', 'aptSeq'])
                or original['cdealType'] or original['cdealDay']):
            raise ValueError('Raw/clean trade identity or cancellation mismatch')
        for left, right in [('excluUseAr', 'area'), ('floor', 'floor'),
                            ('buildYear', 'built_year'), ('dealAmount', 'price_manwon')]:
            if Decimal(original[left].replace(',', '')) != Decimal(row[right]):
                raise ValueError('Raw/clean numeric values disagree')
        code = road_code(original)
        result.append(dict(source_csv_row=row['source_csv_row'], public_road_code=code,
                           public_road_code_provided='1' if code else '0'))
    return result


def prepare(source, root=ROOT):
    root, source = Path(root), Path(source)
    target, manifest = root / ROAD_FILE, root / MANIFEST
    if target.exists() or manifest.exists():
        raise ValueError('Refuse to overwrite a verified public road snapshot')
    expected = json.loads((root / COLLECTION).read_text())
    if hashlib.sha256(source.read_bytes()).hexdigest() != expected['source_sha256']:
        raise ValueError('Original expanded raw snapshot hash mismatch')
    clean_path = root / OUTPUT
    if hashlib.sha256(clean_path.read_bytes()).hexdigest() != expected['prepared_sha256']:
        raise ValueError('Clean snapshot hash mismatch')
    values = extract(read_rows(clean_path), read_rows(source))
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=ROAD_COLUMNS, lineterminator='\n')
        writer.writeheader(); writer.writerows(values)
    report = {'rows': len(values), 'provided_road_code_rows': sum(r['public_road_code_provided'] == '1' for r in values),
              'missing_road_code_rows': sum(r['public_road_code_provided'] == '0' for r in values),
              'original_source_sha256': expected['source_sha256'],
              'clean_source_sha256': expected['prepared_sha256'],
              'prepared_sha256': hashlib.sha256(target.read_bytes()).hexdigest(),
              'source_service': 'MOLIT public apartment trade detail API',
              'source_url': 'https://www.data.go.kr/data/15126468/openapi.do',
              'source_fields': ['roadNmSggCd', 'roadNmCd'],
              'raw_clean_identity_price_area_date_checked': True,
              'navigation_or_coordinate_inputs_read': False,
              'building_numbers_or_address_strings_published': False,
              'historical_road_revision_availability_verified': False}
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print('Verified public road-code attributes:', len(values), '; missing:', report['missing_road_code_rows'])
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=ROOT / '.work/trade-history-20261031/collection/apt_trade_heungdeok_raw.csv')
    args = parser.parse_args()
    try:
        prepare(args.source)
    except (ValueError, KeyError, OSError):
        raise SystemExit('Public road extraction stopped: verify the original source and clean snapshot; no source rows printed.') from None
