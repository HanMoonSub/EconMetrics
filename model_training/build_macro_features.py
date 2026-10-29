"""Join public macro observations by conservatively verified availability date.

No retraining is performed. Restricted spatial rows/results stay private.
"""
import argparse
from collections import Counter
from datetime import date,datetime,timedelta
from decimal import Decimal
import csv
import json
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from prepare_location_data import private_location_path,read_csv,verify_local_processing

ADDED=('macro_bok_base_rate_pct','macro_bok_change_date','macro_bok_available_from',
       'macro_heungdeok_apt_sale_mom_pct','macro_heungdeok_apt_sale_3m_pct',
       'macro_market_reference_period','macro_market_available_from',
       'macro_market_observation_age_days','macro_market_status',
       'macro_publication_date_alignment_verified','macro_market_revision_history_verified')


def validate_events(rates,market):
    if not rates or not market:raise ValueError('Missing macro source is not a zero observation')
    seen=set()
    for row in rates:
        changed=date.fromisoformat(row['change_date']);available=date.fromisoformat(row['available_from'])
        rate=Decimal(row['value_pct'])
        if available!=changed+timedelta(days=1) or not rate.is_finite() or not 0<=rate<=50:
            raise ValueError('Invalid rate availability/value')
        if changed in seen:raise ValueError('Duplicate rate change date')
        seen.add(changed)
    seen=set()
    for row in market:
        end=date.fromisoformat(row['observation_end']);posted=date.fromisoformat(row['archive_posted_date'])
        available=date.fromisoformat(row['available_from'])
        if (row['region_code']!='43113' or end.strftime('%Y-%m')!=row['reference_period']
                or posted<=end or available!=posted+timedelta(days=1)):
            raise ValueError('Market region/period/publication mismatch')
        key=(row['reference_period'],posted)
        if key in seen:raise ValueError('Duplicate market vintage')
        seen.add(key)
        for name in ('mom_pct','three_month_pct'):
            value=Decimal(row[name])
            if not value.is_finite() or not -100<value<100:raise ValueError('Invalid market change')


def asof_values(day,rates,market):
    prior=[r for r in rates if date.fromisoformat(r['available_from'])<=day]
    chosen=[r for r in market if date.fromisoformat(r['available_from'])<=day]
    rate=max(prior,key=lambda r:r['change_date']) if prior else None
    # A late-posted revision of an older month cannot displace a newer known month.
    vintage=max(chosen,key=lambda r:(r['reference_period'],r['archive_posted_date'])) if chosen else None
    return rate,vintage


def enrich(rows,rates,market):
    validate_events(rates,market)
    if not rows or any(r.get('sggCd')!='43113' for r in rows):raise ValueError('Trade scope must remain Heungdeok-gu 43113')
    ids=[r.get('source_csv_row','') for r in rows]
    if any(not k for k in ids) or len(ids)!=len(set(ids)):raise ValueError('Trade identifiers must be unique')
    if any(set(ADDED)&set(r) for r in rows):raise ValueError('Refuse to overwrite existing macro features')
    cache={};result=[]
    for row in rows:
        day=date.fromisoformat(row['contract_date'])
        if day not in cache:cache[day]=asof_values(day,rates,market)
        rate,event=cache[day];added={key:'' for key in ADDED}
        if rate:
            added.update(macro_bok_base_rate_pct=rate['value_pct'],macro_bok_change_date=rate['change_date'],
                         macro_bok_available_from=rate['available_from'])
        if event:
            age=(day-date.fromisoformat(event['observation_end'])).days
            added.update(macro_heungdeok_apt_sale_mom_pct=event['mom_pct'],
                macro_heungdeok_apt_sale_3m_pct=event['three_month_pct'],
                macro_market_reference_period=event['reference_period'],
                macro_market_available_from=event['available_from'],macro_market_observation_age_days=str(age),
                macro_market_status='last_verified_archived_edition_not_guaranteed_latest_release',
                macro_market_revision_history_verified='false')
        else:added['macro_market_status']='no_prior_verified_edition'
        added['macro_publication_date_alignment_verified']='true' if rate and event else 'false'
        result.append({**row,**added})
    if not all(all(a[k]==b[k] for k in a) for a,b in zip(rows,result)):
        raise ValueError('Original trade values changed')
    months=sorted({r['contract_date'][:7] for r in result})
    cutoff=months[-2]+'-01' if len(months)>2 else None
    train=[r for r in result if cutoff and r['contract_date']<cutoff]
    test=[r for r in result if cutoff and r['contract_date']>=cutoff]
    summary={'trade_rows':len(result),'rate_matched_rows':sum(bool(r['macro_bok_base_rate_pct']) for r in result),
        'market_matched_rows':sum(bool(r['macro_market_reference_period']) for r in result),
        'rate_value_counts':dict(Counter(r['macro_bok_base_rate_pct'] for r in result)),
        'market_reference_counts':dict(Counter(r['macro_market_reference_period'] for r in result)),
        'publication_after_contract_violations':sum(
            any(r[k] and r[k]>r['contract_date'] for k in ('macro_bok_available_from','macro_market_available_from')) for r in result),
        'original_trade_values_preserved':True,'model_retrained':False,
        'comparison_test_start':cutoff,'comparison_train_rows':len(train),'comparison_test_rows':len(test),
        'train_rate_levels':sorted({r['macro_bok_base_rate_pct'] for r in train if r['macro_bok_base_rate_pct']}),
        'test_rate_levels':sorted({r['macro_bok_base_rate_pct'] for r in test if r['macro_bok_base_rate_pct']}),
        'market_archive_revision_history_verified':False,
        'raw_or_spatial_values_in_public_report':False}
    summary['rate_varies_in_existing_train_window']=len(summary['train_rate_levels'])>1
    return result,summary


def build(source,rates_path,market_path,usage_path,output):
    usage=json.loads(usage_path.read_text());verify_local_processing(usage)
    source=private_location_path(source,usage);output=private_location_path(output,usage)
    rows,summary=enrich(read_csv(source),read_csv(rates_path),read_csv(market_path))
    output.mkdir(parents=True,exist_ok=True,mode=0o700);output.chmod(0o700)
    path=private_location_path(output/'trades_with_macro_features.csv',usage)
    with path.open('w',encoding='utf-8-sig',newline='') as handle:
        path.chmod(0o600);writer=csv.DictWriter(handle,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    summary['generated_at']=datetime.now(ZoneInfo('Asia/Seoul')).isoformat()
    target=private_location_path(output/'summary.json',usage)
    target.write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n');target.chmod(0o600)
    print(json.dumps(summary,ensure_ascii=False,indent=2));return summary


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('source','rates','market','usage','output'):p.add_argument('--'+name,type=Path,required=True)
    args=p.parse_args();os.umask(0o077)
    try:build(args.source,args.rates,args.market,args.usage,args.output)
    except (ValueError,KeyError,OSError):raise SystemExit('Local macro join stopped; actual trade values withheld.') from None
