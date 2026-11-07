"""Verify unapproved runtimes stop before provenance checks or deserialization."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'model_training'))
from backend import model_runtime


class RuntimeSupportTests(unittest.TestCase):
    def test_changed_package_rejected_before_loading_or_deep_source_access(self):
        trained={'python':'3.13.6','scikit_learn':'1.6.1','numpy':'2.2.6','pandas':'2.2.3','joblib':'1.4.2'}
        with TemporaryDirectory() as name:
            root=Path(name)
            folder=root/model_runtime.original.OUTPUT
            folder.mkdir(parents=True)
            (folder/'metadata.json').write_text(json.dumps({'runtime':trained}))
            actual={**trained,'python':'3.13.17','numpy':'unexpected'}
            with patch.object(model_runtime.original,'runtime',return_value=actual), \
                    patch.object(model_runtime.original,'verify_plan') as verify, \
                    patch.object(model_runtime.joblib,'load') as load, \
                    patch('backend.runtime_support.sys.platform','win32'):
                with self.assertRaisesRegex(ValueError,'not verified'):
                    model_runtime.load_candidate('not-used',root)
                verify.assert_not_called()
                load.assert_not_called()
                self.assertEqual(actual['python'],'3.13.17')
