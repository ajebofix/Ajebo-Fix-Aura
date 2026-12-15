"""Bounded assessment-only photo and video normalization; general intake is unchanged."""
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from threading import BoundedSemaphore
import logging
import math

from PIL import Image, ImageOps
from pillow_heif import register_heif_opener
from evidence.image_sanitizer import (
    EvidenceImageValidationError, SanitizedEvidenceImage, MAX_SANITIZED_BYTES,
    _FORMAT_POLICY, _encode_without_metadata, _read_bounded,
)

register_heif_opener(thumbnails=False, depth_images=False)
_decode = BoundedSemaphore(1)
logger = logging.getLogger(__name__)
LIMIT = 16 * 1024 * 1024
VIDEO_LIMIT = 32 * 1024 * 1024
VIDEO_SECONDS = 60
_GENERIC_MIME = {'', 'application/octet-stream', 'binary/octet-stream'}
_HEIF_MIME = {'image/heic', 'image/heif', 'image/x-heic', 'image/x-heif'}


def sanitize_field_image(stream, *, declared_content_type):
    raw = _read_bounded(stream, LIMIT)
    mime = (declared_content_type or '').partition(';')[0].strip().lower()
    with _decode:
        try:
            with Image.open(BytesIO(raw), formats=('JPEG', 'WEBP', 'PNG', 'HEIF', 'AVIF')) as image:
                fmt = image.format
                if fmt == 'HEIF':
                    allowed = _HEIF_MIME
                elif fmt == 'AVIF':
                    allowed = {'image/avif'} | _HEIF_MIME
                else:
                    allowed = {_FORMAT_POLICY[fmt][0]}
                # iOS picker exports a JPEG from HEIC in some cases, but keeps its original label.
                if mime not in allowed | _GENERIC_MIME and not (fmt == 'JPEG' and mime in _HEIF_MIME):
                    raise EvidenceImageValidationError('Image type does not match file content.')
                # HEIF containers may include alternate stills; Pillow selects the primary image.
                # Never expose auxiliary frames or metadata. Animated formats remain unsupported.
                if max(image.size) > 10000 or image.width * image.height > 25000000 or (fmt != 'HEIF' and getattr(image, 'n_frames', 1) != 1):
                    raise EvidenceImageValidationError('Use one still image up to 25 megapixels. Aura can optimize compatible phone photos before retrying.')
                image.load()
                try:
                    ImageOps.exif_transpose(image, in_place=True)
                except (OSError, ValueError, TypeError, SyntaxError, RuntimeError, KeyError):
                    # Damaged optional EXIF is not a reason to reject a fully decoded raster.
                    # Strip it; verify orientation in the stored preview before disclosure.
                    logger.info('assessment_photo_orientation_metadata_unreadable')
                pixels = image.convert('RGBA' if ('A' in image.getbands() or 'transparency' in image.info) else 'RGB')
                pixels.info.clear()
        except EvidenceImageValidationError:
            raise
        except (OSError, ValueError, TypeError, RuntimeError, SyntaxError, Image.DecompressionBombError, EOFError, KeyError) as exc:
            logger.info('assessment_photo_decode_failed class=%s declared_type=%s', type(exc).__name__, mime if mime in _HEIF_MIME | _GENERIC_MIME | {'image/jpeg','image/png','image/webp','image/avif'} else 'other')
            raise EvidenceImageValidationError('Aura could not decode this photo. Retry with phone optimization or select the original again.') from exc
        with pixels:
            output = 'JPEG' if fmt in ('HEIF', 'AVIF') else fmt
            if pixels.mode == 'RGBA' and output == 'JPEG':
                output = 'PNG'
            for size in (4096, 3264, 2560, 2048):
                pixels.thumbnail((size, size), Image.Resampling.LANCZOS)
                try:
                    data = _encode_without_metadata(pixels, output)
                except EvidenceImageValidationError:
                    continue
                if len(data) <= MAX_SANITIZED_BYTES:
                    content_type, ext = _FORMAT_POLICY[output]
                    return SanitizedEvidenceImage(data, content_type, ext, len(data), sha256(data).hexdigest(),
                                                  pixels.width, pixels.height, fmt)
    raise EvidenceImageValidationError('Image remains too large. Crop to the area of interest.')


@dataclass(frozen=True)
class SanitizedAssessmentVideo:
    payload: bytes
    content_type: str
    extension: str
    byte_size: int
    sha256: str
    width: int
    height: int


def is_field_video(filename, mime):
    return (mime or '').lower().startswith('video/') or (filename or '').lower().endswith(('.mov', '.mp4', '.m4v'))


def sanitize_field_video(stream, *, declared_content_type):
    """Validate and remux bounded phone clips without transcoding or storing auxiliary tracks.

    Source container metadata is omitted; this is not a forensic original. Keep originals.
    Clips remain governed private evidence, and require explicit review before disclosure.
    """
    import av
    raw = _read_bounded(stream, VIDEO_LIMIT)
    mime = (declared_content_type or '').partition(';')[0].strip().lower()
    if mime not in _GENERIC_MIME | {'video/mp4','video/quicktime','video/x-m4v','video/mov'} or raw[4:8] not in (b'ftyp', b'wide', b'moov', b'free'):
        raise EvidenceImageValidationError('Choose a native MP4 or MOV video.')
    with _decode:
        try:
            # Restrict the demuxer and disable external QuickTime media references.
            options = {'enable_drefs':'0', 'use_absolute_path':'0', 'protocol_whitelist':'file,pipe'}
            with av.open(BytesIO(raw), format='mov', mode='r', options=options) as reader:
                videos = list(reader.streams.video)
                audios = list(reader.streams.audio)
                if len(videos) != 1 or len(audios) > 1:
                    raise EvidenceImageValidationError('Choose a video with one picture track and at most one audio track.')
                video = videos[0]
                width, height = video.width, video.height
                seconds = float(reader.duration / av.time_base) if reader.duration else 0
                if not math.isfinite(seconds) or not 0 < seconds <= VIDEO_SECONDS:
                    raise EvidenceImageValidationError('Select or trim a video to 60 seconds or less.')
                if not 0 < width <= 4096 or not 0 < height <= 4096 or width * height > 9_000_000:
                    raise EvidenceImageValidationError('Select a video up to 4K resolution.')
                if video.codec_context.name not in ('h264', 'hevc') or (audios and audios[0].codec_context.name != 'aac'):
                    raise EvidenceImageValidationError('Use a phone MOV or MP4 with H.264/HEVC video and AAC audio.')
                selected = videos + audios
                out = BytesIO()
                with av.open(out, mode='w', format='mp4') as writer:
                    mapping = {s.index:writer.add_stream_from_template(s) for s in selected}
                    # No source tags, location, titles or other tracks.
                    for source in selected:
                        mapping[source.index].metadata.clear()
                    packets = 0
                    for packet in reader.demux(selected):
                        if packet.dts is None:
                            continue
                        packets += 1
                        if packets > 16000:
                            raise EvidenceImageValidationError('Video exceeds Aura’s bounded clip complexity.')
                        packet.stream = mapping[packet.stream.index]
                        writer.mux(packet)
                        if out.tell() > VIDEO_LIMIT:
                            raise EvidenceImageValidationError('Video exceeds the 32 MB storage limit.')
                result = out.getvalue()
            # Confirm that the normalized output is playable and includes real visual data.
            if not result or len(result) > VIDEO_LIMIT:
                raise EvidenceImageValidationError('Video exceeds the 32 MB storage limit.')
            with av.open(BytesIO(result), format='mov', mode='r', options=options) as verified:
                if not verified.duration or verified.duration / av.time_base > VIDEO_SECONDS + 0.05:
                    raise EvidenceImageValidationError('Stored clip exceeds the 60-second limit.')
                frame = next(verified.decode(video=0), None)
                if frame is None or frame.width != width or frame.height != height:
                    raise EvidenceImageValidationError('Aura could not verify the stored clip.')
        except EvidenceImageValidationError:
            raise
        except (av.error.FFmpegError, OSError, ValueError, RuntimeError, EOFError, TypeError) as exc:
            logger.info('assessment_video_decode_failed class=%s', type(exc).__name__)
            raise EvidenceImageValidationError('Aura could not safely read this video. Trim it in Photos or export a compatible MP4 and retry.') from exc
    return SanitizedAssessmentVideo(result, 'video/mp4', '.mp4', len(result), sha256(result).hexdigest(), width, height)
