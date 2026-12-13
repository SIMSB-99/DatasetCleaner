"""The same compact review interface serves filtering and label validation."""
import os
import sqlite3
import streamlit as st

from annotation_io import CATEGORIES, inspect_candidates
from annotation_images import image_bytes
from annotation_store import ConflictError
from review_io import DECISIONS, review_rows, reviewer_id
from review_store import ReviewStore
from hybrid_ui import reset_workspace, review_dirty


@st.cache_resource
def open_store(workflow, path):
    return ReviewStore(workflow, path or None)


def reset_draft():
    for key in ['_review_draft', '_review_answer']:
        st.session_state.pop(key, None)


def task_changed():
    task = st.session_state['_review_task']
    reset_workspace()
    st.query_params['task'] = task


def sidebar(store):
    with st.sidebar:
        upload = st.file_uploader('Image / response CSV', type=['csv'], key='_review_csv')
        root = st.text_input('Dataset root directory', key='_review_root')
        if st.button('Load images', disabled=not upload or not root or review_dirty(), use_container_width=True):
            try:
                rows, actor = review_rows(upload.getvalue(), store.workflow)
                with st.spinner('Loading images…'):
                    resolved, inspected = inspect_candidates(root, rows)
                    selected = store.register_dataset(store.workflow, resolved, inspected,
                                                      previous_id=st.session_state.get('_review_dataset'))
                st.session_state['_review_dataset'] = selected
                st.session_state['_review_import'] = rows
                st.session_state['_review_import_actor'] = actor
                st.session_state.pop('_review_actor', None)
                st.session_state.pop('_review_current', None)
                reset_draft()
                st.rerun()
            except (ValueError, OSError) as error:
                st.error(str(error) if isinstance(error, ValueError) else 'Cannot read the supplied images.')


def session(store):
    selected = st.session_state.get('_review_dataset')
    dataset = next((row for row in store.datasets() if row['id'] == selected), None)
    if not dataset:
        return None
    actor = st.session_state.get('_review_actor')
    if not actor:
        with st.form('_review_identity_form'):
            entry, submit = st.columns([3, 1], vertical_alignment='bottom')
            entered = entry.text_input('Filterer ID' if store.workflow == 'filtering' else 'Reviewer ID',
                                       value=st.session_state.get('_review_import_actor', ''),
                                       placeholder='F1' if store.workflow == 'filtering' else 'R1')
            start = submit.form_submit_button('Start / resume', type='primary', use_container_width=True)
        if start:
            try:
                actor = reviewer_id(entered, store.workflow)
                result = store.restore_decisions(selected, actor, st.session_state.get('_review_import', []))
                st.session_state['_review_actor'] = actor
                st.session_state['_review_pending_filter'] = 'Unreviewed'
                if result['conflicts']:
                    st.session_state['_review_notice'] = 'Existing local decisions were kept where the CSV differed.'
                st.rerun()
            except ValueError as error:
                st.error(str(error))
        return None
    return dataset, actor, store.images(selected, actor)


def go_to(store, dataset, actor, path):
    st.session_state['_review_current'] = path
    store.position(dataset['id'], actor, path)
    reset_draft()


def decision_changed():
    st.session_state['_review_draft']['decision'] = st.session_state['_review_answer'] or ''


def filter_changed():
    st.session_state.pop('_review_current', None)
    reset_draft()


def home(store, dataset, actor, rows):
    scope = st.session_state.get('_review_filter', 'Unreviewed')
    visible = [r for r in rows if scope == 'All' or bool(r['decision'] and r['confirmed']) == (scope == 'Reviewed')]
    if not visible:
        st.caption('No images in this view. Switch to All or Reviewed to revisit decisions.')
        return
    current = st.session_state.get('_review_current')
    paths = [r['image_path'] for r in visible]
    if current not in paths:
        current = paths[0]
    index = paths.index(current)
    row = visible[index]
    if '_review_draft' not in st.session_state or st.session_state['_review_draft']['image_path'] != current:
        go_to(store, dataset, actor, current)
        st.session_state['_review_draft'] = dict(row, saved_decision=row['decision'] or '', decision=row['decision'] or '')
    draft = st.session_state['_review_draft']
    st.session_state['_review_answer'] = draft['decision'] or None
    viewer, editor = st.columns([3.2, 1.6], gap='large')
    usable = True
    with viewer:
        with st.container(key='scene'):
            st.caption('{} · {} / {}'.format(row['public_id'], index + 1, len(visible)))
            try:
                st.image(image_bytes(dataset['root_dir'], row), use_column_width=True)
            except ValueError as error:
                st.error(str(error))
                usable = False
    with editor:
        st.caption('Proposed labels')
        privacy = {'private': 'Private', 'not_private': 'Non-private'}.get(row['privacy_label'], 'Not supplied')
        st.write('Privacy label: ' + privacy)
        st.write('Archetype: ' + CATEGORIES.get(row['archetype'], 'Not supplied'))
        location_parts = row['places365_category'].strip('/').split('/')
        if len(location_parts[0]) == 1 and len(location_parts) > 1:
            location_parts = location_parts[1:]
        location = location_parts[0].replace('_', ' ').capitalize()
        if len(location_parts) > 1:
            location += ' (' + ', '.join(part.replace('_', ' ') for part in location_parts[1:]) + ')'
        st.write('Location: ' + location)
        st.radio('Decision', DECISIONS, horizontal=True, index=None, key='_review_answer',
                 format_func=str.title, on_change=decision_changed)
        if draft['decision'] and not row['confirmed']:
            st.caption('Confirm this decision with Save & Next.')
        if st.button('Save & Next', type='primary', use_container_width=True,
                     disabled=not usable or not draft['decision']):
            try:
                store.save(dataset['id'], actor, current, draft['decision'], draft['revision'])
                remaining = [r for r in visible if r['image_path'] != current]
                if scope == 'Unreviewed':
                    later = [r for r in remaining if r['position'] > row['position']]
                    target = (later or remaining or [row])[0]
                else:
                    target = (visible[index + 1:] or visible[:index] or [row])[0]
                go_to(store, dataset, actor, target['image_path'])
                st.rerun()
            except ConflictError as error:
                st.error(str(error))
        previous, following = st.columns(2)
        back = previous.button('← Previous', disabled=review_dirty() or index == 0, use_container_width=True)
        forward = following.button('Next →', disabled=review_dirty() or index == len(visible) - 1, use_container_width=True)
        if back or forward:
            go_to(store, dataset, actor, visible[index + (1 if forward else -1)]['image_path'])
            st.rerun()
        if review_dirty() and st.button('Reset edits', use_container_width=True):
            reset_draft()
            st.rerun()
        elif not review_dirty():
            st.caption('Saved' if row['decision'] and row['confirmed'] else 'Not reviewed')
        if row['decision']:
            with st.popover('More', use_container_width=True):
                if st.button('Clear saved decision', disabled=review_dirty()):
                    try:
                        store.save(dataset['id'], actor, current, '', row['revision'])
                        reset_draft()
                        st.rerun()
                    except ConflictError as error:
                        st.error(str(error))


def explorer(store, dataset, actor, rows):
    from annotation_explorer import browse
    # Both reviewing tasks show proposed labels; blind annotation uses its own projection.
    event = browse(dataset['root_dir'], rows, key='review_explorer_' + dataset['id'] + '_' + actor)
    if not event or event.get('action') != 'open':
        return
    token = (dataset['id'], actor, event.get('nonce'))
    if token == st.session_state.get('_review_explorer_event'):
        return
    selected = next((r for r in rows if r['public_id'] == event.get('image_id')), None)
    if selected:
        st.session_state['_review_explorer_event'] = token
        go_to(store, dataset, actor, selected['image_path'])
        st.session_state['_review_pending_view'] = 'Home'
        st.session_state['_review_pending_filter'] = 'All'
        st.rerun()


def workspace():
    try:
        task = st.query_params.get('task', 'validation')
        if task not in {'validation', 'filtering'}:
            st.error('Unknown task. Use task=validation or task=filtering.')
            return
        previous = st.session_state.get('_review_last_task')
        if previous and previous != task:
            if review_dirty():
                st.query_params['task'] = previous
                task = previous
            else:
                reset_workspace()
        st.session_state['_review_last_task'] = task
        st.session_state['_review_task'] = task
        with st.sidebar:
            st.radio('Task', ['validation', 'filtering'], horizontal=True, key='_review_task',
                     format_func=lambda value: 'Label validation' if value == 'validation' else 'Initial filtering',
                     disabled=review_dirty(), on_change=task_changed)
        store = open_store(task, os.environ.get('IMGQA_' + task.upper() + '_DB_PATH', ''))
        sidebar(store)
        for target in ['view', 'filter']:
            key = '_review_pending_' + target
            if key in st.session_state:
                st.session_state['_review_' + target] = st.session_state.pop(key)
        navigation, progress, filtering = st.columns([1.7, 3.3, 2.5], vertical_alignment='center')
        with navigation:
            with st.container(key='navigation'):
                view = st.radio('Navigation', ['Home', 'Explorer'], horizontal=True, label_visibility='collapsed',
                                key='_review_view', disabled=review_dirty())
        context = session(store)
        if not context:
            return
        dataset, actor, rows = context
        complete = sum(bool(r['decision'] and r['confirmed']) for r in rows)
        progress.caption('{} · {} / {} completed · {} remaining'.format(actor, complete, len(rows), len(rows) - complete))
        progress.progress(complete / len(rows))
        with filtering:
            st.radio('Decisions', ['Unreviewed', 'Reviewed', 'All'], horizontal=True, label_visibility='collapsed',
                     key='_review_filter', disabled=review_dirty(), on_change=filter_changed)
        with st.sidebar:
            with st.container(key='sidebar_export'):
                name = actor + '.csv'
                st.download_button('Export ' + name, store.export(dataset['id'], actor).encode('utf-8'),
                                   file_name=name, mime='text/csv', use_container_width=True)
        if '_review_notice' in st.session_state:
            st.caption(st.session_state.pop('_review_notice'))
        if view == 'Explorer':
            explorer(store, dataset, actor, rows)
        else:
            home(store, dataset, actor, rows)
    except (OSError, sqlite3.Error):
        st.error('Local reviewing storage is unavailable. Check permissions and conflicting operations.')
    except ValueError as error:
        st.error(str(error))
