"""Review the five held identities against local building-register evidence.

Writes a 68-trade review, not a replacement training set. No network or key.
"""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from collect_building_snapshot import parse_page, validate_identity
from match_kapt_complexes import ROOT, default_source, number_key, road_key, trade_roads, write_csv


def building_key(value):
    value = str(value or '').strip()
    match = re.fullmatch(r'0*(\d+)\s*동?', value)
    return str(int(match.group(1))) if match else value


def load_snapshot(snapshot, targets_path):
    manifest = json.loads((snapshot / 'collection_manifest.json').read_text())
    if not manifest.get('complete') or manifest.get('failed_requests'):
        raise ValueError('Building snapshot is incomplete')
    if manifest['targets_sha256'] != hashlib.sha256(targets_path.read_bytes()).hexdigest():
        raise ValueError('Building query targets changed')
    targets = {t['id']: t for t in json.loads(targets_path.read_text())['targets']}
    expected = {(target, operation) for target in targets for operation in manifest['requested_operations']}
    found, rows = set(), defaultdict(list)
    for result in manifest['results']:
        pair = result['target_id'], result['operation']
        if pair in found or pair not in expected or not result['status'].startswith('complete_'):
            raise ValueError('Missing/duplicate/failed query')
        found.add(pair)
        params = {field: targets[pair[0]][field] for field in ('sigunguCd','bjdongCd','platGbCd','bun','ji')}
        if result['query'] != params:
            raise ValueError('Manifest query differs from targets')
        total = None
        for page, entry in enumerate(result['files'], 1):
            path = (snapshot / entry['path']).resolve()
            if not path.is_relative_to(snapshot.resolve()):
                raise ValueError('Invalid snapshot path')
            if hashlib.sha256(path.read_bytes()).hexdigest() != entry['sha256']:
                raise ValueError('Building evidence file changed')
            body, items = parse_page(path.read_text())
            validate_identity(items, params)
            if int(body['pageNo']) != page or (total is not None and int(body['totalCount']) != total):
                raise ValueError('Building page order/total changed')
            total = int(body['totalCount'])
            rows[pair].extend(items)
        if len(rows[pair]) != result['rows'] or len(rows[pair]) != total:
            raise ValueError('Building record count mismatch')
        keys = [str(row['mgmBldrgstPk']) for row in rows[pair]]
        if len(keys) != len(set(keys)):
            raise ValueError('Duplicate register keys')
    if found != expected:
        raise ValueError('Missing building query results')
    return manifest, targets, rows


def review(source, snapshot, targets_path, rules_path, output):
    manifest, targets, rows = load_snapshot(snapshot, targets_path)
    rules = json.loads(rules_path.read_text())['groups']
    groups = []
    for rule in rules:
        target = targets[rule['target_id']]
        titles = [r for r in rows[(target['id'], 'getBrTitleInfo')]
                  if str(r.get('mainAtchGbCd')) == '0' and r.get('mainPurpsCdNm') == '공동주택'
                  and int(r.get('hhldCnt', 0)) > 0 and r.get('useAprDay') == rule['useAprDay']]
        households = sum(int(r['hhldCnt']) for r in titles)
        if households != rule['expected_households'] or len(titles) != rule['expected_residential_buildings']:
            raise ValueError('Physical group evidence differs from reviewed expectations: ' + rule['id'])
        roads = {road_key(r.get('newPlatPlc', '')) for r in titles}
        if None in roads or len(roads) != 1:
            raise ValueError('Physical group road evidence unclear')
        group = {**rule, 'households': households, 'residential_buildings': len(titles),
                 'top_floor': max(int(r['grndFlrCnt']) for r in titles),
                 'bjd_code': target['sigunguCd'] + target['bjdongCd'],
                 'parcel': str(int(target['bun'])) + ('-' + str(int(target['ji'])) if int(target['ji']) else ''),
                 'road': next(iter(roads)), 'titles': titles}
        groups.append(group)
    with source.open(encoding='utf-8-sig', newline='') as handle:
        reader = csv.DictReader(handle)
        columns, trades = reader.fieldnames, list(reader)
    reviewed_ids = set().union(*(g['aptSeqs'] for g in groups))
    output_rows = []
    for trade in trades:
        if trade['aptSeq'] not in reviewed_ids:
            continue
        candidates = [g for g in groups if trade['aptSeq'] in g['aptSeqs']
                      and trade['sggCd'] + trade['umdCd'] == g['bjd_code']
                      and g['road'] in trade_roads([trade])]
        if len(candidates) > 1:
            candidates = [g for g in candidates if g['useAprDay'][:4] == trade['built_year']]
        if len(candidates) != 1:
            raise ValueError('Trade physical group ambiguous; manual review needed')
        group = candidates[0]
        issues = []
        if trade.get('landCd') != '1':
            issues.append('parcel_type_unverified')
        if group['parcel'] != number_key(trade['jibun']):
            issues.append('parcel_disagrees')
        if group['useAprDay'][:4] != trade['built_year']:
            issues.append('built_year_disagrees')
        dong = building_key(trade['aptDong'])
        matched_dongs = [r for r in group['titles'] if building_key(r['dongNm']) == dong]
        if dong and len(matched_dongs) != 1:
            issues.append('building_name_disagrees')
        floor_limit = int(matched_dongs[0]['grndFlrCnt']) if len(matched_dongs) == 1 else group['top_floor']
        if float(trade['floor']) > floor_limit:
            issues.append('floor_exceeds_register')
        verified = not issues
        added = {'building_review_status': 'verified_physical_group' if verified else 'review_source_conflict',
                 'building_review_issues': ' | '.join(issues),
                 'candidate_group_id': group['id'], 'candidate_parcel': group['parcel'],
                 'candidate_use_approval_date': group['useAprDay'],
                 'candidate_register_pks': ' | '.join(str(r['mgmBldrgstPk']) for r in group['titles']),
                 'building_group_id': group['id'] if verified else '',
                 'building_group_households': group['households'] if verified else '',
                 'building_group_residential_buildings': group['residential_buildings'] if verified else '',
                 'building_group_use_approval_date': group['useAprDay'] if verified else '',
                 'building_group_top_floor': group['top_floor'] if verified else '',
                 'building_register_pk': str(matched_dongs[0]['mgmBldrgstPk']) if verified and len(matched_dongs) == 1 else ''}
        output_rows.append({**trade, **added})
    output.mkdir(parents=True, exist_ok=True)
    write_csv(output / 'trade_register_review.csv', output_rows, list(output_rows[0]))
    group_rows = [{**{k: v for k, v in g.items() if k not in ('titles', 'aptSeqs', 'road')},
                   'aptSeqs': ' | '.join(g['aptSeqs']), 'road': g['road'][0] + ' ' + g['road'][1],
                   'register_pks': ' | '.join(str(r['mgmBldrgstPk']) for r in g['titles'])} for g in groups]
    write_csv(output / 'physical_groups.csv', group_rows, list(group_rows[0]))
    for operation, name in [('getBrTitleInfo', 'building_titles.csv'), ('getBrRecapTitleInfo', 'parcel_recap.csv')]:
        entries = [{'query_target': target, **r} for (target, op), values in rows.items() if op == operation for r in values]
        write_csv(output / name, entries, ['query_target'] + sorted(set().union(*(r.keys() for r in entries)) - {'query_target'}))
    original_preserved = all(all(row[k] == trade[k] for k in columns)
                             for row, trade in zip(output_rows, [r for r in trades if r['aptSeq'] in reviewed_ids]))
    if not original_preserved:
        raise ValueError('Original trade values changed')
    summary = {'generated_at': datetime.now(ZoneInfo('Asia/Seoul')).isoformat(),
               'reviewed_trade_complex_ids': len(reviewed_ids), 'reviewed_trade_rows': len(output_rows),
               'trade_status_counts': dict(Counter(r['building_review_status'] for r in output_rows)),
               'physical_groups': len(groups), 'title_rows': sum(len(v) for (t, op), v in rows.items() if op == 'getBrTitleInfo'),
               'recap_rows': sum(len(v) for (t, op), v in rows.items() if op == 'getBrRecapTitleInfo'),
               'basis_rows': sum(len(v) for (t, op), v in rows.items() if op == 'getBrBasisOulnInfo'),
               'response_pages': sum(len(r['files']) for r in manifest['results']),
               'original_trade_columns_preserved': original_preserved, 'kapt_mapping_changed': False,
               'model_retrained': False, 'unit_area_verified': False,
               'rules_sha256': hashlib.sha256(rules_path.read_bytes()).hexdigest(),
               'snapshot_manifest_sha256': hashlib.sha256((snapshot / 'collection_manifest.json').read_bytes()).hexdigest(),
               'warning': 'Physical residential groups differ from management units. This is a five-identity pilot, not full-region coverage or historical feature validation.'}
    (output / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=default_source())
    parser.add_argument('--snapshot', type=Path, default=ROOT / 'data/external/building_review_20261027')
    parser.add_argument('--targets', type=Path, default=ROOT / 'data/reviews/building_review_targets_20261027.json')
    parser.add_argument('--rules', type=Path, default=ROOT / 'data/reviews/building_identity_rules_20261027.json')
    parser.add_argument('--output', type=Path, default=ROOT / 'reports/building_review_20261027')
    args = parser.parse_args()
    review(args.source, args.snapshot, args.targets, args.rules, args.output)
