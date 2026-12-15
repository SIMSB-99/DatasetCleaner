"""Demand-loaded Explorer checks; no real study images or databases."""
import unittest
from unittest.mock import patch

import annotation_explorer as explorer


class ExplorerLoadingTests(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(public_id=f'IMG-{i}', image_path=f'image_{i:06}.jpg', sha256=str(i),
                          privacy_label='private', archetype='home') for i in range(7900)]

    def test_initial_folder_view_reads_zero_images(self):
        with patch.object(explorer.st, 'session_state', {}), \
                patch.object(explorer, 'thumbnail') as thumbnail, \
                patch.object(explorer, 'explorer_component', return_value=None) as component:
            explorer.browse('unused', self.rows, 'test')
        thumbnail.assert_not_called()
        args = component.call_args.kwargs
        self.assertEqual(len(args['entries']), 7900)
        self.assertTrue(all(row['thumbnail'] == '' for row in args['entries']))
        self.assertEqual(args['thumbnails'], {})
        self.assertNotIn('image_path', args['entries'][0])

    def test_bounded_known_ids_only_and_duplicate_ids_are_not_reloaded(self):
        with patch.object(explorer, 'thumbnail', return_value='pixels') as thumbnail:
            result = explorer.thumbnail_batch('unused', self.rows, ['IMG-2', 'IMG-4', 'IMG-2'])
            self.assertEqual(result, {'IMG-2': 'pixels', 'IMG-4': 'pixels'})
            self.assertEqual(thumbnail.call_count, 2)
            for ids in [None, [], ['missing'], ['IMG-2'] * 33, [1]]:
                self.assertEqual(explorer.thumbnail_batch('unused', self.rows, ids), {})
            self.assertEqual(thumbnail.call_count, 2)

    def test_requested_batch_is_returned_once_without_scanning_the_inventory(self):
        state = {}
        with patch.object(explorer.st, 'session_state', state), \
                patch.object(explorer.st, 'rerun') as rerun, \
                patch.object(explorer, 'thumbnail', return_value='pixels') as thumbnail, \
                patch.object(explorer, 'explorer_component', return_value=None) as component:
            explorer.browse('unused', self.rows, 'test')
            inventory = component.call_args.kwargs['inventory']
            component.return_value = dict(action='thumbnails', inventory=inventory,
                                          request_id='request1', ids=['IMG-2', 'IMG-4'])
            explorer.browse('unused', self.rows, 'test')
            self.assertEqual(thumbnail.call_count, 2)
            rerun.assert_called_once()
            explorer.browse('unused', self.rows, 'test')
            self.assertEqual(component.call_args.kwargs['thumbnails'], {'IMG-2': 'pixels', 'IMG-4': 'pixels'})
            self.assertEqual(thumbnail.call_count, 2)
            component.return_value = dict(action='thumbnails', inventory='stale', request_id='request2', ids=['IMG-5'])
            explorer.browse('unused', self.rows, 'test')
            self.assertEqual(thumbnail.call_count, 2)

    def test_unreadable_thumbnail_does_not_block_other_images(self):
        with patch.object(explorer, 'thumbnail', side_effect=[ValueError('unavailable'), 'pixels']):
            self.assertEqual(explorer.thumbnail_batch('unused', self.rows, ['IMG-2', 'IMG-4']),
                             {'IMG-2': '', 'IMG-4': 'pixels'})


if __name__ == '__main__':
    unittest.main()
