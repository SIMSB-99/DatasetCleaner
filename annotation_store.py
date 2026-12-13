"""Blind storage. The original image_qa.sqlite is never opened or migrated."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import random
import sqlite3
import uuid

from annotation_io import IMAGE_COLUMNS, csv_text, normalize_pair, image_metadata, annotator_id as reviewer_id


class ConflictError(ValueError):
    pass


class Store:
    identity = staticmethod(reviewer_id)

    def __init__(self, path=None):
        default = Path(__file__).resolve().parent / '.local' / 'blind_annotations.sqlite'
        self.path = Path(path or os.environ.get('IMGQA_BLIND_DB_PATH') or default).expanduser().resolve()
        legacy = Path(__file__).resolve().parent / 'image_qa.sqlite'
        configured = os.environ.get('IMGQA_DB_PATH')
        if self.path == legacy or configured and self.path == Path(configured).expanduser().resolve():
            raise ValueError('Use a different database for blind annotation; the legacy database is protected.')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as conn:
            names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if names:
                columns = {r[1] for r in conn.execute('PRAGMA table_info(datasets)')}
                if 'decisions' in names or 'fingerprint' not in columns:
                    raise ValueError('This is not a blind annotation database. Choose a new file; no migration was performed.')
                if 'review_responses' in names and not getattr(self, 'review_mode', False):
                    raise ValueError('Reviewing data cannot be opened as blind annotation storage.')
            conn.executescript('''
                CREATE TABLE IF NOT EXISTS datasets (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, root_dir TEXT NOT NULL,
                    fingerprint TEXT NOT NULL UNIQUE);
                CREATE TABLE IF NOT EXISTS images (
                    dataset_id TEXT NOT NULL REFERENCES datasets(id), image_path TEXT NOT NULL,
                    image_name TEXT NOT NULL, sha256 TEXT NOT NULL, public_id TEXT NOT NULL UNIQUE,
                    position INTEGER NOT NULL, PRIMARY KEY(dataset_id,image_path), UNIQUE(dataset_id,position));
                CREATE TABLE IF NOT EXISTS responses (
                    dataset_id TEXT NOT NULL, reviewer_id TEXT NOT NULL, image_path TEXT NOT NULL,
                    privacy_label TEXT, archetype TEXT, revision INTEGER NOT NULL CHECK(revision>0),
                    PRIMARY KEY(dataset_id,reviewer_id,image_path),
                    FOREIGN KEY(dataset_id,image_path) REFERENCES images(dataset_id,image_path),
                    CHECK ((privacy_label IS NULL AND archetype IS NULL)
                      OR (privacy_label IS NOT NULL AND archetype IS NOT NULL AND (
                        (privacy_label='not_private' AND archetype='non_sensitive_locations')
                      OR (privacy_label='private' AND archetype IN ('home','modesty_undress',
                        'presence_of_confidential_information','rules_prohibiting_data_collection',
                        'risk_of_data_quantification','expectation_of_solitude','outdoor_public_location'))))));
                CREATE TABLE IF NOT EXISTS sessions (
                    dataset_id TEXT NOT NULL REFERENCES datasets(id), reviewer_id TEXT NOT NULL,
                    image_path TEXT NOT NULL, PRIMARY KEY(dataset_id,reviewer_id),
                    FOREIGN KEY(dataset_id,image_path) REFERENCES images(dataset_id,image_path));
                CREATE TABLE IF NOT EXISTS image_metadata (
                    dataset_id TEXT NOT NULL, image_path TEXT NOT NULL,
                    places365_category TEXT NOT NULL, places365_category_index TEXT NOT NULL,
                    places365_image_path TEXT NOT NULL, PRIMARY KEY(dataset_id,image_path),
                    FOREIGN KEY(dataset_id,image_path) REFERENCES images(dataset_id,image_path));
                PRAGMA user_version=2;
            ''')

    @contextmanager
    def connection(self, write=False):
        conn = sqlite3.connect(str(self.path), timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys=ON')
        try:
            if write:
                conn.execute('BEGIN IMMEDIATE')
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def dataset_fingerprint(self, candidates):
        canonical = sorted((r['image_path'], r['sha256']) for r in candidates)
        return hashlib.sha256(json.dumps(canonical, separators=(',', ':')).encode()).hexdigest()

    def can_extend(self, conn, dataset_id, candidates):
        return True

    def register_dataset(self, name, root, candidates, previous_id=None):
        if not str(name).strip() or not candidates:
            raise ValueError('Provide a dataset name and candidates.')
        fingerprint = self.dataset_fingerprint(candidates)
        with self.connection(write=True) as conn:
            existing = conn.execute('SELECT id FROM datasets WHERE fingerprint=?', (fingerprint,)).fetchone()
            if existing:
                self._save_metadata(conn, existing['id'], candidates)
                conn.execute('UPDATE datasets SET name=?,root_dir=? WHERE id=?', (name, str(root), existing['id']))
                return existing['id']
            incoming = {r['image_path']: r['sha256'] for r in candidates}
            parents = []
            for saved in conn.execute('SELECT id,root_dir FROM datasets'):
                if previous_id and saved['id'] != previous_id:
                    continue
                if not previous_id and Path(saved['root_dir']).resolve() != Path(root).resolve():
                    continue
                old = {r['image_path']: r['sha256'] for r in conn.execute(
                    'SELECT image_path,sha256 FROM images WHERE dataset_id=?', (saved['id'],))}
                if old and len(old) < len(incoming) and all(incoming.get(k) == v for k, v in old.items()):
                    if self.can_extend(conn, saved['id'], candidates):
                        parents.append((len(old), saved['id'], old))
            if parents:
                largest = max(p[0] for p in parents)
                matches = [p for p in parents if p[0] == largest]
                if len(matches) != 1:
                    raise ValueError('Multiple saved sets match this expansion. Load the intended original set first.')
                _, dataset_id, old = matches[0]
                position = conn.execute('SELECT max(position) FROM images WHERE dataset_id=?',
                                        (dataset_id,)).fetchone()[0] + 1
                for row in sorted(candidates, key=lambda r: r['image_path']):
                    if row['image_path'] not in old:
                        conn.execute('INSERT INTO images VALUES(?,?,?,?,?,?)',
                            (dataset_id, row['image_path'], row['image_name'], row['sha256'],
                             'IMG-' + uuid.uuid4().hex[:12].upper(), position))
                        position += 1
                self._save_metadata(conn, dataset_id, candidates)
                conn.execute('UPDATE datasets SET name=?,root_dir=?,fingerprint=? WHERE id=?',
                             (name, str(root), fingerprint, dataset_id))
                return dataset_id
            dataset_id = uuid.uuid4().hex
            conn.execute('INSERT INTO datasets VALUES(?,?,?,?)', (dataset_id, name, str(root), fingerprint))
            shuffled = sorted(candidates, key=lambda r: r['image_path'])
            random.Random(fingerprint).shuffle(shuffled)
            for position, row in enumerate(shuffled):
                conn.execute('INSERT INTO images VALUES(?,?,?,?,?,?)',
                             (dataset_id, row['image_path'], row['image_name'], row['sha256'],
                              'IMG-' + uuid.uuid4().hex[:12].upper(), position))
            self._save_metadata(conn, dataset_id, candidates)
        return dataset_id

    @staticmethod
    def _save_metadata(conn, dataset_id, candidates):
        for row in candidates:
            meta = image_metadata(row)
            values = tuple(meta[column] for column in IMAGE_COLUMNS[1:])
            old = conn.execute('SELECT places365_category,places365_category_index,places365_image_path '
                               'FROM image_metadata WHERE dataset_id=? AND image_path=?',
                               (dataset_id, meta['image_path'])).fetchone()
            if old and tuple(old) != values:
                raise ValueError('Source metadata conflicts with the saved image mapping.')
            conn.execute('INSERT OR IGNORE INTO image_metadata VALUES(?,?,?,?,?)',
                         (dataset_id, meta['image_path']) + values)

    def datasets(self):
        with self.connection() as conn:
            return [dict(r) for r in conn.execute('''SELECT d.*,count(i.image_path) AS total
                FROM datasets d JOIN images i ON i.dataset_id=d.id GROUP BY d.id ORDER BY d.name,d.id''')]

    def images(self, dataset_id, reviewer):
        reviewer = self.identity(reviewer)
        with self.connection() as conn:
            return [dict(r) for r in conn.execute('''SELECT i.*,m.places365_category,m.places365_category_index,
                m.places365_image_path,r.privacy_label,r.archetype,
                coalesce(r.revision,0) AS revision FROM images i LEFT JOIN responses r
                ON r.dataset_id=i.dataset_id AND r.image_path=i.image_path AND r.reviewer_id=?
                LEFT JOIN image_metadata m ON m.dataset_id=i.dataset_id AND m.image_path=i.image_path
                WHERE i.dataset_id=? ORDER BY i.position''', (reviewer, dataset_id))]

    def save(self, dataset_id, reviewer, path, privacy, archetype, expected_revision):
        reviewer = self.identity(reviewer)
        p, a = (None, None) if privacy is None and archetype is None else normalize_pair(privacy, archetype)
        with self.connection(write=True) as conn:
            current = conn.execute('SELECT revision FROM responses WHERE dataset_id=? AND reviewer_id=? AND image_path=?',
                                   (dataset_id, reviewer, path)).fetchone()
            revision = current['revision'] if current else 0
            if revision != expected_revision:
                raise ConflictError('This response changed in another tab. Reload saved responses before editing again.')
            revision += 1
            conn.execute('''INSERT INTO responses VALUES(?,?,?,?,?,?)
                ON CONFLICT(dataset_id,reviewer_id,image_path) DO UPDATE SET privacy_label=excluded.privacy_label,
                archetype=excluded.archetype,revision=excluded.revision''', (dataset_id, reviewer, path, p, a, revision))
        return revision

    def position(self, dataset_id, reviewer, path=None):
        reviewer = self.identity(reviewer)
        with self.connection(write=path is not None) as conn:
            if path is not None:
                conn.execute('''INSERT INTO sessions VALUES(?,?,?) ON CONFLICT(dataset_id,reviewer_id)
                    DO UPDATE SET image_path=excluded.image_path''', (dataset_id, reviewer, path))
                return path
            row = conn.execute('SELECT image_path FROM sessions WHERE dataset_id=? AND reviewer_id=?',
                               (dataset_id, reviewer)).fetchone()
            return row['image_path'] if row else None

    def export(self, dataset_id, reviewer):
        reviewer = self.identity(reviewer)
        rows = self.images(dataset_id, reviewer)
        if any(any(row[column] is None for column in IMAGE_COLUMNS) for row in rows):
            raise ValueError('Load the updated Candidate_Metadata.csv to attach image metadata before exporting.')
        return csv_text([dict(image_metadata(row), annotator_id=reviewer,
                              predicted_privacy_label=row['privacy_label'] or '', predicted_archetype=row['archetype'] or '')
                         for row in rows])

    def restore(self, dataset_id, reviewer, responses, overwrite=False):
        reviewer = self.identity(reviewer)
        allowed = {r['image_path']: r for r in self.images(dataset_id, reviewer)}
        validated, seen = [], set()
        for row in responses:
            path = row['image_path']
            if path not in allowed or path in seen:
                raise ValueError('Response membership is invalid or duplicated.')
            seen.add(path)
            if image_metadata(row) != image_metadata(allowed[path]):
                raise ValueError('Response source metadata does not match the candidate image.')
            p, a = normalize_pair(row['privacy_label'], row['archetype'], allow_blank=True)
            if p:
                validated.append((path, p, a))
        with self.connection(write=True) as conn:
            existing = {r['image_path']: dict(r) for r in conn.execute(
                'SELECT * FROM responses WHERE dataset_id=? AND reviewer_id=?', (dataset_id, reviewer))}
            conflicts = sum(1 for path, p, a in validated if path in existing
                            and existing[path]['privacy_label'] is not None
                            and (existing[path]['privacy_label'], existing[path]['archetype']) != (p, a))
            if conflicts and not overwrite:
                raise ConflictError('{} saved responses differ. No data imported. Explicitly enable overwrite to restore.'.format(conflicts))
            imported, unchanged = 0, 0
            for path, p, a in validated:
                old = existing.get(path)
                if old and (old['privacy_label'], old['archetype']) == (p, a):
                    unchanged += 1
                    continue
                conn.execute('''INSERT INTO responses VALUES(?,?,?,?,?,?) ON CONFLICT(dataset_id,reviewer_id,image_path)
                    DO UPDATE SET privacy_label=excluded.privacy_label,archetype=excluded.archetype,revision=excluded.revision''',
                             (dataset_id, reviewer, path, p, a, old['revision'] + 1 if old else 1))
                imported += 1
        return {'imported': imported, 'unchanged': unchanged, 'conflicts': conflicts}
