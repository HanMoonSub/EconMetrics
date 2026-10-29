"""Prepare verified road-address targets; join actual approved entrance coordinates.

prepare needs no geographic dataset or API key. join requires an actual normalized
coordinate CSV plus source metadata; no coordinates are guessed or geocoded online.
"""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from collect_building_snapshot import PARAMS
from enrich_building_features import IDENTITY_FIELDS, load_evidence, read_csv, residential
from match_kapt_complexes import ROOT, digest, integer_text, write_csv

ADDRESS_FIELDS = ('road_code', 'underground_code', 'main_number', 'sub_number')
COORDINATE_FIELDS = ADDRESS_FIELDS + ('source_feature_id', 'x', 'y', 'record_status')
SOURCE = ROOT / 'reports/building_enrichment_20261028/trades_enriched_building.csv'
DEFAULT_OUTPUT = ROOT / 'reports/location_preparation_20261028'


def source_signature(rows):
    fields = IDENTITY_FIELDS + ('source_csv_row', 'bld_match_status', 'bld_register_pk', 'bld_group_id')
    return digest(sorted(tuple(r.get(k, '') for k in fields) for r in rows))


def normalize_address(road, underground, main, sub):
    road = str(road).strip()
    values = tuple(integer_text(v) for v in (underground, main, sub))
    if (not re.fullmatch(r'\d{12}', road) or values[0] not in ('0', '1', '2', '3')
            or not values[1] or int(values[1]) <= 0 or not values[2] or int(values[2]) < 0):
        raise ValueError('Incomplete/invalid coded road address')
    return (road,) + values


def title_address(title):
    return normalize_address(title.get('naRoadCd', ''), title.get('naUgrndCd', ''),
                             title.get('naMainBun', ''), title.get('naSubBun', ''))


def prepare(source, building_snapshot, building_targets, output):
    rows = read_csv(source)
    doc = json.loads(building_targets.read_text())
    manifest, evidence, failures = load_evidence(building_snapshot, doc)
    by_pk = {str(r['mgmBldrgstPk']): r for (t, op), values in evidence.items()
             if op == 'getBrTitleInfo' for r in values}
    groups = {t: [r for r in values if residential(r)] for (t, op), values in evidence.items() if op == 'getBrTitleInfo'}
    links, targets = [], {}
    ids = [r['source_csv_row'] for r in rows]
    if len(ids) != len(set(ids)):
        raise ValueError('Trade row identifiers must be unique')
    for row in rows:
        link = {'source_csv_row': row['source_csv_row'], 'aptSeq': row['aptSeq'], 'aptNm': row['aptNm'],
                'address_target_id': '', 'preparation_status': 'outside_verified_building_scope',
                'key_provenance': '', 'issue': ''}
        if row['bld_match_status'].startswith('matched_'):
            candidates = ([by_pk[row['bld_register_pk']]] if row['bld_register_pk'] in by_pk
                          else groups.get(row['bld_group_id'], []))
            sgg, road_number = integer_text(row['roadNmSggCd']), integer_text(row['roadNmCd'])
            road = sgg + road_number.zfill(7) if len(sgg) == 5 and road_number else ''
            main, sub = integer_text(row['roadNmBonbun']), integer_text(row['roadNmBubun'])
            official = set()
            for title in candidates:
                try:
                    address = title_address(title)
                except ValueError:
                    continue
                if (address[0], address[2], address[3]) == (road, main, sub):
                    official.add(address)
            underground = integer_text(row['roadNmbCd'])
            provenance = 'trade_with_register_check'
            if not underground and len(official) == 1:
                underground = next(iter(official))[1]
                provenance = 'register_filled_underground_code'
            try:
                key = normalize_address(road, underground, main, sub)
                if key not in official:
                    raise ValueError('Trade/register coded road addresses disagree')
            except ValueError as error:
                link.update(preparation_status='review_address_identity', issue=str(error))
            else:
                target_id = 'a_' + '_'.join(key)
                target = targets.setdefault(target_id, {'address_target_id': target_id,
                    **dict(zip(ADDRESS_FIELDS, key)), 'road_name': row['roadNm'],
                    'aptSeqs': set(), 'apt_names': set(), 'trade_rows': 0,
                    'longitude': '', 'latitude': '', 'coordinate_status': 'awaiting_source_data'})
                target['aptSeqs'].add(row['aptSeq']); target['apt_names'].add(row['aptNm'])
                target['trade_rows'] += 1
                link.update(address_target_id=target_id, preparation_status='ready_for_coordinate_join',
                            key_provenance=provenance)
        links.append(link)
    output.mkdir(parents=True, exist_ok=True)
    target_rows = []
    for target in sorted(targets.values(), key=lambda r:r['address_target_id']):
        target_rows.append({**target, 'aptSeqs':' | '.join(sorted(target['aptSeqs'])),
                            'apt_names':' | '.join(sorted(target['apt_names']))})
    write_csv(output/'address_targets.csv', target_rows, list(target_rows[0]))
    write_csv(output/'trade_address_links.csv', links, list(links[0]))
    write_csv(output/'coordinates_template.csv', [], list(COORDINATE_FIELDS))
    summary = {'generated_at':datetime.now(ZoneInfo('Asia/Seoul')).isoformat(),
        'stage':'awaiting_approved_coordinate_data', 'source_trade_rows':len(rows),
        'source_signature':source_signature(rows), 'target_addresses':len(target_rows),
        'preparation_status_counts':dict(Counter(r['preparation_status'] for r in links)),
        'recovered_underground_code_rows':sum(r['key_provenance']=='register_filled_underground_code' for r in links),
        'actual_coordinate_rows':0, 'coordinate_point_type':'address_main_entrance',
        'source_titles_manifest_sha256':hashlib.sha256((building_snapshot/'collection_manifest.json').read_bytes()).hexdigest(),
        'address_targets_sha256':digest(read_csv(output/'address_targets.csv')),
        'trade_address_links_sha256':digest(read_csv(output/'trade_address_links.csv')),
        'actual_navigation_file_received':False, 'model_retrained':False}
    (output/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    return summary


def verify_local_processing(metadata):
    # Receipt/approval alone does not establish the permitted processing scope.
    if (metadata.get('terms_reviewed') is not True
            or metadata.get('local_processing_allowed') is not True
            or not str(metadata.get('terms_reference') or '').strip()):
        raise ValueError('Source terms and local processing permission are not verified')
    if metadata.get('storage_allowed') is not True:
        raise ValueError('Source storage permission is not verified')


def private_location_path(path, metadata):
    if metadata.get('external_upload_allowed') is not False:
        raise ValueError('Restricted source must explicitly prohibit external upload')
    declared = str(metadata.get('private_data_root') or '')
    root = Path(declared)
    if not declared or not root.is_absolute():
        raise ValueError('Declare a private absolute data root')
    root = root.resolve()
    if root == ROOT.resolve() or ROOT.resolve() in root.parents or root in ROOT.resolve().parents:
        raise ValueError('Actual location data must remain outside the Git checkout')
    details = root.stat()
    if not root.is_dir() or details.st_uid != os.getuid() or details.st_mode & 0o077:
        raise ValueError('Private data root must be owned by the user and deny group/other access')
    path = path.resolve()
    if root not in path.parents:
        raise ValueError('Location path escapes the private data root')
    return path


def coordinate_index(path, metadata, wanted):
    verify_local_processing(metadata)
    path = private_location_path(path, metadata)
    if metadata.get('point_type') != 'address_main_entrance':
        raise ValueError('Only a consistent main-entrance point type is supported')
    if metadata.get('crs') not in ('EPSG:5179', 'EPSG:4326'):
        raise ValueError('Declare a supported source CRS; never infer it from numbers')
    if not metadata.get('dataset_name') or not str(metadata.get('source_url','')).startswith('https://'):
        raise ValueError('Source dataset and official URL required')
    period = str(metadata.get('reference_period',''))
    if not re.fullmatch(r'\d{4}-\d{2}(?:-\d{2})?',period):
        raise ValueError('Reference period required as YYYY-MM or YYYY-MM-DD')
    datetime.strptime(period, '%Y-%m-%d' if len(period)==10 else '%Y-%m')
    from pyproj import Transformer
    converter=Transformer.from_crs(metadata['crs'],'EPSG:4326',always_xy=True)
    points=defaultdict(list);seen=set();count=0
    with path.open(encoding='utf-8-sig',newline='') as handle:
        reader=csv.DictReader(handle)
        if not set(COORDINATE_FIELDS).issubset(reader.fieldnames or []):
            raise ValueError('Normalized coordinate CSV columns missing')
        for row in reader:
            count+=1
            key=normalize_address(*(row[k] for k in ADDRESS_FIELDS))
            if row['record_status'] not in ('active','deleted'):
                raise ValueError('Coordinate record status must be explicit')
            if key not in wanted or row['record_status']=='deleted':continue
            identifier=row['source_feature_id'].strip()
            if not identifier or identifier in seen:
                raise ValueError('Missing/duplicate source feature identifier')
            seen.add(identifier)
            x,y=float(row['x']),float(row['y'])
            if not math.isfinite(x) or not math.isfinite(y):raise ValueError('Non-finite coordinate')
            longitude,latitude=converter.transform(x,y,errcheck=True)
            if not (124<=longitude<=132 and 33<=latitude<=39):
                raise ValueError('Coordinate outside broad Korea sanity bounds; inspect CRS/axis order')
            points[key].append((identifier,x,y,longitude,latitude))
    if count==0:raise ValueError('Coordinate template contains no actual records')
    return points


def join(source, prepared, coordinates, metadata_path, output):
    rows=read_csv(source);summary=json.loads((prepared/'summary.json').read_text())
    if source_signature(rows)!=summary['source_signature']:raise ValueError('Trade/address identities changed')
    for name in ('address_targets','trade_address_links'):
        if digest(read_csv(prepared/(name+'.csv')))!=summary[name+'_sha256']:
            raise ValueError('Prepared address evidence changed')
    target_rows=read_csv(prepared/'address_targets.csv')
    target_keys={r['address_target_id']:normalize_address(*(r[k] for k in ADDRESS_FIELDS)) for r in target_rows}
    metadata=json.loads(metadata_path.read_text())
    output=private_location_path(output,metadata)
    points=coordinate_index(coordinates,metadata,set(target_keys.values()))
    from pyproj import Geod
    geod=Geod(ellps='WGS84')
    resolved={}
    for target,key in target_keys.items():
        candidates=sorted(points.get(key,[]))
        if not candidates:resolved[target]=('no_source_coordinate',None,[]);continue
        first=candidates[0]
        if any(abs(geod.inv(first[3],first[4],p[3],p[4])[2])>0.01 for p in candidates[1:]):
            resolved[target]=('review_multiple_entrances',None,[p[0] for p in candidates]);continue
        resolved[target]=('matched_main_entrance',first,[p[0] for p in candidates])
    links=read_csv(prepared/'trade_address_links.csv')
    if [r['source_csv_row'] for r in rows]!=[r['source_csv_row'] for r in links]:
        raise ValueError('Trade/link row order or identity changed')
    enriched=[]
    for row,link in zip(rows,links):
        status,point,ids=resolved[link['address_target_id']] if link['address_target_id'] else (link['preparation_status'],None,[])
        added={'location_status':status,'longitude':point[3] if point else '', 'latitude':point[4] if point else '',
            'location_point_type':'address_main_entrance' if point else '',
            'location_source_ids':' | '.join(ids),'location_reference_period':metadata['reference_period'] if point else '',
            'location_source_crs':metadata['crs'] if point else ''}
        enriched.append({**row,**added})
    if not all(all(a[k]==b[k] for k in a) for a,b in zip(rows,enriched)):
        raise ValueError('Original trade values changed')
    output.mkdir(parents=True,exist_ok=True)
    output.chmod(0o700)
    trades_path=private_location_path(output/'trades_with_locations.csv',metadata)
    summary_path=private_location_path(output/'summary.json',metadata)
    write_csv(trades_path,enriched,list(enriched[0]))
    trades_path.chmod(0o600)
    result={'generated_at':datetime.now(ZoneInfo('Asia/Seoul')).isoformat(),'trade_rows':len(rows),
        'location_status_counts':dict(Counter(r['location_status'] for r in enriched)),
        'matched_trade_rows':sum(r['location_status']=='matched_main_entrance' for r in enriched),
        'coordinate_file_sha256':hashlib.sha256(coordinates.read_bytes()).hexdigest(),
        'source_metadata':{k:metadata[k] for k in ('dataset_name','source_url','reference_period','crs','point_type','storage_allowed','training_allowed') if k in metadata},
        'original_trade_values_preserved':True,
        'historical_availability_verified':False,'model_retrained':False}
    summary_path.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    summary_path.chmod(0o600)
    print(json.dumps(result,ensure_ascii=False,indent=2));return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['prepare','join'])
    parser.add_argument('--source',type=Path,default=SOURCE)
    parser.add_argument('--building-snapshot',type=Path,default=ROOT/'data/external/building_20261028')
    parser.add_argument('--building-targets',type=Path,default=ROOT/'data/reviews/building_targets_20261028.json')
    parser.add_argument('--prepared',type=Path,default=DEFAULT_OUTPUT)
    parser.add_argument('--coordinates',type=Path)
    parser.add_argument('--metadata',type=Path)
    parser.add_argument('--output',type=Path,default=ROOT/'reports/location_join_local')
    args=parser.parse_args()
    if args.action=='prepare':prepare(args.source,args.building_snapshot,args.building_targets,args.prepared)
    else:
        if not args.coordinates or not args.metadata:parser.error('join requires --coordinates and --metadata')
        join(args.source,args.prepared,args.coordinates,args.metadata,args.output)
