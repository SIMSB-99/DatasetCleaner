"""Local, dependency-free Explorer component with a scrollable thumbnail pane."""
import base64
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


def browse(root, rows, key):
    entries = []
    with st.spinner('Loading thumbnails…'):
        for row in rows:
            try:
                pixels = thumbnail(root, row['image_path'], row['sha256'])
            except ValueError:
                pixels = ''
            entries.append({'id': row['public_id'], 'privacy': row['privacy_label'],
                            'archetype': row['archetype'], 'thumbnail': pixels})
    # Only neutral IDs, rendered pixels and this annotator's own answers cross
    # the component boundary. Source paths and historical metadata never do.
    return explorer_component(entries=entries, categories=PRIVATE, key=key, default=None)
