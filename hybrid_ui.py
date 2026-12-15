"""One active interface per browser session, selected by a readable URL."""
import streamlit as st

from annotation_ui import STYLE, workspace as annotation_workspace, dirty
from runtime_setup import forget_setup


def reset_workspace():
    forget_setup()
    for key in list(st.session_state):
        if key.startswith('_') and key not in {'_interface_mode', '_last_interface', '_review_task'}:
            del st.session_state[key]


def review_dirty():
    draft = st.session_state.get('_review_draft')
    return bool(draft and draft['decision'] != draft['saved_decision'])


def mode_changed():
    if dirty() or review_dirty():
        st.session_state['_interface_mode'] = st.session_state['_last_interface']
        return
    selected = st.session_state['_interface_mode']
    reset_workspace()
    st.query_params['mode'] = selected
    st.query_params.pop('task', None)
    st.session_state['_last_interface'] = selected


def run():
    st.set_page_config(page_title='Dataset Annotation Tool', layout='wide', initial_sidebar_state='collapsed')
    requested = st.query_params.get('mode', 'blind')
    if requested not in {'blind', 'validation'}:
        st.error('Unknown interface. Use ?mode=blind or ?mode=validation.')
        return
    previous = st.session_state.get('_last_interface')
    if previous and previous != requested:
        if dirty() or review_dirty():
            st.query_params['mode'] = previous
            requested = previous
        else:
            reset_workspace()
    st.session_state['_last_interface'] = requested
    st.session_state['_interface_mode'] = requested
    st.markdown(STYLE, unsafe_allow_html=True)
    with st.sidebar:
        st.radio('Interface', ['blind', 'validation'], horizontal=True,
                 format_func=lambda value: 'Blind annotation' if value == 'blind' else 'Validation',
                 key='_interface_mode', disabled=dirty() or review_dirty(), on_change=mode_changed)
    if requested == 'blind':
        if '_pending_view' in st.session_state:
            st.session_state['_view'] = st.session_state.pop('_pending_view')
        if '_pending_filter' in st.session_state:
            st.session_state['_annotation_filter'] = st.session_state.pop('_pending_filter')
        annotation_workspace()
    else:
        from review_ui import workspace
        workspace()
