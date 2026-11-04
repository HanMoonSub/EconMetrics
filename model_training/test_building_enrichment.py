from contextlib import redirect_stdout
from copy import deepcopy
import csv
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from enrich_building_features import (BUILDING_FIELDS, GROUP_FIELDS, ROOT, enrich,
    identity_digest, load_evidence, match_trade, prepare, read_csv, residential)


def example():
    target = {'id': 'p_example', 'sigunguCd': '43113', 'bjdongCd': '11500', 'platGbCd': '0',
              'bun': '0100', 'ji': '0000'}
    title = {'mgmBldrgstPk': 'opaque-key-001', 'mainAtchGbCd': '0', 'mainPurpsCdNm': '공동주택',
             'bldNm': '예시아파트', 'dongNm': '101동', 'newPlatPlc': '청주시 예시로 12',
             'useAprDay': '20200101', 'hhldCnt': 60, 'grndFlrCnt': 15}
    trade = {'aptSeq':'example', 'sggCd':'43113', 'umdCd':'11500', 'landCd':'1', 'jibun':'100',
             'roadNm':'예시로', 'roadNmBonbun':'00012', 'roadNmBubun':'00000',
             'aptDong':'101', 'built_year':'2020', 'floor':'5', 'kapt_households':'60.0', 'kapt_buildings':'1',
             'price_manwon':'30000', 'dealAmount':'30,000'}
    evidence = {('p_example','getBrTitleInfo'):[title], ('p_example','getBrRecapTitleInfo'):[{'hhldCnt':60}]}
    return trade, target, title, evidence


class BuildingEnrichmentRulesTests(unittest.TestCase):
    def test_building_and_group_counts_have_distinct_units(self):
        trade, target, title, evidence = example()
        result = match_trade(trade, [target], evidence, {})
        self.assertEqual(result['bld_match_status'], 'matched_building_and_group')
        self.assertEqual(result['bld_register_pk'], 'opaque-key-001')
        self.assertEqual(result['bld_building_households'],60)
        self.assertEqual(result['bld_group_residential_buildings'],1)
        self.assertFalse(residential({**title,'mainPurpsCdNm':'제1종근린생활시설','hhldCnt':18}))
        self.assertFalse(residential({**title,'hhldCnt':0}))

    def test_year_parcel_label_and_floor_conflicts_never_add_features(self):
        for field, value in [('built_year','2019'),('jibun','101'),('aptDong','102'),('floor','16')]:
            trade,target,title,evidence=example();trade[field]=value
            result=match_trade(trade,[target],evidence,{})
            self.assertEqual(result['bld_match_status'],'review_source_conflict')
            self.assertTrue(result['bld_match_issues'])
            self.assertTrue(all(result[k]=='' for k in BUILDING_FIELDS+GROUP_FIELDS))

    def test_household_disagreement_retains_only_verified_building(self):
        trade,target,title,evidence=example();trade['kapt_households']='999'
        result=match_trade(trade,[target],evidence,{})
        self.assertEqual(result['bld_match_status'],'matched_building_only')
        self.assertTrue(result['bld_register_pk'])
        self.assertTrue(all(result[k]=='' for k in GROUP_FIELDS))

    def test_missing_building_label_does_not_invent_one(self):
        trade,target,title,evidence=example();trade['aptDong']='';trade['kapt_buildings']='2';trade['kapt_households']='120'
        evidence[('p_example','getBrTitleInfo')].append({**title,'mgmBldrgstPk':'second','dongNm':'102동'})
        evidence[('p_example','getBrRecapTitleInfo')]=[{'hhldCnt':120}]
        result=match_trade(trade,[target],evidence,{})
        self.assertEqual(result['bld_match_status'],'matched_group_only')
        self.assertEqual(result['bld_group_households'],120)
        self.assertEqual(result['bld_register_pk'],'')
        evidence[('p_example','getBrTitleInfo')][1]['useAprDay']='20210101'
        self.assertEqual(match_trade(trade,[target],evidence,{})['bld_match_status'],'review_source_conflict')

    def test_failed_and_empty_queries_are_distinguished(self):
        trade,target,title,evidence=example()
        result=match_trade(trade,[target],{}, {('p_example','getBrTitleInfo'):'HTTP 503'})
        self.assertEqual(result['bld_match_status'],'api_incomplete')
        result=match_trade(trade,[target],{('p_example','getBrTitleInfo'):[]},{})
        self.assertEqual(result['bld_match_status'],'no_eligible_residential_record')
        result=match_trade(trade,[target],evidence,{('p_example','getBrRecapTitleInfo'):'HTTP 503'})
        self.assertEqual(result['bld_match_status'],'matched_building_only')

    def test_price_is_not_matching_evidence(self):
        trade,target,title,evidence=example();before=match_trade(trade,[target],evidence,{})
        digest_before=identity_digest([trade]);trade.update(price_manwon='1',dealAmount='1')
        self.assertEqual(match_trade(trade,[target],evidence,{}),before)
        self.assertEqual(identity_digest([trade]),digest_before)


class BuildingEnrichmentSnapshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory();cls.path=Path(cls.temp.name)
        cls.source=ROOT/'reports/kapt_review_20261027/trades_enriched_snapshot.csv'
        cls.mapping=ROOT/'reports/kapt_review_20261027/complex_mapping.csv'
        cls.targets=ROOT/'data/reviews/building_targets_20261028.json'
        cls.snapshot=ROOT/'data/external/building_20261028'
        with redirect_stdout(io.StringIO()):
            cls.summary=enrich(cls.source,cls.mapping,cls.targets,cls.snapshot,cls.path/'output')

    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()

    def test_all_original_trade_and_kapt_values_are_preserved(self):
        original=read_csv(self.source);actual=read_csv(self.path/'output/trades_enriched_building.csv')
        self.assertEqual(len(actual),4666)
        for a,b in zip(original,actual):self.assertEqual(a,{k:b[k] for k in a})
        self.assertEqual(self.summary['scope_complex_ids'],136)
        self.assertEqual(self.summary['scope_trade_rows'],4358)
        self.assertEqual(self.summary['complete_queries'],284)
        self.assertEqual(self.summary['failed_queries'],0)
        self.assertTrue(self.summary['collection_complete'])

    def test_unresolved_and_outside_scope_keep_blank_features(self):
        rows=read_csv(self.path/'output/trades_enriched_building.csv')
        outside=[r for r in rows if r['bld_match_status']=='outside_scope'];self.assertEqual(len(outside),308)
        for r in rows:
            if not r['bld_match_status'].startswith('matched_'):
                self.assertTrue(all(r[k]=='' for k in BUILDING_FIELDS+GROUP_FIELDS))
            elif r['bld_match_status']=='matched_building_only':
                self.assertTrue(all(r[k]=='' for k in GROUP_FIELDS))
        self.assertEqual(sum(r['bld_match_status'].startswith('matched_') for r in rows),self.summary['matched_trade_rows'])

    def test_evidence_tampering_rejected(self):
        copy=self.path/'modified_snapshot';shutil.copytree(self.snapshot,copy)
        file=next((copy/'responses').glob('*/getBrTitleInfo/page1.json'));file.write_text(file.read_text()+' ')
        with self.assertRaisesRegex(ValueError,'Evidence bytes changed'):
            load_evidence(copy,json.loads(self.targets.read_text()))

    def test_target_preparation_is_idempotent(self):
        out=self.path/'prepared_targets.json';shutil.copy2(self.targets,out);before=out.read_bytes()
        with redirect_stdout(io.StringIO()):prepare(self.mapping,self.source,ROOT/'data/external/kapt_20261026',out)
        self.assertEqual(before,out.read_bytes())

    def test_changed_source_identity_rejected(self):
        rows=read_csv(self.source);rows[0]['jibun']='different'
        p=self.path/'changed_source.csv'
        with p.open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
        with self.assertRaisesRegex(ValueError,'Source identities'):
            enrich(p,self.mapping,self.targets,self.snapshot,self.path/'must_not_write')
        self.assertFalse((self.path/'must_not_write').exists())

    def test_changed_kapt_identity_rejected(self):
        rows=read_csv(self.source)
        next(r for r in rows if r['kapt_code'])['kapt_code']='incorrect-code'
        p=self.path/'changed_kapt_source.csv'
        with p.open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
        with self.assertRaisesRegex(ValueError,'K-APT identity differs'):
            enrich(p,self.mapping,self.targets,self.snapshot,self.path/'must_not_write_kapt')
        self.assertFalse((self.path/'must_not_write_kapt').exists())


if __name__=='__main__':unittest.main()
