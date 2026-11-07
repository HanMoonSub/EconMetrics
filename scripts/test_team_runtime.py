"""Runtime restore checks using synthetic files, never the private model."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import sys

import team_runtime as runtime


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.raw = b'a,b\n1,2\n'
        self.name = '.work/test/input.csv'
        self.manifest = {'files': {self.name: {
            'sha256': hashlib.sha256(self.raw).hexdigest(), 'size': len(self.raw),
            'delivery': 'public_archive'}}}

    def archive(self, files):
        path = self.root / 'runtime.zip'
        with zipfile.ZipFile(path, 'w') as archive:
            for name, raw in files:
                archive.writestr(name, raw)
        return path

    def test_restore_and_idempotent_restore(self):
        archive = self.archive([(self.name, self.raw)])
        runtime.restore_public(self.root, self.manifest, archive)
        runtime.restore_public(self.root, self.manifest, archive)
        self.assertEqual((self.root / self.name).read_bytes(), self.raw)

    def test_invalid_archive_writes_nothing(self):
        archive = self.archive([(self.name, b'bad')])
        with self.assertRaises(ValueError):
            runtime.restore_public(self.root, self.manifest, archive)
        self.assertFalse((self.root / '.work').exists())

    def test_extra_and_traversal_entries_rejected(self):
        archive = self.archive([(self.name, self.raw), ('../outside', b'bad')])
        with self.assertRaises(ValueError):
            runtime.restore_public(self.root, self.manifest, archive)
        self.assertFalse((self.root / '.work').exists())

    def test_existing_changed_file_is_preserved(self):
        path = self.root / self.name
        path.parent.mkdir(parents=True)
        path.write_bytes(b'user work')
        archive = self.archive([(self.name, self.raw)])
        with self.assertRaises(ValueError):
            runtime.restore_public(self.root, self.manifest, archive)
        self.assertEqual(path.read_bytes(), b'user work')

    def test_only_verified_line_endings_are_repaired(self):
        path = self.root / self.name
        path.parent.mkdir(parents=True)
        path.write_bytes(self.raw.replace(b'\n', b'\r\n'))
        self.assertTrue(runtime.verify_files(self.root, self.manifest))
        self.assertEqual(runtime.verify_files(self.root, self.manifest, repair=True), [])
        path.write_bytes(b'changed,data\r\n')
        self.assertTrue(runtime.verify_files(self.root, self.manifest, repair=True))
        self.assertEqual(path.read_bytes(), b'changed,data\r\n')

    def test_export_never_includes_unlisted_private_file(self):
        path = self.root / self.name
        path.parent.mkdir(parents=True)
        path.write_bytes(self.raw)
        (self.root / 'private-model.joblib').write_bytes(b'not public')
        output = self.root / 'public.zip'
        runtime.export_public(self.root, self.manifest, output)
        with zipfile.ZipFile(output) as archive:
            self.assertEqual(archive.namelist(), [self.name])

    def test_symlink_destination_rejected(self):
        outside = self.root / 'outside'
        outside.mkdir()
        try:
            (self.root / '.work').symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest('Creating symlinks requires additional Windows privileges')
        with self.assertRaises(ValueError):
            runtime.restore_public(self.root, self.manifest, self.archive([(self.name, self.raw)]))

    def test_lfs_pointers_are_never_treated_as_ready_runtime_files(self):
        path=self.root/self.name
        path.parent.mkdir(parents=True)
        info=self.manifest['files'][self.name]
        pointer=('version https://git-lfs.github.com/spec/v1\noid sha256:'+info['sha256']+'\nsize '+str(info['size'])+'\n').encode()
        path.write_bytes(pointer)
        self.assertIn('LFS_POINTER',runtime.verify_files(self.root,self.manifest)[0])
        self.assertEqual(runtime.verify_files(self.root,self.manifest,allow_lfs_pointers=True),[])
        path.write_bytes(pointer.replace(b'size '+str(info['size']).encode(),b'size 999'))
        self.assertTrue(runtime.verify_files(self.root,self.manifest,allow_lfs_pointers=True))

    def test_windows_manifest_keys_use_the_original_posix_spelling(self):
        from pathlib import PureWindowsPath
        sys.path.insert(0,str(runtime.ROOT))
        from backend.contract_paths import contract_path_class
        compatible=contract_path_class(PureWindowsPath)
        root=compatible('C:/repo')
        path=root/'.work/model_input_review/inventory.json'
        self.assertEqual(str(path.relative_to(root)),'.work/model_input_review/inventory.json')
        self.assertEqual(path.drive,'C:')
        self.assertEqual(path.parts,PureWindowsPath('C:/repo/.work/model_input_review/inventory.json').parts)

    def test_python_patch_compatibility_is_explicit_and_preserves_packages(self):
        sys.path.insert(0,str(runtime.ROOT))
        from backend.runtime_support import fingerprints_compatible, python_supported
        trained={'python':'3.13.6','scikit_learn':'1.6.1','numpy':'2.2.6','pandas':'2.2.3','joblib':'1.4.2'}
        newer={**trained,'python':'3.13.17'}
        self.assertTrue(fingerprints_compatible(trained,newer,'win32'))
        self.assertFalse(fingerprints_compatible(trained,newer,'darwin'))
        self.assertFalse(fingerprints_compatible(trained,{**newer,'numpy':'different'},'win32'))
        self.assertFalse(fingerprints_compatible(trained,{**newer,'python':'3.15.0'},'win32'))
        self.assertFalse(fingerprints_compatible(trained,{k:v for k,v in newer.items() if k!='joblib'},'win32'))
        self.assertFalse(fingerprints_compatible(newer,newer,'win32'))
        self.assertFalse(python_supported('3.13.18','win32'))


if __name__ == '__main__':
    unittest.main()
