"""Maintainer: inventory only the existing selected public runtime, without fitting.

Does not enumerate outcome ledgers or copy spatial measurements. Review changes
to the generated manifest before committing it with a new runtime contract.
"""
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def build(root=ROOT):
    root = Path(root)
    names = set()

    def add(name):
        path = root / name
        if (Path(name).is_absolute() or '..' in Path(name).parts or path.is_symlink()
                or not path.resolve().is_relative_to(root.resolve()) or not path.is_file()):
            raise ValueError('Missing/unsafe selected runtime file: ' + name)
        names.add(name)

    def folder(name):
        path = root / name
        if not path.is_dir() or path.is_symlink():
            raise ValueError('Missing selected runtime directory: ' + name)
        # These immutable directories are explicitly selected by ID below.
        for item in path.rglob('*'):
            if item.is_file():
                add(item.relative_to(root).as_posix())

    def read(name):
        add(name)
        return json.loads((root / name).read_text(encoding='utf-8'))

    selected = read('backend/input_review_binding_20261104.json')
    reviewed = read('model_training/reviewed_candidate_plan_20261103.json')
    for identifier in {selected['dataset_id'], reviewed['dataset_id']}:
        prefix = '.work/trade_snapshot_datasets/' + identifier
        folder(prefix)
        folder('.work/model_input_review/' + identifier)
        prepared = read(prefix + '/manifest.json')
        if any(source['month'] > '202609' for source in prepared['sources']):
            raise ValueError('Only the pinned pre-October inputs may be inventoried')
        for source in prepared['sources']:
            folder('.work/trade_snapshots/versions/' + source['snapshot_id'])
        if prepared['selection']:
            add('.work/trade_snapshots/selection_receipts/' + prepared['selection']['receipt_id'] + '.json')
    folder('.work/versioned_model_data/' + reviewed['dataset_id'])
    folder('outputs/reviewed_candidate_20261103')
    for name in [
        'backend/model.pkl', 'backend/metadata.json',
        'backend/research_demo_policy_20261104.json', 'backend/trial_policy_20261104.json',
        'backend/spatial_trial_policy_20261106.json',
        'data/processed/apartment_catalog_reviewed_20261102.json',
        'data/processed/trades_expanded_20261031.csv',
        'reports/apartment_identity_review_20261102/catalog_validation.json',
        'model_training/prospective_study_plan_20261104.json',
        'model_training/versioned_model_data_plan_20261103.json',
        'model_training/frozen_candidate_plan_20261103.json',
        'reports/frozen_candidate_20261103/plan_lock.json',
        'reports/reviewed_candidate_20261103/plan_lock.json',
        'reports/reviewed_candidate_20261103/training_validation.json',
        'reports/prospective_study_20261104/plan_lock.json',
    ]:
        add(name)
    processed = set()
    while names - processed:
        name = sorted(names - processed)[0]
        processed.add(name)
        if not name.endswith('.json'):
            continue
        record = json.loads((root / name).read_text(encoding='utf-8'))

        def walk(value):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key in ('inputs_sha256', 'protected_files_sha256', 'implementation_sha256'):
                        for dependency, expected in item.items():
                            add(dependency)
                            raw = (root / dependency).read_bytes()
                            # The earlier frozen candidate explicitly hashes CSV
                            # after CRLF->LF normalization; newer bindings use bytes.
                            canonical_match = (name in ('model_training/frozen_candidate_plan_20261103.json',
                                                       'model_training/candidate_scope_policy_20261102.json')
                                and dependency.endswith('.csv')
                                and hashlib.sha256(raw.replace(b'\r\n', b'\n')).hexdigest() == expected)
                            if hashlib.sha256(raw).hexdigest() != expected and not canonical_match:
                                raise ValueError('Pinned source changed: ' + dependency)
                    else:
                        walk(item)
            elif isinstance(value, list):
                for item in value:
                    walk(item)
        walk(record)
    tracked = set(subprocess.check_output(['git', 'ls-files', '-z'], cwd=root).decode().split('\0'))
    runtime = read('outputs/reviewed_candidate_20261103/metadata.json')['runtime']
    policy = read('backend/spatial_trial_policy_20261106.json')
    files = {}
    team_assets = json.loads((root / 'docs/publication_allowlist.json').read_text())
    for name in sorted(names):
        if name not in tracked and not name.startswith((
            '.work/trade_snapshot_datasets/', '.work/model_input_review/',
            '.work/trade_snapshots/versions/', '.work/trade_snapshots/selection_receipts/',
            '.work/versioned_model_data/', '.work/duplicate_review_20261103/',
            'outputs/reviewed_candidate_20261103/', 'outputs/frozen_candidate_20261103/',
        )):
            raise ValueError('Unclassified runtime dependency: ' + name)
        raw = (root / name).read_bytes()
        delivery = 'git' if name in tracked or team_assets.get(name, {}).get('distribution') == 'private-team' else 'public_archive'
        files[name] = {'sha256': hashlib.sha256(raw).hexdigest(), 'size': len(raw), 'delivery': delivery}
    packages = {}
    for line in (root / 'backend/requirements.txt').read_text().splitlines():
        if '==' in line and not line.startswith('#') and ';' not in line:
            package, version = line.strip().split('==')
            packages[package] = version
    return {'schema_version': 1, 'python': runtime['python'],
            'packages': packages,
            'model_version': policy['model_version'], 'service_version': policy['service_version'],
            'spatial_bundle_sha256': policy['bundle_sha256'],
            'spatial_delivery': 'git-lfs', 'files': files}


if __name__ == '__main__':
    result = build()
    destination = Path(__file__).with_name('team_runtime_manifest.json')
    destination.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('Inventoried', len(result['files']), 'files; the spatial model is separately pinned through Git LFS.')
