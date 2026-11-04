"""Synthetic full-flow checks and a read-only check of actual reference readiness."""
from contextlib import redirect_stdout, redirect_stderr
import hashlib
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import selected_reference_data as selected
from versioned_model_data import InputUnavailable, sha256


def run(root=selected.ROOT):
    root = Path(root).resolve(); plan = selected.verify_plan(root)
    groups = {'new_selected_reference': ['test_selected_reference_data'],
        'related_regression': ['test_reviewed_evaluation', 'test_reviewed_candidate', 'test_versioned_model_data',
            'test_final_evaluation', 'test_frozen_candidate', 'test_frozen_evaluation',
            'test_trade_snapshot_store', 'test_trade_snapshot_pipeline', 'test_candidate_scope_policy']}
    results = {}
    for name, modules in groups.items():
        suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromName(module) for module in modules)
        capture = io.StringIO()
        with redirect_stdout(capture), redirect_stderr(capture):
            result = unittest.TextTestRunner(stream=capture).run(suite)
        if not result.wasSuccessful(): raise ValueError('Selected reference validation failed')
        results[name] = {'tests_run': result.testsRun, 'failures': len(result.failures),
            'errors': len(result.errors), 'all_passed': True}
    counts = {}
    for name in ['.work/trade_snapshots/selection_receipts', '.work/trade_snapshot_datasets', selected.OUTPUT]:
        folder = root / name
        counts[name] = sorted(path.name for path in folder.iterdir()) if folder.exists() else []
    with patch('joblib.load', side_effect=AssertionError('unexpected model load')) as load, \
         patch.object(selected.snapshots, 'select_versions', side_effect=AssertionError('unexpected selection')) as select, \
         patch.object(selected, 'prepare_dataset', side_effect=AssertionError('unexpected dataset creation')) as prepare, \
         patch('socket.create_connection', side_effect=AssertionError('unexpected network')) as network:
        readiness = selected.preflight(root)
        if readiness['ready_to_select_and_build']: raise ValueError('Audit expects documented current blockers')
        try: selected.select_prepare(root)
        except InputUnavailable: blocked = True
        else: raise ValueError('Blocked source must not create selection or dataset')
        for mock in (load, select, prepare, network): mock.assert_not_called()
    for name, before in counts.items():
        folder = root / name
        after = sorted(path.name for path in folder.iterdir()) if folder.exists() else []
        if after != before: raise ValueError('Actual data inventory changed')
    protected = plan['protected_files_sha256']
    if not all(hashlib.sha256((root / name).read_bytes()).hexdigest() == expected for name, expected in protected.items()):
        raise ValueError('Prior model, metadata or evaluation file changed')
    report = {'checked_at': selected.now_seoul().isoformat(), 'contract_id': selected.CONTRACT,
        'plan_sha256': sha256(root / selected.PLAN),
        'audit_implementation_sha256': sha256(root / 'model_training/audit_selected_reference_data.py'),
        'test_groups': results, 'actual_select_prepare_blocked_before_selection': blocked,
        'actual_new_selection_receipts_created': 0, 'actual_new_datasets_created': 0,
        'actual_new_reference_bundles_created': 0, 'actual_model_loads': 0, 'actual_network_calls': 0,
        'protected_files_checked': len(protected), 'protected_files_sha256': protected,
        'previous_prepared_dataset_and_snapshot_inventory_unchanged': True,
        'real_target_prices_collected_read_or_scored': False, 'training_performed': False,
        'serving_enabled': False, 'final_evaluation_complete': False,
        'historical_publication_times_proven': False}
    selected.write_new(root, selected.REPORT + '/preflight.json', readiness)
    selected.write_new(root, selected.REPORT + '/validation.json', report)
    print(json.dumps({'tests_passed': sum(r['tests_run'] for r in results.values()),
        'reserved_months_blocking': readiness['reserved_months_blocking'],
        'not_yet_available_months': len(readiness['not_yet_available_months']),
        'protected_files_unchanged': len(protected), 'actual_reference_bundle_created': False}))
    return report


if __name__ == '__main__': run()
