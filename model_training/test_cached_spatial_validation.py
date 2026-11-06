"""Cached lookup must exactly preserve the original price-free reference policy."""
import unittest
from unittest.mock import patch

import pandas as pd

from asof_reference_features import available_on
from run_cached_spatial_validation import cached_road_queries
import test_spatial_validation as fixtures
from validate_spatial_models import past_road_queries


class CachedSpatialValidationTests(unittest.TestCase):
    def test_both_modes_are_exactly_equivalent_and_ignore_query_price_and_road(self):
        helper=fixtures.SpatialValidationTests();training,targets=helper.frames()
        targets=pd.concat([targets,targets.assign(source_csv_row='11',contract_date=pd.Timestamp('2026-02-05'))],ignore_index=True)
        for mode in ['contract_lag','monthly_mature']:
            old=past_road_queries(training,targets,helper.model(),mode)
            with patch('run_cached_spatial_validation.available_on',wraps=available_on) as calendar:
                new=cached_road_queries(training,targets,helper.model(),mode)
            pd.testing.assert_frame_equal(old,new)
            self.assertEqual(calendar.call_count,1)
            changed=targets.copy();changed['price_manwon']*=1000;changed['public_road_code']='unused-target-road'
            pd.testing.assert_frame_equal(new,cached_road_queries(training,changed,helper.model(),mode))

    def test_absent_ids_and_conflicting_codes_preserve_missing_road(self):
        helper=fixtures.SpatialValidationTests();training,targets=helper.frames()
        targets=pd.concat([targets,targets.assign(source_csv_row='12',aptSeq='43113-999')],ignore_index=True)
        for mode in ['contract_lag','monthly_mature']:
            pd.testing.assert_frame_equal(past_road_queries(training,targets,helper.model(),mode),
                                          cached_road_queries(training,targets,helper.model(),mode))


if __name__=='__main__':unittest.main()
