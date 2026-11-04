"""Aggregate research context audit on pre-July development rows, without fitting."""
from collections import Counter
import csv
from datetime import date, timedelta
import hashlib
import json
from pathlib import Path

from model_training.project_event_features import ROOT, REGISTRY, MANIFEST, load_context

TRADES = 'data/processed/trades_expanded_20261031.csv'
CATALOG = 'data/processed/apartment_catalog_reviewed_20261102.json'
OUTPUT = 'reports/project_events_20261103/validation.json'
PROTECTED = ('backend/model.pkl', 'backend/metadata.json',
             'model_training/candidate_scope_policy_20261102.json',
             'reports/model_scope_policy_20261102/freeze_manifest.json')


def digest(root, name):
    return hashlib.sha256((root / name).read_bytes()).hexdigest()


def audit(root=ROOT):
    root = Path(root)
    before = {name: digest(root, name) for name in PROTECTED}
    context = load_context(root)
    catalog = json.loads((root / CATALOG).read_text())
    names = {item['apartment_id']: item['dong_name'] for item in catalog['items']}
    counts = {pid: Counter() for pid in context.projects}
    rows = unmatched = mismatches = future_joins = 0
    with (root / TRADES).open(encoding='utf-8-sig', newline='') as stream:
        for row in csv.DictReader(stream):
            when = row['contract_date']
            if not '2024-01-01' <= when < '2026-07-01':
                continue
            rows += 1
            dong = names.get(row['aptSeq'])
            if dong is None:
                unmatched += 1
                continue
            result = context.context(when, dong)
            # Independent oracle: filter required sources and compare dates as
            # ISO strings. Never use the production availability function.
            for pid, project in context.projects.items():
                observed = result[pid]
                counts[pid][observed['stage'] or observed['status']] += 1
                scoped = (project['scope_kind'] == 'city_context'
                          or dong == project['scope_name']
                          or dong.split(' ', 1)[0] == project['scope_name'])
                candidates = []
                if scoped:
                    for event in context.registry['events']:
                        if event['project_id'] != pid:
                            continue
                        ids = set([event['source_id']] + event['scope_source_ids'])
                        if not all(context.checks[sid]['status'] == 'verified' for sid in ids):
                            continue
                        dates = [context.sources[sid]['published_on'] for sid in ids]
                        if all(published < when for published in dates):
                            candidates.append((max(dates), event))
                expected = max(candidates, key=lambda pair: pair[0]) if candidates else None
                expected_id = expected[1]['event_id'] if expected else None
                mismatches += observed['event_id'] != expected_id
                if expected:
                    expected_known = date.fromisoformat(expected[0]) + timedelta(days=1)
                    mismatches += observed['known_from'] != expected_known.isoformat()
                for sid in observed['source_ids']:
                    future_joins += context.sources[sid]['published_on'] >= when
    if rows != 10770 or unmatched or mismatches or future_joins:
        raise ValueError('Development context validation failed')
    after = {name: digest(root, name) for name in PROTECTED}
    if before != after:
        raise ValueError('Protected model/policy artifact changed')
    checks = Counter(item['status'] for item in context.checks.values())
    event_status = {}
    for event in context.events.values():
        available = context.available_from(event)
        event_status[event['event_id']] = {
            'status': 'research_candidate' if available else 'held_source_dependency',
            'known_from': available.isoformat() if available else None,
            'unverified_required_sources': sorted(sid for sid in context.required_sources(event)
                                                   if context.checks[sid]['status'] != 'verified'),
        }
    report = {
        'reviewed_on': '2026-11-03', 'region_code': '43113',
        'purpose': 'research_context_availability_only',
        'source_status_counts': dict(checks), 'event_availability': event_status,
        'development_start_inclusive': '2024-01-01',
        'development_end_exclusive': '2026-07-01', 'development_rows': rows,
        'excluded_for_identity_in_this_timing_audit': 0,
        'identity_note': 'Known identity-conflict rows remain in timing-only counts; candidate fit exclusions stay in the separate frozen scope policy.',
        'unmatched_catalog_rows': unmatched,
        'independent_event_or_date_mismatches': mismatches,
        'same_day_or_future_source_joins': future_joins,
        'project_state_counts': {pid: dict(count) for pid, count in counts.items()},
        'input_sha256': {name: digest(root, name) for name in (REGISTRY, MANIFEST, TRADES, CATALOG)},
        'protected_artifacts_sha256': before,
        'protected_artifacts_unchanged': before == after,
        'price_fields_used': False, 'model_fitted_or_scored': False,
        'october_target_rows_read': False, 'restricted_inputs_read': False,
        'historical_first_publication_or_revision_history_verified': False,
        'causal_effect_estimated': False, 'model_integration_status': 'research_context_only',
    }
    output = root / OUTPUT
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'development_rows': rows, 'mismatches': mismatches,
                      'same_day_or_future_source_joins': future_joins,
                      'event_status_counts': dict(Counter(v['status'] for v in event_status.values()))}))
    return report


if __name__ == '__main__': audit()
