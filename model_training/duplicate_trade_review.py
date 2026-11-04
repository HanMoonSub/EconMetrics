"""Trace identical reported values to source positions; never infer transaction identity."""
from collections import Counter, defaultdict
from datetime import date
import hashlib
import json

PROVENANCE = {'source_month', 'collected_at', 'snapshot_id'}
DERIVED = {'source_csv_row', 'identical_raw_row_flag', 'area', 'built_year', 'price_manwon', 'contract_date'}
COARSE_FIELDS = ['aptSeq', 'dealYear', 'dealMonth', 'dealDay', 'excluUseAr', 'floor', 'dealAmount']


def canonical(row, fields):
    if any(not isinstance(value, str) for value in row.values()):
        raise ValueError('Source fields must remain strings')
    return json.dumps({key: row.get(key, '').strip() for key in fields},
                      ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def is_cancelled(row):
    return bool(row.get('cdealType', '').strip() or row.get('cdealDay', '').strip())


def review(occurrences, previous_rows):
    """An occurrence is an API row plus a unique snapshot/page/item position."""
    fields = sorted(set().union(*(set(item['row']) for item in occurrences),
                                *(set(row) for row in previous_rows)) - PROVENANCE)
    if not set(COARSE_FIELDS + ['sggCd', 'cdealType', 'cdealDay']) <= set(fields):
        raise ValueError('Incomplete source schema')
    if set(fields) & DERIVED:
        raise ValueError('Raw API fields required, not preprocessed rows')
    positions, month_versions, lines, grouped = set(), {}, set(), defaultdict(list)
    for item in occurrences:
        row = item['row']
        position = (item['snapshot_id'], item['page'], item['item_index'])
        if (position in positions or item['source_csv_row'] in lines
                or type(item['item_index']) is not int or item['item_index'] < 1
                or row['sggCd'] != '43113'):
            raise ValueError('Repeated/invalid source position, row number or region')
        positions.add(position); lines.add(item['source_csv_row'])
        month = date(int(row['dealYear']), int(row['dealMonth']), int(row['dealDay'])).strftime('%Y%m')
        if month != item['source_month']:
            raise ValueError('Source month mismatch')
        if month in month_versions and month_versions[month] != item['snapshot_id']:
            raise ValueError('Two snapshots of one month must not be concatenated')
        month_versions[month] = item['snapshot_id']
        grouped[canonical(row, fields)].append(item)
    previous = Counter(canonical(row, fields) for row in previous_rows)
    groups, flagged_clean_lines, histogram = [], [], Counter()
    for signature, items in sorted(grouped.items()):
        if len(items) < 2:
            continue
        cancelled = is_cancelled(items[0]['row'])
        if not cancelled:
            flagged_clean_lines.extend(item['source_csv_row'] for item in items)
            histogram[len(items)] += 1
        group = {'group_signature_sha256': hashlib.sha256(signature.encode()).hexdigest(),
                 'reported_values': json.loads(signature), 'occurrences': len(items),
                 'source_positions': [{key: item[key] for key in
                      ['source_csv_row', 'snapshot_id', 'source_month', 'page', 'item_index']} for item in items],
                 'source_pages': len({(item['snapshot_id'], item['page']) for item in items}),
                 'cancelled': cancelled, 'previous_full_payload_occurrences': previous[signature],
                 'same_multiplicity_in_previous_snapshot': previous[signature] == len(items),
                 'observation': 'same_reported_values_at_distinct_source_positions',
                 'transaction_identity_proven': False,
                 'decision': 'retain_cancelled_outside_inputs' if cancelled else 'retain_and_quarantine_entire_group'}
        groups.append(group)
    clean_groups = [group for group in groups if not group['cancelled']]
    cancelled_groups = [group for group in groups if group['cancelled']]
    coarse = defaultdict(list)
    for item in occurrences:
        if not is_cancelled(item['row']):
            coarse[tuple(item['row'][key].strip() for key in COARSE_FIELDS)].append(item)
    collisions = [items for items in coarse.values() if len({canonical(item['row'], fields) for item in items}) > 1]
    differences = Counter(key for items in collisions for key in fields
                          if len({item['row'].get(key, '').strip() for item in items}) > 1)
    summary = {'raw_rows_checked': len(occurrences), 'source_positions_unique': len(positions),
               'all_identical_groups': len(groups), 'clean_identical_groups': len(clean_groups),
               'clean_flagged_occurrences': len(flagged_clean_lines),
               'clean_multiplicity_histogram': dict(sorted(histogram.items())),
               'clean_source_ids_affected': len({group['reported_values']['aptSeq'] for group in clean_groups}),
               'clean_groups_all_occurrences_within_one_source_page': sum(group['source_pages'] == 1 for group in clean_groups),
               'clean_groups_with_same_previous_multiplicity': sum(group['same_multiplicity_in_previous_snapshot'] for group in clean_groups),
               'cancelled_identical_groups': len(cancelled_groups),
               'cancelled_flagged_occurrences': sum(group['occurrences'] for group in cancelled_groups),
               'coarse_key_distinct_record_collision_groups': len(collisions),
               'coarse_collision_occurrences': sum(map(len, collisions)),
               'coarse_collision_differing_field_group_counts': dict(sorted(differences.items())),
               'source_rows_deleted': 0, 'groups_collapsed': 0, 'groups_auto_released': 0,
               'independent_transactions_confirmed': False}
    return summary, groups, set(flagged_clean_lines)
