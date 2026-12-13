"""Render image pixels without transmitting source paths, EXIF or comments."""
import hashlib
import io
from PIL import Image, ImageOps, UnidentifiedImageError
from annotation_io import resolve_image


def image_bytes(root, row, thumbnail=False):
    try:
        source = resolve_image(root, row['image_path']).read_bytes()
        if hashlib.sha256(source).hexdigest() != row['sha256']:
            raise ValueError('Image content changed. Recheck the dataset in Setup before continuing.')
        with Image.open(io.BytesIO(source)) as original:
            image = ImageOps.exif_transpose(original).convert('RGB')
            if thumbnail:
                image.thumbnail((480, 320))
            clean = Image.new('RGB', image.size)
            clean.paste(image)
            buffer = io.BytesIO()
            clean.save(buffer, format='PNG')
            return buffer.getvalue()
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError):
        raise ValueError('This image cannot be displayed. Check image files or contact the study organizer.') from None
