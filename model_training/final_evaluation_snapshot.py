"""Validate immutable October source pages; never infer success from HTTP alone."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

from compare_public_features import read_rows
from final_evaluation_core import normalize
from prepare_history_dataset import verify_collection


def snapshot_hashes(folder):
    folder = Path(folder)
    names = ['collection_manifest.json', 'monthly_summary.csv', 'apt_trade_heungdeok_raw.csv']
    pages = sorted((folder / 'raw_xml').glob('*.xml'))
    if any(not page.stem.removeprefix('202610_page').isdigit() or not page.stem.startswith('202610_page') for page in pages):
        raise ValueError('Unexpected source month or page filename')
    names += [str(page.relative_to(folder)) for page in pages]
    result = {}
    for name in names:
        path = folder / name
        if not path.resolve().is_relative_to(folder.resolve()):
            raise ValueError('Source symlink escapes snapshot folder')
        result[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def prepare_snapshot(folder, policy, as_of=None):
    folder = Path(folder)
    period = policy['uninspected_evaluation']
    expected = {'region_code': policy['region_code'], 'collection_start_month': '202610', 'collection_end_month': '202610'}
    before = snapshot_hashes(folder)
    manifest, summary, pages = verify_collection(folder, expected)
    stamp = datetime.fromisoformat(manifest['generated_at'])
    if (manifest.get('mode') != 'api' or manifest.get('access_denied') is not False
            or manifest.get('attempted_months') != 1 or manifest.get('requested_months') != 1
            or stamp.tzinfo is None or stamp.utcoffset().total_seconds() != 9 * 3600
            or stamp.date().isoformat() < period['collection_not_before']
            or stamp.date() > (as_of or datetime.now(ZoneInfo('Asia/Seoul')).date())):
        raise ValueError('Snapshot has no eligible live-API retrieval record')
    total = manifest['rows']; page_count = max(1, (total + 999) // 1000)
    if len(pages) != page_count:
        raise ValueError('Unexpected XML page count')
    for index in range(1, page_count + 1):
        xml = ET.fromstring((folder / 'raw_xml' / f'202610_page{index}.xml').read_bytes())
        if xml.findtext('.//pageNo') != str(index) or xml.findtext('.//numOfRows') != '1000':
            raise ValueError('Response page number or requested page size mismatch')
        count = len(xml.findall('.//items/item'))
        if count != min(1000, max(0, total - 1000 * (index - 1))):
            raise ValueError('Unexpected row count within source page')
    raw = read_rows(folder / 'apt_trade_heungdeok_raw.csv')
    if any(datetime.fromisoformat(row['collected_at']) > stamp for row in raw):
        raise ValueError('Row retrieval time follows snapshot completion')
    observations, accounting = normalize(raw, policy)
    if accounting['raw_rows'] != total or before != snapshot_hashes(folder):
        raise ValueError('Snapshot changed during validation')
    evidence = {'source_sha256': before, 'xml_pages_sha256': pages, 'raw_rows': total,
                'all_pages_and_month_checked': True, 'csv_xml_multiset_matched': True,
                'response_codes_and_totals_checked': True, 'accounting': accounting,
                'reporting_or_revision_completion_guaranteed': False}
    return observations, accounting, evidence
