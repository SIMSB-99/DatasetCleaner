"""Local, dependency-free Explorer component with a scrollable thumbnail pane."""
import base64
import hashlib
import io
from pathlib import Path
import streamlit as st
import streamlit.components.v1 as components
from PIL import Image
from annotation_images import image_bytes
from annotation_io import PRIVATE

explorer_component = components.declare_component('annotation_explorer', path=str(Path(__file__).parent / 'explorer_component'))


@st.cache_data(show_spinner=False, max_entries=2048)
def thumbnail(root, path, sha256):
    pixels = image_bytes(root, {'image_path': path, 'sha256': sha256}, thumbnail=True)
    with Image.open(io.BytesIO(pixels)) as image:
        image.thumbnail((220, 160))
        output = io.BytesIO()
        image.save(output, format='JPEG', quality=78)
    return base64.b64encode(output.getvalue()).decode('ascii')


def thumbnail_batch(root, rows, ids):
    """Resolve only bounded, known public IDs; never accept browser-supplied paths."""
    if not isinstance(ids, list) or not 0 < len(ids) <= 32 or any(not isinstance(x, str) for x in ids):
        return {}
    indexed = {row['public_id']: row for row in rows}
    if any(image_id not in indexed for image_id in ids):
        return {}
    result = {}
    for image_id in dict.fromkeys(ids):
        row = indexed[image_id]
        try:
            result[image_id] = thumbnail(root, row['image_path'], row['sha256'])
        except ValueError:
            result[image_id] = ''
    return result


def browse(root, rows, key):
    entries = [{'id': row['public_id'], 'privacy': row['privacy_label'],
                'archetype': row['archetype'], 'thumbnail': ''} for row in rows]
    inventory = hashlib.sha256(repr([(r['public_id'], r['sha256']) for r in rows]).encode()).hexdigest()
    state_key = '_explorer_batch_' + key
    batch = st.session_state.get(state_key, {})
    if batch.get('inventory') != inventory:
        batch = {}
    # Only neutral IDs, rendered pixels and this annotator's own answers cross
    # the component boundary. Source paths and historical metadata never do.
    event = explorer_component(entries=entries, categories=PRIVATE, inventory=inventory,
                               thumbnails=batch.get('thumbnails', {}),
                               request_id=batch.get('request_id', ''), key=key, default=None)
    if isinstance(event, dict) and event.get('action') == 'thumbnails':
        request_id = event.get('request_id')
        if (event.get('inventory') == inventory and isinstance(request_id, str) and 0 < len(request_id) <= 128
                and request_id != batch.get('request_id')):
            pixels = thumbnail_batch(root, rows, event.get('ids'))
            st.session_state[state_key] = dict(inventory=inventory, request_id=request_id, thumbnails=pixels)
            st.rerun()
        return None
    return event
