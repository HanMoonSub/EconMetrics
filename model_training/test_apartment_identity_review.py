"""Selection identity evidence must not silently become merged model history."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from compare_public_features import ROOT
from review_apartment_identities import building_key, load_scoped, verify_group


class ApartmentIdentityReviewTests(unittest.TestCase):
    def setUp(self):
        self.target = dict(sigunguCd='43113', bjdongCd='11400', platGbCd='0', bun='0168', ji='0000')
        self.row = dict(sggCd='43113', umdCd='11400', landCd='1', bonbun='0168', bubun='0000',
                        buildYear='1988', aptDong='A', floor='5', roadNm='합성로', roadNmBonbun='00022', roadNmBubun='00000',
                        dealAmount='10000')
        self.title = dict(mainAtchGbCd='0', mainPurpsCdNm='공동주택', hhldCnt='40', dongNm='A동',
                          useAprDay=' ', newPlatPlc='충청북도 청주시 흥덕구 합성로 22 (복대동)',
                          grndFlrCnt='5', mgmBldrgstPk='synthetic-register-A')
        self.rule = dict(expected_dongs=['A'], expected_households=40, allow_missing_approval_date=True, approval_date='')
        self.counts = {('43113','11400',168,0):1}

    def verify(self, row=None, title=None, rule=None, counts=None):
        return verify_group(rule or self.rule, [row or self.row], self.target,
                            [title or self.title], counts or self.counts)

    def test_alphanumeric_dong_labels_preserve_distinct_buildings(self):
        self.assertEqual([building_key(x) for x in ['A', 'A동', 'a동']], ['A','A','A'])
        self.assertEqual(building_key('0209동'), '209')
        self.assertNotEqual(building_key('A동'), building_key('B동'))
        self.assertNotEqual(building_key('101동'), building_key('201동'))

    def test_missing_approval_year_is_explicitly_unverified_not_filled_with_trade_year(self):
        before = copy.deepcopy(self.row)
        selected, year_verified = self.verify()
        self.assertEqual(selected[0]['mgmBldrgstPk'], 'synthetic-register-A')
        self.assertFalse(year_verified)
        self.assertEqual(self.row, before)
        self.assertEqual(self.row['buildYear'], '1988')

    def test_missing_year_cannot_disambiguate_shared_parcel_or_unlabeled_trade(self):
        for row, counts in [({**self.row,'aptDong':''}, self.counts),
                            (self.row, {('43113','11400',168,0):2})]:
            with self.assertRaises(ValueError):
                self.verify(row=row, counts=counts)

    def test_year_conflict_is_rejected_instead_of_overwritten(self):
        rule = {**self.rule, 'allow_missing_approval_date':False, 'approval_date':'19880101'}
        with self.assertRaises(ValueError):
            self.verify(title={**self.title,'useAprDay':'19910101'}, rule=rule)
        with self.assertRaises(ValueError):
            self.verify(row={**self.row,'buildYear':'1987'}, title={**self.title,'useAprDay':'19880101'}, rule=rule)

    def test_address_dong_floor_and_parcel_disagreements_stop_release(self):
        for field, value in [('roadNm','다른로'),('aptDong','B'),('floor','6'),('bonbun','0169')]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.verify(row={**self.row,field:value})

    def test_register_counts_and_duplicate_buildings_cannot_satisfy_a_review(self):
        with self.assertRaises(ValueError):
            self.verify(title={**self.title,'hhldCnt':'41'})
        with self.assertRaises(ValueError):
            verify_group(self.rule,[self.row],self.target,[self.title,self.title],self.counts)

    def test_selection_identity_is_independent_of_transaction_price(self):
        original = self.verify()
        changed = self.verify(row={**self.row,'dealAmount':'999999999'})
        self.assertEqual(original, changed)

    def test_saved_evidence_hashes_are_enforced_before_release(self):
        real = json.loads((ROOT/'data/reviews/apartment_identity_rules_20261102.json').read_text())['sources']['new']
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = {'snapshot':'snapshot','targets':'targets.json'}
            (root/'targets.json').write_bytes((ROOT/real['targets']).read_bytes())
            manifest = json.loads((ROOT/real['snapshot']/'collection_manifest.json').read_text())
            (root/'snapshot').mkdir()
            (root/'snapshot/collection_manifest.json').write_text(json.dumps(manifest))
            for result in manifest['results']:
                if result['target_id'] == 'myeongseong_a':
                    for entry in result['files']:
                        output = root/'snapshot'/entry['path']; output.parent.mkdir(parents=True,exist_ok=True)
                        output.write_bytes((ROOT/real['snapshot']/entry['path']).read_bytes())
            pins={};load_scoped(root,source,'myeongseong_a',pins)
            first=next(r for r in manifest['results'] if r['target_id']=='myeongseong_a')['files'][0]['path']
            changed=root/'snapshot'/first;changed.write_bytes(changed.read_bytes()+b' ')
            with self.assertRaises(ValueError):load_scoped(root,source,'myeongseong_a',{})

    def test_actual_six_groups_keep_disjoint_keys_and_original_ids_and_years(self):
        review=json.loads((ROOT/'reports/apartment_identity_review_20261102/review.json').read_text())
        old=json.loads((ROOT/'data/processed/apartment_catalog_20261102.json').read_text())['items']
        new=json.loads((ROOT/'data/processed/apartment_catalog_reviewed_20261102.json').read_text())['items']
        expected={'43113-55','43113-115','43113-30','43113-401','43113-416','43113-417'}
        self.assertEqual(set(review['groups']),expected)
        keys=[key for group in review['groups'].values() for key in group['register_pks']]
        self.assertEqual(len(keys),len(set(keys)))
        self.assertEqual({i['apartment_id']:i['built_year'] for i in old},{i['apartment_id']:i['built_year'] for i in new})
        self.assertEqual({k for k,v in review['groups'].items() if not v['approval_year_verified']},{'43113-30','43113-401'})
        self.assertEqual(review['trade_rows_merged'],0)
        self.assertEqual(review['shared_aliases']['명성'],['43113-30','43113-401'])


if __name__ == '__main__':
    unittest.main()
