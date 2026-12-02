from __future__ import annotations

import math
import struct
from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from typing import BinaryIO

import av


class AudioValidationError(ValueError):
    """Base class for WAV validation failures."""


class AudioConfigurationError(AudioValidationError):
    """The caller supplied missing or invalid validation policy."""


class InvalidAudioError(AudioValidationError):
    """The input audio is malformed or inconsistent."""


class UnsupportedAudioError(AudioValidationError):
    """The input audio format is outside the configured allowlist."""


class InvalidAudioFilenameError(InvalidAudioError):
    """The multipart filename is missing or invalid."""


class InvalidWavError(AudioValidationError):
    """The input is structurally invalid or inconsistent."""


class UnsupportedWavError(AudioValidationError):
    """The input is outside the supported classic PCM WAV policy."""


class AudioLimitExceededError(AudioValidationError):
    """The input exceeds an explicitly configured validation limit."""


class AudioDecodeError(AudioValidationError):
    """The decoder failed or decoded samples did not match the WAV structure."""


@dataclass(frozen=True)
class AudioValidationPolicy:
    """Caller-supplied limits and allowlists; this type has no production defaults.

    Metadata byte limits apply to JUNK payload bytes. The RIFF chunk-count limit
    counts every chunk, including fmt and data.
    """

    max_file_size_bytes: int
    max_riff_chunk_count: int
    max_audio_packet_count: int
    max_metadata_chunk_bytes: int
    max_total_metadata_bytes: int
    max_decoded_samples_per_channel: int
    max_duration_seconds: int | float
    allowed_sample_rates: frozenset[int]
    allowed_channel_counts: frozenset[int]
    allowed_channel_layouts: frozenset[str]


@dataclass(frozen=True)
class AudioValidationResult:
    sample_rate: int
    channel_count: int
    channel_layout: str
    data_bytes: int
    expected_samples_per_channel: int
    decoded_samples_per_channel: int
    duration_seconds: float
    metadata_bytes: int
    riff_chunk_count: int


@dataclass(frozen=True)
class _ParsedWav:
    sample_rate: int
    channel_count: int
    byte_rate: int
    block_align: int
    bits_per_sample: int
    data_bytes: int
    metadata_bytes: int
    riff_chunk_count: int


_CLASSIC_PCM_FORMAT_TAG = 1
_PCM_S16_BITS_PER_SAMPLE = 16
_PCM_S16_BYTES_PER_SAMPLE = 2
_SUPPORTED_DECODED_SAMPLE_FORMATS = frozenset({"s16", "s16p"})
_AUDIO_DECODE_EXCEPTIONS = (
    AttributeError,
    TypeError,
    av.error.FFmpegError,
    EOFError,
    OSError,
    RuntimeError,
    ValueError,
)


def _normalize_channel_layout(layout: object) -> tuple[str, int, str]:
    if layout is None:
        raise InvalidWavError("The decoded channel layout is unavailable.")

    layout_name = getattr(layout, "name", None)
    channels = getattr(layout, "channels", None)
    if not isinstance(layout_name, str) or not layout_name or channels is None:
        raise InvalidWavError("The decoded channel layout metadata is incomplete.")

    try:
        channel_count = len(channels)
    except TypeError as exc:
        raise InvalidWavError("The decoded channel list is invalid.") from exc

    if channel_count not in (1, 2):
        raise UnsupportedWavError("Only mono and stereo channel layouts are supported.")

    identities: list[tuple[str, str | None]] = []
    for channel in channels:
        channel_name = getattr(channel, "name", None)
        channel_description = getattr(channel, "description", None)
        if not isinstance(channel_name, str) or not channel_name:
            raise InvalidWavError("A decoded channel identity is unavailable.")
        if channel_description is not None and not isinstance(channel_description, str):
            raise InvalidWavError("A decoded channel description is invalid.")
        identities.append(
            (
                channel_name.upper(),
                channel_description.casefold() if channel_description else None,
            )
        )

    if layout_name == "1 channels" and channel_count == 1:
        if identities == [("NONE", None)] or identities == [("NONE", "none")]:
            return "mono", 1, layout_name
        raise InvalidWavError("The generic mono layout has contradictory channel identity.")
    if layout_name == "mono" and channel_count == 1:
        if identities[0][0] == "FC" and identities[0][1] in (None, "front center"):
            return "mono", 1, layout_name
        raise InvalidWavError("The mono layout does not report the FC channel identity.")
    if layout_name == "2 channels" and channel_count == 2:
        if all(identity in (("NONE", None), ("NONE", "none")) for identity in identities):
            return "stereo", 2, layout_name
        raise InvalidWavError("The generic stereo layout has contradictory channel identities.")
    if layout_name == "stereo" and channel_count == 2:
        if identities == [("FL", None), ("FR", None)] or identities == [
            ("FL", "front left"),
            ("FR", "front right"),
        ]:
            return "stereo", 2, layout_name
        raise InvalidWavError("The stereo layout must report FL, FR channel identities.")

    if layout_name in {"1 channels", "mono", "2 channels", "stereo"}:
        raise InvalidWavError("The channel layout name and channel count are inconsistent.")
    raise UnsupportedWavError("The decoded channel layout is not supported.")


def validate_audio_policy(policy: AudioValidationPolicy | None) -> AudioValidationPolicy:
    if not isinstance(policy, AudioValidationPolicy):
        raise AudioConfigurationError("An AudioValidationPolicy is required.")

    positive_integers = (
        ("maximum file size", policy.max_file_size_bytes),
        ("maximum RIFF chunk count", policy.max_riff_chunk_count),
        ("maximum audio packet count", policy.max_audio_packet_count),
        (
            "maximum decoded samples per channel",
            policy.max_decoded_samples_per_channel,
        ),
    )
    for label, value in positive_integers:
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            raise AudioConfigurationError(
                f"The {label} policy value must be a positive integer."
            )

    metadata_limits = (
        ("maximum metadata chunk size", policy.max_metadata_chunk_bytes),
        ("maximum total metadata size", policy.max_total_metadata_bytes),
    )
    for label, value in metadata_limits:
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise AudioConfigurationError(
                f"The {label} policy value must be a non-negative integer."
            )

    duration = policy.max_duration_seconds
    if (
        not isinstance(duration, (int, float))
        or isinstance(duration, bool)
        or duration <= 0
        or (isinstance(duration, float) and not math.isfinite(duration))
    ):
        raise AudioConfigurationError(
            "The maximum duration policy value must be a finite positive number."
        )

    allowed_sets = (
        ("sample rates", policy.allowed_sample_rates),
        ("channel counts", policy.allowed_channel_counts),
        ("channel layouts", policy.allowed_channel_layouts),
    )
    for label, values in allowed_sets:
        if not isinstance(values, frozenset) or not values:
            raise AudioConfigurationError(
                f"The allowed {label} policy value must be a non-empty frozenset."
            )

    if any(
        not isinstance(value, int) or isinstance(value, bool) or value <= 0
        for value in policy.allowed_sample_rates
    ):
        raise AudioConfigurationError(
            "Allowed sample rates must be positive integers."
        )
    if any(
        not isinstance(value, int) or isinstance(value, bool) or value <= 0
        for value in policy.allowed_channel_counts
    ):
        raise AudioConfigurationError(
            "Allowed channel counts must be positive integers."
        )
    if any(
        not isinstance(value, str) or not value.strip()
        for value in policy.allowed_channel_layouts
    ):
        raise AudioConfigurationError(
            "Allowed channel layouts must be non-empty strings."
        )
    return policy


def _read_exact(file_obj: BinaryIO, size: int, file_size: int) -> bytes:
    position = file_obj.tell()
    if size < 0 or position < 0 or position > file_size or size > file_size - position:
        raise InvalidWavError("A RIFF field extends beyond the input file.")

    remaining = size
    result = bytearray()
    while remaining:
        chunk = file_obj.read(remaining)
        if not isinstance(chunk, (bytes, bytearray)):
            raise InvalidWavError("The WAV input must be a binary file.")
        if not chunk:
            raise InvalidWavError("The WAV input ended before a declared field.")
        if len(chunk) > remaining:
            raise InvalidWavError("The WAV input returned more bytes than requested.")
        result.extend(chunk)
        remaining -= len(chunk)
    return bytes(result)


def _seek_checked(file_obj: BinaryIO, offset: int, file_size: int) -> None:
    if offset < 0 or offset > file_size:
        raise InvalidWavError("A RIFF chunk boundary is outside the input file.")
    file_obj.seek(offset)
    if file_obj.tell() != offset:
        raise InvalidWavError("The WAV input did not seek to a RIFF chunk boundary.")


def _file_size(file_obj: BinaryIO) -> tuple[int, int]:
    if not all(callable(getattr(file_obj, name, None)) for name in ("read", "seek", "tell")):
        raise InvalidWavError("The WAV input must be a seekable binary file.")
    seekable = getattr(file_obj, "seekable", None)
    try:
        if callable(seekable) and not seekable():
            raise InvalidWavError("The WAV input must be seekable.")
        original_position = file_obj.tell()
    except (OSError, ValueError, TypeError) as exc:
        raise InvalidWavError("The WAV input must be a seekable binary file.") from exc

    try:
        file_obj.seek(0, 2)
        size = file_obj.tell()
    except (OSError, ValueError, TypeError) as exc:
        try:
            file_obj.seek(original_position)
        except (OSError, ValueError, TypeError) as restore_exc:
            raise AudioValidationError(
                "The caller-owned WAV file position could not be restored."
            ) from restore_exc
        raise InvalidWavError("The WAV input must be a seekable binary file.") from exc
    try:
        file_obj.seek(original_position)
    except (OSError, ValueError, TypeError) as exc:
        raise AudioValidationError(
            "The caller-owned WAV file position could not be restored."
        ) from exc
    if (
        not isinstance(original_position, int)
        or not isinstance(size, int)
        or original_position < 0
        or size < 0
    ):
        raise InvalidWavError("The WAV input reported an invalid file position.")
    return original_position, size


def _parse_wav(file_obj: BinaryIO, file_size: int, policy: AudioValidationPolicy) -> _ParsedWav:
    if file_size < 12:
        raise InvalidWavError("The RIFF/WAVE header is truncated.")

    _seek_checked(file_obj, 0, file_size)
    header = _read_exact(file_obj, 12, file_size)
    if header[:4] == b"RF64":
        raise UnsupportedWavError("RF64 is not supported.")
    if header[:4] != b"RIFF" or header[8:12] != b"WAVE":
        raise UnsupportedWavError("Only classic RIFF/WAVE input is supported.")

    riff_size = int.from_bytes(header[4:8], "little")
    if riff_size < 4 or riff_size != file_size - 8:
        raise InvalidWavError("The RIFF size does not match the input file size.")
    riff_end = riff_size + 8

    chunk_count = 0
    metadata_bytes = 0
    fmt_fields: tuple[int, int, int, int, int, int] | None = None
    data_bytes: int | None = None
    offset = 12

    while offset < riff_end:
        if riff_end - offset < 8:
            raise InvalidWavError("Unexplained trailing bytes follow the RIFF chunks.")

        chunk_count += 1
        if chunk_count > policy.max_riff_chunk_count:
            raise AudioLimitExceededError("The RIFF chunk count exceeds its configured limit.")

        _seek_checked(file_obj, offset, file_size)
        chunk_header = _read_exact(file_obj, 8, file_size)
        chunk_id = chunk_header[:4]
        chunk_size = int.from_bytes(chunk_header[4:8], "little")
        payload_offset = offset + 8
        remaining_in_riff = riff_end - payload_offset

        if chunk_size > remaining_in_riff:
            raise InvalidWavError("A RIFF chunk payload is truncated.")
        padded_size = chunk_size + (chunk_size & 1)
        if padded_size > remaining_in_riff:
            raise InvalidWavError("An odd-sized RIFF chunk is missing its pad byte.")
        next_offset = payload_offset + padded_size

        if chunk_id == b"fmt ":
            if fmt_fields is not None:
                raise InvalidWavError("The WAV contains multiple fmt chunks.")
            if chunk_size < 16:
                raise InvalidWavError("The PCM fmt chunk is shorter than 16 bytes.")
            if chunk_size != 16:
                raise UnsupportedWavError(
                    "Only the 16-byte classic PCM fmt structure is supported."
                )
            _seek_checked(file_obj, payload_offset, file_size)
            fmt_fields = struct.unpack("<HHIIHH", _read_exact(file_obj, 16, file_size))
        elif chunk_id == b"data":
            if data_bytes is not None:
                raise InvalidWavError("The WAV contains multiple data chunks.")
            if chunk_size == 0:
                raise InvalidWavError("The WAV data chunk is empty.")
            data_bytes = chunk_size
        elif chunk_id == b"JUNK":
            if chunk_size > policy.max_metadata_chunk_bytes:
                raise AudioLimitExceededError(
                    "A JUNK metadata chunk exceeds its configured size limit."
                )
            metadata_bytes += chunk_size
            if metadata_bytes > policy.max_total_metadata_bytes:
                raise AudioLimitExceededError(
                    "Total JUNK metadata exceeds its configured size limit."
                )
        else:
            chunk_name = chunk_id.decode("ascii", errors="replace")
            raise UnsupportedWavError(f"RIFF chunk {chunk_name!r} is not supported.")

        offset = next_offset

    if offset != riff_end:
        raise InvalidWavError("RIFF chunks do not end at the declared RIFF boundary.")
    if fmt_fields is None:
        raise InvalidWavError("The WAV is missing its fmt chunk.")
    if data_bytes is None:
        raise InvalidWavError("The WAV is missing its data chunk.")

    format_tag, channels, sample_rate, byte_rate, block_align, bits_per_sample = fmt_fields
    if format_tag != _CLASSIC_PCM_FORMAT_TAG:
        raise UnsupportedWavError("Only classic PCM format tag 1 is supported.")
    if bits_per_sample != _PCM_S16_BITS_PER_SAMPLE:
        raise UnsupportedWavError("Only signed 16-bit PCM is supported.")
    if channels <= 0 or sample_rate <= 0:
        raise InvalidWavError("The PCM channel count and sample rate must be positive.")
    expected_block_align = channels * _PCM_S16_BYTES_PER_SAMPLE
    if block_align != expected_block_align:
        raise InvalidWavError("The PCM block alignment is inconsistent.")
    if byte_rate != sample_rate * block_align:
        raise InvalidWavError("The PCM byte rate is inconsistent.")
    if data_bytes % block_align:
        raise InvalidWavError("The PCM data size is not a whole number of sample frames.")
    if sample_rate not in policy.allowed_sample_rates:
        raise UnsupportedWavError("The WAV sample rate is not allowed by policy.")
    if channels not in policy.allowed_channel_counts:
        raise UnsupportedWavError("The WAV channel count is not allowed by policy.")

    return _ParsedWav(
        sample_rate=sample_rate,
        channel_count=channels,
        byte_rate=byte_rate,
        block_align=block_align,
        bits_per_sample=bits_per_sample,
        data_bytes=data_bytes,
        metadata_bytes=metadata_bytes,
        riff_chunk_count=chunk_count,
    )


def validate_wav(
    file_obj: BinaryIO,
    policy: AudioValidationPolicy | None = None,
    *,
    frame_consumer: Callable[[av.AudioFrame], None] | None = None,
) -> AudioValidationResult:
    """Validate classic PCM s16le RIFF/WAVE and reconcile its decoded samples.

    The validator never closes ``file_obj``. Its original position is restored
    after success or failure. The PyAV container is always closed before return.
    """

    active_policy = validate_audio_policy(policy)
    if frame_consumer is not None and not callable(frame_consumer):
        raise AudioConfigurationError("The WAV frame consumer must be callable.")
    original_position: int | None = None
    try:
        original_position, size = _file_size(file_obj)
        if size > active_policy.max_file_size_bytes:
            raise AudioLimitExceededError("The WAV file exceeds its configured size limit.")

        parsed = _parse_wav(file_obj, size, active_policy)
        expected_samples = parsed.data_bytes // parsed.block_align
        if expected_samples > active_policy.max_decoded_samples_per_channel:
            raise AudioLimitExceededError(
                "The WAV exceeds its configured decoded-sample limit."
            )

        expected_duration = Fraction(expected_samples, parsed.sample_rate)
        duration_limit = Fraction(str(active_policy.max_duration_seconds))
        if expected_duration > duration_limit:
            raise AudioLimitExceededError(
                "The WAV exceeds its configured duration limit."
            )

        try:
            _seek_checked(file_obj, 0, size)
            with av.open(file_obj, mode="r") as container:
                if container.format.name != "wav":
                    raise UnsupportedWavError("PyAV did not identify a WAV container.")
                if len(container.streams.audio) != 1:
                    raise InvalidWavError("The WAV must contain exactly one audio stream.")

                stream = container.streams.audio[0]
                codec_context = stream.codec_context
                if codec_context.name != "pcm_s16le":
                    raise UnsupportedWavError("The decoded WAV codec is not pcm_s16le.")
                stream_rate = stream.rate or codec_context.sample_rate
                codec_layout, codec_channels, _ = _normalize_channel_layout(
                    codec_context.layout
                )
                stream_layout, stream_channels, _ = _normalize_channel_layout(
                    stream.layout
                )
                if stream_rate != parsed.sample_rate:
                    raise InvalidWavError("The decoded stream properties do not match fmt.")
                if codec_layout != stream_layout or codec_channels != stream_channels:
                    raise InvalidWavError(
                        "The PyAV stream layout properties are inconsistent."
                    )
                if codec_channels != parsed.channel_count:
                    raise InvalidWavError("The decoded stream channel count does not match fmt.")

                decoded_samples = 0
                observed_layout: str | None = None
                for frame in container.decode(stream):
                    frame_rate = int(frame.sample_rate or 0)
                    if frame_rate != parsed.sample_rate:
                        raise InvalidWavError(
                            "A decoded frame sample rate does not match the WAV fmt chunk."
                        )
                    frame_layout, frame_channels, frame_layout_name = (
                        _normalize_channel_layout(frame.layout)
                    )
                    if observed_layout is not None and frame_layout != observed_layout:
                        raise InvalidWavError(
                            "The decoded channel layout changed between frames."
                        )
                    if frame_layout != stream_layout:
                        raise InvalidWavError(
                            "A decoded frame channel layout does not match the stream layout."
                        )
                    if frame_channels != parsed.channel_count:
                        raise InvalidWavError(
                            "A decoded frame channel count does not match the WAV fmt chunk."
                        )
                    if (
                        frame_layout not in active_policy.allowed_channel_layouts
                        and frame_layout_name not in active_policy.allowed_channel_layouts
                    ):
                        raise UnsupportedWavError(
                            "A decoded frame channel layout is not allowed by policy."
                        )
                    observed_layout = frame_layout
                    if frame.format.name not in _SUPPORTED_DECODED_SAMPLE_FORMATS:
                        raise UnsupportedWavError(
                            "PyAV produced an unsupported decoded PCM sample format."
                        )
                    if frame.samples <= 0:
                        raise InvalidWavError("PyAV produced a frame with no samples.")

                    decoded_samples += int(frame.samples)
                    if decoded_samples > active_policy.max_decoded_samples_per_channel:
                        raise AudioLimitExceededError(
                            "Decoded samples exceed the configured per-channel limit."
                        )
                    if decoded_samples > expected_samples:
                        raise AudioDecodeError(
                            "PyAV decoded more samples than the RIFF data chunk declares."
                        )
                    if Fraction(decoded_samples, parsed.sample_rate) > duration_limit:
                        raise AudioLimitExceededError(
                            "Decoded audio exceeds the configured duration limit."
                        )
                    if frame_consumer is not None:
                        frame_consumer(frame)
                    del frame
        except AudioValidationError:
            raise
        except _AUDIO_DECODE_EXCEPTIONS as exc:
            raise AudioDecodeError("PyAV could not decode the complete WAV stream.") from exc

        if decoded_samples != expected_samples:
            raise AudioDecodeError(
                "Decoded samples per channel do not match the RIFF data chunk."
            )
        if observed_layout is None:
            raise AudioDecodeError("PyAV did not produce any decoded audio frames.")

        return AudioValidationResult(
            sample_rate=parsed.sample_rate,
            channel_count=parsed.channel_count,
            channel_layout=observed_layout,
            data_bytes=parsed.data_bytes,
            expected_samples_per_channel=expected_samples,
            decoded_samples_per_channel=decoded_samples,
            duration_seconds=float(Fraction(decoded_samples, parsed.sample_rate)),
            metadata_bytes=parsed.metadata_bytes,
            riff_chunk_count=parsed.riff_chunk_count,
        )
    finally:
        if original_position is not None:
            try:
                file_obj.seek(original_position)
            except (OSError, ValueError, TypeError) as exc:
                raise AudioValidationError(
                    "The caller-owned WAV file position could not be restored."
                ) from exc
