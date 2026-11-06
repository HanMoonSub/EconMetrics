"""Package the selected school/bus weights for an explicitly requested local web trial."""
import argparse
import json
import os
from pathlib import Path
import sys

import joblib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.spatial_trial import FORMAT, MODEL, VERSION
from compare_spatial_models import STUDY, load_spatial, write_private
from prepare_location_data import private_location_path
from trade_snapshot_store import now_seoul
from versioned_model_data import sha256


def prepare(study, spatial_csv, source_manifest, output, *, local_web_trial=False):
    if not local_web_trial:
        raise ValueError('Explicit local web trial authorization is required')
    report = json.loads((ROOT / 'reports/spatial_model_comparison_20261106/validation.json').read_text())
    plan = json.loads((study / 'plan.json').read_text())
    if (sha256(study / 'plan.json') != report['plan_sha256']
            or sha256(study / 'candidates.joblib') != report['model_sha256']
            or sha256(spatial_csv) != plan['input_sha256']['spatial_csv']
            or sha256(source_manifest) != plan['input_sha256']['source_manifest']):
        raise ValueError('The selected research artifact or inputs changed')
    index, metadata = load_spatial(spatial_csv, source_manifest)
    output = private_location_path(output, metadata)
    artifact = joblib.load(study / 'candidates.joblib')
    if (artifact['format'] != 'spatial-warm-ratio-study-v1' or artifact['study_id'] != STUDY
            or artifact['serving_approved'] is not False
            or artifact['input_sha256'] != plan['input_sha256']):
        raise ValueError('Unexpected source candidate')
    # This new binding authorizes local trial inference only. Never rewrite the
    # earlier research declaration or label the adoption threshold as satisfied.
    bundle = {'format': FORMAT, 'model_version': MODEL, 'source_study_id': STUDY,
              'source_model_sha256': report['model_sha256'],
              'source_spatial_sha256': metadata['spatial_csv_sha256'],
              'facility_snapshot_date': metadata['snapshot_date'],
              'local_web_trial_authorized': True, 'model': artifact['models']['school_bus'],
              'protocol': artifact['protocol'], 'spatial_index': index}
    output.mkdir(mode=0o700, exist_ok=False)
    path = output / 'model.joblib'
    with path.open('xb') as stream:
        os.chmod(path, 0o600)
        joblib.dump(bundle, stream, compress=3)
    policy = {'service_version': VERSION, 'model_version': MODEL, 'variant': 'school_bus',
              'bundle_sha256': sha256(path), 'source_model_sha256': report['model_sha256'],
              'source_spatial_sha256': metadata['spatial_csv_sha256'],
              'facility_snapshot_date': metadata['snapshot_date'], 'mapped_apartment_years': len(index),
              'local_web_trial_authorized': True, 'external_artifact_upload_allowed': False,
              'automatic_adoption_threshold_met': False, 'future_validation_complete': False}
    write_private(output / 'binding.json', policy)
    write_private(output / 'receipt.json', {'created_at': now_seoul().isoformat(),
        'authorization': 'User requested school and bus model integration on main for the web trial.',
        'model_retrained': False, 'source_research_artifact_modified': False,
        'private_bundle_sha256': policy['bundle_sha256'], 'external_upload_allowed': False})
    return policy


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('study', 'spatial-csv', 'source-manifest', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--local-web-trial', action='store_true')
    args = parser.parse_args()
    try:
        policy = prepare(args.study, args.spatial_csv, args.source_manifest, args.output,
                         local_web_trial=args.local_web_trial)
    except (ValueError, OSError, KeyError, TypeError):
        parser.exit(1, 'Local web packaging stopped; check the pinned study and private inputs.\n')
    print(json.dumps(policy, indent=2))
