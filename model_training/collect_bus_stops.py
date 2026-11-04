"""Collect an entire city's public TAGO stop list, never apartment coordinates.

Uses TAGO_SERVICE_KEY/MOLIT_SERVICE_KEY or a hidden prompt. No key/URL logging.
"""
import argparse
from datetime import datetime
import getpass
import hashlib
import json
import os
from pathlib import Path
import ssl
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

from collect_building_snapshot import parse_page

BASE = 'https://apis.data.go.kr/1613000/BusSttnInfoInqireService/'


def fetch(operation, params, key):
    if operation not in ('getCtyCodeList', 'getSttnNoList') or set(params)-{'cityCode','pageNo','numOfRows'}:
        raise ValueError('Only city-wide queries without apartment coordinates are allowed')
    query = urllib.parse.urlencode({**params, '_type':'json', 'serviceKey':urllib.parse.unquote(key)})
    import certifi
    context = ssl.create_default_context(cafile=certifi.where())
    try:
        with urllib.request.urlopen(BASE+operation+'?'+query, context=context, timeout=25) as response:
            text = response.read().decode('utf-8-sig')
    except urllib.error.HTTPError as error:
        raise RuntimeError('TAGO HTTP '+str(error.code)) from None
    except urllib.error.URLError as error:
        raise RuntimeError('TAGO network error: '+type(error.reason).__name__) from None
    for secret in {key, urllib.parse.unquote(key), urllib.parse.quote(key,safe='')}:
        if secret:text=text.replace(secret,'[REDACTED]')
    return text


def city_items(text):
    try:
        response=json.loads(text)['response']
        code=str(response['header']['resultCode'])
        items=response['body']['items']['item']
        if code not in ('00','0'):raise ValueError('TAGO city API unsuccessful')
        if isinstance(items,dict):items=[items]
    except (json.JSONDecodeError,KeyError,TypeError):
        root=ET.fromstring(text)
        code=root.findtext('.//resultCode') or root.findtext('.//returnReasonCode')
        if code not in ('00','0'):
            raise ValueError('TAGO city API error code: '+str(code or 'missing'))
        items=[{c.tag:c.text or '' for c in e} for e in root.findall('.//items/item')]
    if not isinstance(items,list) or not items:raise ValueError('Empty/invalid TAGO city list')
    return items


def collect(output, key, city_name='청주시'):
    output.mkdir(parents=True,exist_ok=True,mode=0o700);output.chmod(0o700)
    text=fetch('getCtyCodeList',{},key)
    cities=city_items(text)
    selected=[r for r in cities if str(r.get('cityname','')).strip()==city_name]
    if len(selected)!=1:raise ValueError('Requested city code must be uniquely verified')
    code=str(selected[0]['citycode'])
    (output/'cities.json').write_text(text)
    rows=[];expected=None;page=1;files=[];page_size=None
    while True:
        text=fetch('getSttnNoList',{'cityCode':code,'pageNo':page,'numOfRows':1000},key)
        body,items=parse_page(text)
        if int(body['pageNo'])!=page:raise ValueError('TAGO page mismatch')
        size=int(body['numOfRows'])
        if size<=0 or len(items)>size or (page_size is not None and page_size!=size):
            raise ValueError('TAGO page size invalid or changed')
        page_size=size
        total=int(body['totalCount'])
        if expected is not None and total!=expected:raise ValueError('TAGO total changed across pages')
        expected=total
        if total<=0:raise ValueError('Empty TAGO stop list is not evidence of no bus stops')
        path=output/f'page{page}.json';path.write_text(text)
        files.append({'name':path.name,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
        rows.extend(items)
        if len(rows)==expected:break
        if not items or len(rows)>expected:raise ValueError('TAGO pagination incomplete')
        page+=1
        if page>100:raise ValueError('TAGO pagination exceeded safety limit')
    ids=[str(r.get('nodeid','')).strip() for r in rows]
    if any(not k for k in ids) or len(ids)!=len(set(ids)):raise ValueError('Missing/duplicate TAGO stop IDs')
    (output/'stops.json').write_text(json.dumps(rows,ensure_ascii=False))
    result={'source_url':'https://www.data.go.kr/data/15098534/openapi.do',
        'city_name':city_name,'city_code':code,'rows':len(rows),'totalCount':expected,
        'pages':page,'files':files,'retrieved_at':datetime.now(ZoneInfo('Asia/Seoul')).isoformat(),
        'license':'이용허락범위 제한 없음','crs':'EPSG:4326',
        'historical_availability_verified':False,'apartment_coordinates_sent':False}
    (output/'manifest.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    for path in output.iterdir():
        if path.is_file():path.chmod(0o600)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--city-name',default='청주시')
    args=parser.parse_args();os.umask(0o077)
    key=os.environ.get('TAGO_SERVICE_KEY') or os.environ.get('MOLIT_SERVICE_KEY') or getpass.getpass('Service key (hidden): ')
    try:collect(args.output,key,args.city_name)
    except (ValueError,RuntimeError,ET.ParseError) as error:
        raise SystemExit(str(error)) from None
