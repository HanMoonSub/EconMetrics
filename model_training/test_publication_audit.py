"""Synthetic fixtures only; no production credentials or location records."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from collect_kapt_snapshot import public_basis_response, PUBLIC_OMITTED_FIELDS
from publication_audit import scan_content, private_path, audit


class PublicationAuditTests(unittest.TestCase):
    def scan(self, path, text, **kw):
        return scan_content(path, text.encode(), **kw)

    def test_credentials_in_notebook_source_and_output_are_blocked_without_values(self):
        marker = 'ab' * 32
        for source, outputs in [(['service_key = '+repr(marker)], []), ([], [{'text':marker}])]:
            data = {'cells':[{'cell_type':'code', 'source':source, 'outputs':outputs, 'execution_count':None}]}
            findings = self.scan('notebook.ipynb', json.dumps(data))
            self.assertIn('unclassified-hex', findings)
            self.assertNotIn(marker, str(findings))

    def test_notebook_outputs_and_execution_counters_are_removed(self):
        data = {'cells':[{'cell_type':'code','source':['print(1)'], 'outputs':[], 'execution_count':1}]}
        self.assertIn('saved-notebook-output', self.scan('notebook.ipynb', json.dumps(data)))
        data['cells'][0]['execution_count'] = None
        self.assertEqual(self.scan('notebook.ipynb', json.dumps(data)), [])

    def test_named_source_digests_are_not_credentials(self):
        marker = hashlib.sha256(b'synthetic public source').hexdigest()
        self.assertEqual(self.scan('source.json', json.dumps({'source_signature':marker, 'source_sha256':marker})), [])
        self.assertEqual(self.scan('source.csv', 'month,source_sha256\n202601,'+marker+'\n'), [])
        self.assertIn('unclassified-hex', self.scan('source.json', json.dumps({'serviceKey':marker})))

    def test_empty_location_templates_pass_but_values_are_blocked(self):
        self.assertEqual(self.scan('coordinates_template.csv', 'source_feature_id,x,y\n,,\n'), [])
        self.assertIn('populated-location-data', self.scan('coordinates_template.csv', 'source_feature_id,x,y\nsynthetic,1,2\n'))
        self.assertIn('populated-location-data', self.scan('renamed.csv', 'loc_bus_nearest_straight_m\n0\n'))
        self.assertIn('populated-location-data', self.scan('renamed.json', '{"latitude":0}'))

    def test_restricted_and_credential_paths_including_renamed_folders(self):
        for name in ['.env', 'other/.env.prod', 'other/.ssh/id_rsa', 'sample.7z',
                     'other/match_build_sample.txt', 'reports/location_join_local/data.csv',
                     'trades_with_macro_features.csv', 'docs/file_organization_manifest.json']:
            self.assertTrue(private_path(name), name)
        self.assertFalse(private_path('frontend/.env.example'))
        self.assertIn('credential-literal', self.scan('frontend/.env.example', 'api_key="'+('q'*32)+'"'))

    def test_unreviewed_or_changed_binary_is_blocked(self):
        raw = b'\x00synthetic'
        allowed = {'baseline.pkl':{'sha256':hashlib.sha256(raw).hexdigest()}}
        self.assertEqual(scan_content('baseline.pkl', raw, allowed), [])
        self.assertIn('unreviewed-binary', scan_content('baseline.pkl', raw+b'changed', allowed))
        self.assertIn('unreviewed-binary', scan_content('other.pkl', raw, allowed))

    def test_contact_redaction_is_idempotent_and_preserves_identity_inputs(self):
        item = {'kaptCode':'synthetic', 'kaptdaCnt':100, 'kaptAddr':'synthetic public address',
                **{k:'synthetic contact' for k in PUBLIC_OMITTED_FIELDS}}
        data = {'response':{'header':{'resultCode':'00'}, 'body':{'item':item}}}
        result = public_basis_response(json.dumps(data))
        self.assertEqual(result, public_basis_response(result))
        kept = json.loads(result)['response']['body']['item']
        self.assertEqual(kept, {k:v for k,v in item.items() if k not in PUBLIC_OMITTED_FIELDS})
        self.assertEqual(self.scan('basis.json', result), [])
        self.assertIn('unnecessary-contact', self.scan('basis.json', json.dumps(data)))

    def test_email_detection_and_public_noreply_policy(self):
        email = 'synthetic-person'+'@'+'private.invalid'
        self.assertIn('contact-email', self.scan('notes.txt', email))
        self.assertEqual(self.scan('notes.txt', '1+synthetic'+'@'+'users.noreply.github.com'), [])
        self.assertEqual(self.scan('notes.txt', 'user'+'@'+'example.com'), [])

    def test_index_checks_force_added_ignored_files_and_staged_content(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            def git(*args):
                return subprocess.check_output(['git','-C',str(root),*args], stderr=subprocess.DEVNULL)
            git('init','-q')
            (root/'.gitignore').write_text('.env\n')
            secret = 'ab' * 32
            (root/'.env').write_text('service_key="'+secret+'"')
            git('add','-f','.env','.gitignore')
            # A clean worktree copy must not conceal the already-staged credential.
            (root/'.env').write_text('placeholder')
            checked, findings, identities = audit(root, mode='staged')
            self.assertEqual(checked, 2)
            self.assertIn(('.env','private-path'), findings)
            self.assertIn(('.env','credential-literal'), findings)
            self.assertNotIn(secret, str(findings))
            self.assertEqual(identities, 0)


if __name__ == '__main__':
    unittest.main()
