"""Check the running September demo and save aggregate evidence locally."""
import argparse
from contextlib import nullcontext
from collections import Counter
import csv
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import re
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
MODEL = 'reviewed-split-residual-20261103-input-v1'


def get(base, path, payload=None):
    request = Request(base.rstrip('/')+path,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={'Content-Type':'application/json'} if payload is not None else {})
    try:
        with urlopen(request,timeout=30) as response:
            raw=response.read(); content_type=response.headers.get('Content-Type','')
            return response.status, json.loads(raw) if 'application/json' in content_type else raw.decode()
    except HTTPError as error: return error.code,json.load(error)


def run(base='http://127.0.0.1:8012'):
    code,status=get(base,'/demo/status')
    assert code==200 and status['available'] and status['model_version']==MODEL
    assert status['basis_date']=='2026-09-30' and status['live_price'] is False
    code,html=get(base,'/')
    assert code==200 and 'id="root"' in html
    assets=re.findall(r'(?:src|href)="(/assets/[^\"]+)"',html)
    assert assets
    for asset in assets:
        asset_code,body=get(base,asset);assert asset_code==200
        if asset.endswith('.js'):
            assert '/demo/predict' in body and 'http://localhost:8000' not in body
    items=[]
    for offset in (0,100):
        code,listing=get(base,f'/apartments?limit=100&offset={offset}');assert code==200
        items.extend(listing['items'])
    assert len(items)==189 and len({i['apartment_id'] for i in items})==189
    succeeded,blocked,reasons,example=0,0,Counter(),None
    for item in items:
        payload={'region_code':'43113','apartment_id':item['apartment_id'],'area':84.5,'floor':10,'built_year':item['built_year']}
        code,result=get(base,'/demo/predict',payload)
        if code==409:
            assert 'predicted_price' not in result;blocked+=1;reasons[result['detail']['code']]+=1
        else:
            assert code==200 and result['model_version']==MODEL and result['basis_date']=='2026-09-30'
            assert result['live_price'] is False and result['final_evaluation_complete'] is False
            assert result['reference_rows']>=3 and math.isfinite(result['predicted_price']) and result['predicted_price']>0
            succeeded+=1
            if example is None:example={'name':item['display_name'],'request':payload,'response':result}
    assert example is not None
    changed={**example['request'],'as_of_date':'2026-10-01'}
    code,result=get(base,'/demo/predict',changed);assert code==422 and 'predicted_price' not in result
    # The prior local diagnostic contains already-inspected September rows.
    # Verify its Sept 30 outputs without accessing any new target period.
    prior=ROOT/'outputs/reviewed_diagnostic_20261103/contract_lag_predictions.csv'
    compared=0
    with (prior.open() if prior.is_file() else nullcontext([])) as stream:
        for row in csv.DictReader(stream):
            if row['contract_date'][:10]!='2026-09-30' or int(float(row['own_trade_rows']))<3:continue
            payload={'region_code':'43113','apartment_id':row['aptSeq'],'area':float(row.get('area',0)),
                'floor':int(float(row.get('floor',0))),'built_year':int(float(row.get('built_year',0)))}
            # Detailed diagnostic CSV intentionally omits physical inputs. Use
            # its pinned reference row, rather than infer them from prices.
            source=ROOT/'.work/versioned_model_data/827efab95f1a472294cc4cfb40ae664e/reference.csv'
            with source.open() as values:
                original=next(r for r in csv.DictReader(values) if r['source_csv_row']==row['source_csv_row'])
            payload.update(area=float(original['area']),floor=int(original['floor']),built_year=int(original['built_year']))
            code,result=get(base,'/demo/predict',payload);assert code==200
            assert math.isclose(result['predicted_price'],float(row['reviewed_candidate']),rel_tol=1e-12,abs_tol=1e-8)
            compared+=1
    if prior.is_file(): assert compared>0
    protected=json.loads((ROOT/'model_training/selected_reference_plan_20261103.json').read_text())['protected_files_sha256']
    assert all(hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==expected for name,expected in protected.items())
    report={'checked_at':datetime.now(ZoneInfo('Asia/Seoul')).isoformat(),
        'web_origin':base,'basis_date':'2026-09-30','model_version':MODEL,
        'built_page_and_assets_served':True,'same_origin_frontend_calls_new_demo_endpoint':True,
        'catalog_ids_checked':len(items),'successful_demo_requests':succeeded,'blocked_demo_requests':blocked,
        'blocking_reason_counts':dict(reasons),'client_supplied_date_rejected':True,
        'prior_September_30_diagnostic_rows_exactly_matched':compared,
        'prior_diagnostic_available':prior.is_file(),
        'protected_files_checked':len(protected),'new_weights_created':False,
        'October_targets_read':False,'live_price':False,'final_evaluation_complete':False,
        'synthetic_physical_requests_not_accuracy_evaluation':True}
    folder=ROOT/'.work/september_web_demo_20261104';folder.mkdir(parents=True,exist_ok=False)
    for name,value in [('http_validation.json',report),('example.json',example)]:
        with (folder/name).open('x') as out:json.dump(value,out,ensure_ascii=False,indent=2)
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--base-url',default='http://127.0.0.1:8012')
    run(parser.parse_args().base_url)
