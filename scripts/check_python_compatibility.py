"""Replay the existing model against a 3.13.6 reference; never read outcomes."""
import argparse
from collections import Counter
from datetime import date
import hashlib
import json
import math
from pathlib import Path
import platform
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / 'reports/python31317_compatibility_20261107/reference.json'
sys.path.insert(0, str(ROOT))


def digest_body(body):
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True,
        separators=(',', ':')).encode()).hexdigest()


def record(method, path, response, request=None):
    body = response.json()
    price = body.pop('predicted_price', None)
    result = {'method': method, 'path': path, 'status': response.status_code,
              'response_sha256': digest_body(body)}
    if request is not None:
        result['request'] = request
    if price is not None:
        result['predicted_price'] = price
    return result


def generate(client, application):
    cases = [record('GET', '/api/v1/model', client.get('/api/v1/model'))]
    estimator = application.state.trial_estimator
    if estimator is None or cases[0]['status'] != 200:
        raise ValueError('Reference model is not ready')
    for index, identifier in enumerate(sorted(estimator.candidate.data.review.items)):
        path = '/api/v1/apartments/' + identifier + '/configurations'
        response = client.get(path)
        cases.append(record('GET', path, response))
        if response.status_code == 200:
            body = response.json()
            configurations = body['areas']
            chosen = []
            for option in configurations[:1] + configurations[-1:]:
                for floor in option['floors'][:1] + option['floors'][-1:]:
                    values = {'region_code': '43113', 'apartment_id': identifier,
                              'area': option['area'], 'floor': floor,
                              'built_year': body['built_year']}
                    if values not in chosen:
                        chosen.append(values)
            for values in chosen:
                result = client.post('/api/v1/predictions', json=values)
                cases.append(record('POST', '/api/v1/predictions', result, values))
        if index % 50 == 0:
            print('Reference apartments checked:', index + 1, flush=True)
    # Request validation must also retain its rejection behavior.
    bad = {'region_code': '43113', 'apartment_id': '43113-540',
           'area': 84.839, 'floor': 0, 'built_year': 2020}
    cases.append(record('POST', '/api/v1/predictions',
                        client.post('/api/v1/predictions', json=bad), bad))
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write-reference', action='store_true')
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    from fastapi.testclient import TestClient
    from backend.web import create_web_app
    if args.write_reference and platform.python_version() != '3.13.6':
        raise ValueError('Only the original Python 3.13.6 may create reference values')
    reference = None if args.write_reference else json.loads(REFERENCE.read_text(encoding='utf-8'))
    replay_date = date(2026, 11, 7) if reference is None else date.fromisoformat(reference['replay_date'])
    application = create_web_app()
    with patch('backend.trial.today_seoul', return_value=replay_date), TestClient(application) as client:
        if args.write_reference:
            reference = {'reference_python': platform.python_version(), 'replay_date': replay_date.isoformat(),
                         'model_version': 'school-bus-residual-20261106-v1',
                         'cases': generate(client, application)}
            REFERENCE.parent.mkdir(parents=True, exist_ok=True)
            with REFERENCE.open('x', encoding='utf-8') as stream:
                json.dump(reference, stream, ensure_ascii=False, indent=2)
                stream.write('\n')
        maximum_difference = 0.0
        statuses = Counter()
        price_count = 0
        for index, expected in enumerate(reference['cases']):
            if expected['method'] == 'GET':
                response = client.get(expected['path'])
            else:
                response = client.post(expected['path'], json=expected['request'])
            actual = record(expected['method'], expected['path'], response, expected.get('request'))
            for key in ('status', 'response_sha256'):
                if actual[key] != expected[key]:
                    raise ValueError('Reference response differs at case ' + str(index) + ': ' + key)
            if 'predicted_price' in expected:
                if 'predicted_price' not in actual or not math.isclose(actual['predicted_price'],
                        expected['predicted_price'], rel_tol=1e-12, abs_tol=1e-8):
                    raise ValueError('Reference prediction differs at case ' + str(index))
                maximum_difference = max(maximum_difference,
                    abs(actual['predicted_price'] - expected['predicted_price']))
                price_count += 1
            statuses[str(actual['status'])] += 1
    result = {'python': platform.python_version(), 'platform': sys.platform,
              'reference_python': reference['reference_python'], 'model_version': reference['model_version'],
              'cases_checked': len(reference['cases']), 'predictions_matched': price_count,
              'http_status_counts': dict(statuses), 'maximum_price_difference_manwon': maximum_difference,
              'model_retrained': False, 'future_outcomes_read': False,
              'new_accuracy_metrics_computed': False}
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result))


if __name__ == '__main__':
    main()
