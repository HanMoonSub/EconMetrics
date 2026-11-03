"""Verify stored public reference rows and past statistics independently."""
import csv
from datetime import date, timedelta
import json
from pathlib import Path
import statistics

import pandas as pd

from compare_public_features import ROOT
from frozen_candidate import load_candidate, hypothetical_requests
from prepare_history_dataset import OUTPUT as TRADES
from prepare_public_road_attributes import ROAD_FILE
from segmented_trade_models import COLD_NUMERIC, WARM_NUMERIC


def csv_rows(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def audit(root=ROOT):
    root = Path(root)
    candidate, metadata = load_candidate(root)
    policy = candidate.policy.policy
    raw = {r['source_csv_row']: r for r in csv_rows(root / TRADES)
           if r['aptSeq'] not in policy['scope']['known_conflict_ids']
           and r['contract_date'] < policy['reference']['pool_end_exclusive']}
    roads = {r['source_csv_row']: r['public_road_code'] for r in csv_rows(root / ROAD_FILE)}
    reference = candidate.bundle['reference_rows']
    if set(reference['source_csv_row']) != set(raw) or len(reference) != len(raw):
        raise ValueError('Stored reference row coverage mismatch')
    cells = 0
    for stored in reference.to_dict('records'):
        original = raw[stored['source_csv_row']]
        if (stored['contract_date'].date().isoformat() != original['contract_date']
                or stored['aptSeq'] != original['aptSeq'] or stored['sggCd'] != original['sggCd']
                or stored['dong_code'] != original['sggCd'] + original['umdCd']
                or stored['public_road_code'] != roads[stored['source_csv_row']]):
            raise ValueError('Stored source attribute mismatch')
        for key in ('area', 'floor', 'built_year', 'price_manwon'):
            if float(stored[key]) != float(original[key]):
                raise ValueError('Stored numeric reference mismatch')
        cells += 10
    requests = hypothetical_requests(candidate.policy)
    checked = 0
    for request in requests[::max(1, len(requests) // 48)]:
        day = date.fromisoformat(request['as_of_date'])
        selected = [row for row in raw.values() if row['aptSeq'] == request['apartment_id']
                    and (day - timedelta(days=365)).isoformat() <= row['contract_date']
                    < (day - timedelta(days=30)).isoformat()]
        query = pd.DataFrame([{'contract_date': pd.Timestamp(day), 'source_csv_row': 'independent-query',
                              'aptSeq': request['apartment_id'], 'sggCd': '43113',
                              'dong_code': candidate.policy.items[request['apartment_id']]['dong_code']}])
        observed = candidate.own.transform(query).iloc[0]
        expected = statistics.median(float(row['price_manwon']) / float(row['area']) for row in selected) if selected else None
        if int(observed['hist_complex_count']) != len(selected):
            raise ValueError('Independent past-history count mismatch')
        if expected is not None and abs(observed['hist_complex_ppsm_median'] - expected) > 1e-10:
            raise ValueError('Independent past unit-price mismatch')
        checked += 1
    for key, numeric in (('warm_model', WARM_NUMERIC), ('cold_model', COLD_NUMERIC)):
        model = candidate.bundle[key]
        transformations = model['features'].transformers
        if transformations[0][2] != numeric or transformations[1][2] != ['dong_code']:
            raise ValueError('Unexpected trained model input columns')
        if model['forest'].get_params() != {**model['forest'].get_params(), **candidate.bundle['protocol']['forest']}:
            raise ValueError('Stored forest parameters differ from frozen settings')
    report = {'stored_reference_rows_checked': len(reference), 'stored_reference_cells_checked': cells,
              'independent_history_queries_checked': checked, 'mismatches': 0,
              'training_rows': metadata['training_rows'], 'reference_rows': metadata['reference_rows'],
              'trained_input_columns_verified': True, 'trained_target_is_not_an_input': True,
              'model_fitted_in_this_audit': False, 'restricted_inputs_read': False,
              'october_targets_read': False, 'serving_prices_enabled': False,
              'final_evaluation_complete': False, 'artifact_bundle_sha256': metadata['bundle_sha256']}
    output = root / 'reports/frozen_candidate_20261103/independent_checks.json'
    output.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report))
    return report


if __name__ == '__main__': audit()
