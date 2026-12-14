"""Bounded assessment-only decoder. General intake keeps its original limits."""
from hashlib import sha256
from io import BytesIO
from threading import BoundedSemaphore
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener
from evidence.image_sanitizer import (
    EvidenceImageValidationError, SanitizedEvidenceImage, MAX_SANITIZED_BYTES,
    _FORMAT_POLICY, _encode_without_metadata, _read_bounded,
)

register_heif_opener(thumbnails=False, depth_images=False, auxiliary_images=False)
_decode = BoundedSemaphore(1)
LIMIT = 16 * 1024 * 1024


def sanitize_field_image(stream, *, declared_content_type):
    raw = _read_bounded(stream, LIMIT)
    mime = declared_content_type.partition(';')[0].strip().lower()
    with _decode:
        try:
            with Image.open(BytesIO(raw), formats=('JPEG', 'WEBP', 'PNG', 'HEIF')) as image:
                fmt = image.format
                allowed = ('image/heic', 'image/heif') if fmt == 'HEIF' else (_FORMAT_POLICY[fmt][0],)
                if mime not in allowed:
                    raise EvidenceImageValidationError('Image type does not match file content.')
                if max(image.size) > 10000 or image.width * image.height > 25000000 or getattr(image, 'n_frames', 1) != 1:
                    raise EvidenceImageValidationError('Use one still image up to 25 megapixels.')
                image.load()
                ImageOps.exif_transpose(image, in_place=True)
                pixels = image.convert('RGBA' if 'A' in image.getbands() else 'RGB')
                pixels.info.clear()
        except EvidenceImageValidationError:
            raise
        except (OSError, ValueError, RuntimeError, SyntaxError, Image.DecompressionBombError, EOFError, KeyError) as exc:
            raise EvidenceImageValidationError('Unreadable photo. Try exporting a JPEG or PNG.') from exc
        with pixels:
            output = 'JPEG' if fmt == 'HEIF' else fmt
            if pixels.mode == 'RGBA' and output == 'JPEG':
                output = 'PNG'
            for size in (4096, 3264, 2560, 2048):
                pixels.thumbnail((size, size), Image.Resampling.LANCZOS)
                try:
                    data = _encode_without_metadata(pixels, output)
                except EvidenceImageValidationError:
                    continue
                if len(data) <= MAX_SANITIZED_BYTES:
                    mime, ext = _FORMAT_POLICY[output]
                    return SanitizedEvidenceImage(data, mime, ext, len(data), sha256(data).hexdigest(),
                                                  pixels.width, pixels.height, fmt)
    raise EvidenceImageValidationError('Image remains too large. Crop to the area of interest.')
