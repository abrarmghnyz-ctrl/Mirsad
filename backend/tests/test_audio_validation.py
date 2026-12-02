import io
import math
import struct
from types import SimpleNamespace

import av
import pytest

from backend.app.services.audio_validation import (
    AudioConfigurationError,
    AudioDecodeError,
    AudioLimitExceededError,
    AudioValidationPolicy,
    InvalidWavError,
    UnsupportedWavError,
    validate_wav,
)


# These deliberately small values are test-only and are not production limits.
TEST_POLICY_VALUES = {
    "max_file_size_bytes": 4096,
    "max_riff_chunk_count": 8,
    "max_audio_packet_count": 64,
    "max_metadata_chunk_bytes": 128,
    "max_total_metadata_bytes": 256,
    "max_decoded_samples_per_channel": 1000,
    "max_duration_seconds": 1.0,
    "allowed_sample_rates": frozenset({8000}),
    "allowed_channel_counts": frozenset({1, 2}),
    "allowed_channel_layouts": frozenset(
        {"1 channels", "2 channels", "mono", "stereo"}
    ),
}


def make_policy(**overrides):
    values = {**TEST_POLICY_VALUES, **overrides}
    return AudioValidationPolicy(**values)


def make_fmt(
    *,
    format_tag=1,
    channels=1,
    sample_rate=8000,
    byte_rate=None,
    block_align=None,
    bits_per_sample=16,
    extension=b"",
):
    if block_align is None:
        block_align = channels * ((bits_per_sample + 7) // 8)
    if byte_rate is None:
        byte_rate = sample_rate * block_align
    return (
        struct.pack(
            "<HHIIHH",
            format_tag,
            channels,
            sample_rate,
            byte_rate,
            block_align,
            bits_per_sample,
        )
        + extension
    )


def make_chunk(chunk_id, payload, *, pad=True, declared_size=None):
    size = len(payload) if declared_size is None else declared_size
    padding = b"\xA5" if pad and size % 2 else b""
    return chunk_id + struct.pack("<I", size) + payload + padding


def make_wav(chunks, *, riff_size_delta=0, prefix=b"RIFF", trailing=b""):
    body = b"WAVE" + b"".join(chunks)
    declared_size = len(body) + riff_size_delta
    return prefix + struct.pack("<I", declared_size) + body + trailing


def valid_wav(*, samples=4, channels=1, sample_rate=8000, fmt_chunk=None):
    if fmt_chunk is None:
        fmt_chunk = make_chunk(
            b"fmt ",
            make_fmt(channels=channels, sample_rate=sample_rate),
        )
    data = b"\x00\x00" * samples * channels
    return make_wav([fmt_chunk, make_chunk(b"data", data)])


def test_valid_classic_pcm_s16le_and_caller_file_ownership():
    source = io.BytesIO(valid_wav(samples=8))
    source.seek(5)

    result = validate_wav(source, make_policy())

    assert result.sample_rate == 8000
    assert result.channel_count == 1
    assert result.expected_samples_per_channel == 8
    assert result.decoded_samples_per_channel == 8
    assert result.duration_seconds == 8 / 8000
    assert result.riff_chunk_count == 2
    assert source.closed is False
    assert source.tell() == 5
    source.seek(0)
    assert source.read(4) == b"RIFF"


@pytest.mark.parametrize(
    ("channels", "sample_rate", "layout"),
    [(1, 8000, "mono"), (2, 16000, "stereo")],
)
def test_real_pyav_decodes_classic_pcm_stream_properties(
    channels, sample_rate, layout
):
    wav_bytes = valid_wav(samples=16, channels=channels, sample_rate=sample_rate)
    policy = make_policy(
        allowed_sample_rates=frozenset({sample_rate}),
        allowed_channel_counts=frozenset({channels}),
        allowed_channel_layouts=frozenset({layout, f"{channels} channels"}),
    )

    with av.open(io.BytesIO(wav_bytes), mode="r") as container:
        stream = container.streams.audio[0]
        frame = next(container.decode(stream))
        generic_layout = f"{channels} channels"
        assert stream.layout.name == generic_layout
        assert stream.codec_context.layout.name == generic_layout
        assert frame.layout.name == generic_layout
        assert len(stream.layout.channels) == channels
        assert all(channel.name == "NONE" for channel in frame.layout.channels)

    source = io.BytesIO(wav_bytes)
    result = validate_wav(source, policy)

    assert result.sample_rate == sample_rate
    assert result.channel_count == channels
    assert result.channel_layout == layout
    assert result.decoded_samples_per_channel == 16
    assert result.duration_seconds == 16 / sample_rate
    assert source.closed is False


def test_valid_junk_chunks_before_and_after_data():
    data = b"\x00\x00" * 4
    wav_bytes = make_wav(
        [
            make_chunk(b"JUNK", b"before"),
            make_chunk(b"fmt ", make_fmt()),
            make_chunk(b"data", data),
            make_chunk(b"JUNK", b"after"),
        ]
    )

    result = validate_wav(io.BytesIO(wav_bytes), make_policy())

    assert result.decoded_samples_per_channel == 4
    assert result.metadata_bytes == len(b"before") + len(b"after")
    assert result.riff_chunk_count == 4


def test_generic_pyav_layout_remains_allowed_by_existing_alias_policy():
    policy = make_policy(allowed_channel_layouts=frozenset({"1 channels"}))

    result = validate_wav(io.BytesIO(valid_wav(samples=4)), policy)

    assert result.channel_layout == "mono"


def test_odd_sized_junk_accepts_nonzero_padding_byte():
    wav_bytes = make_wav(
        [
            make_chunk(b"JUNK", b"abc"),
            make_chunk(b"fmt ", make_fmt()),
            make_chunk(b"data", b"\x00\x00" * 4),
        ]
    )

    result = validate_wav(io.BytesIO(wav_bytes), make_policy())

    assert result.metadata_bytes == 3
    assert result.decoded_samples_per_channel == 4


def test_odd_sized_junk_without_padding_is_rejected():
    wav_bytes = make_wav(
        [
            make_chunk(b"JUNK", b"abc", pad=False),
            make_chunk(b"fmt ", make_fmt()),
            make_chunk(b"data", b"\x00\x00" * 4),
        ]
    )

    with pytest.raises(InvalidWavError):
        validate_wav(io.BytesIO(wav_bytes), make_policy())


@pytest.mark.parametrize("riff_size_delta", [-1, 1])
def test_incorrect_riff_size_is_rejected(riff_size_delta):
    wav_bytes = make_wav(
        [make_chunk(b"fmt ", make_fmt()), make_chunk(b"data", b"\x00\x00" * 4)],
        riff_size_delta=riff_size_delta,
    )

    with pytest.raises(InvalidWavError, match="RIFF size"):
        validate_wav(io.BytesIO(wav_bytes), make_policy())


def test_truncated_riff_header_is_rejected():
    with pytest.raises(InvalidWavError, match="header is truncated"):
        validate_wav(io.BytesIO(b"RIFF\x04\x00"), make_policy())


def test_truncated_chunk_payload_is_rejected_even_when_riff_size_matches():
    wav_bytes = valid_wav(samples=4)[:-2]
    wav_bytes = wav_bytes[:4] + struct.pack("<I", len(wav_bytes) - 8) + wav_bytes[8:]

    with pytest.raises(InvalidWavError, match="payload is truncated"):
        validate_wav(io.BytesIO(wav_bytes), make_policy())


def test_truncated_chunk_header_is_rejected():
    wav_bytes = valid_wav() + b"JUNK"
    wav_bytes = wav_bytes[:4] + struct.pack("<I", len(wav_bytes) - 8) + wav_bytes[8:]

    with pytest.raises(InvalidWavError, match="trailing bytes"):
        validate_wav(io.BytesIO(wav_bytes), make_policy())


def test_data_chunk_larger_than_available_payload_is_rejected():
    wav_bytes = make_wav(
        [
            make_chunk(b"fmt ", make_fmt()),
            make_chunk(b"data", b"\x00\x00" * 4, declared_size=10),
        ]
    )
    wav_bytes = wav_bytes[:4] + struct.pack("<I", len(wav_bytes) - 8) + wav_bytes[8:]

    with pytest.raises(InvalidWavError, match="payload is truncated"):
        validate_wav(io.BytesIO(wav_bytes), make_policy())


def test_data_chunk_smaller_than_payload_leaves_unexplained_bytes():
    wav_bytes = make_wav(
        [
            make_chunk(b"fmt ", make_fmt()),
            make_chunk(b"data", b"\x00\x00" * 4, declared_size=6),
        ]
    )

    with pytest.raises(InvalidWavError):
        validate_wav(io.BytesIO(wav_bytes), make_policy())


def test_multiple_data_chunks_are_rejected():
    wav_bytes = make_wav(
        [
            make_chunk(b"fmt ", make_fmt()),
            make_chunk(b"data", b"\x00\x00" * 2),
            make_chunk(b"data", b"\x00\x00" * 2),
        ]
    )

    with pytest.raises(InvalidWavError, match="multiple data"):
        validate_wav(io.BytesIO(wav_bytes), make_policy())


@pytest.mark.parametrize(
    "chunks",
    [
        [make_chunk(b"data", b"\x00\x00" * 4)],
        [make_chunk(b"fmt ", make_fmt())],
    ],
)
def test_missing_fmt_or_data_is_rejected(chunks):
    with pytest.raises(InvalidWavError):
        validate_wav(io.BytesIO(make_wav(chunks)), make_policy())


@pytest.mark.parametrize(
    "chunks",
    [
        [
            make_chunk(b"fmt ", make_fmt()),
            make_chunk(b"fmt ", make_fmt()),
            make_chunk(b"data", b"\x00\x00" * 4),
        ],
        [
            make_chunk(b"fmt ", make_fmt()),
            make_chunk(b"data", b"\x00\x00" * 4),
            make_chunk(b"data", b"\x00\x00" * 4),
        ],
    ],
)
def test_duplicate_fmt_or_data_is_rejected(chunks):
    with pytest.raises(InvalidWavError, match="multiple"):
        validate_wav(io.BytesIO(make_wav(chunks)), make_policy())


def test_empty_data_is_rejected():
    wav_bytes = make_wav(
        [make_chunk(b"fmt ", make_fmt()), make_chunk(b"data", b"")]
    )

    with pytest.raises(InvalidWavError, match="empty"):
        validate_wav(io.BytesIO(wav_bytes), make_policy())


@pytest.mark.parametrize(
    ("fmt_payload", "error"),
    [
        (make_fmt(format_tag=3, bits_per_sample=32), UnsupportedWavError),
        (make_fmt(bits_per_sample=8), UnsupportedWavError),
        (make_fmt(byte_rate=1), InvalidWavError),
        (make_fmt(block_align=1), InvalidWavError),
        (make_fmt(extension=b"\x00\x00"), UnsupportedWavError),
        (make_fmt(format_tag=0xFFFE, extension=b"\x00" * 22), UnsupportedWavError),
    ],
)
def test_unsupported_or_inconsistent_fmt_is_rejected(fmt_payload, error):
    wav_bytes = make_wav(
        [
            make_chunk(b"fmt ", fmt_payload),
            make_chunk(b"data", b"\x00\x00" * 4),
        ]
    )

    with pytest.raises(error):
        validate_wav(io.BytesIO(wav_bytes), make_policy())


def test_rf64_is_rejected():
    wav_bytes = valid_wav()
    rf64 = b"RF64" + wav_bytes[4:]

    with pytest.raises(UnsupportedWavError, match="RF64"):
        validate_wav(io.BytesIO(rf64), make_policy())


@pytest.mark.parametrize("chunk_id", [b"LIST", b"abcd"])
def test_list_and_unknown_chunks_are_rejected(chunk_id):
    wav_bytes = make_wav(
        [
            make_chunk(b"fmt ", make_fmt()),
            make_chunk(chunk_id, b"metadata"),
            make_chunk(b"data", b"\x00\x00" * 4),
        ]
    )

    with pytest.raises(UnsupportedWavError):
        validate_wav(io.BytesIO(wav_bytes), make_policy())


def test_bytes_after_declared_riff_are_rejected():
    wav_bytes = valid_wav() + b"tail"

    with pytest.raises(InvalidWavError, match="RIFF size"):
        validate_wav(io.BytesIO(wav_bytes), make_policy())


def test_file_size_limit_is_enforced():
    wav_bytes = valid_wav(samples=8)

    with pytest.raises(AudioLimitExceededError, match="file"):
        validate_wav(
            io.BytesIO(wav_bytes),
            make_policy(max_file_size_bytes=len(wav_bytes) - 1),
        )


def test_chunk_count_limit_is_enforced():
    wav_bytes = make_wav(
        [
            make_chunk(b"fmt ", make_fmt()),
            make_chunk(b"JUNK", b"x"),
            make_chunk(b"data", b"\x00\x00" * 4),
        ]
    )

    with pytest.raises(AudioLimitExceededError, match="chunk count"):
        validate_wav(io.BytesIO(wav_bytes), make_policy(max_riff_chunk_count=2))


@pytest.mark.parametrize(
    ("max_metadata_chunk_bytes", "max_total_metadata_bytes"),
    [(2, 20), (20, 2)],
)
def test_metadata_limits_are_enforced(
    max_metadata_chunk_bytes,
    max_total_metadata_bytes,
):
    wav_bytes = make_wav(
        [
            make_chunk(b"fmt ", make_fmt()),
            make_chunk(b"JUNK", b"1234"),
            make_chunk(b"data", b"\x00\x00" * 4),
        ]
    )

    with pytest.raises(AudioLimitExceededError, match="metadata"):
        validate_wav(
            io.BytesIO(wav_bytes),
            make_policy(
                max_metadata_chunk_bytes=max_metadata_chunk_bytes,
                max_total_metadata_bytes=max_total_metadata_bytes,
            ),
        )


def test_zero_metadata_limits_reject_nonempty_junk():
    wav_bytes = make_wav(
        [
            make_chunk(b"fmt ", make_fmt()),
            make_chunk(b"JUNK", b"x"),
            make_chunk(b"data", b"\x00\x00" * 4),
        ]
    )

    with pytest.raises(AudioLimitExceededError, match="metadata"):
        validate_wav(
            io.BytesIO(wav_bytes),
            make_policy(
                max_metadata_chunk_bytes=0,
                max_total_metadata_bytes=0,
            ),
        )


@pytest.mark.parametrize(
    ("policy_update", "message"),
    [
        ({"allowed_sample_rates": frozenset({16000})}, "sample rate"),
        ({"allowed_channel_counts": frozenset({2})}, "channel count"),
        ({"max_decoded_samples_per_channel": 3}, "sample"),
        ({"max_duration_seconds": 3 / 8000}, "duration"),
    ],
)
def test_sample_rate_channel_and_decode_limits(policy_update, message):
    wav_bytes = valid_wav(samples=4)

    with pytest.raises((UnsupportedWavError, AudioLimitExceededError), match=message):
        validate_wav(io.BytesIO(wav_bytes), make_policy(**policy_update))


def test_missing_policy_is_a_configuration_error():
    with pytest.raises(AudioConfigurationError, match="required"):
        validate_wav(io.BytesIO(valid_wav()))


@pytest.mark.parametrize(
    "policy_update",
    [
        {"max_file_size_bytes": 0},
        {"max_riff_chunk_count": True},
        {"max_metadata_chunk_bytes": -1},
        {"max_total_metadata_bytes": -1},
        {"max_decoded_samples_per_channel": 0},
        {"max_duration_seconds": math.inf},
        {"allowed_sample_rates": frozenset()},
        {"allowed_channel_counts": frozenset({True})},
        {"allowed_channel_layouts": frozenset({""})},
    ],
)
def test_invalid_policy_values_are_configuration_errors(policy_update):
    with pytest.raises(AudioConfigurationError):
        validate_wav(io.BytesIO(valid_wav()), make_policy(**policy_update))


def make_fake_layout(name, identities):
    return SimpleNamespace(
        name=name,
        channels=[
            SimpleNamespace(name=channel_name, description=description)
            for channel_name, description in identities
        ],
    )


class FakeFrame:
    def __init__(
        self,
        samples,
        *,
        rate=8000,
        channels=1,
        layout="1 channels",
        channel_identities=None,
    ):
        self.samples = samples
        self.sample_rate = rate
        if isinstance(layout, str):
            if channel_identities is None:
                if layout == "mono":
                    channel_identities = [("FC", "front center")]
                elif layout == "stereo":
                    channel_identities = [("FL", "front left"), ("FR", "front right")]
                else:
                    channel_identities = [("NONE", "none")] * channels
            self.layout = make_fake_layout(layout, channel_identities)
        else:
            self.layout = layout
        self.format = SimpleNamespace(name="s16")


class FakeContainer:
    def __init__(self, frames):
        layout = make_fake_layout("1 channels", [("NONE", "none")])
        stream = SimpleNamespace(
            rate=8000,
            layout=layout,
            codec_context=SimpleNamespace(
                name="pcm_s16le",
                sample_rate=8000,
                layout=layout,
            ),
        )
        self.streams = SimpleNamespace(audio=[stream])
        self.format = SimpleNamespace(name="wav")
        self.frames = frames
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()

    def close(self):
        self.closed = True

    def decode(self, _stream):
        yield from self.frames


def frame_with_format(format_name):
    frame = FakeFrame(4)
    frame.format.name = format_name
    return frame


def test_decoded_sample_count_mismatch_closes_container_and_preserves_input(
    monkeypatch,
):
    container = FakeContainer([FakeFrame(3)])
    monkeypatch.setattr(
        "backend.app.services.audio_validation.av.open",
        lambda *_args, **_kwargs: container,
    )
    source = io.BytesIO(valid_wav(samples=4))
    source.seek(3)

    with pytest.raises(AudioDecodeError, match="do not match"):
        validate_wav(source, make_policy())

    assert container.closed is True
    assert source.closed is False
    assert source.tell() == 3


def test_success_closes_container_but_preserves_caller_owned_input(monkeypatch):
    container = FakeContainer([FakeFrame(4)])
    monkeypatch.setattr(
        "backend.app.services.audio_validation.av.open",
        lambda *_args, **_kwargs: container,
    )
    source = io.BytesIO(valid_wav(samples=4))
    source.seek(2)

    result = validate_wav(source, make_policy())

    assert result.decoded_samples_per_channel == 4
    assert container.closed is True
    assert source.closed is False
    assert source.tell() == 2


def test_decoded_sample_count_overrun_is_rejected(monkeypatch):
    container = FakeContainer([FakeFrame(5)])
    monkeypatch.setattr(
        "backend.app.services.audio_validation.av.open",
        lambda *_args, **_kwargs: container,
    )

    with pytest.raises(AudioDecodeError, match="more samples"):
        validate_wav(io.BytesIO(valid_wav(samples=4)), make_policy())
    assert container.closed is True


@pytest.mark.parametrize(
    ("frame", "error"),
    [
        (FakeFrame(4, rate=16000), InvalidWavError),
        (FakeFrame(4, channels=2, layout="2 channels"), InvalidWavError),
        (FakeFrame(4, layout="unsupported layout"), UnsupportedWavError),
        (frame_with_format("s32"), UnsupportedWavError),
    ],
)
def test_decoded_frame_properties_must_match_policy(monkeypatch, frame, error):
    container = FakeContainer([frame])
    monkeypatch.setattr(
        "backend.app.services.audio_validation.av.open",
        lambda *_args, **_kwargs: container,
    )

    with pytest.raises(error):
        validate_wav(io.BytesIO(valid_wav(samples=4)), make_policy())
    assert container.closed is True


def test_stream_codec_must_match_classic_pcm(monkeypatch):
    container = FakeContainer([FakeFrame(4)])
    container.streams.audio[0].codec_context.name = "pcm_f32le"
    monkeypatch.setattr(
        "backend.app.services.audio_validation.av.open",
        lambda *_args, **_kwargs: container,
    )

    with pytest.raises(UnsupportedWavError, match="pcm_s16le"):
        validate_wav(io.BytesIO(valid_wav(samples=4)), make_policy())
    assert container.closed is True


def test_three_channel_wav_is_rejected_before_pyav(monkeypatch):
    monkeypatch.setattr(
        "backend.app.services.audio_validation.av.open",
        lambda *_args, **_kwargs: pytest.fail("three-channel WAV must be rejected"),
    )

    with pytest.raises(UnsupportedWavError, match="channel count"):
        validate_wav(
            io.BytesIO(valid_wav(samples=4, channels=3)),
            make_policy(),
        )


@pytest.mark.parametrize(
    "missing_property",
    ["codec_context", "stream", "codec_channels", "stream_channels"],
)
def test_missing_stream_layout_metadata_is_rejected(monkeypatch, missing_property):
    container = FakeContainer([FakeFrame(4)])
    if missing_property == "codec_context":
        container.streams.audio[0].codec_context.layout = None
    elif missing_property == "stream":
        container.streams.audio[0].layout = None
    elif missing_property == "codec_channels":
        container.streams.audio[0].codec_context.layout = SimpleNamespace(
            name="1 channels"
        )
    else:
        container.streams.audio[0].layout = SimpleNamespace(name="1 channels")
    monkeypatch.setattr(
        "backend.app.services.audio_validation.av.open",
        lambda *_args, **_kwargs: container,
    )

    with pytest.raises(InvalidWavError, match="layout"):
        validate_wav(io.BytesIO(valid_wav(samples=4)), make_policy())
    assert container.closed is True


def test_inconsistent_stream_channel_count_is_rejected(monkeypatch):
    stereo_layout = make_fake_layout(
        "2 channels",
        [("NONE", "none"), ("NONE", "none")],
    )
    container = FakeContainer([FakeFrame(4)])
    container.streams.audio[0].codec_context.layout = stereo_layout
    container.streams.audio[0].layout = stereo_layout
    monkeypatch.setattr(
        "backend.app.services.audio_validation.av.open",
        lambda *_args, **_kwargs: container,
    )

    with pytest.raises(InvalidWavError, match="stream channel count"):
        validate_wav(io.BytesIO(valid_wav(samples=4)), make_policy())
    assert container.closed is True


def test_contradictory_stream_layout_metadata_is_rejected(monkeypatch):
    container = FakeContainer([FakeFrame(4)])
    container.streams.audio[0].codec_context.layout = make_fake_layout(
        "1 channels",
        [("FC", "front center")],
    )
    monkeypatch.setattr(
        "backend.app.services.audio_validation.av.open",
        lambda *_args, **_kwargs: container,
    )

    with pytest.raises(InvalidWavError, match="contradictory"):
        validate_wav(io.BytesIO(valid_wav(samples=4)), make_policy())
    assert container.closed is True


def test_stream_layout_properties_must_normalize_to_the_same_value(monkeypatch):
    container = FakeContainer([FakeFrame(4)])
    container.streams.audio[0].codec_context.layout = make_fake_layout(
        "mono",
        [("FC", "front center")],
    )
    container.streams.audio[0].layout = make_fake_layout(
        "2 channels",
        [("NONE", "none"), ("NONE", "none")],
    )
    monkeypatch.setattr(
        "backend.app.services.audio_validation.av.open",
        lambda *_args, **_kwargs: container,
    )

    with pytest.raises(InvalidWavError, match="stream layout properties"):
        validate_wav(io.BytesIO(valid_wav(samples=4)), make_policy())
    assert container.closed is True


def test_stream_and_frame_generic_and_explicit_layouts_normalize_consistently(
    monkeypatch,
):
    container = FakeContainer([FakeFrame(4)])
    container.streams.audio[0].codec_context.layout = make_fake_layout(
        "mono",
        [("FC", "front center")],
    )
    monkeypatch.setattr(
        "backend.app.services.audio_validation.av.open",
        lambda *_args, **_kwargs: container,
    )

    result = validate_wav(io.BytesIO(valid_wav(samples=4)), make_policy())

    assert result.channel_layout == "mono"


@pytest.mark.parametrize(
    ("channels", "layout_name", "identities", "canonical"),
    [
        (1, "mono", [("FC", "front center")], "mono"),
        (2, "stereo", [("FL", "front left"), ("FR", "front right")], "stereo"),
    ],
)
def test_explicit_pyav_layouts_require_expected_channel_identities(
    monkeypatch, channels, layout_name, identities, canonical
):
    explicit_layout = make_fake_layout(layout_name, identities)
    frame = FakeFrame(4, channels=channels, layout=explicit_layout)
    container = FakeContainer([frame])
    container.streams.audio[0].layout = explicit_layout
    container.streams.audio[0].codec_context.layout = explicit_layout
    monkeypatch.setattr(
        "backend.app.services.audio_validation.av.open",
        lambda *_args, **_kwargs: container,
    )

    result = validate_wav(
        io.BytesIO(valid_wav(samples=4, channels=channels)),
        make_policy(),
    )

    assert result.channel_layout == canonical


@pytest.mark.parametrize(
    ("layout_name", "identities"),
    [
        ("mono", [("FL", "front left")]),
        ("stereo", [("FR", "front right"), ("FL", "front left")]),
    ],
)
def test_explicit_layouts_with_contradictory_channel_identities_are_rejected(
    monkeypatch, layout_name, identities
):
    channels = len(identities)
    explicit_layout = make_fake_layout(layout_name, identities)
    container = FakeContainer(
        [FakeFrame(4, channels=channels, layout=explicit_layout)]
    )
    container.streams.audio[0].layout = explicit_layout
    container.streams.audio[0].codec_context.layout = explicit_layout
    monkeypatch.setattr(
        "backend.app.services.audio_validation.av.open",
        lambda *_args, **_kwargs: container,
    )

    with pytest.raises(InvalidWavError, match="channel identit"):
        validate_wav(
            io.BytesIO(valid_wav(samples=4, channels=channels)),
            make_policy(),
        )
    assert container.closed is True


@pytest.mark.parametrize(
    "frame_layout",
    [
        None,
        make_fake_layout("1 channels", [("FC", "front center")]),
        SimpleNamespace(name="1 channels"),
    ],
)
def test_missing_or_contradictory_frame_layout_metadata_is_rejected(
    monkeypatch, frame_layout
):
    container = FakeContainer([FakeFrame(4, layout=frame_layout)])
    monkeypatch.setattr(
        "backend.app.services.audio_validation.av.open",
        lambda *_args, **_kwargs: container,
    )

    with pytest.raises(InvalidWavError, match="layout|channel"):
        validate_wav(io.BytesIO(valid_wav(samples=4)), make_policy())
    assert container.closed is True


def test_channel_layout_change_across_decoded_frames_is_rejected(monkeypatch):
    container = FakeContainer(
        [
            FakeFrame(2),
            FakeFrame(2, channels=2, layout="2 channels"),
        ]
    )
    monkeypatch.setattr(
        "backend.app.services.audio_validation.av.open",
        lambda *_args, **_kwargs: container,
    )

    with pytest.raises(InvalidWavError, match="changed between frames"):
        validate_wav(io.BytesIO(valid_wav(samples=4)), make_policy())
    assert container.closed is True


def test_decoder_failure_after_partial_output_discards_result_and_closes(
    monkeypatch,
):
    class FailingContainer(FakeContainer):
        def decode(self, _stream):
            yield FakeFrame(2)
            raise OSError("synthetic decoder failure")

    container = FailingContainer([])
    monkeypatch.setattr(
        "backend.app.services.audio_validation.av.open",
        lambda *_args, **_kwargs: container,
    )
    source = io.BytesIO(valid_wav(samples=4))
    source.seek(2)

    with pytest.raises(AudioDecodeError, match="complete WAV"):
        validate_wav(source, make_policy())

    assert container.closed is True
    assert source.closed is False
    assert source.tell() == 2


@pytest.mark.parametrize(
    "decoder_exception",
    [RuntimeError, TypeError, AttributeError],
)
def test_unexpected_decoder_failure_is_reported_as_audio_decode_error(
    monkeypatch, decoder_exception
):
    class FailingContainer(FakeContainer):
        def decode(self, _stream):
            yield FakeFrame(2)
            raise decoder_exception("synthetic decoder failure")

    container = FailingContainer([])
    monkeypatch.setattr(
        "backend.app.services.audio_validation.av.open",
        lambda *_args, **_kwargs: container,
    )

    with pytest.raises(AudioDecodeError, match="complete WAV"):
        validate_wav(io.BytesIO(valid_wav(samples=4)), make_policy())

    assert container.closed is True


def test_structural_failure_does_not_open_pyav(monkeypatch):
    def unexpected_open(*_args, **_kwargs):
        pytest.fail("PyAV must not open structurally invalid input")

    monkeypatch.setattr(
        "backend.app.services.audio_validation.av.open",
        unexpected_open,
    )

    with pytest.raises(InvalidWavError):
        validate_wav(io.BytesIO(valid_wav()[:-1]), make_policy())
