"""Synthetic tests only. Run: python -B -m unittest discover -s tests -v"""
import csv
from contextlib import closing
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image, PngImagePlugin
from annotation_io import (COLUMNS, IMAGE_COLUMNS, CONTROL, PRIVATE, candidate_rows,
                           csv_text, inspect_candidates, normalize_pair, read_csv,
                           relative_path, response_rows, annotator_id, resolve_image)
from annotation_store import Store, ConflictError
from annotation_images import image_bytes


def input_csv(rows):
    fields = list(rows[0])
    return csv_text(rows, fields).encode('utf-8')


def image_row(name):
    return {'image_path': name, 'places365_category': 'a/airfield',
            'places365_category_index': '0', 'places365_image_path': 'a/airfield/' + name}


class AdapterTests(unittest.TestCase):
    def test_candidate_schema_and_blank_answers(self):
        rows, summary = candidate_rows(input_csv([image_row('image_000001.jpg')]))
        self.assertEqual(summary['candidate_count'], 1)
        self.assertEqual(set(rows[0]), set(IMAGE_COLUMNS))
        self.assertNotIn('privacy_label', rows[0])
        for extra in ['decision', 'reviewer_id', 'image_name']:
            with self.assertRaises(ValueError):
                candidate_rows(input_csv([dict(image_row('image_000001.jpg'), **{extra: 'x'})]))

    def test_invalid_metadata_and_duplicate_image_keys(self):
        for changes in [{'image_path': '../x.jpg'}, {'places365_category_index': '365'},
                        {'places365_image_path': 'b/bedroom/source.jpg'}]:
            with self.assertRaises(ValueError):
                candidate_rows(input_csv([dict(image_row('image_000001.jpg'), **changes)]))
        with self.assertRaises(ValueError):
            candidate_rows(input_csv([image_row('a.jpg'), image_row('A.jpg')]))

    def test_paths_and_annotator_identity(self):
        self.assertEqual(annotator_id(' a1 '), 'A1')
        self.assertEqual(annotator_id('A01'), 'A01')
        for value in ['R1', 'A', '../A1', 'A1.csv', '']:
            with self.assertRaises(ValueError):
                annotator_id(value)
        for path in ['../x.jpg', '/x.jpg', 'a/../x.jpg', 'a//x.jpg', 'C:/x.jpg']:
            with self.assertRaises(ValueError):
                relative_path(path)






    def test_pair_consistency_and_aliases(self):
        self.assertEqual(normalize_pair('Non-private', 'Non-sensitive Locations'), ('not_private', CONTROL))
        self.assertEqual(normalize_pair('Private', 'Modesty/Undress'), ('private', 'modesty_undress'))
        for archetype in PRIVATE:
            self.assertEqual(normalize_pair('Private', archetype), ('private', archetype))
        for pair in [('private', CONTROL), ('not_private', 'home'), ('private', ''), ('', 'home')]:
            with self.assertRaises(ValueError):
                normalize_pair(*pair)
        self.assertEqual(normalize_pair('', '', allow_blank=True), ('', ''))


    def test_csv_encoding_and_malformed_rows(self):
        data = 'image_path,description\nimage.jpg,caf\xe9\n'.encode('cp1252')
        self.assertEqual(len(read_csv(data)[1]), 1)
        with self.assertRaises(ValueError):
            read_csv(data, 'utf-8-sig')
        self.assertEqual(len(read_csv(data, 'cp1252')[1]), 1)
        for malformed in ['image_path,image_path\na,b\n', 'image_path,name\na,b,c\n', 'image_path,name\na\n']:
            with self.assertRaises(ValueError):
                read_csv(malformed)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        for i in range(2):
            Image.new('RGB', (32, 20), (i * 100, 30, 80)).save(self.root / f'image_{i+1:06}.png')
        self.candidates, _ = candidate_rows(input_csv([image_row(f'image_{i+1:06}.png') for i in range(2)]))
        root, inspected = inspect_candidates(self.root, self.candidates)
        self.database = self.root / 'blind.sqlite'
        self.store = Store(self.database)
        self.dataset = self.store.register_dataset('Synthetic candidates', root, inspected)

    def tearDown(self):
        self.temp.cleanup()

    def test_additive_source_metadata_keeps_progress_and_image_ids(self):
        old_rows = self.store.images(self.dataset, 'A4')
        self.store.save(self.dataset, 'A4', old_rows[0]['image_path'], 'private', 'home', 0)
        with self.store.connection(write=True) as conn:
            conn.execute('DELETE FROM image_metadata WHERE dataset_id=?', (self.dataset,))
        with self.assertRaises(ValueError):
            self.store.export(self.dataset, 'A4')
        root, inspected = inspect_candidates(self.root, self.candidates)
        self.assertEqual(self.store.register_dataset('Reloaded', root, inspected), self.dataset)
        after = self.store.images(self.dataset, 'A4')
        self.assertEqual([r['public_id'] for r in old_rows], [r['public_id'] for r in after])
        self.assertEqual(after[0]['privacy_label'], 'private')
        self.assertEqual(after[0]['revision'], 1)
        self.assertEqual(len(read_csv(self.store.export(self.dataset, 'A4'))[1]), 2)

    def test_source_mapping_conflicts_cannot_change_saved_set(self):
        root, inspected = inspect_candidates(self.root, self.candidates)
        bad = [dict(r, places365_image_path='a/airfield/different.jpg') for r in inspected]
        before = self.store.datasets()
        with self.assertRaises(ValueError):
            self.store.register_dataset('Wrong mapping', root, bad)
        self.assertEqual(before, self.store.datasets())

    def test_ingestion_does_not_initialize_responses(self):
        rows = self.store.images(self.dataset, 'A01')
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r['privacy_label'] is None and r['revision'] == 0 for r in rows))
        self.assertTrue(all(r['public_id'].startswith('IMG-') and 'collection' not in r['public_id'] for r in rows))

    def test_reviewer_separation_and_duplicate_names(self):
        rows = self.store.images(self.dataset, 'A01')
        self.store.save(self.dataset, 'A01', rows[0]['image_path'], 'private', 'home', 0)
        self.assertEqual(sum(bool(r['privacy_label']) for r in self.store.images(self.dataset, 'A01')), 1)
        self.assertEqual(sum(bool(r['privacy_label']) for r in self.store.images(self.dataset, 'A02')), 0)
        self.assertEqual(len({r['image_name'] for r in rows}), 2)
        self.assertEqual(len({r['image_path'] for r in rows}), 2)

    def test_restart_resume_and_reingestion(self):
        row = self.store.images(self.dataset, 'A01')[0]
        self.store.save(self.dataset, 'A01', row['image_path'], 'not_private', CONTROL, 0)
        self.store.position(self.dataset, 'A01', row['image_path'])
        reopened = Store(self.database)
        self.assertEqual(reopened.position(self.dataset, 'A01'), row['image_path'])
        self.assertEqual(reopened.images(self.dataset, 'A01')[0]['archetype'], CONTROL)
        root, inspected = inspect_candidates(self.root, list(reversed(self.candidates)))
        self.assertEqual(reopened.register_dataset('Renamed', root, inspected), self.dataset)
        self.assertEqual(reopened.images(self.dataset, 'A01')[0]['revision'], 1)

    def test_rx_ax_and_zero_padded_ids_remain_separate_and_exportable(self):
        path = self.store.images(self.dataset, 'A10')[0]['image_path']
        for identity, archetype in [('A10', 'home'), ('A1', 'modesty_undress'), ('A01', 'expectation_of_solitude')]:
            self.store.save(self.dataset, identity, path, 'private', archetype, 0)
            fields, rows = read_csv(self.store.export(self.dataset, identity))
            self.assertEqual(fields, COLUMNS)
            self.assertEqual({r['annotator_id'] for r in rows}, {identity})
            self.assertEqual(self.store.images(self.dataset, identity)[0]['archetype'], archetype)
            restored = response_rows(self.store.export(self.dataset, identity), identity,
                                     [r['image_path'] for r in self.store.images(self.dataset, identity)])
            self.assertEqual(self.store.restore(self.dataset, identity, restored)['unchanged'], 1)
        with self.assertRaises(ValueError):
            response_rows(self.store.export(self.dataset, 'A10'), 'A1',
                          [r['image_path'] for r in self.store.images(self.dataset, 'A1')])

    def test_membership_and_content_changes_do_not_reuse_progress(self):
        root, inspected = inspect_candidates(self.root, self.candidates[:1])
        other = self.store.register_dataset('Other membership', root, inspected)
        self.assertNotEqual(other, self.dataset)
        Image.new('RGB', (32, 20), 'red').save(self.root / 'image_000001.png')
        root, inspected = inspect_candidates(self.root, self.candidates)
        self.assertNotEqual(self.store.register_dataset('Changed image content', root, inspected), self.dataset)

    def test_edit_clear_and_stale_tab_protection(self):
        row = self.store.images(self.dataset, 'A01')[0]
        path = row['image_path']
        self.assertEqual(self.store.save(self.dataset, 'A01', path, 'private', 'home', 0), 1)
        with self.assertRaises(ConflictError):
            self.store.save(self.dataset, 'A01', path, 'not_private', CONTROL, 0)
        self.assertEqual(self.store.save(self.dataset, 'A01', path, None, None, 1), 2)
        self.assertIsNone(self.store.images(self.dataset, 'A01')[0]['privacy_label'])
        with self.assertRaises(ConflictError):
            self.store.save(self.dataset, 'A01', path, 'private', 'home', 0)

    def test_database_constraints_block_inconsistent_and_missing_pairs(self):
        path = self.store.images(self.dataset, 'A01')[0]['image_path']
        for privacy, archetype in [('private', None), (None, 'home'), ('not_private', 'home')]:
            with self.assertRaises(sqlite3.IntegrityError), self.store.connection(write=True) as conn:
                conn.execute('INSERT INTO responses VALUES(?,?,?,?,?,?)', (self.dataset, 'A01', path, privacy, archetype, 1))
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.save(self.dataset, 'A01', 'not-a-member.png', 'private', 'home', 0)

    def test_single_export_and_restore_round_trip(self):
        rows = self.store.images(self.dataset, 'A01')
        self.store.save(self.dataset, 'A01', rows[0]['image_path'], 'not_private', CONTROL, 0)
        before = self.store.images(self.dataset, 'A01')
        exported = self.store.export(self.dataset, 'A01')
        fields, records = read_csv(exported)
        self.assertEqual(fields, COLUMNS)
        self.assertEqual(len(records), 2)
        self.assertEqual(before, self.store.images(self.dataset, 'A01'))
        self.assertNotIn(str(self.root), exported)
        restored = response_rows(exported, 'A01', [r['image_path'] for r in rows])
        fresh = Store(self.root / 'fresh.sqlite')
        root, inspected = inspect_candidates(self.root, self.candidates)
        dataset = fresh.register_dataset('Fresh', root, inspected)
        self.assertEqual(fresh.restore(dataset, 'A01', restored)['imported'], 1)
        self.assertEqual(sum(bool(r['privacy_label']) for r in fresh.images(dataset, 'A01')), 1)

    def test_restore_conflicts_are_atomic_and_blank_does_not_clear(self):
        rows = self.store.images(self.dataset, 'A01')
        path = rows[0]['image_path']
        self.store.save(self.dataset, 'A01', path, 'private', 'home', 0)
        responses = [dict({key: r[key] for key in IMAGE_COLUMNS}, privacy_label='not_private', archetype=CONTROL) for r in rows]
        with self.assertRaises(ConflictError):
            self.store.restore(self.dataset, 'A01', responses)
        self.assertEqual(sum(bool(r['privacy_label']) for r in self.store.images(self.dataset, 'A01')), 1)
        self.store.restore(self.dataset, 'A01', responses, overwrite=True)
        self.store.restore(self.dataset, 'A01', [dict({key: rows[0][key] for key in IMAGE_COLUMNS}, privacy_label='', archetype='')])
        self.assertEqual(self.store.images(self.dataset, 'A01')[0]['privacy_label'], 'not_private')

    def test_restore_identity_membership_and_duplicates(self):
        exported = self.store.export(self.dataset, 'A01')
        allowed = [r['image_path'] for r in self.store.images(self.dataset, 'A01')]
        with self.assertRaises(ValueError):
            response_rows(exported, 'A02', allowed)
        with self.assertRaises(ValueError):
            response_rows(exported, 'A01', allowed[:1])
        _, records = read_csv(exported)
        with self.assertRaises(ValueError):
            response_rows(csv_text(records + records[:1]), 'A01', allowed)

    def test_existing_legacy_database_is_not_modified(self):
        legacy = self.root / 'legacy.sqlite'
        with closing(sqlite3.connect(legacy)) as conn:
            conn.execute('CREATE TABLE decisions(image_id INTEGER PRIMARY KEY)')
            conn.commit()
        before = hashlib.sha256(legacy.read_bytes()).digest()
        with self.assertRaises(ValueError):
            Store(legacy)
        self.assertEqual(hashlib.sha256(legacy.read_bytes()).digest(), before)
        with patch.dict(os.environ, {'IMGQA_DB_PATH': str(legacy)}), self.assertRaises(ValueError):
            Store(legacy)

    def test_image_pixels_are_neutralized_and_source_is_untouched(self):
        path = self.root / 'image_000001.png'
        info = PngImagePlugin.PngInfo()
        info.add_text('Comment', 'secret source category and historical label')
        Image.new('RGB', (41, 29), 'blue').save(path, pnginfo=info)
        source = path.read_bytes()
        row = {'image_path': 'image_000001.png', 'sha256': hashlib.sha256(source).hexdigest()}
        displayed = image_bytes(self.root, row)
        self.assertNotIn(b'secret', displayed)
        with Image.open(io.BytesIO(displayed)) as rendered:
            self.assertEqual(rendered.size, (41, 29))
            self.assertEqual(rendered.getpixel((0, 0)), (0, 0, 255))
            self.assertEqual(rendered.info, {})
        self.assertEqual(path.read_bytes(), source)
        row['sha256'] = '0' * 64
        with self.assertRaises(ValueError):
            image_bytes(self.root, row)


if __name__ == '__main__':
    unittest.main()
