"""Collect public BOK rate history and official archived housing-report metadata.

No API application or credential is needed for these public webpages. Source HTML
is retained locally for review, not published as an unrestricted document copy.
"""
import argparse
import csv
from datetime import date,datetime,timedelta
from decimal import Decimal
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import ssl
import urllib.request
import urllib.parse
from zoneinfo import ZoneInfo

BOK_URL='https://www.bok.or.kr/portal/singl/baseRate/list.do?dataSeCd=01&menuNo=200643'
ARCHIVE_URL='https://www.index.go.kr/unity/potal/main/EachDtlPageDetail.do?idx_cd=1241'


class Tables(HTMLParser):
    def __init__(self):
        super().__init__();self.tables=[];self.table=None;self.row=None;self.cell=None;self.links=[]
    def handle_starttag(self,tag,attrs):
        if tag=='table':self.table=[]
        elif tag=='tr' and self.table is not None:self.row=[]
        elif tag in ('td','th') and self.row is not None:self.cell=[]
        elif tag=='a' and self.row is not None:self.links.append(dict(attrs))
    def handle_data(self,text):
        if self.cell is not None:self.cell.append(text)
    def handle_endtag(self,tag):
        if tag in ('td','th') and self.cell is not None:
            self.row.append(' '.join(''.join(self.cell).split()));self.cell=None
        elif tag=='tr' and self.row is not None:
            self.table.append({'cells':self.row,'links':self.links});self.row=None;self.links=[]
        elif tag=='table' and self.table is not None:
            self.tables.append(self.table);self.table=None


def parse_rates(html, start=date(2024,1,1)):
    parser=Tables();parser.feed(html)
    tables=[t for t in parser.tables if '변경일자' in str(t) and '기준금리' in str(t)]
    if len(tables)!=1:raise ValueError('Expected one official BOK rate-history table')
    year=None;events=[]
    for row in tables[0]:
        cells=row['cells']
        if len(cells)==3 and re.fullmatch(r'\d{4}',cells[0]):year=int(cells[0]);cells=cells[1:]
        if len(cells)!=2 or year is None:continue
        match=re.fullmatch(r'(\d{1,2})월\s*(\d{1,2})일',cells[0])
        if not match:continue
        changed=date(year,*map(int,match.groups()));rate=Decimal(cells[1])
        if not rate.is_finite() or not 0<=rate<=50:raise ValueError('Invalid rate value')
        if changed<start:continue
        events.append({'series':'bok_base_rate','change_date':changed.isoformat(),
            'available_from':(changed+timedelta(days=1)).isoformat(),'value_pct':str(rate),
            'availability_rule':'change_date_plus_one_day_contract_time_unknown','source_url':BOK_URL})
    dates=[r['change_date'] for r in events]
    if not events or len(dates)!=len(set(dates)):raise ValueError('Missing/duplicate rate events')
    return sorted(events,key=lambda r:r['change_date'])


def archive_entries(html):
    parser=Tables();parser.feed(html);rows=[]
    for table in parser.tables:
        for row in table:
            text=' '.join(row['cells'])
            if '전국주택가격동향조사' not in text or '.xlsx' not in text:continue
            found=re.search(r"(\d{2})\.(\d{1,2})월",text)
            dates=re.findall(r'20\d{2}-\d{2}-\d{2}',text)
            if found and dates:
                year,month=map(int,found.groups())
                if year>=25:
                    rows.append({'reference_period':f'{2000+year:04d}-{month:02d}',
                        'listed_date':dates[-1],'title':text,'links':row['links'],'archive_url':ARCHIVE_URL})
    return rows


def fetch(url):
    if url not in (BOK_URL,ARCHIVE_URL):raise ValueError('Only configured public source pages are fetched')
    import certifi
    context=ssl.create_default_context(cafile=certifi.where())
    request=urllib.request.Request(url,headers={'User-Agent':'EconMetrics public-data research/1.0'})
    with urllib.request.urlopen(request,context=context,timeout=30) as response:
        raw=response.read();encoding=response.headers.get_content_charset() or 'utf-8'
    return raw,raw.decode(encoding)


def collect(output, cache):
    output.mkdir(parents=True,exist_ok=True);cache.mkdir(parents=True,exist_ok=True)
    snapshots={}
    for name,url in [('bok_rates',BOK_URL),('housing_archive',ARCHIVE_URL)]:
        raw,html=fetch(url);(cache/(name+'.html')).write_bytes(raw)
        snapshots[name]={'url':url,'sha256':hashlib.sha256(raw).hexdigest(),'html':html}
    rates=parse_rates(snapshots['bok_rates']['html'])
    with (output/'bok_rate_events.csv').open('w',encoding='utf-8-sig',newline='') as handle:
        writer=csv.DictWriter(handle,fieldnames=list(rates[0]));writer.writeheader();writer.writerows(rates)
    archived=archive_entries(snapshots['housing_archive']['html'])
    (output/'housing_archive_entries.json').write_text(json.dumps(archived,ensure_ascii=False,indent=2)+'\n')
    info={'retrieved_at':datetime.now(ZoneInfo('Asia/Seoul')).isoformat(),
        'rate_events':len(rates),'archived_workbooks_listed':len(archived),
        'snapshots':{name:{k:v[k] for k in ('url','sha256')} for name,v in snapshots.items()},
        'rate_observation_start':'2024-01-01','rate_unit':'percent',
        'credentials_used':False,'restricted_location_inputs_used':False,
        'html_redistribution_reviewed':False}
    (output/'collection_manifest.json').write_text(json.dumps(info,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(info,ensure_ascii=False,indent=2));return info


def download_archives(output,cache):
    import certifi
    context=ssl.create_default_context(cafile=certifi.where());saved=[]
    entries=json.loads((output/'housing_archive_entries.json').read_text())
    folder=cache/'workbooks';folder.mkdir(parents=True,exist_ok=True)
    for row in entries:
        if not '2025-06'<=row['reference_period']<='2026-07':continue
        matches=[]
        for link in row['links']:
            found=re.fullmatch(r"javascript:fn_downLoadApndFile\('(\d+)','(\d+)','(\d+)'\)",link.get('href',''))
            if found:matches.append(found.groups())
        if len(matches)!=1:raise ValueError('Archive download identifier must be unique')
        seq,identity,kind=matches[0]
        # The public archive page's fn_downLoadApndFile uses this exact endpoint.
        url='https://www.index.go.kr/unity/potal/FileDown.do?'+urllib.parse.urlencode({'seq':seq,'id':identity,'div':kind})
        path=folder/(row['reference_period']+'.xlsx')
        if not path.exists():
            request=urllib.request.Request(url,headers={'User-Agent':'EconMetrics public-data research/1.0'})
            with urllib.request.urlopen(request,context=context,timeout=30) as response:raw=response.read()
            if not raw.startswith(b'PK'):raise ValueError('Expected an actual XLSX archive response')
            path.write_bytes(raw)
        saved.append({**row,'download_url':url,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
        print('Archived workbook received: '+row['reference_period'],flush=True)
    (output/'housing_workbook_manifest.json').write_text(json.dumps(saved,ensure_ascii=False,indent=2)+'\n')
    return saved


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True);parser.add_argument('--cache',type=Path,required=True)
    parser.add_argument('--download-archives',action='store_true')
    args=parser.parse_args()
    if args.download_archives:download_archives(args.output,args.cache)
    else:collect(args.output,args.cache)
