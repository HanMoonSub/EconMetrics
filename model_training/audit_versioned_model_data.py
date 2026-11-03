"""Independent SQL partition / raw-field audit, without invoking bundle projection."""
import csv
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import sqlite3

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rows(path):
    with path.open(encoding='utf-8-sig', newline='') as handle:
        return list(csv.DictReader(handle))


def audit(root=ROOT):
    plan = json.loads((root / 'model_training/versioned_model_data_plan_20261103.json').read_text())
    dataset = plan['dataset_id']
    source = root / '.work/trade_snapshot_datasets' / dataset
    bundle = root / '.work/versioned_model_data' / dataset
    clean = rows(source / 'data/apt_trade_heungdeok_clean.csv')
    raw = rows(source / 'raw.csv')
    policy = json.loads((root / 'model_training/candidate_scope_policy_20261102.json').read_text())
    catalog = json.loads((root / 'data/processed/apartment_catalog_reviewed_20261102.json').read_text())['items']
    database = sqlite3.connect(':memory:')
    names = list(clean[0])
    database.execute('CREATE TABLE trades (' + ','.join('"' + n + '" TEXT' for n in names) + ')')
    database.executemany('INSERT INTO trades VALUES (' + ','.join('?' for _ in names) + ')',
                         [[r[n] for n in names] for r in clean])
    database.execute('CREATE TABLE catalog (id TEXT, dong TEXT, year INTEGER, status TEXT)')
    database.executemany('INSERT INTO catalog VALUES (?,?,?,?)', [(r['apartment_id'], r['dong_code'],
                         r['built_year'], r['selection_status']) for r in catalog])
    where = ["t.sggCd=?", "t.identical_raw_row_flag='0'", "t.cdealType=''", "t.cdealDay=''",
             "c.status='selectable'", 't.sggCd || t.umdCd = c.dong', 'CAST(t.built_year AS REAL)=c.year',
             't.contract_date>=?', 't.contract_date<?']
    values = ['43113', plan['reference']['start_inclusive'], plan['reference']['pool_end_exclusive']]
    for identifier in policy['scope']['known_conflict_ids']:
        where.append('t.aptSeq<>?'); values.append(identifier)
    for field, bounds in policy['scope']['feature_bounds'].items():
        where.append('CAST(t."' + field + '" AS REAL) BETWEEN ? AND ?')
        values.extend([bounds['min'], bounds['max']])
    sql = 'SELECT t.source_csv_row FROM trades t JOIN catalog c ON t.aptSeq=c.id WHERE ' + ' AND '.join(where)
    admitted = {r[0] for r in database.execute(sql, values)}
    expected_training = {r['source_csv_row'] for r in clean if r['source_csv_row'] in admitted
                         and r['contract_date'] < plan['reference']['training_end_exclusive']}
    fields_checked = 0
    for filename, expected in [('training.csv', expected_training), ('reference.csv', admitted)]:
        output = rows(bundle / filename)
        if len(output) != len(expected) or {r['source_csv_row'] for r in output} != expected:
            raise ValueError('Independent SQL partition disagrees')
        for row in output:
            original = raw[int(row['source_csv_row']) - 2]
            expected_day = '-'.join([original['dealYear'].zfill(4), original['dealMonth'].zfill(2), original['dealDay'].zfill(2)])
            if (row['contract_date'] != expected_day or row['dong_code'] != original['sggCd'] + original['umdCd']
                    or any(row[key] != original[key] for key in ['aptSeq', 'sggCd', 'snapshot_id', 'source_month'])
                    or original['cdealType'] or original['cdealDay']):
                raise ValueError('Raw row identity/lineage differs')
            for output_key, raw_key in [('area', 'excluUseAr'), ('floor', 'floor'),
                                        ('built_year', 'buildYear'), ('price_manwon', 'dealAmount')]:
                if Decimal(row[output_key]) != Decimal(original[raw_key].replace(',', '')):
                    raise ValueError('Raw numeric value differs')
            municipality, road = original.get('roadNmSggCd', '').strip(), original.get('roadNmCd', '').strip()
            code = ''
            if municipality and road:
                if not re.fullmatch('[0-9]{5}', municipality) or not re.fullmatch('[0-9]{1,7}', road):
                    raise ValueError('Invalid source road code')
                code = municipality + road.rjust(7, '0')
            if row['public_road_code'] != code:
                raise ValueError('Public road code differs')
            fields_checked += 12
    protected = json.loads((root / 'reports/duplicate_review_20261103/validation.json').read_text())['protected_files_sha256']
    if protected != {name: digest(root / name) for name in protected}:
        raise ValueError('Protected model/policy changed')
    manifest = json.loads((bundle / 'manifest.json').read_text())
    if any(digest(root / name) != expected for name, expected in manifest['inputs_sha256'].items()):
        raise ValueError('Bundle input binding changed')
    report = {'dataset_id': dataset, 'independent_method': 'SQLite catalog join and scope filters; original raw CSV positions and Decimal values',
              'reference_rows': len(admitted), 'training_rows': len(expected_training),
              'projected_cells_checked_against_raw': fields_checked,
              'all_partition_ids_and_values_match': True, 'input_bindings_checked': len(manifest['inputs_sha256']),
              'protected_files_sha256': protected, 'actual_october_targets_read': False,
              'restricted_inputs_read': False, 'model_fitted_scored_or_activated': False,
              'audit_implementation_sha256': digest(Path(__file__))}
    output = root / 'reports/versioned_model_data_20261103/independent_checks.json'
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('x') as stream:
        stream.write(json.dumps(report, indent=2, sort_keys=True) + '\n')
    print(json.dumps({key: value for key, value in report.items() if key != 'protected_files_sha256'}))
    return report


if __name__ == '__main__':
    audit()
