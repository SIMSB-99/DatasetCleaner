"""Compact annotation workspace and scrollable, reviewer-assigned Explorer."""
import os
import sqlite3
import streamlit as st

from annotation_io import CATEGORIES, CONTROL, PRIVATE, candidate_rows, candidate_reference_labels, inspect_candidates, normalize_pair, annotator_id
from annotation_store import Store, ConflictError
from annotation_images import image_bytes
from runtime_setup import remember_setup, restore_setup


@st.cache_resource
def open_store(path):
    return Store(path or None)


def dirty():
    draft = st.session_state.get('_draft')
    return bool(draft and (draft['privacy_label'], draft['archetype']) !=
                (draft['saved_privacy'], draft['saved_archetype']))


def reset_draft():
    for key in ['_draft', '_privacy_input', '_archetype_input', '_conflict']:
        st.session_state.pop(key, None)


def sidebar(store):
    with st.sidebar:
        upload = st.file_uploader('Candidate CSV', type=['csv'], key='_candidate_csv')
        root = st.text_input('Dataset root directory', key='_image_root')
        if st.button('Load images', disabled=not upload or not root or dirty(), use_container_width=True):
            if dirty():
                st.warning('Save or reset the current edits before loading images.')
                return
            try:
                candidates, _ = candidate_rows(upload.getvalue())
                references = candidate_reference_labels(upload.getvalue())
                with st.spinner('Loading images…'):
                    resolved, inspected = inspect_candidates(root, candidates)
                    selected = store.register_dataset('Candidate images', resolved, inspected,
                                                      previous_id=st.session_state.get('_selected_dataset'))
                st.session_state['_selected_dataset'] = selected
                st.session_state['_candidate_references'] = {selected: references}
                st.session_state.pop('_reviewer', None)
                st.session_state.pop('_active_dataset', None)
                st.session_state.pop('_current_path', None)
                reset_draft()
                remember_setup('blind', store.path)
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
            except OSError:
                st.error('Cannot read the image files. Check the dataset root directory.')


def activate_reviewer(selected, entered, database_path):
    if dirty():
        st.warning('Save or reset the current edits before switching annotator.')
        return
    try:
        actor = annotator_id(entered)
    except ValueError as exc:
        st.error(str(exc))
        return
    reset_draft()
    st.session_state['_reviewer'] = actor
    st.session_state['_active_dataset'] = selected
    st.session_state.pop('_current_path', None)
    st.session_state['_pending_filter'] = 'Unannotated'
    st.session_state['_pending_view'] = 'Home'
    remember_setup('blind', database_path)
    st.rerun()


def session_controls(store):
    selected = st.session_state.get('_selected_dataset')
    dataset = next((row for row in store.datasets() if row['id'] == selected), None)
    if dataset is None:
        return None
    actor = st.session_state.get('_reviewer')
    if not actor or st.session_state.get('_active_dataset') != selected:
        with st.form('_identity'):
            entry, submit = st.columns([3, 1], vertical_alignment='bottom')
            entered = entry.text_input('Annotator ID', placeholder='A1')
            with submit:
                start = st.form_submit_button('Start / resume', use_container_width=True, type='primary')
        if start:
            activate_reviewer(selected, entered, store.path)
        return None
    return dataset, actor, store.images(selected, actor)


def go_to(store, dataset, actor, path):
    st.session_state['_current_path'] = path
    store.position(dataset['id'], actor, path)
    reset_draft()


def privacy_changed():
    draft = st.session_state['_draft']
    draft['privacy_label'] = st.session_state['_privacy_input']
    draft['archetype'] = CONTROL if draft['privacy_label'] == 'not_private' else None
    st.session_state['_archetype_input'] = None


def archetype_changed():
    st.session_state['_draft']['archetype'] = st.session_state['_archetype_input']


def filter_changed():
    if dirty():
        st.session_state['_annotation_filter'] = st.session_state.get('_last_annotation_filter', 'Unannotated')
        return
    st.session_state.pop('_current_path', None)
    reset_draft()


def review(store, dataset, actor, rows):
    mode = st.session_state.get('_annotation_filter', 'Unannotated')
    visible = [row for row in rows if bool(row['privacy_label']) == (mode == 'Annotated')]
    if not visible:
        st.caption('All images are annotated. Switch to Annotated to review them.' if mode == 'Unannotated'
                   else 'No annotated images yet.')
        return
    paths = [row['image_path'] for row in visible]
    # Starting/resuming always begins at the first unfinished image, rather than
    # restoring a previously viewed (possibly already annotated) position.
    current = st.session_state.get('_current_path')
    if current not in paths:
        current = paths[0]
    index = paths.index(current)
    row = visible[index]
    if '_draft' not in st.session_state or st.session_state['_draft']['image_path'] != current:
        if dirty():
            return
        go_to(store, dataset, actor, current)
        st.session_state['_draft'] = dict(row, saved_privacy=row['privacy_label'], saved_archetype=row['archetype'])
    draft = st.session_state['_draft']
    st.session_state['_privacy_input'] = draft['privacy_label']
    st.session_state['_archetype_input'] = draft['archetype'] if draft['privacy_label'] == 'private' else None
    viewer, editor = st.columns([3.2, 1.6], gap='large')
    usable = True
    with viewer:
        with st.container(key='scene'):
            st.caption('{} · {} / {} {}'.format(row['public_id'], index + 1, len(visible), mode.lower()))
            try:
                st.image(image_bytes(dataset['root_dir'], row), use_column_width=True)
            except ValueError as exc:
                st.error(str(exc))
                usable = False
    with editor:
        annotation_controls(store, dataset, actor, rows, visible, index, mode, usable)


@st.fragment
def annotation_controls(store, dataset, actor, rows, visible, index, mode, usable):
    """Rerun answer controls only; keep scene pixels outside selection updates."""
    row = visible[index]
    current = row['image_path']
    draft = st.session_state['_draft']
    references = st.session_state.get('_candidate_references', {}).get(dataset['id'], {})
    display_proposed_labels(dict(row, **references.get(current, {'privacy_label': '', 'archetype': ''})))
    st.radio('Privacy label', ['private', 'not_private'], index=None, horizontal=True,
             format_func=lambda value: 'Private' if value == 'private' else 'Non-private',
             key='_privacy_input', on_change=privacy_changed)
    if draft['privacy_label'] == 'private':
        with st.container(key='archetype_choices'):
            st.radio('Archetype', list(PRIVATE), index=None,
                     format_func=lambda value: PRIVATE[value], key='_archetype_input', on_change=archetype_changed)
        st.caption('Choose the one archetype that most directly explains your privacy judgment.')
    elif draft['privacy_label'] == 'not_private':
        st.caption('Non-sensitive Locations')
    try:
        normalize_pair(draft['privacy_label'], draft['archetype'])
        valid = usable
    except ValueError:
        valid = False
    if st.button('Next →', type='primary', use_container_width=True, disabled=not valid):
        try:
            store.save(dataset['id'], actor, current, draft['privacy_label'], draft['archetype'], draft['revision'])
            if mode == 'Unannotated':
                remaining = [candidate for candidate in rows if candidate['image_path'] != current and not candidate['privacy_label']]
                later = [candidate for candidate in remaining if candidate['position'] > row['position']]
                target = (later or remaining or [row])[0]
            else:
                target = (visible[index + 1:] or visible[:index] or [row])[0]
            go_to(store, dataset, actor, target['image_path'])
            st.rerun()
        except ConflictError as exc:
            st.error(str(exc))
            st.session_state['_conflict'] = True
    if st.button('← Previous', disabled=dirty() or index == 0, use_container_width=True):
        go_to(store, dataset, actor, visible[index - 1]['image_path'])
        st.rerun()
    if dirty():
        if st.button('Reset edits', use_container_width=True):
            reset_draft()
            st.rerun()
    else:
        st.caption('Saved' if row['privacy_label'] else 'Not annotated')
    if st.session_state.get('_conflict') and st.button('Reload saved response'):
        reset_draft()
        st.rerun()
    if row['privacy_label']:
        with st.popover('More', use_container_width=True):
            if st.button('Clear saved response', disabled=dirty()):
                try:
                    store.save(dataset['id'], actor, current, None, None, draft['revision'])
                    reset_draft()
                    st.rerun()
                except ConflictError as exc:
                    st.error(str(exc))


def display_proposed_labels(row):
    """Consistent read-only source labels, independent of selected answers."""
    st.caption('Proposed labels')
    privacy = {'private': 'Private', 'not_private': 'Non-private'}.get(row.get('privacy_label'), row.get('privacy_label') or 'Not supplied')
    st.write('Privacy label: ' + privacy)
    st.write('Archetype: ' + CATEGORIES.get(row.get('archetype'), row.get('archetype') or 'Not supplied'))
    location_parts = row['places365_category'].strip('/').split('/')
    if len(location_parts[0]) == 1 and len(location_parts) > 1:
        location_parts = location_parts[1:]
    location = location_parts[0].replace('_', ' ').capitalize()
    if len(location_parts) > 1:
        location += ' (' + ', '.join(part.replace('_', ' ') for part in location_parts[1:]) + ')'
    st.write('Location: ' + location)


def explorer(store, dataset, actor, rows):
    from annotation_explorer import browse
    event = browse(dataset['root_dir'], rows, key='explorer_{}_{}'.format(dataset['id'], actor))
    if not event or event.get('action') != 'open':
        return
    token = (dataset['id'], actor, event.get('nonce'))
    if token == st.session_state.get('_explorer_event'):
        return
    selected = next((row for row in rows if row['public_id'] == event.get('image_id')), None)
    if selected:
        st.session_state['_explorer_event'] = token
        go_to(store, dataset, actor, selected['image_path'])
        st.session_state['_pending_view'] = 'Home'
        st.session_state['_pending_filter'] = 'Annotated' if selected['privacy_label'] else 'Unannotated'
        st.rerun()


STYLE = '''
<style>
.block-container {padding-top:3.3rem; padding-bottom:.4rem;}
header [data-testid="stToolbar"] {visibility:hidden;}
.st-key-toolbar {margin-bottom:.25rem;}
.st-key-navigation [data-testid="stRadio"] > div {gap:1.2rem;}
.st-key-navigation [data-testid="stRadio"] label > div:first-child {display:none;}
.st-key-navigation [data-testid="stRadio"] label {padding:.3rem .2rem .45rem; border-bottom:2px solid transparent;}
.st-key-navigation [data-testid="stRadio"] label:has(input:checked) {border-bottom-color:#ff4b4b;}
.st-key-scene [data-testid="stImage"] {height:calc(100dvh - 14rem); width:100%; display:flex; align-items:center; justify-content:center; background:#f7f8fa; border-radius:6px;}
.st-key-scene [data-testid="stImage"] img {width:100%; height:100%; max-height:calc(100dvh - 14rem); object-fit:contain;}
.st-key-scene [data-testid="stCaptionContainer"] {margin-bottom:.15rem;}
.st-key-archetype_choices [data-testid="stRadio"] > div {gap:.15rem;}
.st-key-archetype_choices [data-testid="stRadio"] label {min-height:1.4rem;}
.st-key-archetype_choices [data-testid="stMarkdownContainer"] p {font-size:.86rem;line-height:1.2;}
.st-key-annotation_filter [data-testid="stRadio"] > div {gap:.6rem;flex-wrap:nowrap;}
.st-key-annotation_filter [data-testid="stMarkdownContainer"] p {font-size:.85rem;}
[data-testid="stSidebarUserContent"] > div {min-height:calc(100dvh - 6rem);}
[data-testid="stSidebarUserContent"] > div > [data-testid="stVerticalBlockBorderWrapper"] > div > [data-testid="stVerticalBlock"] {min-height:calc(100dvh - 6rem);}
[data-testid="stSidebarUserContent"] [data-testid="stVerticalBlockBorderWrapper"]:has(> div > .st-key-sidebar_export) {margin-top:auto;}
@media (max-width:760px) {.st-key-scene [data-testid="stImage"], .st-key-scene [data-testid="stImage"] img {height:auto; max-height:50dvh;}}
</style>
'''


def workspace():
    try:
        store = open_store(os.environ.get('IMGQA_BLIND_DB_PATH', ''))
        restore_setup('blind', store)
        if '_pending_view' in st.session_state:
            st.session_state['_view'] = st.session_state.pop('_pending_view')
        if '_pending_filter' in st.session_state:
            st.session_state['_annotation_filter'] = st.session_state.pop('_pending_filter')
        sidebar(store)
        if dirty():
            st.session_state['_view'] = st.session_state.get('_last_annotation_view', 'Home')
        with st.container(key='toolbar'):
            navigation, progress, filtering = st.columns([1.7, 3.3, 2.5], vertical_alignment='center')
            with navigation:
                with st.container(key='navigation'):
                    view = st.radio('Navigation', ['Home', 'Explorer'], horizontal=True, label_visibility='collapsed',
                                    key='_view', disabled=dirty())
        context = session_controls(store)
        if not context:
            return
        dataset, actor, rows = context
        complete = sum(row['privacy_label'] is not None for row in rows)
        progress.caption('{} · {} / {} completed · {} remaining'.format(actor, complete, len(rows), len(rows) - complete))
        progress.progress(complete / len(rows))
        with filtering:
            with st.container(key='annotation_filter'):
                st.radio('Annotations', ['Unannotated', 'Annotated'], horizontal=True,
                         label_visibility='collapsed', key='_annotation_filter',
                         disabled=dirty(), on_change=filter_changed)
        with st.sidebar:
            with st.container(key='sidebar_export'):
                st.download_button('Export {}.csv'.format(actor), store.export(dataset['id'], actor).encode('utf-8'),
                                   file_name=actor + '.csv', mime='text/csv', use_container_width=True)
        st.session_state['_last_annotation_view'] = view
        st.session_state['_last_annotation_filter'] = st.session_state.get('_annotation_filter', 'Unannotated')
        if view == 'Explorer':
            explorer(store, dataset, actor, rows)
        else:
            review(store, dataset, actor, rows)
    except (OSError, sqlite3.Error):
        st.error('Local storage is unavailable. Check file permissions and close conflicting database operations.')
    except ValueError as exc:
        st.error(str(exc))


def run():
    st.set_page_config(page_title='Dataset Annotation Tool', layout='wide', initial_sidebar_state='collapsed')
    if '_pending_view' in st.session_state:
        st.session_state['_view'] = st.session_state.pop('_pending_view')
    if '_pending_filter' in st.session_state:
        st.session_state['_annotation_filter'] = st.session_state.pop('_pending_filter')
    st.markdown(STYLE, unsafe_allow_html=True)
    st.navigation([st.Page(workspace, title='Dataset Annotation Tool', default=True)], position='hidden').run()
