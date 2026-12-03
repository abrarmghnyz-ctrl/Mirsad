from __future__ import annotations

import math
import struct
from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction
from typing import BinaryIO

import av


class VideoValidationError(ValueError):
    """Base class for video validation failures."""


class VideoConfigurationError(VideoValidationError):
    """The caller supplied missing or invalid validation policy."""


class InvalidVideoError(VideoValidationError):
    """The input video is malformed or inconsistent."""


class UnsupportedVideoError(VideoValidationError):
    """The input video format is outside the configured allowlist."""


class InvalidVideoFilenameError(InvalidVideoError):
    """The multipart filename is missing or invalid."""


class VideoLimitExceededError(VideoValidationError):
    """The input exceeds an explicitly configured validation limit."""


class VideoDecodeError(VideoValidationError):
    """The decoder failed or decoded data did not match the video structure."""


@dataclass(frozen=True)
class VideoValidationPolicy:
    """Caller-supplied limits and allowlists; this type has no production defaults."""

    max_file_size_bytes: int
    max_duration_seconds: int | float
    max_frame_count: int
    max_dimension: int
    max_pixels: int
    allowed_containers: frozenset[str]
    allowed_video_codecs: frozenset[str]
    allowed_audio_codecs: frozenset[str]


@dataclass(frozen=True)
class VideoStreamInfo:
    codec: str
    width: int
    height: int
    frame_rate: float
    duration_seconds: float
    frame_count: int
    pixel_format: str
    disposition: int


@dataclass(frozen=True)
class AudioStreamInfo:
    codec: str
    sample_rate: int
    channel_count: int
    channel_layout: str
    duration_seconds: float


@dataclass(frozen=True)
class VideoValidationResult:
    container_format: str
    video_stream: VideoStreamInfo | None
    audio_stream: AudioStreamInfo | None
    file_size_bytes: int


_VIDEO_DECODE_EXCEPTIONS = (
    AttributeError,
    TypeError,
    av.error.FFmpegError,
    EOFError,
    OSError,
    RuntimeError,
    ValueError,
)

SUPPORTED_VIDEO_EXTENSIONS = frozenset(
    {".mp4", ".m4v", ".mov", ".3gp", ".3g2", ".mkv", ".webm", ".avi", ".flv"}
)


def validate_video_policy(policy: VideoValidationPolicy | None) -> VideoValidationPolicy:
    if not isinstance(policy, VideoValidationPolicy):
        raise VideoConfigurationError("A VideoValidationPolicy is required.")

    positive_integers = (
        ("maximum file size", policy.max_file_size_bytes),
        ("maximum frame count", policy.max_frame_count),
        ("maximum dimension", policy.max_dimension),
        ("maximum pixels", policy.max_pixels),
    )
    for label, value in positive_integers:
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            raise VideoConfigurationError(
                f"The {label} policy value must be a positive integer."
            )

    duration = policy.max_duration_seconds
    if (
        not isinstance(duration, (int, float))
        or isinstance(duration, bool)
        or duration <= 0
        or (isinstance(duration, float) and not math.isfinite(duration))
    ):
        raise VideoConfigurationError(
            "The maximum duration policy value must be a finite positive number."
        )

    allowed_sets = (
        ("containers", policy.allowed_containers),
        ("video codecs", policy.allowed_video_codecs),
        ("audio codecs", policy.allowed_audio_codecs),
    )
    for label, values in allowed_sets:
        if not isinstance(values, frozenset) or not values:
            raise VideoConfigurationError(
                f"The allowed {label} policy value must be a non-empty frozenset."
            )

    if any(
        not isinstance(value, str) or not value.strip()
        for value in policy.allowed_containers
    ):
        raise VideoConfigurationError("Allowed containers must be non-empty strings.")
    if any(
        not isinstance(value, str) or not value.strip()
        for value in policy.allowed_video_codecs
    ):
        raise VideoConfigurationError("Allowed video codecs must be non-empty strings.")
    if any(
        not isinstance(value, str) or not value.strip()
        for value in policy.allowed_audio_codecs
    ):
        raise VideoConfigurationError("Allowed audio codecs must be non-empty strings.")
    return policy


def _file_size(file_obj: BinaryIO) -> tuple[int, int]:
    if not all(callable(getattr(file_obj, name, None)) for name in ("read", "seek", "tell")):
        raise InvalidVideoError("The video input must be a seekable binary file.")
    seekable = getattr(file_obj, "seekable", None)
    try:
        if callable(seekable) and not seekable():
            raise InvalidVideoError("The video input must be seekable.")
        original_position = file_obj.tell()
    except (OSError, ValueError, TypeError) as exc:
        raise InvalidVideoError("The video input must be a seekable binary file.") from exc

    try:
        file_obj.seek(0, 2)
        size = file_obj.tell()
    except (OSError, ValueError, TypeError) as exc:
        try:
            file_obj.seek(original_position)
        except (OSError, ValueError, TypeError) as restore_exc:
            raise VideoValidationError(
                "The caller-owned video file position could not be restored."
            ) from restore_exc
        raise InvalidVideoError("The video input must be a seekable binary file.") from exc
    try:
        file_obj.seek(original_position)
    except (OSError, ValueError, TypeError) as exc:
        raise VideoValidationError(
            "The caller-owned video file position could not be restored."
        ) from exc
    if (
        not isinstance(original_position, int)
        or not isinstance(size, int)
        or original_position < 0
        or size < 0
    ):
        raise InvalidVideoError("The video input reported an invalid file position.")
    return original_position, size


def _seek_checked(file_obj: BinaryIO, offset: int, file_size: int) -> None:
    if offset < 0 or offset > file_size:
        raise InvalidVideoError("A seek position is outside the input file.")
    file_obj.seek(offset)
    if file_obj.tell() != offset:
        raise InvalidVideoError("The video input did not seek to the requested position.")


def validate_video_filename(filename: str | None) -> str:
    if not isinstance(filename, str):
        raise InvalidVideoFilenameError("A video filename is required.")

    name = filename.strip()
    if (
        not name
        or len(name) > 255
        or "/" in name
        or "\\" in name
        or any(ord(char) < 32 or ord(char) == 127 for char in name)
    ):
        raise InvalidVideoFilenameError("The video filename is invalid.")

    import os
    stem, raw_extension = os.path.splitext(name)
    extension = raw_extension.casefold()
    if not extension or extension == ".":
        raise InvalidVideoFilenameError("The video filename must include an extension.")
    if not stem.strip() or stem in {".", ".."}:
        raise InvalidVideoFilenameError("The video filename is invalid.")
    if extension not in SUPPORTED_VIDEO_EXTENSIONS:
        raise UnsupportedVideoError("The video filename extension is not supported.")
    return extension


def _normalize_channel_layout(layout: object) -> tuple[str, int, str]:
    if layout is None:
        raise InvalidVideoError("The decoded channel layout is unavailable.")

    layout_name = getattr(layout, "name", None)
    channels = getattr(layout, "channels", None)
    if not isinstance(layout_name, str) or not layout_name or channels is None:
        raise InvalidVideoError("The decoded channel layout metadata is incomplete.")

    try:
        channel_count = len(channels)
    except TypeError as exc:
        raise InvalidVideoError("The decoded channel list is invalid.") from exc

    identities: list[tuple[str, str | None]] = []
    for channel in channels:
        channel_name = getattr(channel, "name", None)
        channel_description = getattr(channel, "description", None)
        if not isinstance(channel_name, str) or not channel_name:
            raise InvalidVideoError("A decoded channel identity is unavailable.")
        if channel_description is not None and not isinstance(channel_description, str):
            raise InvalidVideoError("A decoded channel description is invalid.")
        identities.append(
            (
                channel_name.upper(),
                channel_description.casefold() if channel_description else None,
            )
        )

    if layout_name == "1 channels" and channel_count == 1:
        if identities == [("NONE", None)] or identities == [("NONE", "none")]:
            return "mono", 1, layout_name
        raise InvalidVideoError("The generic mono layout has contradictory channel identity.")
    if layout_name == "mono" and channel_count == 1:
        if identities[0][0] == "FC" and identities[0][1] in (None, "front center"):
            return "mono", 1, layout_name
        raise InvalidVideoError("The mono layout does not report the FC channel identity.")
    if layout_name == "2 channels" and channel_count == 2:
        if all(identity in (("NONE", None), ("NONE", "none")) for identity in identities):
            return "stereo", 2, layout_name
        raise InvalidVideoError("The generic stereo layout has contradictory channel identities.")
    if layout_name == "stereo" and channel_count == 2:
        if identities == [("FL", None), ("FR", None)] or identities == [
            ("FL", "front left"),
            ("FR", "front right"),
        ]:
            return "stereo", 2, layout_name
        raise InvalidVideoError("The stereo layout must report FL, FR channel identities.")

    raise UnsupportedVideoError("The decoded channel layout is not supported.")


def validate_video(
    file_obj: BinaryIO,
    filename: str | None,
    policy: VideoValidationPolicy | None = None,
) -> VideoValidationResult:
    """Validate video file structure, streams, and decode a few frames to verify integrity.

    The validator never closes ``file_obj``. Its original position is restored
    after success or failure. The PyAV container is always closed before return.
    """

    active_policy = validate_video_policy(policy)
    extension = validate_video_filename(filename)
    original_position: int | None = None
    try:
        original_position, size = _file_size(file_obj)
        if size <= 0:
            raise InvalidVideoError("The video file is empty.")
        if size > active_policy.max_file_size_bytes:
            raise VideoLimitExceededError("The video file exceeds its configured size limit.")
        _seek_checked(file_obj, 0, size)

        with av.open(file_obj, mode="r", options={"err_detect": "crccheck+explode"}) as container:
            format_names = set((container.format.name or "").casefold().split(","))
            if not format_names.intersection(active_policy.allowed_containers):
                raise UnsupportedVideoError(
                    "The detected video container is not in the allowed list."
                )

            video_streams = list(container.streams.video)
            if len(video_streams) != 1:
                raise InvalidVideoError("The input must contain exactly one video stream.")

            audio_streams = list(container.streams.audio)
            if len(audio_streams) > 1:
                raise InvalidVideoError("The input must contain at most one audio stream.")

            for stream in container.streams:
                if stream.type not in ("video", "audio"):
                    raise InvalidVideoError("The input contains unsupported non-media streams.")

            video_stream = video_streams[0]
            codec_context = video_stream.codec_context
            codec_name = str(codec_context.name or "").casefold()
            if codec_name not in active_policy.allowed_video_codecs:
                raise UnsupportedVideoError("The video codec is not in the allowed list.")

            width = int(video_stream.width or codec_context.width or 0)
            height = int(video_stream.height or codec_context.height or 0)
            if width <= 0 or height <= 0:
                raise InvalidVideoError("Video dimensions could not be determined.")
            if width > active_policy.max_dimension or height > active_policy.max_dimension:
                raise VideoLimitExceededError("Video dimension exceeds the maximum allowed size.")
            if width * height > active_policy.max_pixels:
                raise VideoLimitExceededError("Video pixel count exceeds the maximum allowed size.")

            frame_rate = float(video_stream.average_rate or 0)
            if frame_rate <= 0:
                raise InvalidVideoError("Video frame rate could not be determined.")

            duration = float(video_stream.duration * video_stream.time_base) if video_stream.duration else 0.0
            if duration <= 0 and container.duration:
                duration = float(container.duration) / 1_000_000
            if duration > active_policy.max_duration_seconds:
                raise VideoLimitExceededError("Video duration exceeds the maximum allowed duration.")

            frame_count = int(video_stream.frames or 0)
            if frame_count <= 0:
                frame_count = int(duration * frame_rate)
            if frame_count > active_policy.max_frame_count:
                raise VideoLimitExceededError("Video frame count exceeds the maximum allowed frames.")

            pixel_format = str(video_stream.format.name or codec_context.pix_fmt or "").casefold()
            disposition = int(video_stream.disposition or 0)

            video_info = VideoStreamInfo(
                codec=codec_name,
                width=width,
                height=height,
                frame_rate=frame_rate,
                duration_seconds=duration,
                frame_count=frame_count,
                pixel_format=pixel_format,
                disposition=disposition,
            )

            audio_info = None
            if audio_streams:
                audio_stream = audio_streams[0]
                audio_codec_context = audio_stream.codec_context
                audio_codec_name = str(audio_codec_context.name or "").casefold()
                if audio_codec_name not in active_policy.allowed_audio_codecs:
                    raise UnsupportedVideoError("The audio codec is not in the allowed list.")

                audio_sample_rate = int(audio_stream.rate or audio_codec_context.sample_rate or 0)
                if audio_sample_rate <= 0:
                    raise InvalidVideoError("Audio sample rate could not be determined.")

                audio_channel_count = int(audio_codec_context.channels or 0)
                if audio_channel_count not in (1, 2):
                    raise UnsupportedVideoError("Only mono and stereo audio channel layouts are supported.")

                audio_layout, audio_channels, _ = _normalize_channel_layout(audio_codec_context.layout)

                audio_duration = float(audio_stream.duration * audio_stream.time_base) if audio_stream.duration else duration

                audio_info = AudioStreamInfo(
                    codec=audio_codec_name,
                    sample_rate=audio_sample_rate,
                    channel_count=audio_channels,
                    channel_layout=audio_layout,
                    duration_seconds=audio_duration,
                )

            decoded_frames = 0
            for packet in container.demux(video_stream):
                if packet.size > 0:
                    for frame in packet.decode():
                        if frame.width != width or frame.height != height:
                            raise InvalidVideoError("Decoded frame dimensions do not match stream.")
                        decoded_frames += 1
                        if decoded_frames >= 3:
                            break
                if decoded_frames >= 3:
                    break

            if decoded_frames == 0:
                raise VideoDecodeError("The video stream could not be decoded.")

        return VideoValidationResult(
            container_format=container.format.name or "unknown",
            video_stream=video_info,
            audio_stream=audio_info,
            file_size_bytes=size,
        )
    except VideoValidationError:
        raise
    except _VIDEO_DECODE_EXCEPTIONS as exc:
        raise VideoDecodeError("The video stream could not be decoded completely.") from exc
    finally:
        if original_position is not None:
            try:
                file_obj.seek(original_position)
            except (OSError, ValueError, TypeError) as exc:
                raise VideoValidationError(
                    "The caller-owned video file position could not be restored."
                ) from exc