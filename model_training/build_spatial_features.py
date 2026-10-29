"""Compute current-snapshot school/stop straight-line features entirely offline.

Actual coordinates and per-trade features stay in a restricted private directory.
These features are not approved for historical training or external publication.
"""
import argparse
from collections import Counter
import csv
from datetime import date, datetime
import hashlib
import json
import math
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from prepare_location_data import (private_location_path, read_csv,
                                   verify_local_processing)

LEVELS = {'초등학교':'elem', '중학교':'middle', '고등학교':'high'}
FEATURES = tuple(f'loc_{kind}_{suffix}' for kind in ('elem','middle','high','bus')
                 for suffix in ('nearest_straight_m','count_500m','count_1000m'))


def lon_lat(longitude, latitude):
    try:x,y=float(longitude),float(latitude)
    except (ValueError,TypeError):raise ValueError('Missing/invalid facility coordinate; values withheld') from None
    if not (math.isfinite(x) and math.isfinite(y) and 124<=x<=132 and 33<=y<=39):
        raise ValueError('Facility coordinate outside broad Korea sanity range; values withheld')
    return x,y


def school_points(rows, as_of):
    points={kind:[] for kind in LEVELS.values()};seen=set();counts=Counter()
    for row in rows:
        counts['source_rows']+=1
        identifier=row.get('학교ID','').strip()
        if not identifier or identifier in seen:raise ValueError('Missing/duplicate school identifier')
        seen.add(identifier)
        reference=date.fromisoformat(row['데이터기준일자'])
        if reference>as_of:raise ValueError('School source reference is after analysis date')
        if row.get('운영상태')!='운영':counts['excluded_not_operating']+=1;continue
        if row.get('학교급구분') not in LEVELS:counts['excluded_other_level']+=1;continue
        try:opened=date.fromisoformat(row.get('설립일자',''))
        except ValueError:counts['excluded_unknown_opening_date']+=1;continue
        if opened>reference:counts['excluded_opened_after_snapshot']+=1;continue
        try:point=lon_lat(row.get('경도'),row.get('위도'))
        except ValueError:counts['excluded_bad_coordinate']+=1;continue
        kind=LEVELS[row['학교급구분']]
        points[kind].append(point);counts['usable_'+kind]+=1
    if not seen or any(not vals for vals in points.values()):
        raise ValueError('School snapshot incomplete; missing school groups are not zero schools')
    return points,dict(counts)


def bus_points(rows):
    points=[];seen=set()
    for row in rows:
        identifier=str(row.get('nodeid','')).strip()
        if not identifier or identifier in seen:raise ValueError('Missing/duplicate bus identifier')
        seen.add(identifier)
        points.append(lon_lat(row.get('gpslong'),row.get('gpslati')))
    if not points:raise ValueError('Empty stop snapshot is not evidence of no transit')
    return points


def metrics(point, facilities, geod):
    if not facilities:raise ValueError('Cannot compute nearest distance from missing facilities')
    x,y=point;xs,ys=zip(*facilities)
    distances=geod.inv([x]*len(xs),[y]*len(xs),list(xs),list(ys))[2]
    if any(not math.isfinite(d) or d<0 for d in distances):raise ValueError('Invalid geodesic result')
    # Provided point-to-point distance, never walking time, route distance, or school assignment.
    return {'nearest_straight_m':round(min(distances),3),
            'count_500m':sum(d<=500 for d in distances),
            'count_1000m':sum(d<=1000 for d in distances)}


def enrich_rows(rows, schools, stops=None):
    from pyproj import Geod
    geod=Geod(ellps='WGS84');cache={};result=[]
    identifiers=[r.get('source_csv_row','') for r in rows]
    if not rows or any(not k for k in identifiers) or len(identifiers)!=len(set(identifiers)):
        raise ValueError('Trade rows must have unique preserved source identifiers')
    if any(str(r.get('sggCd',''))!='43113' for r in rows):
        raise ValueError('Prediction trade scope must remain Cheongju Heungdeok-gu 43113')
    if any(set(FEATURES)&set(r) for r in rows):raise ValueError('Refuse to overwrite existing spatial features')
    for row in rows:
        added={key:'' for key in FEATURES}
        school_status=bus_status='not_computed_missing_apartment_location'
        if row.get('location_status')=='matched_main_entrance':
            if row.get('location_point_type')!='address_main_entrance':raise ValueError('Apartment point type mismatch')
            point=lon_lat(row.get('longitude'),row.get('latitude'))
            if point not in cache:
                values={}
                for kind,points in schools.items():
                    values.update({f'loc_{kind}_{key}':value for key,value in metrics(point,points,geod).items()})
                if stops is not None:
                    values.update({f'loc_bus_{key}':value for key,value in metrics(point,stops,geod).items()})
                cache[point]=values
            added.update(cache[point])
            school_status='computed_current_snapshot_approximation'
            bus_status='computed_current_snapshot' if stops is not None else 'awaiting_authorized_source'
        added.update(school_feature_status=school_status,bus_feature_status=bus_status,
                     spatial_feature_training_eligible='false',
                     spatial_feature_historical_availability_verified='false')
        result.append({**row,**added})
    if not all(all(a[k]==b[k] for k in a) for a,b in zip(rows,result)):
        raise ValueError('Original trade values changed during feature generation')
    return result,{'trade_rows':len(rows),'unique_entrance_points':len(cache),
        'school_feature_status_counts':dict(Counter(r['school_feature_status'] for r in result)),
        'bus_feature_status_counts':dict(Counter(r['bus_feature_status'] for r in result)),
        'original_trade_values_preserved':True,'historical_training_eligible':False,'model_retrained':False}


def build(source, schools_path, source_manifest, usage_path, output):
    usage=json.loads(usage_path.read_text());verify_local_processing(usage)
    source=private_location_path(source,usage)
    schools_path=private_location_path(schools_path,usage)
    source_manifest=private_location_path(source_manifest,usage)
    output=private_location_path(output,usage)
    info=json.loads(source_manifest.read_text())
    if (info.get('analysis_purpose')!='current_snapshot_local_feature_validation'
            or info.get('external_release_allowed') is not False
            or info.get('historical_training_allowed') is not False):
        raise ValueError('Source review must restrict this run to local current-snapshot features')
    if hashlib.sha256(schools_path.read_bytes()).hexdigest()!=info['schools']['sha256']:
        raise ValueError('School source changed since review')
    with schools_path.open(encoding=info['schools']['encoding'],newline='') as handle:
        school_rows=list(csv.DictReader(handle))
    references=sorted({r['데이터기준일자'] for r in school_rows})
    if references!=info['schools']['reference_dates']:raise ValueError('School reference-date evidence changed')
    schools,counts=school_points(school_rows,date.fromisoformat(info['analysis_date']))
    stops=None
    if info['bus']['status']=='available':
        stop_path=private_location_path(Path(info['bus']['path']),usage)
        if hashlib.sha256(stop_path.read_bytes()).hexdigest()!=info['bus']['sha256']:
            raise ValueError('Bus source changed since review')
        stops=bus_points(json.loads(stop_path.read_text()))
    rows=read_csv(source);enriched,summary=enrich_rows(rows,schools,stops)
    output.mkdir(parents=True,exist_ok=True,mode=0o700);output.chmod(0o700)
    path=private_location_path(output/'trades_with_spatial_features.csv',usage)
    with path.open('w',encoding='utf-8-sig',newline='') as handle:
        path.chmod(0o600)
        writer=csv.DictWriter(handle,fieldnames=list(enriched[0]));writer.writeheader();writer.writerows(enriched)
    summary.update(generated_at=datetime.now(ZoneInfo('Asia/Seoul')).isoformat(),
        school_source_counts=counts,school_reference_dates=references,bus_source_status=info['bus']['status'],
        distance_method='WGS84 ellipsoidal geodesic straight line; not walking distance',
        school_point_meaning='published school location; not a verified school gate',
        school_source_datum_explicitly_verified=False,
        school_coordinate_interpretation='published longitude and latitude; WGS84 metric approximation',
        raw_or_per_address_values_in_public_report=False,apartment_coordinates_sent=False)
    summary_path=private_location_path(output/'summary.json',usage)
    summary_path.write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n');summary_path.chmod(0o600)
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    return summary


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('source','schools','manifest','usage','output'):parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args();os.umask(0o077)
    try:build(args.source,args.schools,args.manifest,args.usage,args.output)
    except (ValueError,KeyError,OSError):
        raise SystemExit('Local spatial feature generation stopped; actual data values withheld.') from None
