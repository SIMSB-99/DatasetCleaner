"""Canonical candidate and annotation CSVs. Importing never writes data."""
import csv
import hashlib
import io
import re
from pathlib import Path, PureWindowsPath

IMAGE_COLUMNS = ['image_path', 'places365_category', 'places365_category_index', 'places365_image_path']
COLUMNS = ['annotator_id'] + IMAGE_COLUMNS + ['predicted_privacy_label', 'predicted_archetype']
PRIVATE = {
    'home': 'Home', 'modesty_undress': 'Modesty/Undress',
    'presence_of_confidential_information': 'Presence of Confidential Information',
    'rules_prohibiting_data_collection': 'Rules Prohibiting Data Collection',
    'risk_of_data_quantification': 'Risk of Data Quantification',
    'expectation_of_solitude': 'Expectation of Solitude',
    'outdoor_public_location': 'Outdoor Public Location',
}
CONTROL = 'non_sensitive_locations'
CATEGORIES = dict(PRIVATE, **{CONTROL: 'Non-sensitive Locations'})
ALIASES = {
    'modesty': 'modesty_undress', 'nudity': 'modesty_undress', 'modesty_nudity': 'modesty_undress',
    'home_environments': 'home', 'home_environment': 'home', 'homes': 'home',
    'rules': 'rules_prohibiting_data_collection', 'rules_prohibiting_recording': 'rules_prohibiting_data_collection',
    'solitude': 'expectation_of_solitude', 'confidential_information': 'presence_of_confidential_information',
    'confidential_info': 'presence_of_confidential_information', 'data_quantification': 'risk_of_data_quantification',
    'outdoor_public_locations': 'outdoor_public_location', 'public_outdoor_location': 'outdoor_public_location',
    'non_sensitive': CONTROL, 'non_sensitive_location': CONTROL, 'not_sensitive': CONTROL,
}


def annotator_id(value):
    value = str(value or '').strip().upper()
    if not re.fullmatch(r'A[0-9]+', value):
        raise ValueError('Enter your assigned annotator ID as A followed by digits, for example A1.')
    return value


def relative_path(value):
    text = str(value or '').strip().replace('\\', '/')
    if (not text or text.startswith('/') or PureWindowsPath(text).drive or ':' in text
            or any(part in ('', '.', '..') for part in text.split('/'))
            or any(ord(c) < 32 for c in text)):
        raise ValueError('image_path must be a relative path without parent-directory segments.')
    return text


def resolve_image(root, path):
    root = Path(root).expanduser().resolve()
    resolved = (root / relative_path(path)).resolve()
    try:
        resolved.relative_to(root)
    except ValueError:
        raise ValueError('An image resolves outside the selected image root.') from None
    if not resolved.is_file():
        raise ValueError('Some selected images are unavailable. Check the image root and extraction structure.')
    return resolved


def read_csv(data, encoding='auto'):
    try:
        if isinstance(data, bytes) and encoding == 'auto':
            try:
                text = data.decode('utf-8-sig')
            except UnicodeDecodeError:
                text = data.decode('cp1252')
        else:
            text = data.decode(encoding) if isinstance(data, bytes) else str(data)
    except UnicodeDecodeError:
        raise ValueError('Cannot decode this CSV. Use a UTF-8 CSV file.') from None
    reader = csv.DictReader(io.StringIO(text.lstrip('\ufeff'), newline=''))
    fields = reader.fieldnames or []
    if not fields or len(fields) != len(set(fields)):
        raise ValueError('CSV headers are missing or duplicated.')
    rows = []
    for number, row in enumerate(reader, 2):
        if None in row or any(v is None for v in row.values()):
            raise ValueError('Column count is incorrect at CSV row {}.'.format(number))
        if any(v.strip() for v in row.values()):
            rows.append(row)
    if not rows:
        raise ValueError('CSV contains no image records.')
    return fields, rows


def image_metadata(row):
    result = {column: str(row[column]).strip() for column in IMAGE_COLUMNS}
    result['image_path'] = relative_path(result['image_path'])
    if '/' in result['image_path']:
        raise ValueError('Candidate images must use flat filenames relative to the dataset root.')
    category = relative_path(result['places365_category'])
    source = relative_path(result['places365_image_path'])
    index = result['places365_category_index']
    if source.rsplit('/', 1)[0] != category or '/' not in source:
        raise ValueError('Places365 source path must belong to the supplied category.')
    if not re.fullmatch(r'\d+', index) or not 0 <= int(index) < 365:
        raise ValueError('Places365 category indices must be integers in 0..364.')
    result['places365_category_index'] = str(int(index))
    return result


def candidate_rows(data, encoding='auto'):
    """Only the supplied candidate membership is loaded; answers start blank."""
    fields, rows = read_csv(data, encoding)
    optional = {'privacy_label', 'archetype', 'candidate_type'}
    if not set(IMAGE_COLUMNS).issubset(fields) or any(
            key not in IMAGE_COLUMNS and key not in optional and not re.fullmatch(r'R[0-9]+_decision', key)
            for key in fields):
        raise ValueError('Candidate CSV requires canonical image metadata and optional reference/reviewer columns.')
    selected, seen = [], set()
    categories, indices = {}, {}
    for number, row in enumerate(rows, 2):
        meta = image_metadata(row)
        path = meta['image_path']
        if path.casefold() in seen:
            raise ValueError('Duplicate or case-ambiguous image_path at CSV row {}.'.format(number))
        seen.add(path.casefold())
        category, index = meta['places365_category'], meta['places365_category_index']
        if categories.get(category, index) != index or indices.get(index, category) != category:
            raise ValueError('Places365 category/index mappings conflict within the candidate CSV.')
        categories[category], indices[index] = index, category
        selected.append(meta)
    return selected, {'input_count': len(rows), 'candidate_count': len(selected)}


def candidate_reference_labels(data, encoding='auto'):
    """Read display-only source labels separately from annotation responses."""
    _, rows = read_csv(data, encoding)
    return {image_metadata(row)['image_path']: {
        key: row.get(key, '').strip() for key in ('privacy_label', 'archetype')
    } for row in rows}


def normalize_pair(privacy, archetype, allow_blank=False):
    p = re.sub(r'\s+', '_', str(privacy or '').strip().lower().replace('-', '_'))
    if p in ('private', 'privacy_sensitive', 'sensitive', 'yes', 'true', '1'):
        p = 'private'
    elif p in ('not_private', 'non_private', 'not_sensitive', 'public', 'no', 'false', '0'):
        p = 'not_private'
    a = re.sub(r'[^a-z0-9]+', '_', str(archetype or '').strip().lower().replace('&', 'and')).strip('_')
    a = ALIASES.get(a, a)
    if not p and not a and allow_blank:
        return '', ''
    if p == 'not_private' and a == CONTROL or p == 'private' and a in PRIVATE:
        return p, a
    raise ValueError('Choose a consistent privacy label and archetype; Non-private requires Non-sensitive Locations.')


def response_rows(data, expected_reviewer, allowed_paths, encoding='auto'):
    expected_reviewer = annotator_id(expected_reviewer)
    fields, rows = read_csv(data, encoding)
    if set(fields) != set(COLUMNS):
        raise ValueError('Restore requires exactly: ' + ', '.join(COLUMNS))
    allowed_paths, seen, result = set(allowed_paths), set(), []
    for number, row in enumerate(rows, 2):
        if annotator_id(row['annotator_id']) != expected_reviewer:
            raise ValueError('CSV annotator ID does not match the active annotator.')
        meta = image_metadata(row)
        path = meta['image_path']
        if path not in allowed_paths or path in seen:
            raise ValueError('Response membership is invalid or duplicated at CSV row {}.'.format(number))
        seen.add(path)
        p, a = normalize_pair(row['predicted_privacy_label'], row['predicted_archetype'], allow_blank=True)
        result.append(dict(meta, privacy_label=p, archetype=a))
    return result


def csv_text(rows, columns=COLUMNS):
    buffer = io.StringIO(newline='')
    writer = csv.DictWriter(buffer, fieldnames=columns, lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def inspect_candidates(root, candidates):
    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        raise ValueError('Select an existing image root directory.')
    inspected = []
    for row in candidates:
        resolved = resolve_image(root, row['image_path'])
        digest = hashlib.sha256()
        with resolved.open('rb') as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b''):
                digest.update(chunk)
        inspected.append(dict(row, image_name=row['image_path'], sha256=digest.hexdigest()))
    return root, inspected
