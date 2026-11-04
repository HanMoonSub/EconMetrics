"""Read one approved monthly navigation archive member locally, without row logging.

Only requested coded addresses and entrance coordinates are retained. The source
archive is never copied or extracted wholesale. Run in the approved local context;
metadata records a review decision, not a grant of rights by this program.
"""
import argparse
from collections import Counter
import csv
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import subprocess

from prepare_location_data import (ADDRESS_FIELDS, COORDINATE_FIELDS,
                                   normalize_address, read_csv, verify_local_processing)


def parse_monthly_buildings(lines, wanted, *, snapshot_type):
    if snapshot_type != 'monthly_full':
        raise ValueError('Only an explicitly declared monthly full snapshot is supported')
    counts = Counter()
    wanted_roads = {key[0] for key in wanted}
    rows, identifiers = [], set()
    for number, line in enumerate(lines, 1):
        fields = line.rstrip('\r\n').split('|')
        counts['source_rows'] += 1
        if len(fields) != 33:
            raise ValueError(f'Expected 33 source columns at line {number}; raw content withheld')
        status = fields[32].strip()
        if status not in ('', '31', '34', '63'):
            raise ValueError(f'Unknown change code at line {number}; raw content withheld')
        counts['blank_change_code_rows' if not status else 'explicit_change_code_rows'] += 1
        if fields[4].strip() not in wanted_roads:
            continue
        try:
            key = normalize_address(fields[4], fields[6], fields[7], fields[8])
        except ValueError:
            counts['invalid_address_rows_on_target_roads'] += 1
            continue
        if key not in wanted:
            continue
        counts['target_source_rows'] += 1
        if status == '63':
            counts['target_deleted_rows'] += 1
            continue
        identifier = fields[10].strip()
        if not re.fullmatch(r'\d{25}', identifier) or identifier in identifiers:
            raise ValueError(f'Invalid/duplicate target building identifier at line {number}; values withheld')
        identifiers.add(identifier)
        x, y = fields[25].strip(), fields[26].strip()
        if not x or not y:
            counts['target_missing_entrance_rows'] += 1
            continue
        try:
            numbers = (float(x), float(y))
        except ValueError:
            raise ValueError(f'Invalid target entrance at line {number}; values withheld') from None
        if not all(math.isfinite(n) for n in numbers):
            raise ValueError(f'Non-finite target entrance at line {number}; values withheld')
        if 0 in numbers:
            counts['target_zero_entrance_rows'] += 1
            continue
        rows.append({**dict(zip(ADDRESS_FIELDS, key)), 'source_feature_id': identifier,
                     'x': x, 'y': y, 'record_status': 'active'})
    if not counts['source_rows']:
        raise ValueError('Empty archive member')
    counts['retained_coordinate_rows'] = len(rows)
    counts['retained_addresses'] = len({tuple(r[k] for k in ADDRESS_FIELDS) for r in rows})
    return rows, dict(counts)


def import_archive(archive, member, prepared, metadata_path, private_root):
    metadata = json.loads(metadata_path.read_text())
    verify_local_processing(metadata)
    if metadata.get('crs') != 'EPSG:5179' or metadata.get('encoding') != 'cp949':
        raise ValueError('Verified source CRS and encoding must be explicit')
    if not re.fullmatch(r'match_build_[a-z]+\.txt', member):
        raise ValueError('Select exactly one regional building member')
    private_root = private_root.resolve()
    # Keep real coordinates outside the Git checkout and normal cloud document folders.
    if private_root.parent != Path('/private/tmp') or not private_root.name.startswith('econmetrics-address-'):
        raise ValueError('Use a dedicated /private/tmp/econmetrics-address-* directory')
    private_root.mkdir(mode=0o700, parents=False, exist_ok=True)
    if private_root.stat().st_uid != os.getuid():
        raise ValueError('Private directory must belong to the current user')
    private_root.chmod(0o700)
    targets = read_csv(prepared / 'address_targets.csv')
    wanted = {normalize_address(*(r[k] for k in ADDRESS_FIELDS)) for r in targets}
    with subprocess.Popen(['/usr/bin/bsdtar', '-xOf', str(archive), member],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
        try:
            with io.TextIOWrapper(process.stdout, encoding='cp949', errors='strict', newline='') as lines:
                rows, counts = parse_monthly_buildings(lines, wanted,
                    snapshot_type=metadata.get('snapshot_type'))
            process.stderr.read()
            if process.wait() != 0:
                raise ValueError('Regional archive read failed; diagnostic contents withheld')
        except BaseException:
            process.terminate()
            process.wait()
            raise
    if not rows:
        raise ValueError('No usable target entrance records; no coordinate output created')
    output = private_root / 'entrances.csv'
    # Refuse symlinks and existing results rather than overwrite a previous receipt.
    with output.open('x', encoding='utf-8-sig', newline='') as handle:
        os.chmod(output, 0o600)
        writer = csv.DictWriter(handle, fieldnames=COORDINATE_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    result = {'source_member': member, 'source_encoding': 'cp949', 'source_columns': 33,
        'snapshot_type': 'monthly_full', 'target_addresses': len(wanted), **counts,
        'blank_change_code_interpretation': 'present in approved monthly full snapshot; not an explicit event code',
        'normalized_sha256': hashlib.sha256(output.read_bytes()).hexdigest(),
        'raw_rows_logged': False, 'network_requests': False, 'model_retrained': False}
    summary = private_root / 'import_summary.json'
    with summary.open('x', encoding='utf-8') as handle:
        os.chmod(summary, 0o600)
        handle.write(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--member', default='match_build_chungbuk.txt')
    parser.add_argument('--prepared', type=Path, required=True)
    parser.add_argument('--metadata', type=Path, required=True)
    parser.add_argument('--private-root', type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        result = import_archive(args.archive, args.member, args.prepared, args.metadata, args.private_root)
    except (ValueError, UnicodeError, OSError):
        raise SystemExit('Local navigation import stopped. No source rows or coordinates are displayed.') from None
    print(json.dumps(result, ensure_ascii=False, indent=2))
