from copy import deepcopy
from datetime import date,datetime
import unittest

from collect_macro_sources import parse_rates
from extract_archived_market import extract_values
from build_macro_features import enrich,asof_values,validate_events


class MacroFeatureTests(unittest.TestCase):
    def setUp(self):
        self.rates=[{'change_date':'2025-05-29','available_from':'2025-05-30','value_pct':'2.50'},
                    {'change_date':'2026-07-16','available_from':'2026-07-17','value_pct':'2.75'}]
        self.market=[{'region_code':'43113','reference_period':'2026-05','observation_end':'2026-05-31',
                     'archive_posted_date':'2026-06-15','available_from':'2026-06-16','mom_pct':'0.1','three_month_pct':'0.3'},
                    {'region_code':'43113','reference_period':'2026-06','observation_end':'2026-06-30',
                     'archive_posted_date':'2026-07-15','available_from':'2026-07-16','mom_pct':'0.2','three_month_pct':'0.4'}]

    def test_rate_rowspan_and_next_day_cutoff(self):
        html='<table><tr><th>변경일자</th><th>기준금리</th></tr><tr><td rowspan="2">2026</td><td>08월 27일</td><td>3.00</td></tr><tr><td>07월 16일</td><td>2.75</td></tr></table>'
        result=parse_rates(html)
        self.assertEqual(result[0]['change_date'],'2026-07-16')
        self.assertEqual(result[1]['available_from'],'2026-08-28')
        with self.assertRaises(ValueError):parse_rates('<table><tr><td>unrelated</td></tr></table>')

    def test_day_of_announcement_and_month_end_are_not_lookahead(self):
        rate,market=asof_values(date(2026,7,15),self.rates,self.market)
        self.assertEqual((rate['value_pct'],market['reference_period']),('2.50','2026-05'))
        rate,market=asof_values(date(2026,7,16),self.rates,self.market)
        self.assertEqual((rate['value_pct'],market['reference_period']),('2.50','2026-06'))
        self.assertEqual(asof_values(date(2026,7,17),self.rates,self.market)[0]['value_pct'],'2.75')
        self.assertEqual(asof_values(date(2020,1,1),self.rates,self.market),(None,None))

    def test_late_old_vintage_does_not_displace_newer_month(self):
        late={**self.market[0],'archive_posted_date':'2026-07-20','available_from':'2026-07-21'}
        self.assertEqual(asof_values(date(2026,7,25),self.rates,self.market+[late])[1]['reference_period'],'2026-06')

    def test_scope_preservation_and_no_training_side_effect(self):
        rows=[{'source_csv_row':'synthetic-1','sggCd':'43113','contract_date':'2026-07-16',
               'price_manwon':'synthetic-price','spatial_feature_training_eligible':'false'}]
        original=deepcopy(rows);result,summary=enrich(rows,self.rates,self.market)
        self.assertEqual(rows,original)
        self.assertEqual(result[0]['spatial_feature_training_eligible'],'false')
        self.assertEqual(result[0]['price_manwon'],'synthetic-price')
        self.assertEqual(summary['publication_after_contract_violations'],0)
        self.assertFalse(summary['model_retrained'])
        with self.assertRaises(ValueError):enrich([{**rows[0],'sggCd':'43111'}],self.rates,self.market)
        with self.assertRaises(ValueError):enrich(result,self.rates,self.market)

    def test_invalid_dates_duplicates_and_missing_sources_fail(self):
        for rates,market in [(self.rates+self.rates,self.market),([],self.market),
                             (self.rates,[{**self.market[0],'available_from':'2026-05-01'}]),
                             (self.rates,[{**self.market[0],'region_code':'43111'}])]:
            with self.assertRaises(ValueError):validate_events(rates,market)

    def test_archived_edition_region_type_and_month_must_match(self):
        header=[None]*11+[datetime(2026,m,1) for m in (3,4,5,6)]
        row=[None]*11+[100,102,105,110]
        for index,value in {3:'청주',4:'흥덕',5:'43113',6:'01.아파트',7:'001',8:'매매지수',9:'001'}.items():row[index]=value
        result=extract_values(header,[row],'2026-06')
        self.assertEqual(result['three_month_pct'],'10.000000')
        for period,rows in [('2026-05',[row]),('2026-06',[row,row]),('2026-06',[[*row[:5],'43111',*row[6:]]])]:
            with self.assertRaises(ValueError):extract_values(header,rows,period)


if __name__=='__main__':unittest.main()
