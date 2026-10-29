from contextlib import redirect_stdout
from copy import deepcopy
import csv
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest

from prepare_location_data import (ADDRESS_FIELDS, COORDINATE_FIELDS, ROOT, SOURCE,
    coordinate_index, join, normalize_address, prepare, read_csv)


class LocationFixture:
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory();cls.root=Path(cls.temp.name)
        cls.prepared=cls.root/'prepared'
        with redirect_stdout(io.StringIO()):
            cls.summary=prepare(SOURCE,ROOT/'data/external/building_20261028',
                ROOT/'data/reviews/building_targets_20261028.json',cls.prepared)

    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()


class LocationPreparationTests(LocationFixture,unittest.TestCase):
    def test_unreviewed_terms_block_processing_before_coordinate_file_is_opened(self):
        reviewed={'terms_reviewed':True,'local_processing_allowed':True,
                  'terms_reference':'Synthetic test terms only'}
        for field,value in [('terms_reviewed',False),('local_processing_allowed',None),
                            ('terms_reference','')]:
            with self.subTest(field=field),self.assertRaisesRegex(ValueError,'terms'):
                coordinate_index(self.root/'must_not_be_opened.csv',
                                 {**reviewed,field:value},set())

    def test_actual_coordinates_are_not_invented(self):
        self.assertEqual(self.summary['source_trade_rows'],4666)
        self.assertEqual(self.summary['target_addresses'],138)
        self.assertEqual(self.summary['preparation_status_counts'],
            {'ready_for_coordinate_join':4116,'outside_verified_building_scope':550})
        self.assertEqual(self.summary['actual_coordinate_rows'],0)
        self.assertFalse(self.summary['actual_navigation_file_received'])
        for row in read_csv(self.prepared/'address_targets.csv'):
            self.assertEqual((row['latitude'],row['longitude']),('',''))

    def test_missing_underground_codes_need_register_evidence(self):
        self.assertEqual(self.summary['recovered_underground_code_rows'],195)
        links=read_csv(self.prepared/'trade_address_links.csv')
        self.assertEqual(sum(r['key_provenance']=='register_filled_underground_code' for r in links),195)
        with self.assertRaises(ValueError):normalize_address('431133014065','','1036','0')

    def test_address_numbers_normalize_but_bad_codes_do_not(self):
        self.assertEqual(normalize_address('431133014065','0','0012','0000'),('431133014065','0','12','0'))
        for values in [('short','0','12','0'),('431133014065','9','12','0'),('431133014065','0','0','0')]:
            with self.assertRaises(ValueError):normalize_address(*values)


@unittest.skipUnless(importlib.util.find_spec('pyproj'),'Optional pyproj required for coordinate conversion tests')
class LocationJoinTests(LocationFixture,unittest.TestCase):
    def setUp(self):
        from pyproj import Transformer
        self.target=read_csv(self.prepared/'address_targets.csv')[0]
        self.key=normalize_address(*(self.target[k] for k in ADDRESS_FIELDS))
        x,y=Transformer.from_crs('EPSG:4326','EPSG:5179',always_xy=True).transform(127.4,36.6)
        # Synthetic coordinates are only temporary test fixtures, never project results.
        self.point={**dict(zip(ADDRESS_FIELDS,self.key)),'source_feature_id':'synthetic-001',
                    'x':str(x),'y':str(y),'record_status':'active'}
        self.metadata={'dataset_name':'synthetic_test_only','source_url':'https://example.invalid/test-only',
            'reference_period':'2026-09','crs':'EPSG:5179','point_type':'address_main_entrance',
            'terms_reviewed':True,'local_processing_allowed':True,
            'terms_reference':'Synthetic test terms only; not permission for real data',
            'external_upload_allowed':False,'private_data_root':str(self.root),
            'storage_allowed':True,'training_allowed':False}

    def coordinate_file(self,rows,name='points.csv'):
        path=self.root/name
        with path.open('w',encoding='utf-8-sig',newline='') as f:
            w=csv.DictWriter(f,fieldnames=COORDINATE_FIELDS);w.writeheader();w.writerows(rows)
        return path

    def test_verified_crs_conversion(self):
        points=coordinate_index(self.coordinate_file([self.point]),self.metadata,{self.key})
        self.assertAlmostEqual(points[self.key][0][3],127.4,places=7)
        self.assertAlmostEqual(points[self.key][0][4],36.6,places=7)

    def test_coordinate_outputs_and_symlinks_cannot_escape_private_root(self):
        path=self.coordinate_file([self.point])
        meta=self.root/'private-metadata.json';meta.write_text(json.dumps(self.metadata))
        with tempfile.TemporaryDirectory() as outside:
            output=Path(outside)/'public-report'
            with self.assertRaisesRegex(ValueError,'private data root'):
                join(SOURCE,self.prepared,path,meta,output)
            self.assertFalse(output.exists())
            link=self.root/'escaping-link';link.symlink_to(outside,target_is_directory=True)
            with self.assertRaisesRegex(ValueError,'private data root'):
                coordinate_index(link/'points.csv',self.metadata,{self.key})
            inside=self.root/'linked-output';inside.mkdir(exist_ok=True)
            outside_file=Path(outside)/'must-stay-empty.csv'
            (inside/'trades_with_locations.csv').symlink_to(outside_file)
            with self.assertRaisesRegex(ValueError,'private data root'):
                join(SOURCE,self.prepared,path,meta,inside)
            self.assertFalse(outside_file.exists())

    def test_unknown_storage_or_different_point_type_rejected(self):
        path=self.coordinate_file([self.point])
        for field,value in [('storage_allowed',None),('point_type','building_center'),('crs','unknown')]:
            meta={**self.metadata,field:value}
            with self.assertRaises(ValueError):coordinate_index(path,meta,{self.key})

    def test_duplicate_identifiers_and_wrong_axis_rejected(self):
        with self.assertRaisesRegex(ValueError,'duplicate'):
            coordinate_index(self.coordinate_file([self.point,self.point]),self.metadata,{self.key})
        point={**self.point,'x':'36.6','y':'127.4'}
        with self.assertRaises(ValueError):coordinate_index(self.coordinate_file([point]),{**self.metadata,'crs':'EPSG:4326'},{self.key})

    def test_deleted_records_and_empty_template(self):
        p=self.coordinate_file([{**self.point,'record_status':'deleted'}])
        self.assertFalse(coordinate_index(p,self.metadata,{self.key}))
        with self.assertRaisesRegex(ValueError,'no actual records'):
            coordinate_index(self.prepared/'coordinates_template.csv',self.metadata,{self.key})

    def test_distinct_entrances_do_not_get_averaged(self):
        path=self.coordinate_file([self.point,{**self.point,'source_feature_id':'synthetic-002','x':str(float(self.point['x'])+100)}])
        meta=self.root/'metadata.json';meta.write_text(json.dumps(self.metadata))
        with redirect_stdout(io.StringIO()):result=join(SOURCE,self.prepared,path,meta,self.root/'ambiguous')
        self.assertEqual(result['matched_trade_rows'],0)
        for r in read_csv(self.root/'ambiguous/trades_with_locations.csv'):
            self.assertEqual((r['longitude'],r['latitude']),('',''))
        self.assertIn('review_multiple_entrances',result['location_status_counts'])

    def test_original_rows_preserved_and_csv_newlines_portable(self):
        for name in ['address_targets.csv','trade_address_links.csv']:
            p=self.prepared/name;p.write_bytes(p.read_bytes().replace(b'\r\n',b'\n'))
        points=self.coordinate_file([self.point,{**self.point,'source_feature_id':'synthetic-002'}])
        meta=self.root/'metadata.json';meta.write_text(json.dumps(self.metadata))
        with redirect_stdout(io.StringIO()):result=join(SOURCE,self.prepared,points,meta,self.root/'joined')
        self.assertEqual(result['matched_trade_rows'],int(self.target['trade_rows']))
        before=read_csv(SOURCE);after=read_csv(self.root/'joined/trades_with_locations.csv')
        self.assertEqual(len(after),4666)
        for a,b in zip(before,after):self.assertEqual(a,{k:b[k] for k in a})


if __name__=='__main__':unittest.main()
