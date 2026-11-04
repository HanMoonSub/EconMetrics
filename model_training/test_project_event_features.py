import copy
from datetime import date
import json
from pathlib import Path
import tempfile
import unittest

from model_training.collect_project_event_sources import verify_page
from model_training.project_event_features import EventContext, load_context, REGISTRY, MANIFEST, ROOT


class ProjectEventTests(unittest.TestCase):
    def setUp(self):
        self.registry = json.loads((ROOT / REGISTRY).read_text())
        self.manifest = json.loads((ROOT / MANIFEST).read_text())

    def build(self):
        return EventContext(self.registry, self.manifest)

    def ctx(self, when):
        return self.build().context(when, '가경동')['ctx']

    def test_publication_day_excluded(self):
        self.assertEqual(self.ctx('2024-02-16')['status'], 'unknown')

    def test_next_day_available(self):
        self.assertEqual(self.ctx('2024-02-17')['stage'], 'proposal_preparation')
        self.assertEqual(self.ctx('2024-02-17')['days_since_known'], 0)

    def test_latest_verified_stage_not_opening(self):
        self.assertEqual(self.ctx('2025-11-04')['stage'], 'proposal_preparation')
        self.assertEqual(self.ctx('2025-11-05')['stage'], 'feasibility_passed')

    def test_retrospective_milestone_does_not_backfill(self):
        self.registry['events'][0]['milestone_on'] = '2024-01-01'
        self.assertEqual(self.ctx('2024-02-01')['status'], 'unknown')

    def test_scope_source_must_also_be_verified(self):
        self.assertEqual(self.build().context('2025-09-01', '오송읍 만수리')['osong3']['status'],
                         'unverified_source')
        self.assertIsNone(self.build().context('2025-09-01', '오송읍 만수리')['osong3']['stage'])

    def test_later_geographic_source_delays_availability(self):
        source = self.registry['sources'][0]
        source['published_on'] = '2025-12-01'
        self.manifest['sources'][0]['published_on'] = '2025-12-01'
        event = self.registry['events'][1]
        self.registry['events'] = [event]
        self.assertEqual(self.build().available_from(event), date(2025, 12, 2))

    def test_administrative_token_boundary(self):
        context = self.build()
        self.assertEqual(context.context('2026-04-01', '가경동')['gagyeong_2026_132']['status'], 'unverified_source')
        self.assertEqual(context.context('2026-04-01', '가경동외지역')['gagyeong_2026_132']['status'], 'not_scoped')
        self.assertEqual(context.context('2026-04-01', '오송읍 만수리')['osong3']['status'], 'unverified_source')

    def test_later_cancelled_state_is_not_forced_progress(self):
        self.registry['events'][1]['stage'] = 'cancelled'
        self.assertEqual(self.ctx('2025-11-05')['stage'], 'cancelled')

    def test_later_delayed_state_is_not_forced_progress(self):
        self.registry['events'][1]['stage'] = 'delayed'
        self.assertEqual(self.ctx('2025-11-05')['stage'], 'delayed')

    def test_same_day_conflicting_states_rejected(self):
        event = copy.deepcopy(self.registry['events'][0])
        event.update(event_id='conflict', stage='opened')
        self.registry['events'].append(event)
        with self.assertRaises(ValueError): self.build()

    def test_unverified_flag_cannot_override_hold(self):
        self.manifest['sources'][2]['usable_for_timing'] = True
        with self.assertRaises(ValueError): self.build()

    def test_nonofficial_url_rejected(self):
        self.registry['sources'][0]['url'] = 'https://example.com/source'
        with self.assertRaises(ValueError): self.build()

    def test_unreviewed_location_fields_rejected(self):
        self.registry['projects'][0]['latitude'] = 0
        with self.assertRaises(ValueError): self.build()

    def test_unknown_region_rejected(self):
        with self.assertRaises(ValueError): self.build().context('2026-01-01', '가경동', '11110')

    def test_manifest_tampering_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / REGISTRY).parent.mkdir(parents=True)
            (root / REGISTRY).write_text(json.dumps(self.registry) + ' ')
            (root / MANIFEST).write_text(json.dumps(self.manifest))
            with self.assertRaises(ValueError): load_context(root)

    def test_page_requires_visible_date_and_markers(self):
        source = {'date_text': '2025.11.04', 'markers': ['통과']}
        self.assertFalse(verify_page(source, b'<script>2025.11.04</script>'))
        self.assertTrue(verify_page(source, '<p>2025.11.04 통과</p>'.encode()))


if __name__ == '__main__': unittest.main()
