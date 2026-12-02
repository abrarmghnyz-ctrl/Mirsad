from __future__ import annotations

import math
import os
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction
from typing import BinaryIO

import av

from backend.app.services.audio_validation import (
    AudioDecodeError,
    AudioLimitExceededError,
    AudioValidationError,
    AudioValidationPolicy,
    InvalidAudioError,
    InvalidAudioFilenameError,
    InvalidWavError,
    UnsupportedAudioError,
    _AUDIO_DECODE_EXCEPTIONS,
    _file_size,
    _normalize_channel_layout,
    _seek_checked,
    validate_audio_policy,
    validate_wav,
)


MODEL_SAMPLE_RATE = 16_000
SUPPORTED_AUDIO_EXTENSIONS = frozenset(
    {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wma"}
)


@dataclass(frozen=True)
class _AudioFormatSpec:
    container_names: frozenset[str]
    codec_names: frozenset[str]
    display_name: str


_FORMAT_SPECS = {
    ".mp3": _AudioFormatSpec(
        frozenset({"mp3"}),
        frozenset({"mp3", "mp3float"}),
        "MP3",
    ),
    ".m4a": _AudioFormatSpec(
        frozenset({"mov", "mp4", "m4a", "3gp", "3g2", "mj2"}),
        frozenset({"aac"}),
        "M4A",
    ),
    ".aac": _AudioFormatSpec(
        frozenset({"aac"}),
        frozenset({"aac"}),
        "AAC",
    ),
    ".flac": _AudioFormatSpec(
        frozenset({"flac"}),
        frozenset({"flac"}),
        "FLAC",
    ),
    ".ogg": _AudioFormatSpec(
        frozenset({"ogg"}),
        frozenset({"vorbis", "opus"}),
        "OGG",
    ),
    ".opus": _AudioFormatSpec(
        frozenset({"ogg"}),
        frozenset({"opus"}),
        "Opus",
    ),
    ".wma": _AudioFormatSpec(
        frozenset({"asf"}),
        frozenset({"wmav1", "wmav2"}),
        "WMA",
    ),
}


@dataclass(frozen=True)
class ProcessableAudio:
    audio_format: str
    codec: str
    sample_rate: int
    channel_count: int
    channel_layout: str
    decoded_samples_per_channel: int
    duration_seconds: float
    file_size_bytes: int
    data_bytes: int | None
    pcm_s16le_16khz_mono: bytearray


def validate_audio_filename(filename: str | None) -> str:
    if not isinstance(filename, str):
        raise InvalidAudioFilenameError("An audio filename is required.")

    name = filename.strip()
    if (
        not name
        or len(name) > 255
        or "/" in name
        or "\\" in name
        or any(unicodedata.category(char) == "Cc" for char in name)
    ):
        raise InvalidAudioFilenameError("The audio filename is invalid.")

    stem, raw_extension = os.path.splitext(name)
    extension = raw_extension.casefold()
    if not extension or extension == ".":
        raise InvalidAudioFilenameError("The audio filename must include an extension.")
    if not stem.strip() or stem in {".", ".."}:
        raise InvalidAudioFilenameError("The audio filename is invalid.")
    if extension not in SUPPORTED_AUDIO_EXTENSIONS:
        raise UnsupportedAudioError("The audio filename extension is not supported.")
    return extension


class _PcmCollector:
    def __init__(self, policy: AudioValidationPolicy):
        maximum_by_duration = math.ceil(
            MODEL_SAMPLE_RATE * float(policy.max_duration_seconds)
        )
        self._maximum_samples = min(
            policy.max_decoded_samples_per_channel,
            maximum_by_duration,
        )
        self._resampler = av.AudioResampler(
            format="s16",
            layout="mono",
            rate=MODEL_SAMPLE_RATE,
        )
        self._samples = 0
        self._input_samples = 0
        self._tiny_fallback_frames: list[av.AudioFrame] | None = []
        self._buffer = bytearray()

    def _append(self, frames) -> None:
        for frame in frames:
            samples = int(frame.samples)
            if samples <= 0:
                raise InvalidAudioError("The decoder produced an empty resampled frame.")
            if self._samples + samples > self._maximum_samples:
                raise AudioLimitExceededError(
                    "Resampled audio exceeds its configured duration or sample limit."
                )
            pcm = frame.to_ndarray().tobytes()
            if len(pcm) != samples * 2:
                raise AudioDecodeError("The decoder produced inconsistent resampled audio.")
            self._buffer.extend(pcm)
            self._samples += samples
        if self._samples > 0:
            self._tiny_fallback_frames = None

    def consume(self, frame: av.AudioFrame) -> None:
        self._input_samples += int(frame.samples)
        if self._tiny_fallback_frames is not None:
            if self._input_samples <= 256:
                self._tiny_fallback_frames.append(frame)
            else:
                self._tiny_fallback_frames = None
        self._append(self._resampler.resample(frame))

    def finish(self) -> bytearray:
        self._append(self._resampler.resample(None))
        if self._samples == 0 and self._input_samples > 0 and self._tiny_fallback_frames:
            fallback_resampler = av.AudioResampler(
                format="s16",
                layout="mono",
                rate=MODEL_SAMPLE_RATE,
                options={"filter_size": "1"},
            )
            for frame in self._tiny_fallback_frames:
                self._append(fallback_resampler.resample(frame))
            self._append(fallback_resampler.resample(None))
            if self._samples == 0:
                mono_resampler = av.AudioResampler(format="s16", layout="mono")
                for frame in self._tiny_fallback_frames:
                    for mono_frame in mono_resampler.resample(frame):
                        pcm = mono_frame.to_ndarray().tobytes()
                        if len(pcm) >= 2:
                            self._buffer.extend(pcm[:2])
                            self._samples += 1
                            break
                    if self._samples > 0:
                        break
        self._tiny_fallback_frames = None
        if self._samples <= 0 or len(self._buffer) != self._samples * 2:
            raise AudioDecodeError("The decoder did not produce usable audio samples.")
        return self._buffer


def _validate_metadata(container, stream, policy: AudioValidationPolicy) -> None:
    total_bytes = 0
    seen: set[int] = set()
    for metadata in (
        getattr(container, "metadata", None),
        getattr(stream, "metadata", None),
        getattr(stream.codec_context, "metadata", None),
    ):
        if metadata is None or id(metadata) in seen:
            continue
        seen.add(id(metadata))
        if not isinstance(metadata, Mapping):
            raise InvalidAudioError("Audio metadata is invalid.")
        for key, value in metadata.items():
            if not isinstance(key, str) or not isinstance(value, str):
                raise InvalidAudioError("Audio metadata contains invalid values.")
            item_bytes = len(key.encode("utf-8")) + len(value.encode("utf-8"))
            if item_bytes > policy.max_metadata_chunk_bytes:
                raise AudioLimitExceededError(
                    "An audio metadata field exceeds its configured size limit."
                )
            total_bytes += item_bytes
            if total_bytes > policy.max_total_metadata_bytes:
                raise AudioLimitExceededError(
                    "Audio metadata exceeds its configured total size limit."
                )


def _allowed_layout(
    canonical_layout: str,
    raw_layout: str,
    policy: AudioValidationPolicy,
) -> bool:
    return (
        canonical_layout in policy.allowed_channel_layouts
        or raw_layout in policy.allowed_channel_layouts
    )


def _validate_compressed_audio(
    file_obj: BinaryIO,
    extension: str,
    policy: AudioValidationPolicy,
    collector: _PcmCollector,
) -> ProcessableAudio:
    original_position: int | None = None
    try:
        original_position, file_size = _file_size(file_obj)
        if file_size <= 0:
            raise InvalidAudioError("The audio file is empty.")
        if file_size > policy.max_file_size_bytes:
            raise AudioLimitExceededError("The audio file exceeds its configured size limit.")
        _seek_checked(file_obj, 0, file_size)

        spec = _FORMAT_SPECS[extension]
        try:
            with av.open(
                file_obj,
                mode="r",
                options={"err_detect": "crccheck+explode"},
            ) as container:
                format_names = set((container.format.name or "").casefold().split(","))
                if not format_names.intersection(spec.container_names):
                    raise UnsupportedAudioError(
                        "The detected audio container does not match the filename extension."
                    )
                if len(container.streams.audio) != 1:
                    raise InvalidAudioError(
                        "The input must contain exactly one audio stream."
                    )
                for extra_stream in container.streams:
                    if extra_stream.type == "audio":
                        continue
                    if extra_stream.type == "video" and (
                        extra_stream.disposition & av.stream.Disposition.attached_pic
                    ):
                        continue
                    raise InvalidAudioError(
                        "The input contains unsupported non-audio streams."
                    )

                stream = container.streams.audio[0]
                codec_context = stream.codec_context
                codec_name = str(codec_context.name or "").casefold()
                if codec_name not in spec.codec_names:
                    raise UnsupportedAudioError(
                        "The detected audio codec does not match the filename extension."
                    )

                stream_rate = int(stream.rate or codec_context.sample_rate or 0)
                if stream_rate not in policy.allowed_sample_rates:
                    raise UnsupportedAudioError(
                        "The audio sample rate is not allowed by policy."
                    )

                codec_layout, codec_channels, _ = _normalize_channel_layout(
                    codec_context.layout
                )
                stream_layout, stream_channels, stream_layout_name = (
                    _normalize_channel_layout(stream.layout)
                )
                if codec_layout != stream_layout or codec_channels != stream_channels:
                    raise InvalidAudioError(
                        "The decoder stream channel layouts are inconsistent."
                    )
                if stream_channels not in policy.allowed_channel_counts:
                    raise UnsupportedAudioError(
                        "The audio channel count is not allowed by policy."
                    )
                if not _allowed_layout(stream_layout, stream_layout_name, policy):
                    raise UnsupportedAudioError(
                        "The audio channel layout is not allowed by policy."
                    )

                _validate_metadata(container, stream, policy)
                codec_context.options = {"err_detect": "crccheck+explode"}

                decoded_samples = 0
                packet_count = 0
                total_demux_packets = 0
                observed_layout: str | None = None
                for packet in container.demux(stream):
                    total_demux_packets += 1
                    if total_demux_packets > policy.max_audio_packet_count + 16:
                        raise AudioLimitExceededError(
                            "The audio packet count exceeds its configured limit."
                        )
                    if packet.size > 0:
                        packet_count += 1
                        if packet_count > policy.max_audio_packet_count:
                            raise AudioLimitExceededError(
                                "The audio packet count exceeds its configured limit."
                            )
                    if getattr(packet, "is_corrupt", False):
                        raise InvalidAudioError("The audio stream contains a corrupt packet.")

                    for frame in packet.decode():
                        frame_rate = int(frame.sample_rate or 0)
                        if frame_rate != stream_rate:
                            raise InvalidAudioError(
                                "A decoded frame sample rate differs from the audio stream."
                            )
                        frame_layout, frame_channels, frame_layout_name = (
                            _normalize_channel_layout(frame.layout)
                        )
                        if frame_layout != stream_layout or frame_channels != stream_channels:
                            raise InvalidAudioError(
                                "A decoded frame layout differs from the audio stream."
                            )
                        if observed_layout is not None and frame_layout != observed_layout:
                            raise InvalidAudioError(
                                "The decoded channel layout changed between frames."
                            )
                        if not _allowed_layout(frame_layout, frame_layout_name, policy):
                            raise UnsupportedAudioError(
                                "A decoded frame layout is not allowed by policy."
                            )
                        if frame.samples <= 0:
                            raise InvalidAudioError(
                                "The decoder produced a frame with no samples."
                            )

                        decoded_samples += int(frame.samples)
                        if decoded_samples > policy.max_decoded_samples_per_channel:
                            raise AudioLimitExceededError(
                                "Decoded audio exceeds its per-channel sample limit."
                            )
                        if Fraction(decoded_samples, stream_rate) > Fraction(
                            str(policy.max_duration_seconds)
                        ):
                            raise AudioLimitExceededError(
                                "Decoded audio exceeds its configured duration limit."
                            )
                        collector.consume(frame)
                        observed_layout = frame_layout
                        del frame

                if decoded_samples <= 0 or observed_layout is None:
                    raise InvalidAudioError("The audio file contains no decodable samples.")
                if packet_count <= 0:
                    raise InvalidAudioError("The audio file contains no audio packets.")
        except AudioValidationError:
            raise
        except _AUDIO_DECODE_EXCEPTIONS as exc:
            raise AudioDecodeError("The audio stream could not be decoded completely.") from exc

        return ProcessableAudio(
            audio_format=spec.display_name,
            codec=codec_name,
            sample_rate=stream_rate,
            channel_count=stream_channels,
            channel_layout=stream_layout,
            decoded_samples_per_channel=decoded_samples,
            duration_seconds=float(Fraction(decoded_samples, stream_rate)),
            file_size_bytes=file_size,
            data_bytes=None,
            pcm_s16le_16khz_mono=collector.finish(),
        )
    finally:
        if original_position is not None:
            try:
                file_obj.seek(original_position)
            except (OSError, ValueError, TypeError) as exc:
                raise AudioValidationError(
                    "The caller-owned audio file position could not be restored."
                ) from exc


def process_audio_file(
    file_obj: BinaryIO,
    filename: str | None,
    policy: AudioValidationPolicy | None,
) -> ProcessableAudio:
    active_policy = validate_audio_policy(policy)
    extension = validate_audio_filename(filename)
    collector = _PcmCollector(active_policy)

    if extension == ".wav":
        result = validate_wav(
            file_obj,
            active_policy,
            frame_consumer=collector.consume,
        )
        return ProcessableAudio(
            audio_format="WAV",
            codec="pcm_s16le",
            sample_rate=result.sample_rate,
            channel_count=result.channel_count,
            channel_layout=result.channel_layout,
            decoded_samples_per_channel=result.decoded_samples_per_channel,
            duration_seconds=result.duration_seconds,
            file_size_bytes=_file_size(file_obj)[1],
            data_bytes=result.data_bytes,
            pcm_s16le_16khz_mono=collector.finish(),
        )

    return _validate_compressed_audio(
        file_obj,
        extension,
        active_policy,
        collector,
    )
