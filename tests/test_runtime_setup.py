"""Reconnects use process memory; all images and response storage are temporary."""
import gc
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from streamlit.testing.v1 import AppTest
from annotation_io import inspect_candidates
from annotation_store import Store
from review_store import ReviewStore
from runtime_setup import workspaces


class RuntimeSetupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(gc.collect)
        self.root = Path(self.temp.name)
        env = {'IMGQA_' + name.upper() + '_DB_PATH': str(self.root / (name + '.sqlite'))
               for name in ['blind', 'filtering', 'validation']}
        self.env = patch.dict(os.environ, env)
        self.env.start()
        self.addCleanup(self.env.stop)
        workspaces()[0].clear()
        self.addCleanup(workspaces()[0].clear)
        rows = []
        for i in range(2):
            path = f'image_{i:06}.jpg'
            Image.new('RGB', (20, 20)).save(self.root / path)
            rows.append(dict(image_path=path, places365_category='a/airfield', places365_category_index='0',
                             places365_image_path='a/airfield/' + path, privacy_label='private',
                             archetype='home', candidate_type=''))
        _, self.images = inspect_candidates(self.root, rows)
        self.app_file = str(Path(__file__).resolve().parents[1] / 'App.py')

    def start(self, scope):
        app = AppTest.from_file(self.app_file)
        if scope == 'blind':
            store, actor = Store(self.root / 'blind.sqlite'), 'A1'
            dataset = store.register_dataset('Test', self.root, self.images)
            app.session_state['_selected_dataset'] = dataset
            app.session_state['_image_root'] = str(self.root)
            app.session_state['_candidate_references'] = {dataset: {
                r['image_path']: dict(privacy_label='private', archetype='home') for r in self.images}}
            field = 'Annotator ID'
        else:
            store, actor = ReviewStore(scope), 'F1' if scope == 'filtering' else 'R1'
            dataset = store.register_dataset('Test', self.root, self.images)
            app.query_params['mode'], app.query_params['task'] = 'validation', scope
            app.session_state['_review_dataset'] = dataset
            app.session_state['_review_root'] = str(self.root)
            field = 'Filterer ID' if scope == 'filtering' else 'Reviewer ID'
        app.run(timeout=20)
        next(x for x in app.text_input if x.label == field).set_value(actor)
        next(x for x in app.button if x.label == 'Start / resume').click().run()
        self.assertFalse(app.exception)
        return app, store, dataset, actor

    def reconnect(self, app):
        fresh = AppTest.from_file(self.app_file)
        fresh.query_params.update(app.query_params)
        with patch('annotation_ui.inspect_candidates', side_effect=AssertionError('Reconnect must not rescan')), \
                patch('review_ui.inspect_candidates', side_effect=AssertionError('Reconnect must not rescan')):
            fresh.run(timeout=20)
        self.assertFalse(fresh.exception)
        return fresh

    def test_reconnect_all_modes_restores_identity_root_labels_and_saved_progress(self):
        for scope in ['blind', 'filtering', 'validation']:
            with self.subTest(scope=scope):
                app, store, dataset, actor = self.start(scope)
                first = store.images(dataset, actor)[0]
                if scope == 'blind':
                    app.radio(key='_privacy_input').set_value('not_private').run()
                else:
                    app.radio(key='_review_answer').set_value('keep')
                next(x for x in app.button if x.label == 'Next →').click().run()
                if scope == 'blind':
                    app.radio(key='_privacy_input').set_value('private').run()
                else:
                    app.radio(key='_review_answer').set_value('discard')
                fresh = self.reconnect(app)
                self.assertNotIn('Start / resume', [x.label for x in fresh.button])
                self.assertEqual(next(x.value for x in fresh.text_input if x.label == 'Dataset root directory'), str(self.root))
                self.assertEqual(fresh.session_state['_reviewer' if scope == 'blind' else '_review_actor'], actor)
                self.assertIsNone(fresh.radio(key='_privacy_input' if scope == 'blind' else '_review_answer').value)
                self.assertNotEqual(fresh.session_state['_current_path' if scope == 'blind' else '_review_current'], first['image_path'])
                self.assertIn('Archetype: Home', '\n'.join(x.value for x in fresh.markdown))
                self.assertIn('Export ' + actor + '.csv', [x.label for x in fresh.sidebar.get('download_button')])
                self.assertEqual(sum(bool(r.get('privacy_label') if scope == 'blind' else r['decision'])
                                     for r in store.images(dataset, actor)), 1)

    def test_new_workspace_does_not_inherit_another_reviewer(self):
        app, _, _, _ = self.start('validation')
        fresh = AppTest.from_file(self.app_file).run(timeout=20)
        self.assertFalse(fresh.exception)
        self.assertNotIn('_review_actor', fresh.session_state)
        self.assertNotIn('_selected_dataset', fresh.session_state)
        self.assertNotEqual(app.query_params['workspace'], fresh.query_params['workspace'])

    def test_new_process_memory_requires_setup_but_preserves_saved_responses(self):
        app, store, dataset, actor = self.start('validation')
        row = store.images(dataset, actor)[0]
        store.save(dataset, actor, row['image_path'], 'unsure', 0)
        workspaces()[0].clear()  # Simulate empty memory in a restarted Streamlit process.
        fresh = self.reconnect(app)
        self.assertNotIn('_review_dataset', fresh.session_state)
        self.assertEqual(next(x.value for x in fresh.text_input if x.label == 'Dataset root directory'), '')
        self.assertEqual(sum(r['decision'] == 'unsure' for r in store.images(dataset, actor)), 1)

    def test_changing_modes_explicitly_forgets_setup(self):
        app, _, _, _ = self.start('validation')
        app.radio(key='_interface_mode').set_value('blind').run()
        self.assertFalse(app.exception)
        self.assertNotIn('_review_dataset', app.session_state)
        fresh = self.reconnect(app)
        self.assertNotIn('_selected_dataset', fresh.session_state)
        self.assertFalse(workspaces()[0])

    def test_scope_change_does_not_restore_validation_as_filtering(self):
        app, _, _, _ = self.start('validation')
        app.query_params['task'] = 'filtering'
        fresh = self.reconnect(app)
        self.assertNotIn('_review_actor', fresh.session_state)
        self.assertNotIn('_review_dataset', fresh.session_state)


if __name__ == '__main__':
    unittest.main()
