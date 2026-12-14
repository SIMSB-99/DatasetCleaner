"""Synthetic FX/RX/AX round-trips; never open live study databases."""
import gc
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from streamlit.testing.v1 import AppTest
from annotation_io import IMAGE_COLUMNS, candidate_rows, csv_text, inspect_candidates, read_csv, response_rows
from annotation_store import Store
from review_io import FILTER_COLUMNS, REVIEW_COLUMNS, export_rows, review_rows
from review_store import ReviewStore


class HybridFlowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        # Release finalized SQLite handles before Windows removes the fixture directory.
        self.addCleanup(gc.collect)
        self.root = Path(self.temp.name)
        env = {'IMGQA_' + mode.upper() + '_DB_PATH': str(self.root / (mode + '.sqlite'))
               for mode in ['blind', 'filtering', 'validation']}
        self.environment = patch.dict(os.environ, env)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.rows = []
        for i in range(1, 4):
            name = f'image_{i:06}.jpg'
            Image.new('RGB', (30, 20), (i * 40, 50, 60)).save(self.root / name)
            self.rows.append(dict(image_path=name, places365_category='s/street', places365_category_index='319',
                places365_image_path='s/street/' + name, privacy_label='not_private',
                archetype='non_sensitive_locations', candidate_type='clear'))
        _, self.inspected = inspect_candidates(self.root, self.rows)

    def test_filterer_and_reviewer_schemas_are_distinct(self):
        records = [dict(r, filterer_id='F1', decision='unsure') for r in self.rows]
        parsed, actor = review_rows(csv_text(records, FILTER_COLUMNS), 'filtering')
        self.assertEqual(actor, 'F1')
        exported = export_rows(parsed, actor, 'filtering')
        columns, data = read_csv(exported)
        self.assertEqual(columns, FILTER_COLUMNS)
        self.assertTrue(all(r['decision'] == 'keep' for r in data))
        with self.assertRaises(ValueError):
            review_rows(exported, 'validation')
        reviewed = [dict(r, reviewer_id='R1', decision='unsure') for r in self.rows]
        parsed, actor = review_rows(csv_text(reviewed, REVIEW_COLUMNS), 'validation')
        self.assertTrue(all(r['decision'] == 'unsure' for r in read_csv(export_rows(parsed, actor))[1]))

    def test_filtering_and_validation_progress_cannot_mix(self):
        filtering, validation = ReviewStore('filtering'), ReviewStore('validation')
        fd = filtering.register_dataset('Filtering', self.root, self.inspected[:2])
        rd = validation.register_dataset('Validation', self.root, self.inspected[:2])
        filtering.save(fd, 'F1', self.rows[0]['image_path'], 'keep', 0)
        filtering.position(fd, 'F1', self.rows[0]['image_path'])
        validation.save(rd, 'R1', self.rows[0]['image_path'], 'discard', 0)
        self.assertEqual(filtering.register_dataset('Expanded', self.root, self.inspected), fd)
        self.assertEqual(validation.register_dataset('Expanded', self.root, self.inspected), rd)
        self.assertEqual(next(r for r in filtering.images(fd, 'F1') if r['image_path'] == self.rows[0]['image_path'])['decision'], 'keep')
        self.assertEqual(next(r for r in validation.images(rd, 'R1') if r['image_path'] == self.rows[0]['image_path'])['decision'], 'discard')
        with self.assertRaises(ValueError):
            filtering.images(fd, 'R1')

    def test_blind_projection_does_not_preload_reference_answers(self):
        supplied = [dict(r, R1_decision='keep', R2_decision='discard') for r in self.rows]
        projected, _ = candidate_rows(csv_text(supplied, list(supplied[0])))
        self.assertEqual(set(projected[0]), set(IMAGE_COLUMNS))
        _, images = inspect_candidates(self.root, projected)
        store = Store()
        dataset = store.register_dataset('Blind', self.root, images)
        self.assertTrue(all(r['privacy_label'] is None for r in store.images(dataset, 'A1')))
        row = store.images(dataset, 'A1')[0]
        store.save(dataset, 'A1', row['image_path'], 'private', 'home', 0)
        exported = store.export(dataset, 'A1')
        fields, _ = read_csv(exported)
        self.assertEqual(fields[-2:], ['predicted_privacy_label', 'predicted_archetype'])
        restored = response_rows(exported, 'A1', [r['image_path'] for r in images])
        self.assertEqual(sum(r['privacy_label'] == 'private' for r in restored), 1)

    def test_filtering_ui_accepts_f1_and_exports_f1(self):
        store = ReviewStore('filtering')
        dataset = store.register_dataset('Filter', self.root, self.inspected)
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'App.py'))
        app.query_params['mode'] = 'validation'
        app.query_params['task'] = 'filtering'
        app.session_state['_review_dataset'] = dataset
        app.run(timeout=20)
        next(x for x in app.text_input if x.label == 'Filterer ID').set_value('F1')
        next(x for x in app.button if x.label == 'Start / resume').click().run()
        self.assertFalse(app.exception)
        self.assertIn('Export F1.csv', [x.label for x in app.sidebar.get('download_button')])
        self.assertIn('Location: Street', '\n'.join(x.value for x in app.markdown))
        app.radio(key='_review_answer').set_value('unsure')
        next(x for x in app.button if x.label == 'Next →').click().run()
        self.assertFalse(app.exception)
        exported, actor = review_rows(store.export(dataset, 'F1'), 'filtering')
        self.assertEqual(actor, 'F1')
        self.assertEqual(sum(r['decision'] == 'keep' for r in exported), 1)

    def test_next_submits_decision_and_blank_does_not_advance_in_both_tasks(self):
        for workflow, actor in [('filtering', 'F1'), ('validation', 'R1')]:
            with self.subTest(workflow=workflow):
                store = ReviewStore(workflow)
                dataset = store.register_dataset(workflow, self.root, self.inspected)
                app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'App.py'))
                app.query_params['mode'] = 'validation'
                app.query_params['task'] = workflow
                app.session_state['_review_dataset'] = dataset
                app.session_state['_review_actor'] = actor
                app.run(timeout=20)
                first = app.session_state['_review_current']
                self.assertEqual(sum(x.label == 'Next →' for x in app.button), 1)
                self.assertNotIn('Save & Next', [x.label for x in app.button])
                next(x for x in app.button if x.label == 'Next →').click().run()
                self.assertEqual(app.session_state['_review_current'], first)
                self.assertTrue(app.warning)
                self.assertFalse(any(r['decision'] for r in store.images(dataset, actor)))
                app.radio(key='_review_answer').set_value('keep')
                self.assertFalse(any(r['decision'] for r in store.images(dataset, actor)))
                next(x for x in app.button if x.label == 'Next →').click().run()
                self.assertFalse(app.exception)
                self.assertNotEqual(app.session_state['_review_current'], first)
                self.assertIsNone(app.radio(key='_review_answer').value)
                saved = next(r for r in store.images(dataset, actor) if r['image_path'] == first)
                self.assertEqual(saved['decision'], 'keep')
                self.assertTrue(saved['confirmed'])
                # Revisit and edit a saved response using the same single submit action.
                app.radio(key='_review_filter').set_value('All').run()
                app.session_state['_review_current'] = first
                app.run()
                self.assertEqual(app.radio(key='_review_answer').value, 'keep')
                app.radio(key='_review_answer').set_value('discard')
                next(x for x in app.button if x.label == 'Next →').click().run()
                self.assertFalse(app.exception)
                saved = next(r for r in store.images(dataset, actor) if r['image_path'] == first)
                self.assertEqual(saved['decision'], 'discard')
                self.assertEqual(saved['revision'], 2)

    def test_proposed_labels_are_visible_in_both_review_tasks(self):
        locations = [dict(r, places365_category='s/swimming_pool/indoor',
                          places365_image_path='s/swimming_pool/indoor/' + r['image_path']) for r in self.rows]
        _, inspected = inspect_candidates(self.root, locations)
        for workflow, actor in [('filtering', 'F1'), ('validation', 'R1')]:
            with self.subTest(workflow=workflow):
                store = ReviewStore(workflow)
                dataset = store.register_dataset(workflow, self.root, inspected)
                app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'App.py'))
                app.query_params['mode'] = 'validation'
                app.query_params['task'] = workflow
                app.session_state['_review_dataset'] = dataset
                app.session_state['_review_actor'] = actor
                app.run(timeout=20)
                self.assertFalse(app.exception)
                text = '\n'.join(x.value for x in app.markdown)
                self.assertIn('Privacy label: Non-private', text)
                self.assertIn('Archetype: Non-sensitive Locations', text)
                self.assertIn('Location: Swimming pool (indoor)', text)
                self.assertFalse(any(r['decision'] for r in store.images(dataset, actor)))

    def test_filtering_without_proposed_labels_displays_not_supplied(self):
        inspected = [dict(r, privacy_label='', archetype='', candidate_type='') for r in self.inspected]
        store = ReviewStore('filtering')
        dataset = store.register_dataset('Unlabelled filtering', self.root, inspected)
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'App.py'))
        app.query_params['mode'] = 'validation'
        app.query_params['task'] = 'filtering'
        app.session_state['_review_dataset'] = dataset
        app.session_state['_review_actor'] = 'F1'
        app.run(timeout=20)
        self.assertFalse(app.exception)
        text = '\n'.join(x.value for x in app.markdown)
        self.assertIn('Privacy label: Not supplied', text)
        self.assertIn('Archetype: Not supplied', text)

    def test_review_explorer_receives_proposed_labels_for_both_tasks(self):
        import review_ui
        for workflow, actor in [('filtering', 'F1'), ('validation', 'R1')]:
            with self.subTest(workflow=workflow):
                store = ReviewStore(workflow)
                with patch('annotation_explorer.browse', return_value=None) as browse:
                    review_ui.explorer(store, {'id': 'test', 'root_dir': str(self.root)}, actor, self.rows)
                self.assertIs(browse.call_args.args[1], self.rows)
                self.assertEqual(browse.call_args.args[1][0]['archetype'], 'non_sensitive_locations')

    def test_shortcuts_save_advance_and_preserve_task_export_rules(self):
        for workflow, actor in [('filtering', 'F1'), ('validation', 'R1')]:
            with self.subTest(workflow=workflow):
                store = ReviewStore(workflow)
                dataset = store.register_dataset(workflow, self.root, self.inspected)
                app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'App.py'))
                app.query_params['mode'] = 'validation'
                app.query_params['task'] = workflow
                app.session_state['_review_dataset'] = dataset
                app.session_state['_review_actor'] = actor
                with patch('review_ui.review_shortcuts', return_value=None) as bridge:
                    app.run(timeout=20)
                    for number, decision in enumerate(['keep', 'discard', 'unsure']):
                        current = app.session_state['_review_current']
                        event = dict(context=bridge.call_args.kwargs['context'], decision=decision, nonce=str(number))
                        bridge.return_value = event
                        app.run()
                        self.assertFalse(app.exception)
                        records = store.images(dataset, actor)
                        saved = next(r for r in records if r['image_path'] == current)
                        self.assertEqual(saved['decision'], decision)
                        self.assertEqual(saved['revision'], 1)
                        self.assertTrue(saved['confirmed'])
                        # Persisted component values must not save the next image again.
                        app.run()
                        self.assertEqual(sum(bool(r['decision']) for r in store.images(dataset, actor)), number + 1)
                exported = read_csv(store.export(dataset, actor))[1]
                expected = {'keep', 'discard'} if workflow == 'filtering' else {'keep', 'discard', 'unsure'}
                self.assertEqual({r['decision'] for r in exported}, expected)

    def test_shortcut_events_ignore_stale_malformed_and_repeated_inputs(self):
        import review_ui
        with patch.object(review_ui.st, 'session_state', {}):
            self.assertEqual(review_ui.shortcut_decision(None, 'current'), '')
            self.assertEqual(review_ui.shortcut_decision(dict(context='old', decision='keep', nonce='a'), 'current'), '')
            self.assertEqual(review_ui.shortcut_decision(dict(context='current', decision='invalid', nonce='a'), 'current'), '')
            self.assertEqual(review_ui.shortcut_decision(dict(context='current', decision='keep', nonce=1), 'current'), '')
            event = dict(context='current', decision='keep', nonce='a')
            self.assertEqual(review_ui.shortcut_decision(event, 'current'), 'keep')
            self.assertEqual(review_ui.shortcut_decision(event, 'current'), '')


if __name__ == '__main__':
    unittest.main()
