from copy import deepcopy
from datetime import date
import unittest
from unittest.mock import patch

from build_spatial_features import bus_points,enrich_rows,metrics,school_points,FEATURES
from collect_bus_stops import city_items,collect,fetch


class SpatialFeatureTests(unittest.TestCase):
    # Synthetic fixtures only. None are received apartment or facility records.
    def schools(self):
        return [{'학교ID':'synthetic-'+str(i),'운영상태':'운영','학교급구분':level,
                 '설립일자':'2000-01-01','데이터기준일자':'2026-10-01','경도':'127.4','위도':'36.6'}
                for i,level in enumerate(('초등학교','중학교','고등학교'))]

    def test_status_date_axis_and_identity_are_checked(self):
        rows=self.schools()
        points,counts=school_points(rows,date(2026,10,29));self.assertEqual(counts['source_rows'],3)
        for changed in ([*rows,rows[0]], [{**r,'데이터기준일자':'2027-01-01'} for r in rows],
                        [{**r,'경도':'36.6','위도':'127.4'} for r in rows],
                        [{**r,'운영상태':'폐교'} for r in rows],
                        [{**r,'설립일자':'2026-10-15'} for r in rows]):
            with self.assertRaises(ValueError):school_points(changed,date(2026,10,29))

    def test_radius_counts_boundaries_and_nearest_distance(self):
        from pyproj import Geod
        g=Geod(ellps='WGS84');origin=(127.4,36.6)
        p400=g.fwd(*origin,90,400)[:2];p600=g.fwd(*origin,90,600)[:2]
        result=metrics(origin,[p400,p600],g)
        self.assertAlmostEqual(result['nearest_straight_m'],400,places=2)
        self.assertEqual((result['count_500m'],result['count_1000m']),(1,2))
        with self.assertRaises(ValueError):metrics(origin,[],g)

    def test_unavailable_bus_is_blank_and_original_trade_scope_preserved(self):
        schools,_=school_points(self.schools(),date(2026,10,29))
        rows=[{'source_csv_row':'1','sggCd':'43113','price_manwon':'synthetic-price',
               'location_status':'matched_main_entrance','location_point_type':'address_main_entrance',
               'longitude':'127.4','latitude':'36.6'},
              {'source_csv_row':'2','sggCd':'43113','location_status':'outside_verified_building_scope',
               'longitude':'','latitude':''}]
        original=deepcopy(rows);enriched,summary=enrich_rows(rows,schools)
        self.assertEqual(rows,original)
        self.assertEqual(enriched[0]['loc_bus_nearest_straight_m'],'')
        self.assertEqual(enriched[0]['bus_feature_status'],'awaiting_authorized_source')
        self.assertEqual(enriched[0]['loc_elem_nearest_straight_m'],0)
        self.assertTrue(all(enriched[1][field]=='' for field in FEATURES))
        self.assertTrue(all(r['spatial_feature_training_eligible']=='false' for r in enriched))
        with self.assertRaises(ValueError):enrich_rows([{**rows[0],'sggCd':'43111'}],schools)
        with self.assertRaises(ValueError):enrich_rows(enriched,schools)

    def test_bus_duplicate_ids_cannot_inflate_counts_and_no_apartment_query(self):
        point={'nodeid':'synthetic-stop','gpslong':'127.4','gpslati':'36.6'}
        self.assertEqual(len(bus_points([point])),1)
        for rows in ([],[point,point]):
            with self.assertRaises(ValueError):bus_points(rows)
        with self.assertRaises(ValueError):fetch('getCrdntPrxmtSttnList',{'gpsLati':36.6},'not-a-real-key')

    def test_available_bus_features_still_cannot_enter_historical_training(self):
        schools,_=school_points(self.schools(),date(2026,10,29))
        stops=bus_points([{'nodeid':'synthetic-stop','gpslong':'127.4','gpslati':'36.6'}])
        row={'source_csv_row':'1','sggCd':'43113','location_status':'matched_main_entrance',
             'location_point_type':'address_main_entrance','longitude':'127.4','latitude':'36.6'}
        result,summary=enrich_rows([row],schools,stops)
        self.assertEqual(result[0]['bus_feature_status'],'computed_current_snapshot')
        self.assertEqual(result[0]['loc_bus_nearest_straight_m'],0)
        self.assertEqual(result[0]['loc_bus_count_500m'],1)
        self.assertFalse(summary['historical_training_eligible'])
        self.assertEqual(result[0]['spatial_feature_training_eligible'],'false')

    def test_city_response_denial_and_pagination_are_not_silent_success(self):
        import json,tempfile
        from pathlib import Path
        cities=json.dumps({'response':{'header':{'resultCode':'00'},'body':{
            'items':{'item':[{'cityname':'청주시','citycode':'synthetic-city'}]}}}})
        self.assertEqual(city_items(cities)[0]['cityname'],'청주시')
        denied='<OpenAPI_ServiceResponse><cmmMsgHeader><returnReasonCode>30</returnReasonCode></cmmMsgHeader></OpenAPI_ServiceResponse>'
        with self.assertRaises(ValueError):city_items(denied)
        page=json.dumps({'response':{'header':{'resultCode':'00'},'body':{
            'pageNo':1,'numOfRows':1000,'totalCount':2,'items':{'item':[]}}}})
        with tempfile.TemporaryDirectory() as folder,patch('collect_bus_stops.fetch',side_effect=[cities,page]):
            with self.assertRaisesRegex(ValueError,'incomplete'):collect(Path(folder),'synthetic-key')


if __name__=='__main__':unittest.main()
