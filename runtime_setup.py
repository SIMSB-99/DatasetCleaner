"""Remember loaded setup for reconnects, only while this Streamlit process lives."""
from copy import deepcopy
import re
import secrets
import threading

import streamlit as st


@st.cache_resource
def workspaces():
    return {}, threading.RLock()


def workspace_id():
    value = st.query_params.get('workspace', '')
    if not re.fullmatch(r'[A-Za-z0-9_-]{32}', value):
        value = secrets.token_urlsafe(24)
        st.query_params['workspace'] = value
    return value


def forget_setup():
    saved, lock = workspaces()
    with lock:
        saved.pop(st.query_params.get('workspace', ''), None)


def remember_setup(scope, database_path):
    keys = (['_selected_dataset', '_candidate_references', '_reviewer', '_active_dataset', '_image_root']
            if scope == 'blind' else
            ['_review_dataset', '_review_actor', '_review_root', '_review_import', '_review_import_actor'])
    state = {key: st.session_state[key] for key in keys if key in st.session_state}
    if state.get('_review_actor'):
        state.pop('_review_import', None)  # Imported decisions are already in SQLite.
    record = dict(scope=scope, database=str(database_path), state=deepcopy(state))
    token = workspace_id()
    saved, lock = workspaces()
    with lock:
        saved[token] = record


def restore_setup(scope, store):
    """Restore only on a new browser session, without uploads or image scans."""
    token = workspace_id()
    if st.session_state.get('_setup_restored'):
        return
    st.session_state['_setup_restored'] = True
    saved, lock = workspaces()
    with lock:
        record = deepcopy(saved.get(token))
    if not record or record['scope'] != scope or record['database'] != str(store.path):
        return
    dataset_key = '_selected_dataset' if scope == 'blind' else '_review_dataset'
    if record['state'].get(dataset_key) not in {row['id'] for row in store.datasets()}:
        return
    st.session_state.update(record['state'])
    if scope == 'blind':
        st.session_state['_pending_view'] = 'Home'
        st.session_state['_pending_filter'] = 'Unannotated'
    else:
        st.session_state['_review_pending_view'] = 'Home'
        st.session_state['_review_pending_filter'] = 'Unreviewed'
