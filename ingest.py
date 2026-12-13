"""Load blind candidate membership; legacy validation is on label_validation_interface."""
import argparse
from pathlib import Path
from annotation_io import candidate_rows, inspect_candidates
from annotation_store import Store


def ingest(dataset_name, root_dir, csv_path, expected_count=None, encoding='auto'):
    rows, summary = candidate_rows(Path(csv_path).read_bytes(), encoding)
    if expected_count is not None and len(rows) != expected_count:
        raise ValueError('Selected {} candidates, not the expected {}.'.format(len(rows), expected_count))
    root, inspected = inspect_candidates(root_dir, rows)
    return Store().register_dataset(dataset_name, root, inspected), summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', required=True)
    parser.add_argument('--root', required=True)
    parser.add_argument('--csv', required=True)
    parser.add_argument('--expected-count', type=int)
    parser.add_argument('--encoding', choices=['auto', 'utf-8-sig', 'cp1252'], default='auto')
    args = parser.parse_args()
    try:
        _, summary = ingest(args.dataset, args.root, args.csv, args.expected_count, args.encoding)
        print('Loaded {} candidates. No responses were initialized.'.format(summary['candidate_count']))
    except (ValueError, OSError) as exc:
        parser.exit(1, 'Ingestion failed: {}\n'.format(exc if isinstance(exc, ValueError) else 'Cannot read selected files.'))
