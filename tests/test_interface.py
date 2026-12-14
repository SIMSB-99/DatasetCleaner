"""Real Streamlit UI tests with synthetic images and a temporary database."""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image
from annotation_io import CONTROL, inspect_candidates, candidate_reference_labels, csv_text
from annotation_store import Store

HAS_STREAMLIT = importlib.util.find_spec('streamlit') is not None
if HAS_STREAMLIT:
    import streamlit as st
    from streamlit.testing.v1 import AppTest


@unittest.skipUnless(HAS_STREAMLIT, 'Streamlit is not installed')
class InterfaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.environment = patch.dict(os.environ, {'IMGQA_BLIND_DB_PATH': str(self.root / 'test.sqlite')})
        self.environment.start()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.environment.stop)
        self.store = Store(self.root / 'test.sqlite')

    def start(self):
        (self.root / 'source_category').mkdir()
        candidates = []
        for i in range(2):
            name = '{}.png'.format(i)
            path = name
            Image.new('RGB', (40, 30), (i * 100, 30, 50)).save(self.root / path)
            candidates.append({'image_path': path, 'places365_category': 'a/airfield',
                               'places365_category_index': '0', 'places365_image_path': 'a/airfield/' + name})
        root, inspected = inspect_candidates(self.root, candidates)
        self.dataset = self.store.register_dataset('Synthetic dataset', root, inspected)
        self.app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'App.py'))
        # Represents the result of the sidebar's CSV/image loading action.
        self.app.session_state['_selected_dataset'] = self.dataset
        self.app.run(timeout=20)
        self.assertFalse(self.app.exception)

    def button(self, label):
        return next(button for button in self.app.button if button.label == label)

    def activate(self, identity='A01'):
        if not any(field.label == 'Annotator ID' for field in self.app.text_input):
            # A new browser session, after loading the same CSV, has only the ID prompt.
            self.app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'App.py'))
            self.app.session_state['_selected_dataset'] = self.dataset
            self.app.run(timeout=20)
        next(field for field in self.app.text_input if field.label == 'Annotator ID').set_value(identity)
        self.button('Start / resume').click().run()
        self.assertFalse(self.app.exception)

    def test_empty_setup_title_navigation_and_minimal_sidebar(self):
        app = Path(__file__).resolve().parents[1] / 'App.py'
        with patch('streamlit.set_page_config', wraps=st.set_page_config) as config:
            self.app = AppTest.from_file(str(app)).run(timeout=20)
        self.assertFalse(self.app.exception)
        self.assertEqual(self.app.radio(key='_view').options, ['Home', 'Explorer'])
        self.assertEqual(config.call_args.kwargs['page_title'], 'Dataset Annotation Tool')
        self.assertEqual(config.call_args.kwargs['initial_sidebar_state'], 'collapsed')
        self.assertEqual([field.label for field in self.app.sidebar.text_input], ['Dataset root directory'])
        self.assertEqual([button.label for button in self.app.sidebar.button], ['Load images'])
        self.assertEqual(self.app.sidebar.get('file_uploader')[0].proto.label, 'Candidate CSV')
        for element in ['caption', 'title', 'selectbox', 'checkbox', 'warning', 'info']:
            self.assertEqual(len(self.app.sidebar.get(element)), 0)

    def test_loaded_csv_prompts_only_for_identity(self):
        self.start()
        self.assertEqual([field.label for field in self.app.main.text_input], ['Annotator ID'])
        self.assertEqual(len(self.app.main.selectbox), 0)
        self.assertEqual([b.label for b in self.app.main.button], ['Start / resume'])
        self.activate('A1')
        labels = [s.label for s in self.app.selectbox]
        self.assertNotIn('Candidate set', labels)
        self.assertNotIn('Show images', labels)
        self.assertNotIn('Saved image', labels)
        self.assertEqual(len(self.app.main.get('file_uploader')), 0)
        self.assertFalse(any('Restore' in e.label or 'Select for Home' in e.label for e in self.app.button))

    def test_uploaded_reference_labels_display_without_initializing_or_overwriting_answers(self):
        self.start()
        rows = self.store.images(self.dataset, 'A1')
        supplied = [dict(row, privacy_label='private', archetype='home') for row in rows]
        references = candidate_reference_labels(csv_text(supplied, list(supplied[0])))
        self.app.session_state['_candidate_references'] = {self.dataset: references}
        self.activate('A1')
        text = '\n'.join(x.value for x in self.app.markdown)
        self.assertIn('Privacy label: Private', text)
        self.assertIn('Archetype: Home', text)
        self.assertIn('Location: Airfield', text)
        self.assertIsNone(self.app.radio(key='_privacy_input').value)
        self.assertTrue(all(row['privacy_label'] is None for row in self.store.images(self.dataset, 'A1')))
        self.app.radio(key='_privacy_input').set_value('not_private').run()
        self.button('Next →').click().run()
        self.app.radio(key='_annotation_filter').set_value('Annotated').run()
        self.assertFalse(self.app.exception)
        self.assertEqual(self.app.radio(key='_privacy_input').value, 'not_private')
        self.assertIn('Privacy label: Private', '\n'.join(x.value for x in self.app.markdown))
        saved = next(row for row in self.store.images(self.dataset, 'A1') if row['privacy_label'])
        self.assertEqual((saved['privacy_label'], saved['archetype']), ('not_private', CONTROL))
        self.assertNotIn('candidate_type', self.store.export(self.dataset, 'A1').splitlines()[0])

    def test_label_free_or_other_dataset_input_does_not_display_saved_answers_as_reference(self):
        self.start()
        rows = self.store.images(self.dataset, 'A1')
        self.store.save(self.dataset, 'A1', rows[0]['image_path'], 'private', 'home', 0)
        self.app.session_state['_candidate_references'] = {'other_dataset': {
            rows[0]['image_path']: {'privacy_label': 'private', 'archetype': 'home'}}}
        self.activate('A1')
        self.app.radio(key='_annotation_filter').set_value('Annotated').run()
        text = '\n'.join(x.value for x in self.app.markdown)
        self.assertIn('Privacy label: Not supplied', text)
        self.assertIn('Archetype: Not supplied', text)
        self.assertIn('Location: Airfield', text)
        self.assertEqual(self.app.radio(key='_privacy_input').value, 'private')

    def test_both_annotation_paths_and_single_save_action(self):
        self.start()
        self.activate()
        self.assertIsNone(self.app.radio(key='_privacy_input').value)
        self.app.radio(key='_privacy_input').set_value('not_private').run()
        self.assertEqual(len([s for s in self.app.radio if s.key == '_archetype_input']), 0)
        self.button('Next →').click().run()
        self.assertFalse(self.app.exception)
        self.assertEqual(self.store.images(self.dataset, 'A01')[0]['archetype'], CONTROL)
        self.assertIsNone(self.app.radio(key='_privacy_input').value)
        self.app.radio(key='_privacy_input').set_value('private').run()
        self.assertIsNone(self.app.radio(key='_archetype_input').value)
        self.assertTrue(self.button('Next →').disabled)
        self.assertEqual(sum(b.label == 'Next →' for b in self.app.button), 1)
        self.app.radio(key='_archetype_input').set_value('home').run()
        self.button('Next →').click().run()
        self.assertFalse(self.app.exception)
        self.assertEqual(sum(bool(r['privacy_label']) for r in self.store.images(self.dataset, 'A01')), 2)
        self.assertNotIn('Save', [b.label for b in self.app.button])
        self.assertNotIn('source_category', str(self.app.main))

    def test_dirty_edits_reset_clear_and_reviewer_switching(self):
        self.start()
        self.activate()
        self.app.radio(key='_privacy_input').set_value('not_private').run()
        self.assertFalse(self.button('Next →').disabled)
        self.assertTrue(self.app.radio(key='_view').disabled)
        self.button('Reset edits').click().run()
        self.assertIsNone(self.app.radio(key='_privacy_input').value)
        self.app.radio(key='_privacy_input').set_value('not_private').run()
        self.button('Next →').click().run()
        self.app.radio(key='_annotation_filter').set_value('Annotated').run()
        self.button('Clear saved response').click().run()
        self.assertFalse(self.app.exception)
        self.assertEqual(sum(bool(r['privacy_label']) for r in self.store.images(self.dataset, 'A01')), 0)
        self.activate('A02')
        self.assertIsNone(self.app.radio(key='_privacy_input').value)
        self.assertEqual(self.app.session_state['_reviewer'], 'A02')

    def test_fragment_edits_cannot_be_discarded_by_stale_mode_or_filter_controls(self):
        import annotation_ui
        import hybrid_ui
        state = {'_draft': dict(privacy_label='private', archetype='home',
                               saved_privacy=None, saved_archetype=None),
                 '_interface_mode': 'validation', '_last_interface': 'blind',
                 '_annotation_filter': 'Annotated', '_last_annotation_filter': 'Unannotated'}
        with patch.object(annotation_ui.st, 'session_state', state):
            hybrid_ui.mode_changed()
            self.assertEqual(state['_interface_mode'], 'blind')
            annotation_ui.filter_changed()
            self.assertEqual(state['_annotation_filter'], 'Unannotated')
            self.assertEqual(state['_draft']['archetype'], 'home')

    def test_single_digit_ids_and_progress_resume(self):
        self.start()
        self.activate('A1')
        self.app.radio(key='_privacy_input').set_value('not_private').run()
        self.button('Next →').click().run()
        self.assertEqual(sum(bool(r['privacy_label']) for r in self.store.images(self.dataset, 'A1')), 1)
        self.assertIn('Export A1.csv', [b.label for b in self.app.sidebar.get('download_button')])
        self.activate('A10')
        self.assertIsNone(self.app.radio(key='_privacy_input').value)
        self.activate('A1')
        self.assertIsNone(self.app.radio(key='_privacy_input').value)
        self.app.radio(key='_annotation_filter').set_value('Annotated').run()
        self.assertEqual(self.app.radio(key='_privacy_input').value, 'not_private')

    def test_resume_ignores_last_viewed_annotated_image(self):
        self.start()
        rows = self.store.images(self.dataset, 'A4')
        self.store.save(self.dataset, 'A4', rows[0]['image_path'], 'private', 'home', 0)
        self.store.position(self.dataset, 'A4', rows[0]['image_path'])
        self.activate('A4')
        self.assertEqual(self.app.session_state['_current_path'], rows[1]['image_path'])
        self.assertEqual(self.app.radio(key='_annotation_filter').value, 'Unannotated')
        self.assertIsNone(self.app.radio(key='_privacy_input').value)
        self.assertEqual(len(self.app.main.get('download_button')), 0)
        self.assertEqual(len(self.app.main.get('popover')), 0)

    def test_explorer_click_opens_the_image_directly(self):
        self.start()
        self.activate('A1')
        target = self.store.images(self.dataset, 'A1')[1]
        with patch('annotation_explorer.explorer_component', return_value={
                'action': 'open', 'image_id': target['public_id'], 'nonce': 'synthetic-click'}) as component:
            self.app.radio(key='_view').set_value('Explorer').run()
        self.assertFalse(self.app.exception)
        self.assertEqual(self.app.radio(key='_view').value, 'Home')
        self.assertEqual(self.app.session_state['_current_path'], target['image_path'])
        payload = component.call_args.kwargs['entries']
        self.assertEqual(len(payload), 2)
        self.assertEqual(set(payload[0]), {'id', 'privacy', 'archetype', 'thumbnail'})
        self.assertNotIn('image_path', payload[0])


if __name__ == '__main__':
    unittest.main()
