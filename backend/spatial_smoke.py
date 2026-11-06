"""Check the actual local web model against the already sealed forecast ledger.

No realized outcome data is read, and no new accuracy estimate is computed.
Only aggregate verification results are printed or written to the report.
"""
import argparse
from collections import Counter
from datetime import date
import json
import math
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.spatial_trial import MODEL, ROOT, load_spatial_trial
from backend.web import create_web_app
from spatial_followup import verify_forward
from versioned_model_data import sha256


def verify(ledger, bundle_path=None):
    plan, seal, events = verify_forward(ledger)
    before = {name: sha256(ledger / 'forward' / name) for name in
              ('plan.json', 'plan_lock.json', 'forecasts.json', 'seal.json', 'COMMITTED.json')}
    estimator = load_spatial_trial(bundle_path)
    counts, matched, difference = Counter(), 0, 0.
    app = create_web_app(trial_loader=lambda: estimator)
    # Replay the sealed date solely for numerical integration verification.
    # The normal service always reads today's Seoul date and accepts no date input.
    with patch('backend.trial.today_seoul', return_value=date.fromisoformat(plan['forecast_date'])), TestClient(app) as client:
        status = client.get('/api/v1/model')
        if status.status_code != 200 or status.json()['model_version'] != MODEL:
            raise ValueError('The web route did not load the selected school/bus model')
        for event in events:
            request = {k: event['request'][k] for k in ('apartment_id', 'area', 'floor', 'built_year')}
            request['region_code'] = '43113'
            response = client.post('/api/v1/predictions', json=request)
            counts[str(response.status_code)] += 1
            if event['blocking_reasons']:
                if (response.status_code != 409 or 'predicted_price' in response.json()
                        or response.json()['detail']['code'] != 'spatial_features_unavailable'):
                    raise ValueError('An unsupported request received a price or unexpected error')
                continue
            body = response.json()
            if (response.status_code != 200 or body['model_version'] != MODEL
                    or body['accessibility_features_applied'] is not True
                    or body['reference_rows'] != event['own_reference_rows']):
                raise ValueError('Supported web inference failed')
            delta = abs(body['predicted_price'] - event['predictions_manwon']['school_bus'])
            if not math.isclose(body['predicted_price'], event['predictions_manwon']['school_bus'], rel_tol=1e-12, abs_tol=1e-8):
                raise ValueError('Web inference differs from the sealed school/bus price')
            difference = max(difference, delta)
            matched += 1
        for name, digest in before.items():
            if sha256(ledger / 'forward' / name) != digest:
                raise ValueError('The sealed ledger changed during web verification')
        schema = client.get('/openapi.json').json()
        if schema['paths']['/api/v1/predictions']['post']['responses']['200']['content']['application/json']['schema']['$ref'] != '#/components/schemas/SpatialPrediction':
            raise ValueError('Unexpected public prediction schema')
    if matched != seal['saved_forecasts'] or sum(counts.values()) != seal['registered_requests']:
        raise ValueError('The full registered cohort was not checked')
    return {'model_version': MODEL, 'registered_requests_checked': len(events),
            'http_status_counts': dict(counts), 'supported_predictions_matched': matched,
            'maximum_price_difference_manwon': difference,
            'sealed_ledger_preserved': True, 'future_outcomes_read': False,
            'new_accuracy_metrics_computed': False, 'private_data_published': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ledger', type=Path, required=True, help='Parent of the private forward/ ledger')
    parser.add_argument('--bundle', type=Path)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    result = verify(args.ledger, args.bundle)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(result, ensure_ascii=False, indent=2))
