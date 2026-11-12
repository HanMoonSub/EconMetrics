"""Verify/restore the pinned local runtime without changing or retraining a model.

Uses the standard library until --load-model. Public archives never include the
separately governed spatial model. No download, key, or outcome-data collection.
"""
import argparse
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path, PurePosixPath
import platform
import stat
import struct
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = Path(__file__).with_name('team_runtime_manifest.json')


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def safe_file(root, name):
    relative = PurePosixPath(name)
    if (relative.is_absolute() or '..' in relative.parts or '\\' in name
            or ':' in name or not relative.parts):
        raise ValueError('Unsafe archive path')
    path = Path(root)
    for part in relative.parts:
        path = path / part
        if path.is_symlink():
            raise ValueError('Symlink runtime path')
    if not path.resolve().is_relative_to(Path(root).resolve()):
        raise ValueError('Runtime path escaped root')
    return path


def read_manifest(path=MANIFEST):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def verify_files(root, manifest, repair=False, allow_lfs_pointers=False):
    issues = []
    for name, expected in manifest['files'].items():
        path = safe_file(root, name)
        if not path.is_file():
            issues.append('MISSING ' + name)
            continue
        raw = path.read_bytes()
        if digest(raw) == expected['sha256']:
            continue
        if raw.startswith(b'version https://git-lfs.github.com/spec/v1\n'):
            pointer = ('version https://git-lfs.github.com/spec/v1\noid sha256:'
                       + expected['sha256'] + '\nsize ' + str(expected['size']) + '\n').encode()
            if allow_lfs_pointers and raw == pointer:
                continue
            issues.append('LFS_POINTER ' + name + ': run git lfs pull')
            continue
        lf = raw.replace(b'\r\n', b'\n')
        alternatives = [lf, lf.replace(b'\n', b'\r\n')]
        matched = next((value for value in alternatives if digest(value) == expected['sha256']), None)
        if repair and matched is not None:
            path.write_bytes(matched)
            print('LINE_ENDINGS_RESTORED ' + name)
        else:
            issues.append(('LINE_ENDINGS ' if matched is not None else 'HASH_MISMATCH ') + name)
    return issues


def spatial_path():
    configured = os.environ.get('ECONMETRICS_SPATIAL_BUNDLE')
    repository = ROOT / 'runtime/models/spatial/model.joblib'
    return (Path(configured) if configured else repository if repository.exists() else
            Path.home() / '.local/share/EconMetrics/private/spatial-20261106/web-v1/model.joblib')


def check(root, manifest, repair=False, load_model=False, diagnose=False):
    issues = []
    sys.path.insert(0, str(root))
    from backend.runtime_support import python_supported, supported_python_versions
    if not python_supported(platform.python_version()):
        issues.append('PYTHON expected=' + ','.join(supported_python_versions()) + ' actual=' + platform.python_version())
    if struct.calcsize('P') != 8:
        issues.append('ARCHITECTURE: use the regular 64-bit Python build')
    for name, expected in manifest['packages'].items():
        try:
            actual = metadata.version(name)
        except metadata.PackageNotFoundError:
            actual = 'missing'
        if actual != expected:
            issues.append('PACKAGE ' + name + ' expected=' + expected + ' actual=' + actual)
    # Windows does not normally provide IANA time zones through the OS.
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo('Asia/Seoul')
    except (KeyError, ImportError):
        issues.append('TIMEZONE install tzdata using backend/requirements.txt')
    issues.extend(verify_files(root, manifest, repair))
    path = spatial_path()
    expected = manifest['spatial_bundle_sha256']
    if not path.is_file():
        issues.append('SPATIAL_MODEL_MISSING: run git lfs pull; see docs/TEAM_SETUP.md')
    elif digest(path.read_bytes()) != expected:
        if path.read_bytes().startswith(b'version https://git-lfs.github.com/spec/v1\n'):
            issues.append('SPATIAL_MODEL_LFS_POINTER: run git lfs pull')
        else:
            issues.append('SPATIAL_MODEL_HASH_MISMATCH')
    public_model = Path(root) / 'runtime/models/public/model.joblib'
    if not public_model.is_file():
        issues.append('PUBLIC_MODEL_MISSING: run git lfs pull; see docs/TEAM_SETUP.md')
    elif public_model.read_bytes()[:64].startswith(b'version https://git-lfs.github.com/spec/v1\n'):
        issues.append('PUBLIC_MODEL_LFS_POINTER: run git lfs pull')
    if not (Path(root) / 'frontend/dist/index.html').is_file():
        issues.append('FRONTEND_BUILD_MISSING: npm --prefix frontend run build')
    if not issues and load_model:
        sys.path.insert(0, str(root))
        from backend.apartment_catalog import ApartmentCatalog
        from backend.input_review_binding import load_selected_review
        from backend.research_demo import load_demo
        from backend.spatial_trial import load_spatial_trial
        from backend.contract_paths import configure_contract_paths
        from backend.ensemble_model import load_ensemble
        configure_contract_paths()
        for label, loader in [('catalog', ApartmentCatalog), ('selected_inputs', load_selected_review),
                              ('september_demo', load_demo), ('spatial_model', load_spatial_trial),
                              ('public_model', load_ensemble)]:
            try:
                loaded = loader()
                if label == 'spatial_model':
                    context = loaded.status()
                    if (context['model_version'] != manifest['model_version']
                            or context['service_version'] != manifest['service_version']):
                        raise ValueError('Unexpected model identity')
                if label == 'public_model':
                    print('READY public_model ' + loaded.status()['model_version'])
                    continue
                print('READY ' + label)
            except Exception as error:
                issues.append('LOAD_FAILED ' + label + ' (' + type(error).__name__ + ')')
                if diagnose:
                    issues.append('DETAIL ' + label + ': ' + str(error).replace(str(root), '<repo>')[:240])
    return issues


def export_public(root, manifest, output):
    issues = verify_files(root, manifest)
    if issues:
        raise ValueError('Source runtime is incomplete; run check first')
    # Explicit immutable allowlist; never recurse through .work or private data.
    with zipfile.ZipFile(output, 'x', compression=zipfile.ZIP_DEFLATED) as archive:
        for name, info in manifest['files'].items():
            if info['delivery'] == 'public_archive':
                archive.write(safe_file(root, name), name)
    print('PUBLIC_ARCHIVE_CREATED (spatial model excluded)')


def restore_public(root, manifest, archive_path):
    allowed = {name: info for name, info in manifest['files'].items()
               if info['delivery'] == 'public_archive'}
    with zipfile.ZipFile(archive_path) as archive:
        entries = archive.infolist()
        names = [entry.filename for entry in entries]
        if len(names) != len(set(names)) or set(names) != set(allowed):
            raise ValueError('Archive must contain exactly the pinned public runtime files')
        # Verify the entire archive and all destinations before writing any file.
        for entry in entries:
            info = allowed[entry.filename]
            path = safe_file(root, entry.filename)
            if (stat.S_ISLNK(entry.external_attr >> 16) or entry.file_size != info['size']
                    or digest(archive.read(entry)) != info['sha256']):
                raise ValueError('Archive integrity check failed')
            if path.exists() and (not path.is_file() or digest(path.read_bytes()) != info['sha256']):
                raise ValueError('Existing runtime file differs; preserve it before restoring: ' + entry.filename)
        for entry in entries:
            path = safe_file(root, entry.filename)
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open('xb') as stream:
                    stream.write(archive.read(entry))
    print('PUBLIC_RUNTIME_RESTORED (spatial model still requires approved provisioning)')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    checker = commands.add_parser('check')
    checker.add_argument('--repair-line-endings', action='store_true')
    checker.add_argument('--load-model', action='store_true')
    checker.add_argument('--diagnose', action='store_true', help='Local/CI exception detail; never an HTTP response')
    for name in ('export-public', 'restore-public'):
        command = commands.add_parser(name)
        command.add_argument('archive', type=Path)
    args = parser.parse_args()
    manifest = read_manifest()
    try:
        if args.command == 'check':
            issues = check(ROOT, manifest, args.repair_line_endings, args.load_model, args.diagnose)
            for issue in issues:
                print(issue)
            if issues:
                print('NOT_READY: no model was substituted; see docs/TEAM_SETUP.md')
                return 1
            print('READY ' + manifest['model_version'])
        elif args.command == 'export-public':
            export_public(ROOT, manifest, args.archive)
        else:
            restore_public(ROOT, manifest, args.archive)
    except (ValueError, OSError, zipfile.BadZipFile) as error:
        print('STOP: ' + str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
