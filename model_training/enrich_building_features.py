"""Prepare parcel queries and conservatively join physical building evidence.

python3 model_training/enrich_building_features.py prepare
python3 model_training/enrich_building_features.py enrich
No API key is needed here. Online downloads use collect_building_snapshot.py.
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

from collect_building_snapshot import PARAMS, parse_page, validate_identity
from match_kapt_complexes import ROOT, basis_parcel, digest, number_key, road_key, trade_roads, write_csv
from review_building_registers import building_key

IDENTITY_FIELDS = ('aptSeq', 'aptNm', 'sggCd', 'umdCd', 'landCd', 'jibun',
                   'roadNm', 'roadNmBonbun', 'roadNmBubun', 'built_year', 'aptDong', 'area', 'floor')


def read_csv(path):
    with path.open(encoding='utf-8-sig', newline='') as handle:
        return list(csv.DictReader(handle))


def identity_digest(rows):
    return digest(sorted(tuple(row.get(k, '') for k in IDENTITY_FIELDS) for row in rows))


def prepare(mapping_path, source, kapt_snapshot, output):
    mapping = read_csv(mapping_path)
    accepted = {r['aptSeq']: r for r in mapping if r['kaptCode'] and r['match_status'].startswith('matched_')}
    trades = read_csv(source)
    for trade in trades:
        if trade['aptSeq'] in accepted and trade.get('kapt_code') != accepted[trade['aptSeq']]['kaptCode']:
            raise ValueError('Trade K-APT identity differs from mapping')
    queries = {}
    def add(seq, bjd, mountain, parcel, origin):
        normalized = number_key(parcel)
        if not re.fullmatch(r'\d{10}', bjd) or not normalized:
            raise ValueError('Invalid parcel identity: ' + seq)
        main, _, sub = normalized.partition('-')
        if int(main) > 9999 or (sub and int(sub) > 9999):
            raise ValueError('Unsupported parcel number: ' + seq)
        params = dict(sigunguCd=bjd[:5], bjdongCd=bjd[5:], platGbCd='1' if mountain else '0',
                      bun=main.zfill(4), ji=(sub or '0').zfill(4))
        query_id = 'p_' + '_'.join(params[k] for k in PARAMS)
        target = queries.setdefault(query_id, dict(id=query_id, name=accepted[seq]['aptNm'],
                                                  aptSeqs=[], origins=[], **params))
        if seq not in target['aptSeqs']:
            target['aptSeqs'].append(seq)
        entry = {'aptSeq': seq, 'origin': origin}
        if entry not in target['origins']:
            target['origins'].append(entry)
    for row in trades:
        if row['aptSeq'] in accepted:
            if row.get('landCd') not in ('1', '2'):
                raise ValueError('Trade parcel type needs review: ' + row['aptSeq'])
            add(row['aptSeq'], row['sggCd'] + row['umdCd'], row['landCd'] == '2', row['jibun'], 'trade')
    for seq, row in accepted.items():
        item = json.loads((kapt_snapshot / 'basis' / (row['kaptCode'] + '.json')).read_text())['response']['body']['item']
        parcel = basis_parcel(item)
        if parcel:
            add(seq, *parcel, 'kapt')
    document = {'scope': 'Current accepted K-APT trade identities only; no changes to management-code mapping or training.',
                'prepared_at': datetime.now(ZoneInfo('Asia/Seoul')).isoformat(),
                'matched_complex_ids': len(accepted), 'matched_trade_rows': sum(r['aptSeq'] in accepted for r in trades),
                'mapping_sha256': digest(mapping), 'source_identity_sha256': identity_digest(trades),
                'targets': [queries[k] for k in sorted(queries)]}
    if output.exists():
        previous = json.loads(output.read_text())
        candidate = {**document, 'prepared_at': previous.get('prepared_at')}
        if candidate == previous:
            document = previous
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(document, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({k:v for k,v in document.items() if k != 'targets'}, ensure_ascii=False, indent=2))
    print('Unique parcel queries:', len(queries))
    return document


def nonnegative_integer(value):
    try:
        number = float(str(value).strip())
        return int(number) if number >= 0 and number.is_integer() else None
    except (ValueError, TypeError, OverflowError):
        return None


def approval_date(value):
    value = str(value or '').strip()
    if not re.fullmatch(r'\d{8}', value):
        return ''
    try:
        datetime.strptime(value, '%Y%m%d')
    except ValueError:
        return ''
    return value


def load_evidence(snapshot, document):
    """Validate every saved successful query; preserve failed-query identities."""
    manifest = json.loads((snapshot / 'collection_manifest.json').read_text())
    targets = {t['id']: t for t in document['targets']}
    expected = {(t, op) for t in targets for op in ('getBrTitleInfo', 'getBrRecapTitleInfo')}
    if set(manifest['requested_operations']) != {'getBrTitleInfo', 'getBrRecapTitleInfo'}:
        raise ValueError('Expected title and recap operations only')
    records, failures, seen = {}, {}, set()
    for result in manifest['results']:
        pair = result['target_id'], result['operation']
        if pair not in expected or pair in seen:
            raise ValueError('Unknown/duplicate query in snapshot')
        seen.add(pair)
        params = {k: targets[pair[0]][k] for k in PARAMS}
        if params != result['query']:
            raise ValueError('Query identity changed')
        if result['status'] == 'failed':
            failures[pair] = result.get('error', 'unspecified error')
            continue
        if not result['status'].startswith('complete_'):
            raise ValueError('Unknown query completion status')
        rows, expected_total = [], None
        for page, entry in enumerate(result['files'], 1):
            path = (snapshot / entry['path']).resolve()
            if not path.is_relative_to(snapshot.resolve()):
                raise ValueError('Unsafe evidence path')
            if hashlib.sha256(path.read_bytes()).hexdigest() != entry['sha256']:
                raise ValueError('Evidence bytes changed')
            body, items = parse_page(path.read_text())
            validate_identity(items, params)
            if int(body.get('pageNo', 0)) != page or int(body.get('numOfRows', 0)) != 100:
                raise ValueError('Unexpected page identity')
            total = int(body['totalCount'])
            if expected_total is not None and total != expected_total:
                raise ValueError('Total changed between pages')
            expected_total = total
            rows.extend(items)
        if len(rows) != expected_total or len(rows) != result['rows']:
            raise ValueError('Incomplete query evidence')
        pks = [str(r['mgmBldrgstPk']) for r in rows]
        if len(pks) != len(set(pks)):
            raise ValueError('Duplicate register PK')
        records[pair] = rows
    if seen != expected:
        raise ValueError('Collection did not attempt every query')
    if len(failures) != manifest['failed_requests']:
        raise ValueError('Failure count differs from manifest')
    if len(records) != manifest['complete_requests'] or manifest['complete'] != (not failures):
        raise ValueError('Completion flags disagree with query evidence')
    return manifest, records, failures


def residential(row):
    """Positive household count excludes parking, shops and ancillary structures."""
    return (str(row.get('mainAtchGbCd')) == '0' and row.get('mainPurpsCdNm') == '공동주택'
            and (nonnegative_integer(row.get('hhldCnt')) or 0) > 0)


def group_scope(titles, recap, kapt, recap_failed=False):
    households = sum(nonnegative_integer(r['hhldCnt']) for r in titles)
    issues = []
    expected_households = nonnegative_integer(kapt.get('kapt_households'))
    expected_buildings = nonnegative_integer(kapt.get('kapt_buildings'))
    if not expected_households:
        issues.append('kapt_households_missing')
    elif households != expected_households:
        issues.append('kapt_households_disagrees')
    if not expected_buildings:
        issues.append('kapt_buildings_missing')
    elif len(titles) != expected_buildings:
        issues.append('kapt_residential_buildings_disagrees')
    if recap_failed:
        issues.append('recap_query_failed')
    elif len(recap) > 1:
        issues.append('multiple_parcel_recaps')
    elif len(recap) == 1:
        if nonnegative_integer(recap[0].get('hhldCnt')) != households:
            issues.append('recap_households_disagrees')
    elif len(titles) > 1:
        issues.append('missing_recap_for_multiple_buildings')
    return households, issues


BUILDING_FIELDS = ('bld_register_pk', 'bld_building_name', 'bld_dong_name',
                   'bld_use_approval_date', 'bld_building_households', 'bld_building_top_floor')
GROUP_FIELDS = ('bld_group_id', 'bld_group_households', 'bld_group_residential_buildings',
                'bld_group_top_floor', 'bld_group_use_approval_date')


def match_trade(trade, targets, evidence, failures):
    """Require an exact road, parcel, year and, when given, building label."""
    result = {field: '' for field in BUILDING_FIELDS + GROUP_FIELDS}
    result.update(bld_match_status='outside_scope', bld_match_issues='', bld_group_scope_issues='',
                  bld_candidate_register_pks='', bld_query_targets='', bld_source_files='')
    if not targets:
        return result
    result['bld_query_targets'] = ' | '.join(t['id'] for t in targets)
    all_titles = [(t, r) for t in targets for r in evidence.get((t['id'], 'getBrTitleInfo'), []) if residential(r)]
    roads = trade_roads([trade])
    candidates = [(t, r) for t, r in all_titles
                  if trade['sggCd'] + trade['umdCd'] == t['sigunguCd'] + t['bjdongCd']
                  and road_key(r.get('newPlatPlc', '')) in roads]
    result['bld_candidate_register_pks'] = ' | '.join(sorted({str(r['mgmBldrgstPk']) for t, r in candidates}))
    if not candidates:
        if any((t['id'], 'getBrTitleInfo') in failures for t in targets):
            status, issue = 'api_incomplete', 'title_query_failed'
        elif not all_titles:
            status, issue = 'no_eligible_residential_record', 'no_positive_household_residential_title'
        else:
            status, issue = 'review_source_conflict', 'road_disagrees_or_missing'
        result.update(bld_match_status=status, bld_match_issues=issue)
        return result
    dong = building_key(trade['aptDong'])
    if dong:
        filtered = [(t, r) for t, r in candidates if building_key(r.get('dongNm', '')) == dong]
        if not filtered:
            result.update(bld_match_status='review_source_conflict', bld_match_issues='building_label_disagrees')
            return result
        candidates = filtered
    if len({t['id'] for t, r in candidates}) != 1 or (dong and len(candidates) != 1):
        result.update(bld_match_status='review_ambiguous', bld_match_issues='multiple_register_candidates')
        return result
    target = candidates[0][0]
    selected = [r for t, r in candidates]
    issues = []
    parcel = str(int(target['bun'])) + ('-' + str(int(target['ji'])) if int(target['ji']) else '')
    if number_key(trade['jibun']) != parcel:
        issues.append('parcel_disagrees')
    if trade.get('landCd') not in ('1', '2') or str(int(trade['landCd']) - 1) != target['platGbCd']:
        issues.append('parcel_type_disagrees')
    dates = {approval_date(r.get('useAprDay')) for r in selected}
    if '' in dates:
        issues.append('use_approval_date_missing')
    elif {d[:4] for d in dates} != {trade['built_year']}:
        issues.append('built_year_disagrees_or_ambiguous')
    floors = [nonnegative_integer(r.get('grndFlrCnt')) for r in selected]
    if None in floors or not floors:
        issues.append('top_floor_missing')
    elif float(trade['floor']) > max(floors):
        issues.append('floor_exceeds_register')
    result['bld_source_files'] = 'responses/' + target['id'] + '/getBrTitleInfo/'
    if issues:
        result.update(bld_match_status='review_source_conflict', bld_match_issues=' | '.join(issues))
        return result
    titles = [r for r in evidence[(target['id'], 'getBrTitleInfo')] if residential(r)]
    recap = evidence.get((target['id'], 'getBrRecapTitleInfo'), [])
    households, scope_issues = group_scope(titles, recap, trade, (target['id'], 'getBrRecapTitleInfo') in failures)
    result['bld_group_scope_issues'] = ' | '.join(scope_issues)
    if not scope_issues:
        all_floors = [nonnegative_integer(r.get('grndFlrCnt')) for r in titles]
        all_dates = {approval_date(r.get('useAprDay')) for r in titles}
        result.update(bld_group_id=target['id'], bld_group_households=households,
                      bld_group_residential_buildings=len(titles),
                      bld_group_top_floor=max(all_floors) if None not in all_floors else '',
                      bld_group_use_approval_date=next(iter(all_dates)) if len(all_dates) == 1 and '' not in all_dates else '')
    if len(selected) == 1:
        title = selected[0]
        result.update(bld_register_pk=str(title['mgmBldrgstPk']), bld_building_name=title.get('bldNm', ''),
                      bld_dong_name=title.get('dongNm', ''), bld_use_approval_date=approval_date(title['useAprDay']),
                      bld_building_households=nonnegative_integer(title['hhldCnt']),
                      bld_building_top_floor=nonnegative_integer(title.get('grndFlrCnt')))
        result['bld_match_status'] = 'matched_building_only' if scope_issues else 'matched_building_and_group'
    else:
        result['bld_match_status'] = 'review_group_scope' if scope_issues else 'matched_group_only'
    return result


def enrich(source, mapping_path, targets_path, snapshot, output):
    trades, mapping = read_csv(source), read_csv(mapping_path)
    document = json.loads(targets_path.read_text())
    if document['source_identity_sha256'] != identity_digest(trades) or document['mapping_sha256'] != digest(mapping):
        raise ValueError('Source identities or K-APT mapping changed; prepare/review targets again')
    manifest, evidence, failures = load_evidence(snapshot, document)
    if manifest['targets_sha256'] != hashlib.sha256(targets_path.read_bytes()).hexdigest():
        raise ValueError('Snapshot target file changed')
    accepted = {r['aptSeq']: r for r in mapping if r['kaptCode'] and r['match_status'].startswith('matched_')}
    for trade in trades:
        if trade['aptSeq'] in accepted and trade.get('kapt_code') != accepted[trade['aptSeq']]['kaptCode']:
            raise ValueError('Trade K-APT identity differs from mapping')
    by_seq = defaultdict(list)
    for target in document['targets']:
        for seq in target['aptSeqs']:
            if seq not in accepted:
                raise ValueError('Target includes an unaccepted K-APT identity')
            by_seq[seq].append(target)
    if set(by_seq) != set(accepted):
        raise ValueError('Query scope omits accepted identities')
    enriched = [{**trade, **match_trade(trade, by_seq.get(trade['aptSeq'], []), evidence, failures)} for trade in trades]
    group_users = defaultdict(set)
    for row in enriched:
        if row['bld_group_id']:
            group_users[row['bld_group_id']].add(row['aptSeq'])
    for row in enriched:
        if row['bld_group_id'] and len(group_users[row['bld_group_id']]) > 1:
            for field in GROUP_FIELDS:
                row[field] = ''
            row['bld_group_scope_issues'] += (' | ' if row['bld_group_scope_issues'] else '') + 'shared_physical_group'
            row['bld_match_status'] = 'matched_building_only' if row['bld_register_pk'] else 'review_group_scope'
    originals = list(trades[0])
    if len(enriched) != len(trades) or not all(all(a[k] == b[k] for k in originals) for a, b in zip(trades, enriched)):
        raise ValueError('Original rows or values changed')
    output.mkdir(parents=True, exist_ok=True)
    write_csv(output / 'trades_enriched_building.csv', enriched, list(enriched[0]))
    selected = [r for r in enriched if r['aptSeq'] in accepted]
    review_rows = [r for r in selected if not r['bld_match_status'].startswith('matched_') or r['bld_group_scope_issues']]
    write_csv(output / 'trade_review.csv', review_rows, list(enriched[0]))
    inventories = []
    for seq, record in sorted(accepted.items()):
        rows = [r for r in selected if r['aptSeq'] == seq]
        statuses = Counter(r['bld_match_status'] for r in rows)
        scope_counts = Counter(issue for r in rows for issue in r['bld_group_scope_issues'].split(' | ') if issue)
        inventories.append({'aptSeq': seq, 'aptNm': record['aptNm'], 'kaptCode': record['kaptCode'],
                            'trade_count': len(rows), 'matched_trades': sum(r['bld_match_status'].startswith('matched_') for r in rows),
                            'building_matched_trades': sum(bool(r['bld_register_pk']) for r in rows),
                            'group_matched_trades': sum(bool(r['bld_group_id']) for r in rows),
                            'status_counts': json.dumps(statuses, ensure_ascii=False, sort_keys=True),
                            'source_issues': ' | '.join(sorted(set(i for r in rows for i in r['bld_match_issues'].split(' | ') if i))),
                            'group_scope_issues': ' | '.join(sorted(scope_counts)),
                            'candidate_targets': ' | '.join(t['id'] for t in by_seq[seq])})
    write_csv(output / 'complex_review.csv', inventories, list(inventories[0]))
    titles = [{'query_target': target, **r} for (target, op), rows in evidence.items() if op == 'getBrTitleInfo' for r in rows]
    if titles:
        write_csv(output / 'building_titles.csv', titles, ['query_target'] + sorted(set().union(*(r.keys() for r in titles)) - {'query_target'}))
    parcel_inventory = []
    for target in document['targets']:
        raw_titles = evidence.get((target['id'], 'getBrTitleInfo'), [])
        homes = [r for r in raw_titles if residential(r)]
        recaps = evidence.get((target['id'], 'getBrRecapTitleInfo'), [])
        parcel_inventory.append({'query_target': target['id'], 'aptSeqs': ' | '.join(target['aptSeqs']),
            'name': target['name'], **{k:target[k] for k in PARAMS},
            'title_query_status': 'failed' if (target['id'], 'getBrTitleInfo') in failures else 'complete',
            'title_records': len(raw_titles), 'residential_buildings': len(homes),
            'residential_households': sum(nonnegative_integer(r['hhldCnt']) for r in homes),
            'residential_approval_dates': ' | '.join(sorted({str(r.get('useAprDay','')).strip() for r in homes})),
            'recap_query_status': 'failed' if (target['id'], 'getBrRecapTitleInfo') in failures else 'complete',
            'recap_records': len(recaps), 'recap_household_values': ' | '.join(str(r.get('hhldCnt','')) for r in recaps),
            'all_title_purpose_counts': json.dumps(Counter(r.get('mainPurpsCdNm','') for r in raw_titles), ensure_ascii=False, sort_keys=True),
            'residential_register_pks': ' | '.join(str(r['mgmBldrgstPk']) for r in homes)})
    write_csv(output / 'parcel_inventory.csv', parcel_inventory, list(parcel_inventory[0]))
    summary = {'generated_at': datetime.now(ZoneInfo('Asia/Seoul')).isoformat(),
               'scope_complex_ids': len(accepted), 'scope_trade_rows': len(selected), 'total_trade_rows': len(trades),
               'queried_parcels': len(document['targets']), 'complete_queries': manifest['complete_requests'],
               'failed_queries': len(failures), 'collection_complete': manifest['complete'],
               'title_records': len(titles), 'scope_status_counts': dict(Counter(r['bld_match_status'] for r in selected)),
               'matched_trade_rows': sum(r['bld_match_status'].startswith('matched_') for r in selected),
               'building_feature_rows': sum(bool(r['bld_register_pk']) for r in selected),
               'group_feature_rows': sum(bool(r['bld_group_id']) for r in selected),
               'outside_scope_trade_rows': len(trades) - len(selected),
               'complexes_with_any_features': sum(r['matched_trades'] > 0 for r in inventories),
               'complexes_with_all_trades_matched': sum(r['matched_trades'] == r['trade_count'] for r in inventories),
               'original_values_preserved': True, 'kapt_mapping_changed': False, 'model_retrained': False,
               'matching_uses_prices': False, 'unit_area_verified': False, 'historical_availability_verified': False,
               'targets_sha256': hashlib.sha256(targets_path.read_bytes()).hexdigest(),
               'snapshot_manifest_sha256': hashlib.sha256((snapshot / 'collection_manifest.json').read_bytes()).hexdigest()}
    (output / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['prepare', 'enrich'])
    parser.add_argument('--mapping', type=Path, default=ROOT / 'reports/kapt_review_20261027/complex_mapping.csv')
    parser.add_argument('--source', type=Path, default=ROOT / 'reports/kapt_review_20261027/trades_enriched_snapshot.csv')
    parser.add_argument('--kapt-snapshot', type=Path, default=ROOT / 'data/external/kapt_20261026')
    parser.add_argument('--targets', type=Path, default=ROOT / 'data/reviews/building_targets_20261028.json')
    parser.add_argument('--snapshot', type=Path, default=ROOT / 'data/external/building_20261028')
    parser.add_argument('--output', type=Path, default=ROOT / 'reports/building_enrichment_20261028')
    args = parser.parse_args()
    if args.action == 'prepare':
        prepare(args.mapping, args.source, args.kapt_snapshot, args.targets)
    else:
        enrich(args.source, args.mapping, args.targets, args.snapshot, args.output)
