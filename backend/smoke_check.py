"""Check the running API with public example inputs; never evaluate new prices."""
import argparse
from collections import Counter
from datetime import datetime
import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo


def request_json(base, path, payload=None, expected=200):
    request = Request(base.rstrip('/') + path,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={'Content-Type': 'application/json'} if payload is not None else {})
    try:
        with urlopen(request, timeout=20) as response:
            status, result = response.status, json.load(response)
    except HTTPError as error:
        status, result = error.code, json.load(error)
    if status != expected:
        raise ValueError('Unexpected API status; check model and selected input deployment')
    return result


def check(base='http://127.0.0.1:8011'):
    day = datetime.now(ZoneInfo('Asia/Seoul')).date().isoformat()
    health = request_json(base, '/health')
    status = request_json(base, '/model-inputs/status')
    if not health['model_ready'] or not status['review_available'] or status['candidate_price_available'] is not False:
        raise ValueError('Unexpected model/input readiness')
    first = request_json(base, '/apartments?limit=100&offset=0')
    items = list(first['items'])
    for offset in range(100, first['total'], 100):
        items.extend(request_json(base, '/apartments?limit=100&offset=' + str(offset))['items'])
    if len(items) != first['total'] or len({item['apartment_id'] for item in items}) != len(items):
        raise ValueError('Catalog pagination mismatch')
    reasons, unknown, selected, eligible, example = Counter(), 0, 0, 0, None
    for item in items:
        payload = {'region_code': '43113', 'apartment_id': item['apartment_id'], 'as_of_date': day,
            'area': 84.5, 'floor': 10, 'built_year': item['built_year']}
        result = request_json(base, '/model-inputs/check', payload)
        if result['dataset_id'] != status['binding']['dataset_id'] or result['candidate_price_available'] is not False:
            raise ValueError('Review used wrong data or activated candidate prices')
        reasons.update(result['blocking_reasons']); unknown += result['own_trade_rows'] is None
        eligible += result['input_checks_passed']
        selected += 'dataset_selection_pending' not in result['blocking_reasons']
        if example is None and item['apartment_id'] != '43113-51': example = result
    prediction = request_json(base, '/predict', {'area': 84.5, 'floor': 10, 'built_year': 2015})
    if set(prediction) != {'predicted_price'} or prediction['predicted_price'] <= 0:
        raise ValueError('Existing prediction contract changed')
    request_json(base, '/predict', {'area': 0, 'floor': 10, 'built_year': 2015}, expected=422)
    return {'checked_on': day, 'real_http_server_checked': True,
        'synthetic_requests_against_real_api': True, 'catalog_ids_checked': len(items),
        'selected_review_requests': selected, 'input_checks_passed': eligible,
        'unknown_history_count': unknown, 'blocking_reason_counts': dict(reasons),
        'binding': status['binding'], 'existing_predict_succeeded': True, 'invalid_predict_returned_422': True,
        'candidate_price_available': False, 'new_accuracy_metrics_computed': False}, example


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', default='http://127.0.0.1:8011')
    args = parser.parse_args()
    try:
        report, _ = check(args.base_url)
        print(json.dumps(report, ensure_ascii=False, indent=2))
    except (ValueError, KeyError, OSError):
        parser.exit(1, '실행 중인 API 검증을 중단했습니다. 서버·선택 버전·자료 상태를 확인하세요.\n')
