"""Load the same reviewed weights on explicitly verified inference runtimes.

Training tools/records remain frozen. Exact original runtimes use the original
loader. The Windows patch compatibility path retains every artifact, provenance,
schema and fixture check while comparing runtime fields through an allowlist.
"""
import json
from pathlib import Path

import joblib

from backend.runtime_support import fingerprints_compatible
import reviewed_candidate as original
from segmented_trade_models import with_anchors
from versioned_model_data import safe_path, sha256


def validate_compatible_metadata(root, plan, expected_bundle_sha256):
    folder = safe_path(root, original.OUTPUT)
    metadata = json.loads(safe_path(root, original.OUTPUT + '/metadata.json').read_text(encoding='utf-8'))
    marker = json.loads(safe_path(root, original.OUTPUT + '/COMMITTED.json').read_text(encoding='utf-8'))
    if (marker != {'metadata_sha256': sha256(folder / 'metadata.json')}
            or metadata['artifact_version'] != original.VERSION
            or not fingerprints_compatible(metadata['runtime'], original.runtime())
            or metadata['plan_sha256'] != sha256(root / original.PLAN)
            or metadata['consumer_binding'] != plan['consumer_binding']
            or metadata['data_files_sha256'] != plan['data_files_sha256']
            or metadata['serving_enabled'] is not False or metadata['final_evaluation_complete'] is not False
            or metadata['actual_october_targets_read'] is not False
            or metadata['new_accuracy_metrics_computed'] is not False
            or metadata['training_rows'] != plan['input_summary']['training_rows']
            or metadata['training_feature_reference_rows'] != metadata['training_rows']
            or metadata['reference_rows'] != plan['input_summary']['reference_rows']
            or not plan['model']['minimum_warm_training_rows'] <= metadata['warm_training_rows'] <= metadata['training_rows']
            or metadata['serialization_fixture_rows'] != 64
            or metadata['bundle_sha256'] != expected_bundle_sha256
            or sha256(safe_path(root, original.OUTPUT + '/candidate.joblib')) != expected_bundle_sha256):
        raise ValueError('Model metadata/hash/runtime mismatch; no deserialization')
    return metadata


def load_candidate(expected_bundle_sha256, root=original.ROOT):
    root = Path(root).resolve()
    recorded = json.loads(safe_path(root, original.OUTPUT + '/metadata.json').read_text(encoding='utf-8'))
    actual = original.runtime()
    if recorded['runtime'] == actual:
        return original.load_candidate(expected_bundle_sha256, root)
    if not fingerprints_compatible(recorded['runtime'], actual):
        raise ValueError('Inference runtime is not verified for this model')
    plan, data = original.verify_plan(root)
    metadata = validate_compatible_metadata(root, plan, expected_bundle_sha256)
    bundle = joblib.load(safe_path(root, original.OUTPUT + '/candidate.joblib'))
    if (bundle['artifact_version'] != original.VERSION or bundle['protocol'] != plan['model']
            or bundle['consumer_binding'] != plan['consumer_binding']
            or bundle['data_files_sha256'] != plan['data_files_sha256']
            or 'reference_rows' in bundle or 'price_manwon' in bundle['fixture_features']):
        raise ValueError('Serialized model/input binding mismatch')
    fixture = bundle['fixture_features']
    _, _, support = with_anchors(fixture, bundle['fallback_ppsm'],
                                 plan['model']['history_features']['minimum_complex_trades'])
    if len(fixture) != 64 or not fixture.index.is_unique or int(support.sum()) != 32:
        raise ValueError('Serialization fixture route count mismatch')
    return original.ReviewedCandidate(bundle, data, plan), metadata
