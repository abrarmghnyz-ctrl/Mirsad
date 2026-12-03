from __future__ import annotations

import io
import math
import os
import tempfile
from dataclasses import dataclass
from fractions import Fraction
from typing import BinaryIO, Iterator

import av
import numpy as np
from PIL import Image

from backend.app.config import get_backend_settings
from backend.app.services.video_validation import (
    VideoConfigurationError,
    VideoDecodeError,
    VideoLimitExceededError,
    UnsupportedVideoError,
    VideoValidationError,
    VideoValidationPolicy,
    VideoValidationResult,
    _file_size,
    _seek_checked,
    validate_video,
    validate_video_policy,
)


VIDEO_MODEL_FRAME_RATE = 2.0
_MAX_FRAME_EXTRACT_COUNT = 50


@dataclass(frozen=True)
class ExtractedFrame:
    index: int
    timestamp_seconds: float
    image_bytes: bytes
    width: int
    height: int


@dataclass(frozen=True)
class ExtractedAudio:
    pcm_s16le_16khz_mono: bytearray
    sample_rate: int
    channel_count: int
    channel_layout: str
    duration_seconds: float
    decoded_samples_per_channel: int


@dataclass(frozen=True)
class ProcessableVideo:
    container_format: str
    video_stream: VideoValidationResult | None
    audio_stream: VideoValidationResult | None
    file_size_bytes: int
    duration_seconds: float
    extracted_frames: tuple[ExtractedFrame, ...]
    extracted_audio: ExtractedAudio | None


def _video_validation_policy(settings) -> VideoValidationPolicy:
    return VideoValidationPolicy(
        max_file_size_bytes=settings.max_video_upload_bytes,
        max_duration_seconds=settings.max_video_duration_seconds,
        max_frame_count=settings.max_video_frame_count,
        max_dimension=settings.max_video_dimension,
        max_pixels=settings.max_video_pixels,
        allowed_containers=settings.allowed_video_containers,
        allowed_video_codecs=settings.allowed_video_codecs,
        allowed_audio_codecs=settings.allowed_video_audio_codecs,
    )


def _extract_frames(container: av.container.InputContainer, video_stream: av.stream.Stream, max_frames: int) -> list[ExtractedFrame]:
    frames = []
    frame_interval = max(1, video_stream.frames // max_frames) if video_stream.frames else 30
    decoded = 0

    try:
        for packet in container.demux(video_stream):
            for frame in packet.decode():
                if decoded % frame_interval == 0 and len(frames) < max_frames:
                    img = frame.to_image()
                    if img.mode != "RGB":
                        img = img.convert("RGB")

                    buf = io.BytesIO()
                    img.save(buf, format="PNG", optimize=True)
                    img_bytes = buf.getvalue()

                    frames.append(ExtractedFrame(
                        index=decoded,
                        timestamp_seconds=float(frame.time) if frame.time else float(decoded) / frame_interval,
                        image_bytes=img_bytes,
                        width=frame.width,
                        height=frame.height,
                    ))
                decoded += 1
                if len(frames) >= max_frames:
                    break
            if len(frames) >= max_frames:
                break
    except (av.error.FFmpegError, OSError, ValueError, RuntimeError, EOFError) as exc:
        raise VideoDecodeError("Failed to extract frames from video.") from exc

    return frames


def _extract_audio(container: av.container.InputContainer, audio_stream: av.stream.Stream, video_duration: float) -> ExtractedAudio | None:
    try:
        resampler = av.AudioResampler(
            format="s16",
            layout="mono",
            rate=16000,
        )

        buffer = bytearray()
        decoded_samples = 0
        max_samples = 16000 * int(video_duration) + 16000

        codec_context = audio_stream.codec_context
        audio_layout, audio_channels, _ = _normalize_audio_layout(codec_context.layout)

        for packet in container.demux(audio_stream):
            for frame in packet.decode():
                if frame.samples <= 0:
                    continue
                resampled_frames = resampler.resample(frame)
                for rframe in resampled_frames:
                    pcm = rframe.to_ndarray().tobytes()
                    if len(pcm) != rframe.samples * 2:
                        raise VideoDecodeError("Resampled audio produced inconsistent data.")
                    buffer.extend(pcm)
                    decoded_samples += rframe.samples
                    if decoded_samples > max_samples:
                        break
            if decoded_samples > max_samples:
                break

        resampled_frames = resampler.resample(None)
        for rframe in resampled_frames:
            pcm = rframe.to_ndarray().tobytes()
            if len(pcm) != rframe.samples * 2:
                raise VideoDecodeError("Resampled audio flush produced inconsistent data.")
            buffer.extend(pcm)
            decoded_samples += rframe.samples

        if decoded_samples == 0 or len(buffer) != decoded_samples * 2:
            return None

        return ExtractedAudio(
            pcm_s16le_16khz_mono=buffer,
            sample_rate=16000,
            channel_count=1,
            channel_layout="mono",
            duration_seconds=float(decoded_samples) / 16000,
            decoded_samples_per_channel=decoded_samples,
        )
    except (av.error.FFmpegError, OSError, ValueError, RuntimeError, EOFError) as exc:
        raise VideoDecodeError("Failed to extract audio from video.") from exc


def _normalize_audio_layout(layout: object) -> tuple[str, int, str]:
    if layout is None:
        raise VideoValidationError("The decoded channel layout is unavailable.")

    layout_name = getattr(layout, "name", None)
    channels = getattr(layout, "channels", None)
    if not isinstance(layout_name, str) or not layout_name or channels is None:
        raise VideoValidationError("The decoded channel layout metadata is incomplete.")

    try:
        channel_count = len(channels)
    except TypeError as exc:
        raise VideoValidationError("The decoded channel list is invalid.") from exc

    identities: list[tuple[str, str | None]] = []
    for channel in channels:
        channel_name = getattr(channel, "name", None)
        channel_description = getattr(channel, "description", None)
        if not isinstance(channel_name, str) or not channel_name:
            raise VideoValidationError("A decoded channel identity is unavailable.")
        if channel_description is not None and not isinstance(channel_description, str):
            raise VideoValidationError("A decoded channel description is invalid.")
        identities.append(
            (
                channel_name.upper(),
                channel_description.casefold() if channel_description else None,
            )
        )

    if layout_name == "1 channels" and channel_count == 1:
        if identities == [("NONE", None)] or identities == [("NONE", "none")]:
            return "mono", 1, layout_name
        raise VideoValidationError("The generic mono layout has contradictory channel identity.")
    if layout_name == "mono" and channel_count == 1:
        if identities[0][0] == "FC" and identities[0][1] in (None, "front center"):
            return "mono", 1, layout_name
        raise VideoValidationError("The mono layout does not report the FC channel identity.")
    if layout_name == "2 channels" and channel_count == 2:
        if all(identity in (("NONE", None), ("NONE", "none")) for identity in identities):
            return "stereo", 2, layout_name
        raise VideoValidationError("The generic stereo layout has contradictory channel identities.")
    if layout_name == "stereo" and channel_count == 2:
        if identities == [("FL", None), ("FR", None)] or identities == [
            ("FL", "front left"),
            ("FR", "front right"),
        ]:
            return "stereo", 2, layout_name
        raise VideoValidationError("The stereo layout must report FL, FR channel identities.")

    raise VideoValidationError("The decoded channel layout is not supported.")


def process_video_file(
    file_obj: BinaryIO,
    filename: str | None,
    policy: VideoValidationPolicy | None = None,
) -> ProcessableVideo:
    active_policy = validate_video_policy(policy)
    extension = filename.casefold().split('.')[-1] if filename and '.' in filename else ""
    if f".{extension}" not in SUPPORTED_VIDEO_EXTENSIONS:
        raise UnsupportedVideoError("The video filename extension is not supported.")

    validation_result = validate_video(file_obj, filename, active_policy)

    original_position: int | None = None
    try:
        original_position, size = _file_size(file_obj)
        _seek_checked(file_obj, 0, size)

        with av.open(file_obj, mode="r", options={"err_detect": "crccheck+explode"}) as container:
            video_stream = container.streams.video[0]
            extracted_frames = _extract_frames(container, video_stream, active_policy.max_frame_count)

            extracted_audio = None
            if container.streams.audio:
                container.seek(0)
                audio_stream = container.streams.audio[0]
                video_duration = validation_result.video_stream.duration_seconds if validation_result.video_stream else 0
                extracted_audio = _extract_audio(container, audio_stream, video_duration)

    except VideoValidationError:
        raise
    except (av.error.FFmpegError, OSError, ValueError, RuntimeError, EOFError) as exc:
        raise VideoDecodeError("The video file could not be processed completely.") from exc
    finally:
        if original_position is not None:
            try:
                file_obj.seek(original_position)
            except (OSError, ValueError, TypeError) as exc:
                raise VideoValidationError(
                    "The caller-owned video file position could not be restored."
                ) from exc

    return ProcessableVideo(
        container_format=validation_result.container_format,
        video_stream=validation_result,
        audio_stream=validation_result,
        file_size_bytes=size,
        duration_seconds=validation_result.video_stream.duration_seconds if validation_result.video_stream else 0.0,
        extracted_frames=tuple(extracted_frames),
        extracted_audio=extracted_audio,
    )

# Export constants
SUPPORTED_VIDEO_EXTENSIONS = frozenset(
    {".mp4", ".m4v", ".mov", ".3gp", ".3g2", ".mkv", ".webm", ".avi", ".flv"}
)