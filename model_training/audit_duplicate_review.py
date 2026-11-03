"""Independently group source values with SQLite and reconcile local review evidence."""
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import sqlite3
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def audit(root=ROOT):
    root = Path(root)
    report_dir = root / 'reports/duplicate_review_20261103'
    report = json.loads((report_dir / 'validation.json').read_text())
    dataset = root / '.work/trade_snapshot_datasets' / report['dataset_id']
    with (dataset / 'raw.csv').open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))
    fields = sorted(set().union(*(row.keys() for row in rows)) - {'source_month', 'collected_at', 'snapshot_id'})
    coarse_fields = ['aptSeq', 'dealYear', 'dealMonth', 'dealDay', 'excluUseAr', 'floor', 'dealAmount']
    db = sqlite3.connect(':memory:')
    try:
        db.execute('CREATE TABLE current_rows (line INTEGER PRIMARY KEY, payload TEXT, coarse TEXT, cancelled INTEGER)')
        vector = lambda row: json.dumps([row.get(key, '').strip() for key in fields], ensure_ascii=False)
        values = [(index, vector(row), json.dumps([row[key].strip() for key in coarse_fields]),
                   int(bool(row['cdealType'].strip() or row['cdealDay'].strip()))) for index, row in enumerate(rows, 2)]
        db.executemany('INSERT INTO current_rows VALUES (?,?,?,?)', values)
        grouped = db.execute('SELECT payload, COUNT(*), MIN(cancelled) FROM current_rows GROUP BY payload HAVING COUNT(*)>1').fetchall()
        clean = [item for item in grouped if item[2] == 0]
        cancelled = [item for item in grouped if item[2] == 1]
        flagged = {str(line) for (line,) in db.execute('''SELECT line FROM current_rows
            WHERE cancelled=0 AND payload IN (SELECT payload FROM current_rows
            GROUP BY payload HAVING COUNT(*)>1)''')}
        coarse = db.execute('''SELECT COUNT(*), COUNT(DISTINCT payload) FROM current_rows
            WHERE cancelled=0 GROUP BY coarse HAVING COUNT(DISTINCT payload)>1''').fetchall()
        expected = {'all_identical_groups': len(grouped), 'clean_identical_groups': len(clean),
                    'clean_flagged_occurrences': sum(item[1] for item in clean),
                    'cancelled_identical_groups': len(cancelled),
                    'cancelled_flagged_occurrences': sum(item[1] for item in cancelled),
                    'coarse_key_distinct_record_collision_groups': len(coarse),
                    'coarse_collision_occurrences': sum(item[0] for item in coarse)}
        if any(report['summary'][key] != value for key, value in expected.items()):
            raise ValueError('SQLite group totals disagree with review')
        if report['summary']['clean_multiplicity_histogram'] != {str(key): value for key, value in Counter(item[1] for item in clean).items()}:
            raise ValueError('SQLite multiplicities disagree')
        with (dataset / 'data/apt_trade_heungdeok_clean.csv').open(encoding='utf-8-sig', newline='') as stream:
            marks = {row['source_csv_row'] for row in csv.DictReader(stream) if row['identical_raw_row_flag'] == '1'}
        if marks != flagged:
            raise ValueError('SQLite duplicate flags disagree with preprocessing')
        previous_file = root / '.work/trade-history-20261031/collection/apt_trade_heungdeok_raw.csv'
        with previous_file.open(encoding='utf-8-sig', newline='') as stream:
            previous = list(csv.DictReader(stream))
        db.execute('CREATE TABLE previous_rows (payload TEXT)')
        db.executemany('INSERT INTO previous_rows VALUES (?)', [(vector(row),) for row in previous])
        old_counts = dict(db.execute('SELECT payload, COUNT(*) FROM previous_rows GROUP BY payload'))
        stable = sum(old_counts.get(payload, 0) == count for payload, count, _ in clean)
        if stable != report['summary']['clean_groups_with_same_previous_multiplicity']:
            raise ValueError('SQLite prior multiplicities disagree')
        groups_file = root / '.work/duplicate_review_20261103/group_review.json'
        groups = json.loads(groups_file.read_text())
        if digest(groups_file) != report['group_review_sha256'] or len(groups) != len(grouped):
            raise ValueError('Local group ledger differs')
        actual_counts = {payload: count for payload, count, _ in grouped}
        page_cache, position_count, ledger_flags = {}, 0, set()
        for group in groups:
            if actual_counts.get(vector(group['reported_values'])) != group['occurrences']:
                raise ValueError('Local group payload/multiplicity differs from SQL')
            for item in group['source_positions']:
                row = rows[int(item['source_csv_row']) - 2]
                if vector(row) != vector(group['reported_values']) or row['snapshot_id'] != item['snapshot_id']:
                    raise ValueError('Ledger row differs from raw CSV')
                path = root / '.work/trade_snapshots/versions' / item['snapshot_id'] / item['page']
                if path not in page_cache:
                    page_cache[path] = ET.fromstring(path.read_bytes()).findall('.//items/item')
                xml_item = page_cache[path][item['item_index'] - 1]
                xml_row = {child.tag: (child.text or '').strip() for child in xml_item}
                if vector(xml_row) != vector(row):
                    raise ValueError('Ledger source position differs from XML')
                position_count += 1
                if not group['cancelled']:
                    ledger_flags.add(item['source_csv_row'])
        if ledger_flags != flagged or position_count != sum(item[1] for item in grouped):
            raise ValueError('Ledger membership differs from SQL')
    finally:
        db.close()
    binding_file = root / '.work/duplicate_review_20261103/source_bindings.json'
    if digest(binding_file) != report['source_bindings_sha256']:
        raise ValueError('Source binding record changed')
    bindings = json.loads(binding_file.read_text())
    if any(digest(root / name) != value for name, value in bindings.items()):
        raise ValueError('Reviewed source changed')
    if any(digest(root / name) != value for name, value in report['protected_files_sha256'].items()):
        raise ValueError('Protected model/policy changed')
    if (root / 'outputs/final_evaluation_20261103/target_access.json').exists():
        raise ValueError('Unexpected target access')
    result = {'independent_method': 'SQLite GROUP BY on ordered full-field vectors; XML position lookup',
              'raw_rows_grouped': len(rows), 'previous_rows_grouped': len(previous),
              'group_ledger_positions_checked': position_count, 'clean_flagged_rows_matched': len(flagged),
              'stable_previous_clean_group_multiplicities': stable,
              'all_sql_counts_match': True, 'all_ledger_xml_positions_match': True,
              'source_files_hash_checked': len(bindings), 'protected_model_policy_hashes_match': True,
              'actual_october_targets_read': False, 'models_fitted_or_scored': False,
              'audit_implementation_sha256': digest(Path(__file__)),
              'test_implementation_sha256': digest(root / 'model_training/test_duplicate_trade_review.py')}
    output = report_dir / 'independent_checks.json'
    with output.open('x') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2); stream.write('\n')
    print(json.dumps(result))
    return result


if __name__ == '__main__':
    try:
        audit()
    except (ValueError, KeyError, OSError, IndexError):
        raise SystemExit('중복 독립 검증 중단: SQL 집계·원본 위치·해시를 확인하세요. 실제 행은 출력하지 않습니다.') from None
