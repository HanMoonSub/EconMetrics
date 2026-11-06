"""Prepare private school/bus study inputs from reviewed local source files."""
import argparse
import csv
from datetime import date, datetime
import json
import os
from pathlib import Path

from build_spatial_features import bus_points, enrich_rows, school_points
from collect_building_snapshot import parse_page
from compare_spatial_models import MODE, spatial_index, write_private
from prepare_location_data import private_location_path, read_csv, verify_local_processing
from trade_snapshot_store import now_seoul
from versioned_model_data import sha256


def verified_stops(directory):
    rows, sources, seen = [], [], set()
    manifests = sorted(directory.glob('*/manifest.json'))
    if not manifests:
        raise ValueError('Collected bus manifests are required')
    for path in manifests:
        manifest = json.loads(path.read_text())
        if (manifest['source_url'] != 'https://www.data.go.kr/data/15098534/openapi.do'
                or manifest['crs'] != 'EPSG:4326'
                or manifest['historical_availability_verified'] is not False
                or manifest['apartment_coordinates_sent'] is not False
                or manifest['pages'] != len(manifest['files'])):
            raise ValueError('Bus source provenance mismatch')
        if datetime.fromisoformat(manifest['retrieved_at']).date() > now_seoul().date():
            raise ValueError('Bus retrieval date is in the future')
        city_rows = []
        for number, item in enumerate(manifest['files'], 1):
            if item['name'] != f'page{number}.json':
                raise ValueError('Bus page order mismatch')
            page = path.parent / item['name']
            if sha256(page) != item['sha256']:
                raise ValueError('Collected bus page changed')
            body, items = parse_page(page.read_text())
            if (int(body['pageNo']) != number
                    or int(body['totalCount']) != manifest['totalCount']):
                raise ValueError('Bus page coverage mismatch')
            city_rows.extend(items)
        if (len(city_rows) != manifest['rows'] or len(city_rows) != manifest['totalCount']
                or city_rows != json.loads((path.parent / 'stops.json').read_text())):
            raise ValueError('Bus rows differ from verified pages')
        ids = [row['nodeid'] for row in city_rows]
        if len(set(ids)) != len(ids) or seen.intersection(ids):
            raise ValueError('Duplicate stop IDs across collected pages or cities')
        seen.update(ids); rows.extend(city_rows)
        sources.append({'city_name': manifest['city_name'], 'rows': len(city_rows),
                        'retrieved_at': manifest['retrieved_at'], 'manifest_sha256': sha256(path)})
    return rows, sources


def prepare(locations, schools, bus_directory, usage_path, output, *, research_authorized=False,
            school_encoding='cp949'):
    if not research_authorized:
        raise ValueError('This separate local research run must be explicitly requested')
    usage = json.loads(usage_path.read_text()); verify_local_processing(usage)
    locations = private_location_path(locations, usage)
    bus_directory = private_location_path(bus_directory, usage)
    output = private_location_path(output, usage)
    with schools.open(encoding=school_encoding, newline='') as stream:
        school_rows = list(csv.DictReader(stream))
    points, school_counts = school_points(school_rows, now_seoul().date())
    school_dates = sorted({row['데이터기준일자'] for row in school_rows})
    stops, bus_sources = verified_stops(bus_directory)
    facility_points = bus_points(stops)
    rows, summary = enrich_rows(read_csv(locations), points, facility_points)
    # Reject partial measurements and record ambiguous ID/year mappings before fitting.
    import pandas as pd
    index = spatial_index(pd.DataFrame(rows))
    output.mkdir(mode=0o700, exist_ok=False)
    feature_path = output / 'trades_with_spatial_features.csv'
    with feature_path.open('x', encoding='utf-8-sig', newline='') as stream:
        os.chmod(feature_path, 0o600)
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader(); writer.writerows(rows)
    snapshot_date = max(school_dates + [value['retrieved_at'][:10] for value in bus_sources])
    date.fromisoformat(snapshot_date)
    manifest = {**usage, 'study_mode': MODE, 'snapshot_date': snapshot_date,
                'prepared_at': now_seoul().isoformat(), 'local_research_training_allowed': True,
                'historical_availability_verified': False,
                'source_urls': ['https://www.data.go.kr/data/15021148/standard.do',
                                'https://www.data.go.kr/data/15098534/openapi.do', usage['source_url']],
                'spatial_csv_sha256': sha256(feature_path), 'school_csv_sha256': sha256(schools),
                'location_csv_sha256': sha256(locations), 'usage_sha256': sha256(usage_path),
                'school_reference_dates': school_dates, 'bus_sources': bus_sources,
                'scope': 'Newly requested local current-snapshot sensitivity study only; '
                         'no historical availability, redistribution or serving approval.'}
    write_private(output / 'study_source_manifest.json', manifest)
    result = {**summary, 'school_source_counts': school_counts,
              'school_reference_dates': school_dates, 'bus_source_rows': len(stops),
              'spatial_mapping': index.attrs['source_summary'],
              'historical_availability_verified': False, 'model_fitted': False,
              'source_manifest_sha256': sha256(output / 'study_source_manifest.json')}
    write_private(output / 'preparation.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('locations', 'schools', 'bus-directory', 'usage', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--school-encoding', default='cp949')
    parser.add_argument('--local-research', action='store_true')
    args = parser.parse_args()
    try:
        result = prepare(args.locations, args.schools, args.bus_directory, args.usage, args.output,
                         research_authorized=args.local_research, school_encoding=args.school_encoding)
    except (ValueError, OSError, KeyError, TypeError):
        parser.exit(1, 'Spatial preparation stopped; check private sources and provenance.\n')
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))


if __name__ == '__main__':
    main()
