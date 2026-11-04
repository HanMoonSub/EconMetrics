"""Build a public-ID selection inventory; ambiguous identities stay unselectable.

Only the verified MOLIT transaction snapshot is used. Parcel keys are inspected
locally for collisions and never included in the generated selection inventory.
"""
import argparse
from collections import Counter, defaultdict
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import unicodedata

from compare_public_features import ROOT, read_rows
from prepare_history_dataset import OUTPUT
from prepare_public_road_attributes import COLLECTION, extract

CATALOG = 'data/processed/apartment_catalog_20261102.json'
MANIFEST = 'reports/apartment_catalog_20261102/validation.json'
END = '2026-07-01'


def text(value):
    return ' '.join(unicodedata.normalize('NFC', value).split())


def parcel(row):
    parts = [row.get(k, '').strip() for k in ['bonbun', 'bubun']]
    if any(not re.fullmatch(r'\d{1,4}', part) for part in parts):
        raise ValueError('Invalid public parcel components')
    return (row['sggCd'], row['umdCd'], row['landCd'].strip(), *map(int, parts))


def build_catalog(clean, raw):
    # Date selection precedes any reserved target/identity inspection.
    selected = [r for r in clean if date.fromisoformat(r['contract_date']) < date.fromisoformat(END)]
    extract(selected, raw)  # Existing independent raw/clean numeric + identity guard.
    groups = defaultdict(list)
    for row in selected:
        original = raw[int(row['source_csv_row']) - 2]
        if not re.fullmatch(r'43113-\d+', original['aptSeq']):
            raise ValueError('Invalid public apartment identifier')
        groups[original['aptSeq']].append(original)
    items, parcels, displays = [], defaultdict(set), defaultdict(set)
    for identifier, rows in sorted(groups.items()):
        variants = {key: {text(r[key]) for r in rows}
                    for key in ['aptNm', 'umdNm', 'umdCd', 'buildYear']}
        parcel_keys = {parcel(r) for r in rows}
        reasons = []
        if any('' in values for values in variants.values()) or any(not key[2] for key in parcel_keys):
            reasons.append('missing_identity_field')
        if any(len(values) != 1 for values in variants.values()) or len(parcel_keys) != 1:
            reasons.append('multiple_identity_values')
        first = rows[0]
        item = {'apartment_id': identifier, 'name': text(first['aptNm']),
                'dong_name': text(first['umdNm']), 'dong_code': '43113' + first['umdCd'],
                'built_year': int(first['buildYear']), 'review_reasons': reasons}
        for key in parcel_keys:
            parcels[key].add(identifier)
        for row in rows:
            displays[(text(row['umdCd']), text(row['aptNm']), int(row['buildYear']))].add(identifier)
        items.append(item)
    parcel_held = set().union(*(ids for ids in parcels.values() if len(ids) > 1)) if parcels else set()
    display_held = set().union(*(ids for ids in displays.values() if len(ids) > 1)) if displays else set()
    for item in items:
        if item['apartment_id'] in parcel_held:
            item['review_reasons'].append('shared_public_parcel')
        if item['apartment_id'] in display_held:
            item['review_reasons'].append('ambiguous_display_label')
        item['selection_status'] = 'review_required' if item['review_reasons'] else 'selectable'
    return items, {'development_rows_checked': len(selected), 'reserved_rows_excluded': len(clean) - len(selected),
                   'apartment_ids': len(items),
                   'selectable_ids': sum(i['selection_status'] == 'selectable' for i in items),
                   'review_required_ids': sum(i['selection_status'] == 'review_required' for i in items),
                   'review_reason_counts': dict(Counter(reason for i in items for reason in i['review_reasons']))}


def prepare(source, root=ROOT):
    root, source = Path(root), Path(source)
    target, manifest = root / CATALOG, root / MANIFEST
    if target.exists() or manifest.exists():
        raise ValueError('Read the recorded catalog; overwrites are prohibited')
    collection = json.loads((root / COLLECTION).read_text())
    raw_digest = hashlib.sha256(source.read_bytes()).hexdigest()
    clean_digest = hashlib.sha256((root / OUTPUT).read_bytes()).hexdigest()
    if raw_digest != collection['source_sha256'] or clean_digest != collection['prepared_sha256']:
        raise ValueError('Verified public source snapshot changed')
    items, counts = build_catalog(read_rows(root / OUTPUT), read_rows(source))
    artifact = {'schema_version': 1, 'region_code': '43113', 'source_snapshot_date': '2026-10-31',
                'inventory_end_exclusive': END, 'physical_complex_identity_verified': False,
                'items': items}
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(artifact, ensure_ascii=False, indent=2) + '\n')
    model = json.loads((root / 'model_training/segmented_protocol_20261102.json').read_text())
    report = {**counts, 'catalog_sha256': hashlib.sha256(target.read_bytes()).hexdigest(),
              'raw_source_sha256': raw_digest, 'clean_source_sha256': clean_digest,
              'model_protocol_sha256': hashlib.sha256((root / 'model_training/segmented_protocol_20261102.json').read_bytes()).hexdigest(),
              'reference_policy': {'evaluation_start': model['validation_windows'][-1][0],
                  'evaluation_end_exclusive': model['validation_windows'][-1][1],
                  'pool_end_exclusive': '2026-04-01', 'lookback_days': 365, 'minimum_age_days': 30,
                  'interpretation': 'Historical reference lookup using the final development fold training pool; no price endpoint.'},
              'source_service': 'MOLIT public apartment trade detail API',
              'raw_clean_identity_and_numeric_values_checked': True,
              'parcel_keys_published': False, 'restricted_inputs_read': False,
              'model_training_or_scoring_performed': False, 'physical_complex_identity_verified': False}
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print('Public inventory:', counts)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=ROOT / '.work/trade-history-20261031/collection/apt_trade_heungdeok_raw.csv')
    try:
        prepare(parser.parse_args().source)
    except (ValueError, KeyError, OSError):
        raise SystemExit('Catalog preparation stopped: verify public source snapshots; no source rows printed.') from None
