"""Resolve selection holds with scoped, hash-checked official building evidence.

Preserve public IDs and reported years; never merge trades or management codes.
"""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re

from collect_building_snapshot import PARAMS, parse_page, validate_identity
from compare_public_features import ROOT, read_rows
from match_kapt_complexes import road_key, trade_roads
from prepare_apartment_catalog import CATALOG as ORIGINAL, MANIFEST as ORIGINAL_MANIFEST, build_catalog, text
from prepare_history_dataset import OUTPUT
from prepare_public_road_attributes import COLLECTION
from review_building_registers import building_key as numeric_building_key

RULES = 'data/reviews/apartment_identity_rules_20261102.json'
CATALOG = 'data/processed/apartment_catalog_reviewed_20261102.json'
REPORT = 'reports/apartment_identity_review_20261102'
MANIFEST = REPORT + '/catalog_validation.json'


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def building_key(value):
    value = str(value or '').strip()
    letter = re.fullmatch(r'([A-Za-z])\s*동?', value)
    return letter.group(1).upper() if letter else numeric_building_key(value)


def load_scoped(root, source, target_id, pins):
    root = Path(root).resolve()
    snapshot, target_path = root / source['snapshot'], root / source['targets']
    manifest_path = snapshot / 'collection_manifest.json'
    manifest = json.loads(manifest_path.read_text())
    if not manifest['complete'] or manifest['failed_requests'] or manifest['targets_sha256'] != digest(target_path):
        raise ValueError('Incomplete or changed register source')
    targets = [t for t in json.loads(target_path.read_text())['targets'] if t['id'] == target_id]
    if len(targets) != 1:
        raise ValueError('Unknown register target')
    target = targets[0]
    pins[str(manifest_path.relative_to(root))] = digest(manifest_path)
    pins[str(target_path.relative_to(root))] = digest(target_path)
    result = {}
    for operation in ['getBrTitleInfo', 'getBrRecapTitleInfo']:
        entries = [r for r in manifest['results'] if (r['target_id'], r['operation']) == (target_id, operation)]
        if len(entries) != 1 or not entries[0]['status'].startswith('complete_'):
            raise ValueError('Missing or repeated title/recap query')
        entry, rows, total = entries[0], [], None
        params = {field: target[field] for field in PARAMS}
        if entry['query'] != params or not entry['files']:
            raise ValueError('Query identity mismatch')
        for page, file in enumerate(entry['files'], 1):
            path = (snapshot / file['path']).resolve()
            if not path.is_relative_to(snapshot.resolve()) or digest(path) != file['sha256']:
                raise ValueError('Changed or invalid response file')
            body, items = parse_page(path.read_text())
            validate_identity(items, params)
            if (int(body['pageNo']) != page or int(body['numOfRows']) != 100
                    or total is not None and int(body['totalCount']) != total):
                raise ValueError('Register pagination mismatch')
            total = int(body['totalCount']); rows.extend(items)
            pins[str(path.relative_to(root))] = digest(path)
        if len(rows) != total or len(rows) != entry['rows'] or len({str(r['mgmBldrgstPk']) for r in rows}) != len(rows):
            raise ValueError('Incomplete or duplicate register rows')
        result[operation] = rows
    return target, result, manifest['retrieved_at']


def verify_group(rule, rows, target, titles, parcel_id_counts):
    residential = [r for r in titles if str(r.get('mainAtchGbCd')) == '0'
                   and r.get('mainPurpsCdNm') == '공동주택' and int(r.get('hhldCnt') or 0) > 0]
    expected = set(rule['expected_dongs'])
    selected = [r for r in residential if building_key(r.get('dongNm')) in expected]
    if (not selected or len(selected) != len(expected)
            or {building_key(r['dongNm']) for r in selected} != expected
            or sum(int(r['hhldCnt']) for r in selected) != rule['expected_households']):
        raise ValueError('Reviewed residential group changed')
    dates = {str(r.get('useAprDay', '')).strip() for r in selected}
    key = (target['sigunguCd'], target['bjdongCd'], int(target['bun']), int(target['ji']))
    missing_year = dates == {''}
    if missing_year:
        # A missing date is never treated as evidence of 1988. Selection identity
        # may use one uniquely identified building on a distinct parcel instead.
        if (not rule['allow_missing_approval_date'] or len(expected) != 1
                or parcel_id_counts[key] != 1 or any(not building_key(r.get('aptDong')) for r in rows)):
            raise ValueError('Missing approval date cannot resolve a shared/ambiguous group')
    elif rule['allow_missing_approval_date'] or dates != {rule['approval_date']}:
        raise ValueError('Approval dates conflict with the reviewed rule')
    official_roads = {road_key(r.get('newPlatPlc', '')) for r in selected}
    if None in official_roads or len(official_roads) != 1 or trade_roads(rows) != official_roads:
        raise ValueError('Trade and building roads differ')
    for row in rows:
        if (row['sggCd'] != target['sigunguCd'] or row['umdCd'] != target['bjdongCd']
                or row['landCd'] != '1' or target['platGbCd'] != '0'
                or int(row['bonbun']) != int(target['bun']) or int(row['bubun']) != int(target['ji'])):
            raise ValueError('Trade and building parcels differ')
        if not missing_year and str(row['buildYear']) != rule['approval_date'][:4]:
            raise ValueError('Reported year disagrees with register approval year')
        dong = building_key(row.get('aptDong'))
        matched = [r for r in selected if building_key(r['dongNm']) == dong]
        if dong and len(matched) != 1:
            raise ValueError('Trade building label has no unique register match')
        limit = int(matched[0]['grndFlrCnt']) if matched else max(int(r['grndFlrCnt']) for r in selected)
        if float(row['floor']) > limit:
            raise ValueError('Trade exceeds register building height')
    return selected, not missing_year


def review(raw_path, root=ROOT):
    root, raw_path = Path(root).resolve(), Path(raw_path)
    if (root / CATALOG).exists() or (root / MANIFEST).exists():
        raise ValueError('Read the archived review; overwrites are prohibited')
    collection = json.loads((root / COLLECTION).read_text())
    if digest(raw_path) != collection['source_sha256'] or digest(root / OUTPUT) != collection['prepared_sha256']:
        raise ValueError('Public trade snapshot changed')
    raw, clean = read_rows(raw_path), read_rows(root / OUTPUT)
    original = json.loads((root / ORIGINAL).read_text())
    rebuilt, _ = build_catalog(clean, raw)
    if rebuilt != original['items']:
        raise ValueError('Original catalog no longer matches public source identities')
    document = json.loads((root / RULES).read_text())
    rules = document['groups']
    if len({r['apartment_id'] for r in rules}) != len(rules):
        raise ValueError('Duplicate review rules')
    held = {r['apartment_id'] for r in original['items'] if r['selection_status'] == 'review_required'}
    if {r['apartment_id'] for r in rules} != held:
        raise ValueError('Review rules must cover exactly the original held IDs')
    profiles, parcel_ids = defaultdict(list), defaultdict(set)
    for row in clean:
        if row['contract_date'] >= '2026-07-01':
            continue
        item = raw[int(row['source_csv_row']) - 2]
        profiles[item['aptSeq']].append(item)
        parcel_ids[(item['sggCd'], item['umdCd'], int(item['bonbun']), int(item['bubun']))].add(item['aptSeq'])
    pins = {name: digest(root / name) for name in [RULES, ORIGINAL, ORIGINAL_MANIFEST, OUTPUT]}
    groups, seen_pks, cache, covered_pks = {}, set(), {}, defaultdict(set)
    for rule in rules:
        pair = rule['source'], rule['target']
        if pair not in cache:
            cache[pair] = load_scoped(root, document['sources'][pair[0]], pair[1], pins)
        target, evidence, retrieved = cache[pair]
        rows = profiles[rule['apartment_id']]
        selected, year_verified = verify_group(rule, rows, target, evidence['getBrTitleInfo'],
                                              {key: len(ids) for key, ids in parcel_ids.items()})
        pks = {str(r['mgmBldrgstPk']) for r in selected}
        if seen_pks & pks:
            raise ValueError('Two public IDs were assigned overlapping physical building keys')
        seen_pks.update(pks); covered_pks[pair].update(pks)
        names = sorted({text(str(r.get('bldNm', ''))) for r in selected} - {''})
        groups[rule['apartment_id']] = {'display_name': rule['display_name'], 'official_building_names': names,
            'register_pks': sorted(pks), 'building_dongs': sorted(rule['expected_dongs']),
            'households': rule['expected_households'], 'source': rule['source'], 'target': rule['target'],
            'source_retrieved_at': retrieved, 'development_rows_checked': len(rows),
            'approval_year_verified': year_verified, 'approval_date': rule['approval_date'] if year_verified else None,
            'reported_year': int(rows[0]['buildYear']), 'reported_year_changed': False,
            'missing_trade_building_label_rows': sum(not building_key(r.get('aptDong')) for r in rows),
            'interpretation': 'Selection group only; no public-ID merge, ownership verification or management-code assignment.'}
    for pair, (_, evidence, _) in cache.items():
        expected_pks = {str(r['mgmBldrgstPk']) for r in evidence['getBrTitleInfo']
                        if str(r.get('mainAtchGbCd')) == '0' and r.get('mainPurpsCdNm') == '공동주택'
                        and int(r.get('hhldCnt') or 0) > 0}
        if covered_pks[pair] != expected_pks:
            raise ValueError('A scoped parcel contains unreviewed residential buildings')
    items = []
    for old in original['items']:
        item = {**old, 'display_name': old['name'], 'aliases': [old['name']], 'identity_review_status': 'not_individually_reviewed'}
        if old['apartment_id'] in groups:
            group = groups[old['apartment_id']]
            item.update(display_name=group['display_name'], aliases=sorted(set([old['name'], group['display_name'], *group['official_building_names']])),
                        selection_status='selectable', review_reasons=[],
                        identity_review_status='selection_group_reviewed' if group['approval_year_verified'] else 'selection_group_reviewed_year_unavailable')
        items.append(item)
    labels = [(i['dong_code'], i['display_name'], i['built_year']) for i in items if i['selection_status'] == 'selectable']
    if len(labels) != len(set(labels)):
        raise ValueError('Reviewed selection labels still collide')
    aliases = defaultdict(set)
    for item in items:
        for alias in item['aliases']:
            aliases[text(alias)].add(item['apartment_id'])
    report = {'reviewed_ids': sorted(groups), 'groups': groups,
              'shared_aliases': {alias: sorted(ids) for alias, ids in aliases.items() if len(ids) > 1},
              'alias_policy': 'Shared aliases return multiple labeled results; never choose or merge an ID automatically.',
              'inputs_sha256': pins, 'expanded_raw_source_sha256': collection['source_sha256'],
              'original_ids_preserved': True, 'trade_rows_merged': 0, 'kapt_mapping_changed': False,
              'model_training_performed': False, 'restricted_inputs_read': False}
    artifact = {**{k: v for k, v in original.items() if k != 'items'}, 'schema_version': 2,
                'catalog_version': '20261102-reviewed', 'items': items}
    (root / CATALOG).write_text(json.dumps(artifact, ensure_ascii=False, indent=2) + '\n')
    folder = root / REPORT; folder.mkdir(parents=True, exist_ok=True)
    (folder / 'review.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    manifest = json.loads((root / ORIGINAL_MANIFEST).read_text())
    manifest.update(apartment_ids=len(items), selectable_ids=len(labels), review_required_ids=len(items)-len(labels),
        reviewed_ids=sorted(groups), review_reason_counts={}, catalog_version='20261102-reviewed',
        catalog_sha256=digest(root / CATALOG), review_sha256=digest(folder / 'review.json'),
        original_catalog_sha256=digest(root / ORIGINAL), approval_year_unavailable_ids=sorted(k for k,v in groups.items() if not v['approval_year_verified']))
    (root / MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
    print('Reviewed public IDs:', len(groups), '; selectable:', len(labels), '; missing register approval year:', len(manifest['approval_year_unavailable_ids']))
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=ROOT / '.work/trade-history-20261031/collection/apt_trade_heungdeok_raw.csv')
    try:
        review(parser.parse_args().source)
    except (ValueError, KeyError, OSError, TypeError):
        raise SystemExit('Identity review stopped: check pinned public sources and explicit rules; no source rows printed.') from None
