import io
import math
import struct

import av
import numpy as np
import pytest

from backend.app.services.audio_formats import (
    MODEL_SAMPLE_RATE,
    SUPPORTED_AUDIO_EXTENSIONS,
    process_audio_file,
    validate_audio_filename,
)
from backend.app.services.audio_validation import (
    AudioLimitExceededError,
    AudioValidationError,
    AudioValidationPolicy,
    InvalidAudioError,
    InvalidAudioFilenameError,
    InvalidWavError,
    UnsupportedAudioError,
    UnsupportedWavError,
)


def make_policy(**overrides) -> AudioValidationPolicy:
    defaults = {
        "max_file_size_bytes": 1024 * 1024,
        "max_riff_chunk_count": 32,
        "max_audio_packet_count": 5000,
        "max_metadata_chunk_bytes": 1024,
        "max_total_metadata_bytes": 4096,
        "max_decoded_samples_per_channel": 480_000,
        "max_duration_seconds": 10.0,
        "allowed_sample_rates": frozenset({8000, 16000, 22050, 24000, 32000, 44100, 48000}),
        "allowed_channel_counts": frozenset({1, 2}),
        "allowed_channel_layouts": frozenset({"mono", "stereo"}),
    }
    defaults.update(overrides)
    return AudioValidationPolicy(**defaults)


def make_pcm_wav(*, sample_rate=16000, channels=1, duration_s=0.5, freq=440.0) -> bytes:
    n = max(1, int(sample_rate * duration_s))
    t = np.arange(n, dtype=np.float32) / sample_rate
    mono = (np.sin(2.0 * math.pi * freq * t) * 12000.0).astype("<i2")
    if channels == 2:
        interleaved = np.column_stack([mono, mono]).reshape(-1)
    else:
        interleaved = mono
    data = interleaved.tobytes()
    block_align = channels * 2
    byte_rate = sample_rate * block_align
    fmt = struct.pack("<HHIIHH", 1, channels, sample_rate, byte_rate, block_align, 16)
    body = (
        b"WAVE"
        + b"fmt "
        + struct.pack("<I", len(fmt))
        + fmt
        + b"data"
        + struct.pack("<I", len(data))
        + data
    )
    return b"RIFF" + struct.pack("<I", len(body)) + body


def encode_audio_bytes(
    *,
    container_format: str,
    codec: str,
    sample_rate: int = 16000,
    channels: int = 1,
    duration_s: float = 0.5,
    bit_rate: int | None = None,
    metadata: dict[str, str] | None = None,
) -> bytes:
    layout = "mono" if channels == 1 else "stereo"
    n = int(sample_rate * duration_s)
    t = np.arange(n, dtype=np.float32) / sample_rate
    wave = (np.sin(2.0 * math.pi * 440.0 * t) * 0.4).astype(np.float32)
    sample_fmt = "fltp" if codec in {"wmav1", "wmav2"} else "s16"
    if sample_fmt == "fltp":
        arr = np.tile(wave, (channels, 1))
    else:
        pcm = (wave * 32767.0).astype(np.int16)
        if channels == 1:
            arr = pcm.reshape(1, -1)
        else:
            arr = np.column_stack([pcm, pcm]).reshape(1, -1)

    buf = io.BytesIO()
    with av.open(buf, mode="w", format=container_format) as container:
        if metadata:
            for k, v in metadata.items():
                container.metadata[k] = v
        stream = container.add_stream(codec, rate=sample_rate)
        stream.layout = layout
        if bit_rate is not None:
            stream.bit_rate = bit_rate
        frame = av.AudioFrame.from_ndarray(arr, format=sample_fmt, layout=layout)
        frame.sample_rate = sample_rate
        for packet in stream.encode(frame):
            container.mux(packet)
        for packet in stream.encode(None):
            container.mux(packet)
    return buf.getvalue()


FORMAT_GENERATORS = [
    (".wav", "WAV", lambda: make_pcm_wav(sample_rate=16000, duration_s=0.4)),
    (".mp3", "MP3", lambda: encode_audio_bytes(container_format="mp3", codec="libmp3lame", sample_rate=16000)),
    (".m4a", "M4A", lambda: encode_audio_bytes(container_format="ipod", codec="aac", sample_rate=16000)),
    (".aac", "AAC", lambda: encode_audio_bytes(container_format="adts", codec="aac", sample_rate=16000)),
    (".flac", "FLAC", lambda: encode_audio_bytes(container_format="flac", codec="flac", sample_rate=16000)),
    (".ogg", "OGG", lambda: encode_audio_bytes(container_format="ogg", codec="libopus", sample_rate=48000)),
    (".opus", "Opus", lambda: encode_audio_bytes(container_format="opus", codec="libopus", sample_rate=48000)),
    (".wma", "WMA", lambda: encode_audio_bytes(container_format="asf", codec="wmav2", sample_rate=44100, bit_rate=64000)),
]


@pytest.mark.parametrize("ext,expected_format,builder", FORMAT_GENERATORS)
def test_all_supported_formats_decode_to_16khz_mono_pcm(ext, expected_format, builder):
    raw = builder()
    source = io.BytesIO(raw)
    source.seek(3)

    result = process_audio_file(source, f"clip{ext}", make_policy())

    assert result.audio_format == expected_format
    assert result.channel_count == 1
    assert result.channel_layout == "mono"
    assert result.duration_seconds > 0.2
    assert result.file_size_bytes == len(raw)
    assert len(result.pcm_s16le_16khz_mono) > 0
    assert len(result.pcm_s16le_16khz_mono) % 2 == 0
    expected_min_samples = int(MODEL_SAMPLE_RATE * 0.2)
    assert len(result.pcm_s16le_16khz_mono) // 2 >= expected_min_samples
    assert source.closed is False
    assert source.tell() == 3


@pytest.mark.parametrize(
    "bad_name",
    [None, "", "   ", "no_extension", ".wav", "..wav", "track.", "dir/a.wav", r"dir\a.wav", "bad\x00.wav", "a" * 252 + ".wav"],
)
def test_invalid_audio_filenames_are_rejected(bad_name):
    with pytest.raises(InvalidAudioFilenameError):
        validate_audio_filename(bad_name)


@pytest.mark.parametrize("ext", [".exe", ".txt", ".webm", ".amr", ".mp4", ".wmv"])
def test_unsupported_extensions_are_rejected(ext):
    assert ext not in SUPPORTED_AUDIO_EXTENSIONS
    with pytest.raises(UnsupportedAudioError):
        validate_audio_filename(f"sample{ext}")


def test_extension_and_content_mismatches_are_rejected():
    wav_bytes = make_pcm_wav()
    mp3_bytes = encode_audio_bytes(container_format="mp3", codec="libmp3lame")
    m4a_bytes = encode_audio_bytes(container_format="ipod", codec="aac")
    aac_bytes = encode_audio_bytes(container_format="adts", codec="aac")
    flac_bytes = encode_audio_bytes(container_format="flac", codec="flac")

    mismatches = [
        ("spoofed.wav", mp3_bytes, UnsupportedWavError),
        ("spoofed.mp3", wav_bytes, UnsupportedAudioError),
        ("spoofed.m4a", aac_bytes, UnsupportedAudioError),
        ("spoofed.aac", m4a_bytes, UnsupportedAudioError),
        ("spoofed.ogg", flac_bytes, UnsupportedAudioError),
        ("spoofed.opus", mp3_bytes, UnsupportedAudioError),
        ("spoofed.wma", flac_bytes, UnsupportedAudioError),
    ]
    for filename, payload, expected_error in mismatches:
        with pytest.raises(expected_error):
            process_audio_file(io.BytesIO(payload), filename, make_policy())


def test_mp4_with_video_stream_disguised_as_m4a_is_rejected():
    buf = io.BytesIO()
    with av.open(buf, mode="w", format="mp4") as out:
        vstream = out.add_stream("mpeg4", rate=10)
        vstream.width = 64
        vstream.height = 64
        vstream.pix_fmt = "yuv420p"
        astream = out.add_stream("aac", rate=16000)
        astream.layout = "mono"

        vframe = av.VideoFrame.from_ndarray(np.zeros((64, 64, 3), dtype=np.uint8), format="rgb24")
        for p in vstream.encode(vframe):
            out.mux(p)
        for p in vstream.encode(None):
            out.mux(p)

        pcm = np.zeros((1, 1600), dtype=np.int16)
        aframe = av.AudioFrame.from_ndarray(pcm, format="s16", layout="mono")
        aframe.sample_rate = 16000
        for p in astream.encode(aframe):
            out.mux(p)
        for p in astream.encode(None):
            out.mux(p)

    with pytest.raises(InvalidAudioError, match="non-audio"):
        process_audio_file(io.BytesIO(buf.getvalue()), "disguised.m4a", make_policy())


def test_corrupted_and_non_audio_payloads_are_rejected():
    m4a_bytes = encode_audio_bytes(container_format="ipod", codec="aac")
    flac_bytes = encode_audio_bytes(container_format="flac", codec="flac")
    aac_bytes = encode_audio_bytes(container_format="adts", codec="aac")
    ogg_bytes = encode_audio_bytes(container_format="ogg", codec="libopus", sample_rate=48000)

    # Truncated files
    for filename, truncated in [
        ("cut.m4a", m4a_bytes[: len(m4a_bytes) // 2]),
        ("cut.flac", flac_bytes[: len(flac_bytes) // 2]),
        ("cut.aac", aac_bytes[:10]),
        ("cut.ogg", ogg_bytes[: len(ogg_bytes) // 2]),
    ]:
        with pytest.raises(AudioValidationError):
            process_audio_file(io.BytesIO(truncated), filename, make_policy())

    # Empty and plain text payloads
    for ext in SUPPORTED_AUDIO_EXTENSIONS:
        with pytest.raises((InvalidAudioError, InvalidWavError)):
            process_audio_file(io.BytesIO(b""), f"empty{ext}", make_policy())
        with pytest.raises(AudioValidationError):
            process_audio_file(io.BytesIO(b"not audio content at all"), f"text{ext}", make_policy())


def test_compressed_resource_and_policy_limits_are_enforced():
    mp3_bytes = encode_audio_bytes(container_format="mp3", codec="libmp3lame", sample_rate=16000, duration_s=0.5)
    flac_meta_bytes = encode_audio_bytes(
        container_format="flac",
        codec="flac",
        sample_rate=16000,
        duration_s=0.3,
        metadata={"comment": "x" * 200},
    )

    with pytest.raises(AudioLimitExceededError, match="size limit"):
        process_audio_file(
            io.BytesIO(mp3_bytes),
            "big.mp3",
            make_policy(max_file_size_bytes=len(mp3_bytes) - 1),
        )

    with pytest.raises(AudioLimitExceededError, match="packet count"):
        process_audio_file(
            io.BytesIO(mp3_bytes),
            "manypackets.mp3",
            make_policy(max_audio_packet_count=2),
        )

    with pytest.raises(AudioLimitExceededError, match="duration limit"):
        process_audio_file(
            io.BytesIO(mp3_bytes),
            "toolong.mp3",
            make_policy(max_duration_seconds=0.1),
        )

    with pytest.raises(AudioLimitExceededError, match="sample limit"):
        process_audio_file(
            io.BytesIO(mp3_bytes),
            "manysamples.mp3",
            make_policy(max_decoded_samples_per_channel=100),
        )

    with pytest.raises(AudioLimitExceededError, match="metadata"):
        process_audio_file(
            io.BytesIO(flac_meta_bytes),
            "meta.flac",
            make_policy(max_metadata_chunk_bytes=50),
        )

    with pytest.raises(UnsupportedAudioError, match="sample rate"):
        process_audio_file(
            io.BytesIO(mp3_bytes),
            "rate.mp3",
            make_policy(allowed_sample_rates=frozenset({44100})),
        )

    with pytest.raises(UnsupportedAudioError, match="channel count"):
        process_audio_file(
            io.BytesIO(mp3_bytes),
            "chan.mp3",
            make_policy(allowed_channel_counts=frozenset({2})),
        )
