"""CSV adapters for the shared filtering/label-validation interface."""
import re

from annotation_io import IMAGE_COLUMNS, csv_text, image_metadata, normalize_pair, read_csv

REFERENCE_COLUMNS = ['privacy_label', 'archetype', 'candidate_type']
REVIEW_COLUMNS = ['reviewer_id'] + IMAGE_COLUMNS + REFERENCE_COLUMNS + ['decision']
FILTER_COLUMNS = ['filterer_id'] + IMAGE_COLUMNS + REFERENCE_COLUMNS + ['decision']
DECISIONS = ['keep', 'unsure', 'discard']


def reviewer_id(value, workflow='validation'):
    value = str(value or '').strip().upper()
    pattern = r'F[0-9]+' if workflow == 'filtering' else r'R[0-9]+'
    if not re.fullmatch(pattern, value):
        raise ValueError('Enter the assigned filterer ID, for example F1.' if workflow == 'filtering'
                         else 'Enter the assigned reviewer ID, for example R1.')
    return value


def decision(value):
    value = str(value or '').strip().lower()
    if value not in ['', *DECISIONS]:
        raise ValueError('Decisions must be Keep, Unsure, Discard or blank.')
    return value


def review_rows(data, workflow, encoding='auto'):
    if workflow not in {'filtering', 'validation'}:
        raise ValueError('Choose filtering or label validation.')
    fields, rows = read_csv(data, encoding)
    identity_column = 'filterer_id' if workflow == 'filtering' else 'reviewer_id'
    allowed = set(IMAGE_COLUMNS + REFERENCE_COLUMNS + [identity_column, 'decision', 'image_name'])
    if not set(IMAGE_COLUMNS).issubset(fields) or set(fields) - allowed:
        raise ValueError('Use canonical image metadata, optional proposed labels, the task identity and decision.')
    if ('privacy_label' in fields) != ('archetype' in fields):
        raise ValueError('Proposed privacy label and archetype must be supplied together.')
    if workflow == 'validation' and not {'privacy_label', 'archetype'}.issubset(fields):
        raise ValueError('Label validation requires proposed privacy_label and archetype.')
    selected, identities, seen = [], set(), set()
    category_indices, index_categories = {}, {}
    for row in rows:
        meta = image_metadata(row)
        path = meta['image_path']
        if path.casefold() in seen:
            raise ValueError('Duplicate or case-ambiguous image_path.')
        seen.add(path.casefold())
        if row.get('image_name', path).strip() != path:
            raise ValueError('image_name must match the flat image_path when supplied.')
        category, index = meta['places365_category'], meta['places365_category_index']
        if category_indices.get(category, index) != index or index_categories.get(index, category) != category:
            raise ValueError('Places365 categories and indices conflict.')
        category_indices[category], index_categories[index] = index, category
        privacy, archetype = normalize_pair(row.get('privacy_label'), row.get('archetype'),
                                           allow_blank=workflow == 'filtering')
        kind = row.get('candidate_type', '').strip().lower()
        if kind not in {'', 'clear', 'challenging'} or kind and archetype != 'non_sensitive_locations':
            raise ValueError('candidate_type is clear/challenging only for non-sensitive proposed labels.')
        actor = row.get(identity_column, '').strip()
        if actor:
            actor = reviewer_id(actor, workflow)
            identities.add(actor)
        answer = decision(row.get('decision'))
        if answer and not actor:
            raise ValueError('Saved decisions require their task identity.')
        selected.append(dict(meta, privacy_label=privacy, archetype=archetype,
                             candidate_type=kind, decision=answer, **{identity_column: actor}))
    if len(identities) > 1:
        raise ValueError('Load one reviewer response file at a time.')
    return selected, next(iter(identities), '')


def export_rows(rows, actor, workflow='validation'):
    actor = reviewer_id(actor, workflow)
    identity_column = 'filterer_id' if workflow == 'filtering' else 'reviewer_id'
    exported = []
    for row in rows:
        answer = row.get('decision') or ''
        if workflow == 'filtering' and answer == 'unsure':
            answer = 'keep'
        exported.append(dict(image_metadata(row), **{identity_column: actor},
                             **{key: row.get(key) or '' for key in REFERENCE_COLUMNS}, decision=answer))
    return csv_text(exported, FILTER_COLUMNS if workflow == 'filtering' else REVIEW_COLUMNS)
