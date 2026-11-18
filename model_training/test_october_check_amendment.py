import argparse
import unittest
from unittest.mock import patch

import pandas as pd

import october_check_amendment_20261116 as am


class AmendmentTests(unittest.TestCase):
    def test_refuses_before_amended_date_without_reading_targets(self):
        with patch.object(am, 'today', return_value=pd.Timestamp('2026-11-16')), \
                patch.object(am, 'check_plan', return_value={}), \
                patch.object(am.public, 'run_october') as public_run, \
                patch.object(am.location, 'cmd_run') as location_run, \
                patch.object(am.public, 'cmd_collect') as collect:
            for cmd in (am.cmd_run, am.cmd_collect):
                with self.assertRaises(SystemExit):
                    cmd(argparse.Namespace())
            public_run.assert_not_called(); location_run.assert_not_called(); collect.assert_not_called()

    def test_opens_on_17th_and_only_moves_the_date(self):
        with patch.object(am, 'today', return_value=pd.Timestamp('2026-11-17')):
            am.require_open()
        self.assertEqual(am.public.OCTOBER_OPEN, pd.Timestamp('2026-11-30'))  # final evaluation unchanged
        self.assertEqual(am.public.MIN_IN_SCOPE, 150)
        self.assertEqual(am.location.MIN_IN_SCOPE, 150)


if __name__ == '__main__':
    unittest.main()
