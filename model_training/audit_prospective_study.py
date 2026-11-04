"""Independently compare saved forward forecasts; never opens future targets."""
import json
import unittest

import joblib
import numpy as np
import pandas as pd

from frozen_candidate import feature_frame
from prospective_study import (BASE, LOCAL, REPORT, ROOT, check_hashes,
    selected_reference, verify_forecasts, write)
from reviewed_candidate import load_candidate
from segmented_trade_models import WARM_NUMERIC
from trade_snapshot_store import now_seoul


def audit(root=ROOT):
    p, seal, events = verify_forecasts(root)
    reference, _, items = selected_reference(root, p)
    candidate, _ = load_candidate(p['model_sha256'], root)
    baseline = joblib.load(root / 'backend/model.pkl')
    available = [e for e in events if not e['blocking_reasons']]
    # Independent pandas masks and NumPy medians for EVERY supported request.
    for e in available:
        r = e['request']
        own = reference[(reference.aptSeq == r['apartment_id'])
            & (reference.contract_date >= pd.Timestamp(p['reference_start_inclusive']))
            & (reference.contract_date < pd.Timestamp(p['reference_end_exclusive']))]
        anchor = float(np.median(own.price_manwon.to_numpy() / own.area.to_numpy()))
        if (len(own) != e['own_reference_rows'] or len(own) < 3
                or not np.isclose(anchor * r['area'], e['predictions_manwon']['past_unit_median'], rtol=0, atol=1e-9)):
            raise ValueError('Independent own-history support/naive price differs')
    indices = sorted(set(np.linspace(0, len(available) - 1, min(24, len(available)), dtype=int)))
    for i in indices:
        e = available[i]; r = e['request']
        own = reference[reference.aptSeq == r['apartment_id']]
        codes = set(own.public_road_code) - {''}
        query = pd.DataFrame([{'source_csv_row': 'independent-forward-audit',
            'contract_date': pd.Timestamp(p['forecast_date']), 'aptSeq': r['apartment_id'],
            'sggCd': '43113', 'dong_code': items[r['apartment_id']]['dong_code'],
            'public_road_code': next(iter(codes)) if len(codes) == 1 else '',
            **{k: r[k] for k in BASE}}])
        features = feature_frame(reference, query, candidate.plan['model'])
        anchor = float(np.median(own.price_manwon.to_numpy() / own.area.to_numpy()))
        features['model_anchor_ppsm'] = anchor
        features['model_has_own_history'] = 1
        # Direct stored pipeline; NOT the shared predict_prepared wrapper.
        price = float(candidate.bundle['warm_model'].predict(features[WARM_NUMERIC + ['dong_code']])[0]) * anchor * r['area']
        base = float(baseline.predict(query[BASE])[0])
        if not all(np.isclose(a, b, rtol=0, atol=1e-8) for a, b in [
                (price, e['predictions_manwon']['candidate']), (base, e['predictions_manwon']['serving_baseline'])]):
            raise ValueError('Independent pipeline reconstruction differs')
    suite = unittest.defaultTestLoader.discover(str(root / 'model_training'), pattern='test_prospective_study.py')
    tests = unittest.TextTestRunner(verbosity=1).run(suite)
    if not tests.wasSuccessful(): raise ValueError('Forward-study tests failed')
    check_hashes(root, p['protected_files_sha256'])
    verify_forecasts(root)
    result = {'study_id': p['study_id'], 'checked_at': now_seoul().isoformat(),
        'new_tests_passed': tests.testsRun, 'all_saved_naive_prices_and_support_checked': len(available),
        'direct_candidate_pipeline_reconstructions': len(indices), 'direct_serving_baseline_reconstructions': len(indices),
        'all_comparisons_match': True, 'protected_files_checked': len(p['protected_files_sha256']),
        'forecast_manifest_bound_to_public_summary': True, 'forecast_rows': seal['registered_requests'],
        'future_target_files_opened': False, 'october_target_files_opened': False,
        'new_performance_metrics_computed': False, 'retraining_performed': False}
    write(root, REPORT + '/independent_checks.json', result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return result


if __name__ == '__main__':
    audit()
