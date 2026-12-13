"""Separate local stores for initial filtering and proposed-label validation."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3

from annotation_io import image_metadata, normalize_pair
from annotation_store import Store, ConflictError
from review_io import reviewer_id, decision, export_rows


class ReviewStore(Store):
    review_mode = True
    def identity(self, value):
        return reviewer_id(value, self.workflow)

    def __init__(self, workflow, path=None):
        if workflow not in {'filtering', 'validation'}:
            raise ValueError('Unknown reviewing workflow.')
        self.workflow = workflow
        base = Path(__file__).resolve().parent / '.local'
        path = Path(path or os.environ.get('IMGQA_' + workflow.upper() + '_DB_PATH')
                    or base / (workflow + '.sqlite')).expanduser().resolve()
        blind = Path(os.environ.get('IMGQA_BLIND_DB_PATH') or base / 'blind_annotations.sqlite').resolve()
        if path == blind:
            raise ValueError('Reviewing and blind annotations require separate database files.')
        if path.is_file():
            with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as conn:
                names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if names and 'review_workflow' not in names:
                    raise ValueError('Choose a separate reviewing database; existing annotation/legacy data is protected.')
                if 'review_workflow' in names and conn.execute('SELECT name FROM review_workflow').fetchone()[0] != workflow:
                    raise ValueError('Filtering and label validation require separate database files.')
        super().__init__(path)
        with self.connection(write=True) as conn:
            conn.executescript('''
                CREATE TABLE IF NOT EXISTS review_workflow(name TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS review_metadata(
                    dataset_id TEXT NOT NULL, image_path TEXT NOT NULL,
                    privacy_label TEXT NOT NULL, archetype TEXT NOT NULL, candidate_type TEXT NOT NULL,
                    PRIMARY KEY(dataset_id,image_path),
                    FOREIGN KEY(dataset_id,image_path) REFERENCES images(dataset_id,image_path));
                CREATE TABLE IF NOT EXISTS review_responses(
                    dataset_id TEXT NOT NULL, reviewer_id TEXT NOT NULL, image_path TEXT NOT NULL,
                    decision TEXT CHECK(decision IN ('keep','unsure','discard') OR decision IS NULL),
                    confirmed INTEGER NOT NULL CHECK(confirmed IN (0,1)), revision INTEGER NOT NULL,
                    PRIMARY KEY(dataset_id,reviewer_id,image_path),
                    FOREIGN KEY(dataset_id,image_path) REFERENCES images(dataset_id,image_path));
            ''')
            conn.execute('INSERT OR IGNORE INTO review_workflow VALUES(?)', (workflow,))

    def dataset_fingerprint(self, candidates):
        canonical = [(r['image_path'], r['sha256']) +
                     ((r['privacy_label'], r['archetype']) if self.workflow == 'validation' else ())
                     for r in candidates]
        return hashlib.sha256(json.dumps([self.workflow, sorted(canonical)], separators=(',', ':')).encode()).hexdigest()

    def can_extend(self, conn, dataset_id, candidates):
        if self.workflow == 'filtering':
            return True
        references = {r['image_path']: (r['privacy_label'], r['archetype']) for r in candidates}
        return all(references.get(r['image_path']) == (r['privacy_label'], r['archetype'])
                   for r in conn.execute('SELECT * FROM review_metadata WHERE dataset_id=?', (dataset_id,)))

    def register_dataset(self, name, root, candidates, previous_id=None):
        # A changed proposed label creates a new task identity. Carry only answers
        # whose actual image, source metadata and proposed labels remain unchanged.
        with self.connection() as conn:
            exact = conn.execute('SELECT id FROM datasets WHERE fingerprint=?',
                                 (self.dataset_fingerprint(candidates),)).fetchone()
        if exact:
            return super().register_dataset(name, root, candidates, previous_id)
        incoming = {r['image_path']: r['sha256'] for r in candidates}
        with self.connection() as conn:
            saved = [dict(r) for r in conn.execute('SELECT id,root_dir FROM datasets')]
            possible = []
            for item in saved:
                if previous_id and item['id'] != previous_id:
                    continue
                if not previous_id and Path(item['root_dir']).resolve() != Path(root).resolve():
                    continue
                old = {r['image_path']: r['sha256'] for r in conn.execute(
                    'SELECT image_path,sha256 FROM images WHERE dataset_id=?', (item['id'],))}
                if old and all(incoming.get(k) == v for k, v in old.items()):
                    possible.append((len(old), item['id']))
        baseline = None
        if possible:
            largest = max(n for n, _ in possible)
            matches = [key for n, key in possible if n == largest]
            if len(matches) > 1:
                raise ValueError('Multiple prior reviewing sets match. Load the intended original set first.')
            baseline = matches[0]
        selected = super().register_dataset(name, root, candidates, previous_id)
        if baseline and selected != baseline and selected not in {r['id'] for r in saved}:
            with self.connection(write=True) as conn:
                conn.execute('''INSERT INTO review_responses
                    SELECT ?,r.reviewer_id,r.image_path,r.decision,r.confirmed,r.revision
                    FROM review_responses r JOIN images old USING(dataset_id,image_path)
                    JOIN images new ON new.dataset_id=? AND new.image_path=old.image_path AND new.sha256=old.sha256
                    JOIN image_metadata om ON om.dataset_id=old.dataset_id AND om.image_path=old.image_path
                    JOIN image_metadata nm ON nm.dataset_id=new.dataset_id AND nm.image_path=new.image_path
                    JOIN review_metadata op ON op.dataset_id=old.dataset_id AND op.image_path=old.image_path
                    JOIN review_metadata np ON np.dataset_id=new.dataset_id AND np.image_path=new.image_path
                    WHERE r.dataset_id=? AND om.places365_category=nm.places365_category
                    AND om.places365_category_index=nm.places365_category_index
                    AND om.places365_image_path=nm.places365_image_path
                    AND (?='filtering' OR (op.privacy_label=np.privacy_label AND op.archetype=np.archetype))''',
                    (selected, selected, baseline, self.workflow))
        return selected

    def _save_metadata(self, conn, dataset_id, candidates):
        Store._save_metadata(conn, dataset_id, candidates)
        for row in candidates:
            privacy, archetype = normalize_pair(row['privacy_label'], row['archetype'],
                                               allow_blank=self.workflow == 'filtering')
            conn.execute('''INSERT INTO review_metadata VALUES(?,?,?,?,?)
                ON CONFLICT(dataset_id,image_path) DO UPDATE SET privacy_label=excluded.privacy_label,
                archetype=excluded.archetype,candidate_type=excluded.candidate_type''',
                (dataset_id, row['image_path'], privacy, archetype, row.get('candidate_type', '')))

    def images(self, dataset_id, reviewer):
        reviewer = self.identity(reviewer)
        with self.connection() as conn:
            return [dict(row) for row in conn.execute('''SELECT i.*,m.places365_category,
                m.places365_category_index,m.places365_image_path,p.privacy_label,p.archetype,p.candidate_type,
                r.decision,coalesce(r.confirmed,0) AS confirmed,coalesce(r.revision,0) AS revision
                FROM images i JOIN image_metadata m USING(dataset_id,image_path)
                JOIN review_metadata p USING(dataset_id,image_path)
                LEFT JOIN review_responses r ON r.dataset_id=i.dataset_id AND r.image_path=i.image_path
                AND r.reviewer_id=? WHERE i.dataset_id=? ORDER BY i.position''', (reviewer, dataset_id))]

    def save(self, dataset_id, reviewer, path, answer, expected_revision, confirmed=True):
        reviewer, answer = self.identity(reviewer), decision(answer)
        with self.connection(write=True) as conn:
            old = conn.execute('SELECT revision FROM review_responses WHERE dataset_id=? AND reviewer_id=? AND image_path=?',
                               (dataset_id, reviewer, path)).fetchone()
            revision = old['revision'] if old else 0
            if revision != expected_revision:
                raise ConflictError('This decision changed in another tab. Reload it before editing.')
            conn.execute('''INSERT INTO review_responses VALUES(?,?,?,?,?,?)
                ON CONFLICT(dataset_id,reviewer_id,image_path) DO UPDATE SET decision=excluded.decision,
                confirmed=excluded.confirmed,revision=excluded.revision''',
                (dataset_id, reviewer, path, answer or None, int(bool(answer) and confirmed), revision + 1))
        return revision + 1

    def restore_decisions(self, dataset_id, reviewer, rows, confirmed=True):
        """Import missing decisions atomically. Saved local work takes precedence."""
        reviewer = self.identity(reviewer)
        allowed = {r['image_path']: r for r in self.images(dataset_id, reviewer)}
        prepared, seen = [], set()
        for row in rows:
            path = row['image_path']
            if path in seen or path not in allowed or image_metadata(row) != image_metadata(allowed[path]):
                raise ValueError('Imported decisions do not match the loaded images.')
            seen.add(path)
            identity_column = 'filterer_id' if self.workflow == 'filtering' else 'reviewer_id'
            if row.get(identity_column) and self.identity(row[identity_column]) != reviewer:
                raise ValueError('Response reviewer ID does not match the active reviewer.')
            if self.workflow == 'validation' and any(row[k] != allowed[path][k] for k in ['privacy_label', 'archetype']):
                raise ValueError('Imported decisions refer to different proposed labels.')
            prepared.append((path, decision(row.get('decision'))))
        imported = conflicts = 0
        with self.connection(write=True) as conn:
            for path, answer in prepared:
                if not answer:
                    continue
                old = conn.execute('SELECT * FROM review_responses WHERE dataset_id=? AND reviewer_id=? AND image_path=?',
                                   (dataset_id, reviewer, path)).fetchone()
                if old:
                    conflicts += bool(old['decision'] and old['decision'] != answer)
                    continue
                conn.execute('INSERT INTO review_responses VALUES(?,?,?,?,?,1)',
                             (dataset_id, reviewer, path, answer, int(confirmed)))
                imported += 1
        return {'imported': imported, 'conflicts': conflicts}

    def export(self, dataset_id, reviewer):
        rows = self.images(dataset_id, reviewer)
        # Model suggestions must not become completed human decisions by export/import.
        return export_rows([dict(row, decision=row['decision'] if row['confirmed'] else '') for row in rows], reviewer, self.workflow)
