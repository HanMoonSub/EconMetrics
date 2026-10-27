"""Match downloaded K-APT snapshots to transaction complexes without using prices.

Uses only local files; no API keys or network access. Run from the project root:
python3 model_training/match_kapt_complexes.py
"""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime
from difflib import SequenceMatcher
import hashlib
import json
from pathlib import Path
import re
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
FEATURE_MAP = {'kaptdaCnt': 'households', 'kaptDongCnt': 'buildings',
               'codeHeatNm': 'heating', 'codeHallNm': 'hall_type',
               'codeSaleNm': 'sale_type', 'kaptUsedate': 'use_approval_date',
               'kaptTopFloor': 'top_floor', 'kaptBaseFloor': 'basement_floors',
               'kaptBcompany': 'builder', 'kaptTarea': 'total_floor_area'}


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(',', ':')).encode()).hexdigest()


def trade_identity_digest(rows):
    """Bind a review to identity evidence, including mixed-building groups, never price."""
    fields = ('aptSeq', 'aptNm', 'sggCd', 'umdCd', 'jibun', 'roadNm',
              'roadNmBonbun', 'roadNmBubun', 'built_year', 'aptDong', 'area')
    return digest(sorted(tuple(row.get(field, '') for field in fields) for row in rows))


def apply_reviews(path, mapping, groups, listing, good):
    """Apply snapshot-bound case decisions without relaxing automatic matching rules."""
    document = json.loads(path.read_text())
    if document.get('schema_version') != 1:
        raise ValueError('Unsupported review schema')
    if document.get('snapshot_sha256') != digest({'listing': listing, 'basis': good}):
        raise ValueError('Review snapshot changed; review the new evidence first')
    cases = document['cases']
    by_seq = {row['aptSeq']: row for row in mapping}
    seen = set()
    for case in cases:
        seq = case['aptSeq']
        if seq in seen or seq not in by_seq:
            raise ValueError('Duplicate or unknown review aptSeq: ' + seq)
        seen.add(seq)
        record = by_seq[seq]
        if not record['match_status'].startswith('review_'):
            raise ValueError('Review must refer to an unresolved conflict: ' + seq)
        if (case['expected_status'] != record['match_status'] or
                case['expected_proposed_kaptCode'] != record['proposed_kaptCode'] or
                case['trade_identity_sha256'] != trade_identity_digest(groups[seq])):
            raise ValueError('Stale review identity or automatic result: ' + seq)
        decision = case['decision']
        if decision not in ('accept_identity', 'hold'):
            raise ValueError('Unsupported review decision: ' + seq)
        withheld = case.get('withheld_fields', [])
        if len(withheld) != len(set(withheld)) or set(withheld) - set(FEATURE_MAP):
            raise ValueError('Unknown or duplicate withheld K-APT fields: ' + seq)
        if not case.get('reason') or not case.get('next_action'):
            raise ValueError('Review explanation is required: ' + seq)
        evidence = case.get('evidence', [])
        urls = [item['url'] for item in evidence]
        if any(not url.startswith('https://') for url in urls):
            raise ValueError('Evidence must have an HTTPS URL: ' + seq)
        if decision == 'accept_identity':
            # This review format resolves a single contradictory address only.
            # Ambiguous groups/shared management codes need a separate scoped design.
            code = case['kaptCode']
            if (record['match_status'] != 'review_partial_address_conflict' or
                    not code or code != record['proposed_kaptCode'] or code not in good):
                raise ValueError('Review cannot bypass ambiguity/shared-code guards: ' + seq)
            if not evidence or any(not item.get('observation') for item in evidence):
                raise ValueError('Accepted identity needs cited observations: ' + seq)
            record['kaptCode'] = code
            record['match_status'] = 'matched_reviewed_identity'
            record['match_method'] += ';case_review'
        elif case.get('kaptCode'):
            raise ValueError('Held review cannot assign a K-APT code: ' + seq)
        record.update(review_decision=decision, review_reason=case['reason'],
                      review_evidence_urls=' | '.join(urls),
                      withheld_fields=' | '.join(withheld), review_date=document['review_date'])
    # Never let an override introduce an accepted many-to-one mapping.
    assigned = [row['kaptCode'] for row in mapping if row['kaptCode']]
    if len(assigned) != len(set(assigned)):
        raise ValueError('Reviewed results introduce a shared K-APT code')
    return document


def default_source():
    """Support the existing GitHub layout and this local analysis workspace."""
    candidates = [
        ROOT / 'model_training/data/apt_trade_heungdeok_clean.csv',
        ROOT / 'data/processed/apt_trade_heungdeok_clean.csv',
    ]
    return next((path for path in candidates if path.is_file()), candidates[0])


def name_key(value):
    value = unicodedata.normalize('NFKC', str(value or '')).lower()
    value = re.sub(r'\(주\)|주식회사|아파트', '', value)
    return re.sub(r'[^가-힣a-z0-9]', '', value)


def integer_text(value):
    try:
        return str(int(float(value)))
    except (ValueError, TypeError):
        return ''


def number_key(value):
    match = re.fullmatch(r'\s*(\d+)(?:-(\d+))?\s*', str(value or ''))
    if not match:
        return ''
    main, sub = match.groups()
    return integer_text(main) + ('-' + integer_text(sub) if sub and int(sub) else '')


def road_key(value):
    found = re.search(r'(\S+(?:로|길))\s+(\d+(?:-\d+)?)(?:\s|$)', value or '')
    return (found.group(1), number_key(found.group(2))) if found else None


def trade_roads(rows):
    found = set()
    for row in rows:
        main = integer_text(row.get('roadNmBonbun'))
        sub = integer_text(row.get('roadNmBubun'))
        if row.get('roadNm') and main and main != '0':
            found.add((row['roadNm'].strip(), main + ('-' + sub if sub and sub != '0' else '')))
    return found


def basis_parcel(item):
    # Take the lot number immediately after the locality, not digits in apt names.
    found = re.search(r'(?:동|리|가)\s+(산\s*)?(\d+(?:-\d+)?)(?:\s|$)', item.get('kaptAddr') or '')
    if not found:
        return None
    # Mountain lots require a separate flag; do not equate them with ordinary lots.
    return (item.get('bjdCode', ''), bool(found.group(1)), number_key(found.group(2)))


def write_csv(path, rows, columns):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)


def build(source, snapshot, output, reviews=None):
    with source.open(encoding='utf-8-sig', newline='') as handle:
        reader = csv.DictReader(handle)
        original_columns = reader.fieldnames
        trades = list(reader)
    groups = defaultdict(list)
    for row in trades:
        if not row['aptSeq']:
            raise ValueError('A transaction is missing aptSeq')
        groups[row['aptSeq']].append(row)
    response = json.loads((snapshot / 'list_page1.json').read_text())['response']
    if str(response['header']['resultCode']) not in ('00', '0'):
        raise ValueError('List request did not succeed')
    listing = response['body']['items']
    if len(listing) != int(response['body']['totalCount']):
        raise ValueError('Incomplete paginated list; collect all pages first')
    if len({item['kaptCode'] for item in listing}) != len(listing):
        raise ValueError('Duplicate K-APT codes in list')
    good, errors = {}, []
    for entry in listing:
        code = entry['kaptCode']
        path = snapshot / 'basis' / (code + '.json')
        try:
            payload = json.loads(path.read_text())
            data = payload.get('response', {})
            header = data.get('header', {})
            item = data.get('body', {}).get('item')
            if str(header.get('resultCode')) not in ('00', '0') or not isinstance(item, dict):
                error = payload.get('OpenAPI_ServiceResponse', {}).get('cmmMsgHeader', header)
                errors.append({**entry, 'error': json.dumps(error, ensure_ascii=False)})
                continue
            if item.get('kaptCode') != code:
                raise ValueError('Returned code mismatch')
            good[code] = item
        except (OSError, ValueError, KeyError, TypeError) as error:
            errors.append({**entry, 'error': type(error).__name__})
    inventory, mapping = [], []
    for apt_seq, group in sorted(groups.items()):
        row = group[0]
        names = sorted({r['aptNm'] for r in group})
        bjds = {r['sggCd'] + r['umdCd'] for r in group}
        parcels = {(r['sggCd'] + r['umdCd'], False, number_key(r['jibun'])) for r in group if number_key(r['jibun'])}
        roads = trade_roads(group)
        trade_names = {name_key(n) for n in names}
        base = {
            'aptSeq': apt_seq, 'aptNm': ' | '.join(names), 'trade_count': len(group),
            'umdNm': ' | '.join(sorted({r['umdNm'] for r in group})),
            'bjd_codes': ' | '.join(sorted(bjds)),
            'jibun': ' | '.join(sorted({r['jibun'] for r in group})),
            'road_addresses': ' | '.join(n + ' ' + a for n, a in sorted(roads)),
            'built_years': ' | '.join(sorted({r['built_year'] for r in group})),
            'contract_start': min(r['contract_date'] for r in group),
            'contract_end': max(r['contract_date'] for r in group),
            'name_variant_count': len(names),
        }
        inventory.append(base)
        road_hits, parcel_hits, name_hits = set(), set(), set()
        for code, item in good.items():
            if item.get('bjdCode') not in bjds:
                continue
            if road_key(item.get('doroJuso')) in roads:
                road_hits.add(code)
            if basis_parcel(item) in parcels:
                parcel_hits.add(code)
            if name_key(item.get('kaptName')) in trade_names:
                name_hits.add(code)
        chosen, status, method = '', 'unmatched', ''
        address_hits = road_hits | parcel_hits
        if len(address_hits) == 1:
            chosen = next(iter(address_hits))
            if name_hits and chosen not in name_hits:
                chosen, status, method = '', 'review_conflict', 'address_name_disagree'
            else:
                status = 'matched_address'
                method = '+'.join(label for label, hits in [('road', road_hits), ('parcel', parcel_hits)] if chosen in hits)
        elif len(address_hits) > 1:
            status, method = 'review_ambiguous', 'multiple_address_candidates'
        elif len(name_hits) == 1:
            # Address disagreement must not be overruled by an identical name.
            candidate = good[next(iter(name_hits))]
            candidate_road = road_key(candidate.get('doroJuso'))
            candidate_parcel = basis_parcel(candidate)
            if (roads and candidate_road and candidate_road not in roads) or (parcels and candidate_parcel and candidate_parcel not in parcels):
                status, method = 'review_conflict', 'name_equal_address_disagree'
            else:
                chosen, status, method = next(iter(name_hits)), 'matched_name_locality', 'exact_normalized_name+bjd'
        elif len(name_hits) > 1:
            status, method = 'review_ambiguous', 'multiple_name_candidates'
        candidates = []
        for entry in listing:
            if entry.get('bjdCode') not in bjds:
                continue
            similarity = max(SequenceMatcher(None, n, name_key(entry['kaptName'])).ratio() for n in trade_names)
            candidates.append((similarity, entry['kaptCode'], entry['kaptName']))
        candidates.sort(reverse=True)
        suggested = candidates[:3]
        item = good.get(chosen, {})
        if chosen and status.startswith('matched_'):
            external_road = road_key(item.get('doroJuso'))
            external_parcel = basis_parcel(item)
            road_conflict = bool(roads and external_road and external_road not in roads)
            parcel_conflict = bool(parcels and external_parcel and external_parcel not in parcels)
            if road_conflict or parcel_conflict:
                status = 'review_partial_address_conflict'
                method += ';' + '+'.join(label for label, conflict in [('road_disagrees', road_conflict), ('parcel_disagrees', parcel_conflict)] if conflict)
        record = {**base, 'match_status': status, 'match_method': method,
                  'kaptCode': chosen if status.startswith('matched_') else '',
                  'proposed_kaptCode': chosen, 'kaptName': item.get('kaptName', ''),
                  'kapt_parcel_address': item.get('kaptAddr', ''),
                  'kapt_road_address': item.get('doroJuso', ''),
                  'candidate_codes': ' | '.join(c for _, c, _ in suggested),
                  'candidate_names': ' | '.join(n for _, _, n in suggested),
                  'candidate_similarities': ' | '.join(f'{s:.3f}' for s, _, _ in suggested),
                  'snapshot_date': snapshot.name.removeprefix('kapt_')}
        mapping.append(record)
    reverse = defaultdict(list)
    for record in mapping:
        if record['kaptCode']:
            reverse[record['kaptCode']].append(record)
    for code, records in reverse.items():
        if len(records) > 1:
            for record in records:
                record['match_status'] = 'review_many_to_one'
                record['match_method'] += ';shared_kapt_code'
                record['kaptCode'] = ''
    for record in mapping:
        record.update(automatic_match_status=record['match_status'], review_decision='',
                      review_reason='', review_evidence_urls='', withheld_fields='', review_date='')
    review_document = apply_reviews(reviews, mapping, groups, listing, good) if reviews else None
    by_seq = {r['aptSeq']: r for r in mapping}
    enriched = []
    for row in trades:
        match = by_seq[row['aptSeq']]
        accepted = match['match_status'].startswith('matched_')
        item = good.get(match['kaptCode'], {}) if accepted else {}
        added = {'kapt_code': item.get('kaptCode', ''),
                 'kapt_name': item.get('kaptName', ''),
                 'kapt_match_status': match['match_status'],
                 'kapt_match_method': match['match_method'],
                 'kapt_snapshot_date': match['snapshot_date'],
                 'kapt_review_decision': match['review_decision'],
                 'kapt_review_evidence_urls': match['review_evidence_urls'],
                 'kapt_withheld_fields': match['withheld_fields']}
        withheld = set(match['withheld_fields'].split(' | '))
        added.update({'kapt_' + target: '' if origin in withheld else item.get(origin, '')
                      for origin, target in FEATURE_MAP.items()})
        enriched.append({**row, **added})
    output.mkdir(parents=True, exist_ok=True)
    write_csv(output / 'trade_complex_inventory.csv', inventory, list(inventory[0]))
    write_csv(output / 'complex_mapping.csv', mapping, list(mapping[0]))
    review = [r for r in mapping if not r['match_status'].startswith('matched_')]
    write_csv(output / 'complex_review.csv', review, list(mapping[0]))
    if review_document:
        cases = {case['aptSeq']: case for case in review_document['cases']}
        audited = [{**record, 'next_action': cases[record['aptSeq']]['next_action']}
                   for record in mapping if record['aptSeq'] in cases]
        write_csv(output / 'case_review.csv', audited, list(audited[0]))
    write_csv(output / 'api_errors.csv', errors, list(listing[0]) + ['error'])
    good_rows = [good[k] for k in sorted(good)]
    good_columns = sorted(set().union(*(item.keys() for item in good_rows))) if good_rows else ['kaptCode']
    write_csv(output / 'kapt_basis_snapshot.csv', good_rows, good_columns)
    extra_columns = [key for key in enriched[0] if key not in original_columns]
    write_csv(output / 'trades_enriched_snapshot.csv', enriched, original_columns + extra_columns)
    counts = Counter(r['match_status'] for r in mapping)
    matched_complexes = sum(v for k, v in counts.items() if k.startswith('matched_'))
    matched_trades = sum(1 for row in enriched if row['kapt_code'])
    summary = {
        'generated_at': datetime.now().astimezone().isoformat(),
        'trade_rows': len(trades), 'trade_complex_ids': len(groups),
        'api_list_total': len(listing), 'api_basis_success': len(good), 'api_basis_errors': len(errors),
        'complex_match_status_counts': dict(counts), 'matched_complexes': matched_complexes,
        'matched_trades': matched_trades, 'complex_match_rate': matched_complexes / len(groups),
        'trade_match_rate': matched_trades / len(trades),
        'original_trade_columns_preserved': all(all(a[key] == b[key] for key in original_columns) for a, b in zip(trades, enriched)),
        'matching_uses_prices': False,
        'automatic_matched_complexes': sum(r['automatic_match_status'].startswith('matched_') for r in mapping),
        'reviewed_identity_complexes': counts['matched_reviewed_identity'],
        'review_decision_counts': dict(Counter(r['review_decision'] for r in mapping if r['review_decision'])),
        'review_file_sha256': hashlib.sha256(reviews.read_bytes()).hexdigest() if reviews else None,
        'review_date': review_document['review_date'] if review_document else None,
        'withheld_field_complex_counts': dict(Counter(
            field for record in mapping if record['kaptCode']
            for field in record['withheld_fields'].split(' | ') if field)),
        'review_warning': 'Identity corroboration is not cadastral verification or a full feature audit. Review evidence is current; no historical availability claim.',
        'snapshot_warning': 'Current K-APT snapshot; historical availability not established. Not yet used for training.',
        'sources': ['https://www.data.go.kr/data/15057332/openapi.do', 'https://www.data.go.kr/data/15058453/openapi.do'],
    }
    if len(enriched) != len(trades) or not summary['original_trade_columns_preserved']:
        raise ValueError('Trade row/column integrity check failed')
    (output / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=default_source())
    parser.add_argument('--snapshot', type=Path, default=ROOT / 'data/external/kapt_20261026')
    parser.add_argument('--output', type=Path, default=ROOT / 'reports/kapt_matching_20261026')
    parser.add_argument('--reviews', type=Path, help='Audited case decisions bound to the source snapshot')
    args = parser.parse_args()
    if args.reviews and args.output.resolve() == (ROOT / 'reports/kapt_matching_20261026').resolve():
        parser.error('Use a separate --output directory to preserve the original automatic report')
    build(args.source, args.snapshot, args.output, args.reviews)
