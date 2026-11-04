"""Research-only dated project context. No prices, coordinates, or model loading.

Observed publications are incomplete evidence, not historical market knowledge or
proof that a particular apartment benefits. The daily lag is a conservative
joining convention, not verification of first publication/revision history.
"""
from datetime import date, timedelta
import hashlib
import json
from pathlib import Path

from model_training.collect_project_event_sources import official_url

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = 'data/external/project_events_20261103/registry.json'
MANIFEST = 'data/external/project_events_20261103/source_manifest.json'
STAGES = {'proposal_preparation', 'committee_reviewed', 'approval_reported',
          'approval_notified', 'feasibility_passed', 'construction_started',
          'opened', 'delayed', 'cancelled'}


def day(value):
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError('Use an ISO calendar date')
    return parsed


def unique(items, key):
    result = {item[key]: item for item in items}
    if len(result) != len(items):
        raise ValueError('Duplicate identifier')
    return result


def fields(item, required, optional=()):
    if not set(required) <= set(item) or set(item) - set(required) - set(optional):
        raise ValueError('Unexpected or missing field')


class EventContext:
    def __init__(self, registry, manifest):
        fields(registry, ('schema_version', 'region_code', 'reviewed_on', 'sources',
                         'projects', 'events', 'timing_rule', 'history_complete',
                         'price_direction_assigned', 'model_integration_status'))
        if (registry['schema_version'] != 1 or registry['region_code'] != '43113'
                or registry['history_complete'] is not False
                or registry['price_direction_assigned'] is not False
                or registry['model_integration_status'] != 'research_context_only'):
            raise ValueError('Research-only registry required')
        day(registry['reviewed_on'])
        self.registry = registry
        self.sources = unique(registry['sources'], 'source_id')
        self.projects = unique(registry['projects'], 'project_id')
        self.events = unique(registry['events'], 'event_id')
        self.checks = unique(manifest['sources'], 'source_id')
        if set(self.sources) != set(self.checks):
            raise ValueError('Manifest coverage mismatch')
        for sid, source in self.sources.items():
            fields(source, ('source_id', 'url', 'publisher', 'published_on',
                            'date_text', 'markers', 'status'), ('reason',))
            official_url(source['url'])
            check = self.checks[sid]
            for key in ('source_id', 'url', 'publisher', 'published_on'):
                if check[key] != source[key]:
                    raise ValueError('Source provenance mismatch')
            if source['published_on'] is not None:
                day(source['published_on'])
            if check['usable_for_timing'] is not (check['status'] == 'verified'):
                raise ValueError('Inconsistent verification flag')
            if check['status'] == 'verified' and (
                    source['status'] != 'candidate' or not source['published_on']
                    or check['full_page_checked'] is not True
                    or len(check.get('retrieved_content_sha256', '')) != 64):
                raise ValueError('Verified source evidence missing')
        for project in self.projects.values():
            fields(project, ('project_id', 'name', 'scope_kind', 'scope_name',
                             'category', 'spatial_effect_verified'))
            if project['scope_kind'] not in {'city_context', 'admin_context'}:
                raise ValueError('Unsupported scope')
            if project['scope_kind'] == 'city_context' and project['scope_name'] != '청주시':
                raise ValueError('City scope not reviewed')
            if project['spatial_effect_verified'] is not False:
                raise ValueError('Spatial effects have not been verified')
        seen = set()
        for event in self.events.values():
            fields(event, ('event_id', 'project_id', 'source_id', 'stage',
                           'milestone_on', 'scope_source_ids', 'fact_summary'))
            if event['project_id'] not in self.projects or event['stage'] not in STAGES:
                raise ValueError('Unknown project or stage')
            if not event['scope_source_ids']:
                raise ValueError('Geographic context needs source evidence')
            required = self.required_sources(event)
            if not required <= set(self.sources):
                raise ValueError('Missing source')
            if event['milestone_on']:
                day(event['milestone_on'])
            available = self.available_from(event)
            tie = (event['project_id'], available)
            if available and tie in seen:
                raise ValueError('Same-day project states need explicit review')
            seen.add(tie)

    @staticmethod
    def required_sources(event):
        return {event['source_id'], *event['scope_source_ids']}

    def available_from(self, event):
        required = self.required_sources(event)
        if any(self.checks[sid]['status'] != 'verified' for sid in required):
            return None
        return max(day(self.sources[sid]['published_on']) for sid in required) + timedelta(days=1)

    def context(self, contract_date, dong_name, region_code='43113'):
        query = day(contract_date)
        if region_code != self.registry['region_code']:
            raise ValueError('Region outside research scope')
        output = {}
        for pid, project in self.projects.items():
            in_scope = (project['scope_kind'] == 'city_context'
                        or dong_name == project['scope_name']
                        or dong_name.startswith(project['scope_name'] + ' '))
            base = {'status': 'not_scoped', 'stage': None, 'known_from': None,
                    'days_since_known': None, 'event_id': None, 'source_ids': [],
                    'history_complete': False, 'spatial_effect_verified': False}
            if in_scope:
                observed = []
                held = False
                for event in self.events.values():
                    if event['project_id'] != pid:
                        continue
                    available = self.available_from(event)
                    if available is not None and available <= query:
                        observed.append((available, event))
                    elif available is None:
                        # Quality metadata only; never emit an unverified stage.
                        publication = self.sources[event['source_id']]['published_on']
                        held |= publication is not None and day(publication) < query
                base['status'] = 'unverified_source' if held else 'unknown'
                if observed:
                    available, event = max(observed, key=lambda pair: pair[0])
                    base.update(status='observed', stage=event['stage'],
                                known_from=available.isoformat(),
                                days_since_known=(query - available).days,
                                event_id=event['event_id'],
                                source_ids=sorted(self.required_sources(event)))
            output[pid] = base
        return output


def load_context(root=ROOT):
    root = Path(root)
    raw = (root / REGISTRY).read_bytes()
    registry = json.loads(raw)
    manifest = json.loads((root / MANIFEST).read_text())
    if hashlib.sha256(raw).hexdigest() != manifest['registry_sha256']:
        raise ValueError('Registry changed after source review')
    if (manifest['historical_first_publication_or_revision_history_verified'] is not False
            or manifest['raw_html_published'] is not False
            or manifest['restricted_inputs_read'] is not False):
        raise ValueError('Manifest outside reviewed research scope')
    return EventContext(registry, manifest)
