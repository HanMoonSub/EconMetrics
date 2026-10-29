"""Extract Heungdeok apartment sale changes from dated official monthly editions.

Only the edition's own reference month is retained; a later revised workbook is
never assigned backwards to the earlier month's original publication date.
"""
import argparse
import calendar
import csv
from datetime import date,datetime,timedelta
from decimal import Decimal
import hashlib
import json
from pathlib import Path


def month_before(period, months):
    y,m=map(int,period.split('-'));n=y*12+m-1-months
    return f'{n//12:04d}-{n%12+1:02d}'


def extract_values(header, rows, period):
    columns={}
    for index,value in enumerate(header):
        if isinstance(value,(date,datetime)):
            key=value.strftime('%Y-%m')
            if key in columns:raise ValueError('Duplicate reference-month column')
            columns[key]=index
    if not columns or max(columns)!=period:raise ValueError('Workbook edition/reference month mismatch')
    selected=[r for r in rows if len(r)>10 and str(r[5]).strip()=='43113'
              and str(r[7]).strip()=='001' and str(r[9]).strip()=='001']
    if len(selected)!=1:raise ValueError('Heungdeok apartment sale series must be unique')
    row=selected[0]
    if ('청주' not in str(row[3]) or '흥덕' not in str(row[4])
            or '아파트' not in str(row[6]) or str(row[8])!='매매지수'):
        raise ValueError('Region/housing/statistic labels disagree with codes')
    values={}
    for lag in (0,1,3):
        key=month_before(period,lag)
        if key not in columns:raise ValueError('Required previous index month missing')
        value=Decimal(str(row[columns[key]]))
        if not value.is_finite() or value<=0:raise ValueError('Invalid source price index')
        values[lag]=value
    return { 'mom_pct':str(((values[0]/values[1]-1)*100).quantize(Decimal('0.000001'))),
             'three_month_pct':str(((values[0]/values[3]-1)*100).quantize(Decimal('0.000001')))}


def extract(manifest_path, cache, output):
    import openpyxl
    manifest=json.loads(manifest_path.read_text());events=[]
    for item in sorted(manifest,key=lambda r:r['reference_period']):
        period=item['reference_period'];path=cache/'workbooks'/(period+'.xlsx')
        if hashlib.sha256(path.read_bytes()).hexdigest()!=item['sha256']:
            raise ValueError('Archived workbook evidence changed')
        workbook=openpyxl.load_workbook(path,read_only=True,data_only=True)
        try:
            sheet=workbook['지역별지수'];rows=sheet.iter_rows(values_only=True)
            header=next(rows);values=extract_values(header,rows,period)
        finally:workbook.close()
        posted=date.fromisoformat(item['listed_date']);year,month=map(int,period.split('-'))
        end=date(year,month,calendar.monthrange(year,month)[1])
        if posted<=end:raise ValueError('Publication must follow the observed month')
        events.append({'series':'heungdeok_apartment_sale_change','region_code':'43113',
            'reference_period':period,'observation_end':end.isoformat(),
            'archive_posted_date':posted.isoformat(),'available_from':(posted+timedelta(days=1)).isoformat(),
            **values,'availability_rule':'official_archive_listing_date_plus_one_day',
            'source_url':item['download_url'],'archive_url':item['archive_url'],
            'source_sha256':item['sha256'],'source_version_revision_history_verified':'false'})
    if not events:raise ValueError('No archived market events extracted')
    with output.open('w',encoding='utf-8-sig',newline='') as handle:
        writer=csv.DictWriter(handle,fieldnames=list(events[0]));writer.writeheader();writer.writerows(events)
    print(json.dumps({'archived_market_editions':len(events),
        'reference_start':events[0]['reference_period'],'reference_end':events[-1]['reference_period'],
        'region_code':'43113','latest_revised_series_backfilled':False},ensure_ascii=False))
    return events


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('manifest','cache','output'):p.add_argument('--'+name,type=Path,required=True)
    args=p.parse_args();extract(args.manifest,args.cache,args.output)
