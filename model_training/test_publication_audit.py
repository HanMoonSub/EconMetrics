"""Synthetic fixtures only; no production credentials or location records."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from collect_kapt_snapshot import public_basis_response, PUBLIC_OMITTED_FIELDS
from publication_audit import scan_content, private_path, audit, published_revisions, push_findings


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

    def test_private_team_exception_is_exact_and_keeps_credentials_blocked(self):
        raw = b'loc_bus_nearest_straight_m\n1\n'
        allowed = {'runtime/spatial/fixture.csv': {'sha256':hashlib.sha256(raw).hexdigest(),
            'distribution':'private-team'}}
        self.assertEqual(scan_content('runtime/spatial/fixture.csv',raw,allowed), [])
        self.assertIn('populated-location-data', scan_content('runtime/spatial/fixture.csv',raw+b'2\n',allowed))
        secret = ('api_key="'+'q'*32+'"').encode()
        allowed['fixture.txt'] = {'sha256':hashlib.sha256(secret).hexdigest(),'distribution':'private-team'}
        self.assertIn('credential-literal',scan_content('fixture.txt',secret,allowed))

    def test_lfs_pointer_must_match_approved_original_digest_and_size(self):
        oid=hashlib.sha256(b'\x00synthetic model').hexdigest()
        allowed={'.work/fixture.joblib':{'sha256':oid,'size':16,'lfs':True,'distribution':'private-team'}}
        pointer=('version https://git-lfs.github.com/spec/v1\noid sha256:'+oid+'\nsize 16\n').encode()
        self.assertEqual(scan_content('.work/fixture.joblib',pointer,allowed),[])
        self.assertTrue(scan_content('.work/fixture.joblib',pointer.replace(b'size 16',b'size 17'),allowed))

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


class PushAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.git('init', '-q')
        self.git('config', 'user.name', 'Synthetic')
        self.git('config', 'user.email', '1+synthetic'+'@'+'users.noreply.github.com')
        (self.root/'notes.txt').write_text('Synthetic public file')
        self.git('add', 'notes.txt')
        self.git('commit', '-qm', 'Synthetic clean commit')
        self.clean = self.git('rev-parse', 'HEAD').decode().strip()
        tree = self.git('rev-parse', 'HEAD^{tree}').decode().strip()
        # An orphan recovery record must never enter a published branch history.
        self.private = self.git('-c', 'user.email=synthetic'+'@'+'private.invalid',
                                'commit-tree', tree, '-m', 'Synthetic recovery record').decode().strip()
        self.git('update-ref', 'refs/codex/synthetic-recovery', self.private)

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.root), *args], stderr=subprocess.DEVNULL)

    def test_internal_recovery_refs_remain_visible_to_full_audit(self):
        _, _, all_identities = audit(self.root, history=True)
        _, _, branch_identities = audit(self.root, history=True,
                                       history_revisions=published_revisions(self.root))
        self.assertEqual(all_identities, 2)
        self.assertEqual(branch_identities, 0)
        self.assertEqual(self.git('rev-parse', 'refs/codex/synthetic-recovery').decode().strip(), self.private)

    def test_push_checks_the_pushed_commit_and_its_history(self):
        zero = '0'*40
        clean = f'refs/heads/main {self.clean} refs/heads/main {zero}\n'
        private = f'refs/heads/other {self.private} refs/heads/other {zero}\n'
        self.assertEqual(push_findings(self.root, [clean]), [])
        self.assertIn(('push', 'historical-personal-email'), push_findings(self.root, [private]))

    def test_push_skips_history_already_on_the_remote(self):
        zero = '0'*40
        tree = self.git('rev-parse', 'HEAD^{tree}').decode().strip()
        child = self.git('commit-tree', tree, '-p', self.private,
                         '-m', 'Synthetic clean child').decode().strip()
        line = f'refs/heads/feature {child} refs/heads/feature {zero}\n'
        self.assertIn(('push', 'historical-personal-email'), push_findings(self.root, [line], 'origin'))
        self.git('update-ref', 'refs/remotes/origin/main', self.private)
        self.assertEqual(push_findings(self.root, [line], 'origin'), [])
        self.assertEqual(push_findings(self.root, [line]), [])
        # Another remote's tracking refs do not count as published on this one.
        self.assertIn(('push', 'historical-personal-email'), push_findings(self.root, [line], 'mirror'))
        own = self.git('-c', 'user.email=synthetic'+'@'+'private.invalid', 'commit-tree', tree,
                       '-p', self.private, '-m', 'Synthetic new private').decode().strip()
        line = f'refs/heads/feature {own} refs/heads/feature {zero}\n'
        self.assertIn(('push', 'historical-personal-email'), push_findings(self.root, [line], 'origin'))

    def test_push_rejects_internal_refs_and_malformed_updates(self):
        zero = '0'*40
        internal = f'refs/codex/synthetic-recovery {self.private} refs/codex/synthetic-recovery {zero}\n'
        self.assertIn(('push', 'internal-ref-push-blocked'), push_findings(self.root, [internal]))
        self.assertIn(('push', 'invalid-push-input'), push_findings(self.root, ['malformed']))

    def test_unverified_account_uses_explicit_redaction_without_invented_attribution(self):
        tree = self.git('rev-parse', 'HEAD^{tree}').decode().strip()
        redacted = self.git('-c', 'user.email=redacted@example.invalid', 'commit-tree', tree,
                            '-m', 'Synthetic redacted identity').decode().strip()
        line = f'refs/heads/main {redacted} refs/heads/main '+('0'*40)+'\n'
        self.assertEqual(push_findings(self.root, [line]), [])


if __name__ == '__main__':
    unittest.main()
