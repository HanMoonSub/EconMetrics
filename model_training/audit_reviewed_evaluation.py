"""Reproducible preparation checks; never collects or opens real target prices."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import run_reviewed_evaluation as runner
from trade_snapshot_store import now_seoul
from versioned_model_data import sha256


def run(root=runner.ROOT):
    root = Path(root).resolve()
    protocol = runner.verify_protocol(root)
    groups = {'new_synthetic': ['test_reviewed_evaluation'],
              'related_regression': ['test_reviewed_candidate', 'test_versioned_model_data',
                  'test_final_evaluation', 'test_frozen_candidate', 'test_frozen_evaluation',
                  'test_trade_snapshot_store', 'test_trade_snapshot_pipeline', 'test_candidate_scope_policy']}
    results = {}
    for group, modules in groups.items():
        suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromName(name) for name in modules)
        capture = io.StringIO()
        with redirect_stdout(capture), redirect_stderr(capture):
            result = unittest.TextTestRunner(stream=capture).run(suite)
        if not result.wasSuccessful():
            raise ValueError('Synthetic or regression validation failed')
        results[group] = {'tests_run': result.testsRun, 'failures': len(result.failures),
                          'errors': len(result.errors), 'all_passed': True}
    with patch('reviewed_candidate.feature_frame', side_effect=AssertionError('unexpected features')) as features, \
         patch('reviewed_candidate.predict_prepared', side_effect=AssertionError('unexpected prediction')) as predict, \
         patch('sklearn.ensemble.RandomForestRegressor.predict', side_effect=AssertionError('unexpected baseline')) as base, \
         patch('socket.create_connection', side_effect=AssertionError('unexpected network')) as network:
        preflight = runner.preflight(root)
        try:
            runner.evaluate(root)
        except ValueError:
            real_evaluate_blocked = True
        else:
            raise ValueError('Real evaluation must remain blocked')
        for mock in (features, predict, base, network): mock.assert_not_called()
    protected = protocol['protected_files_sha256']
    # Independent hashlib path, rather than reusing the model verifier.
    if not all(hashlib.sha256((root / name).read_bytes()).hexdigest() == expected
               for name, expected in protected.items()):
        raise ValueError('Protected file changed')
    report = {'checked_at': now_seoul().isoformat(), 'protocol_id': protocol['protocol_id'],
        'protocol_sha256': sha256(root / runner.PROTOCOL),
        'audit_implementation_sha256': sha256(root / 'model_training/audit_reviewed_evaluation.py'),
        'test_groups': results, 'real_evaluate_command_blocked_before_target_access': real_evaluate_blocked,
        'actual_preflight_feature_and_model_calls': 0, 'actual_preflight_network_calls': 0,
        'protected_files_checked': len(protected), 'protected_files_sha256': protected,
        'existing_model_and_October_protocol_unchanged': True,
        'actual_target_prices_collected_read_or_scored': False, 'actual_forecasts_written': False,
        'training_performed': False, 'new_accuracy_metrics_computed': False,
        'serving_enabled': False, 'final_evaluation_complete': False,
        'external_timestamp_attestation': False}
    runner.write_new(root, runner.REPORT + '/preflight.json', preflight)
    runner.write_new(root, runner.REPORT + '/validation.json', report)
    print(json.dumps({'tests_passed': sum(v['tests_run'] for v in results.values()),
        'actual_requests_checked': preflight['apartment_requests_checked'],
        'actual_input_checks_passed': preflight['input_checks_passed'],
        'protected_files_unchanged': len(protected), 'real_target_prices_accessed': False}))
    return report


if __name__ == '__main__': run()
