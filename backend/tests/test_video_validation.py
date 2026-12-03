import io
import math
from fractions import Fraction
from types import SimpleNamespace

import av
import pytest

from backend.app.services.video_validation import (
    AudioStreamInfo,
    InvalidVideoError,
    InvalidVideoFilenameError,
    UnsupportedVideoError,
    VideoConfigurationError,
    VideoDecodeError,
    VideoLimitExceededError,
    VideoValidationPolicy,
    VideoValidationResult,
    VideoStreamInfo,
    validate_video,
    validate_video_filename,
    validate_video_policy,
    SUPPORTED_VIDEO_EXTENSIONS,
)

TEST_POLICY_VALUES = {
    "max_file_size_bytes": 4096,
    "max_duration_seconds": 1.0,
    "max_frame_count": 10,
    "max_dimension": 320,
    "max_pixels": 100000,
    "allowed_containers": frozenset({"mov", "mp4", "webm"}),
    "allowed_video_codecs": frozenset({"h264", "vp8", "vp9"}),
    "allowed_audio_codecs": frozenset({"aac", "opus"}),
}

def make_policy(**overrides):
    values = {**TEST_POLICY_VALUES, **overrides}
    return VideoValidationPolicy(**values)


class FakeVideoStream:
    def __init__(
        self,
        *,
        name="h264",
        width=160,
        height=120,
        average_rate=Fraction(30, 1),
        duration=1000000,
        time_base=Fraction(1, 1000000),
        frames=5,
        format_name="yuv420p",
        codec_context=None,
        disposition=0,
    ):
        self.name = name
        self.width = width
        self.height = height
        self.average_rate = average_rate
        self.duration = duration
        self.time_base = time_base
        self.frames = frames
        self.format = SimpleNamespace(name=format_name)
        self.codec_context = codec_context or SimpleNamespace(
            name=name,
            width=width,
            height=height,
            pix_fmt=format_name,
        )
        self.disposition = disposition
        self.type = "video"


class FakeAudioStream:
    def __init__(
        self,
        *,
        name="aac",
        rate=16000,
        duration=1000000,
        time_base=Fraction(1, 1000000),
        channels=1,
        layout=None,
        codec_context=None,
    ):
        self.name = name
        self.rate = rate
        self.duration = duration
        self.time_base = time_base
        self.channels = channels
        self.layout = layout
        self.codec_context = codec_context or SimpleNamespace(
            name=name,
            sample_rate=rate,
            channels=channels,
            layout=layout,
        )
        self.type = "audio"


class FakeStreamContainer:
    """Mock for PyAV's StreamContainer - iterable with .video and .audio properties."""
    def __init__(self, video_streams=None, audio_streams=None):
        self._video = list(video_streams or [])
        self._audio = list(audio_streams or [])
        self._all = self._video + self._audio

    def __iter__(self):
        return iter(self._all)

    @property
    def video(self):
        return self._video

    @property
    def audio(self):
        return self._audio


class FakeContainer:
    def __init__(
        self,
        *,
        format_name="mov,mp4,m4a,3gp,3g2,mj2",
        video_streams=None,
        audio_streams=None,
        duration=None,
        packets=None,
        frames=None,
    ):
        self.format = SimpleNamespace(name=format_name)
        self.streams = FakeStreamContainer(video_streams, audio_streams)
        self.duration = duration
        self._packets = packets or []
        self._frames = frames or []
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()

    def close(self):
        self.closed = True

    def demux(self, stream):
        for packet in self._packets:
            yield packet


class FakePacket:
    def __init__(self, size, frames=None):
        self.size = size
        self._frames = frames or []

    def decode(self):
        for frame in self._frames:
            yield frame


class FakeFrame:
    def __init__(self, width=160, height=120):
        self.width = width
        self.height = height


def make_valid_video_container(
    *,
    video_streams=None,
    audio_streams=None,
    packets=None,
    format_name="mov,mp4,m4a,3gp,3g2,mj2",
    duration=None,
):
    if video_streams is None:
        video_stream = FakeVideoStream(
            codec_context=SimpleNamespace(
                name="h264",
                width=160,
                height=120,
                pix_fmt="yuv420p",
            ),
        )
        video_streams = [video_stream]

    if audio_streams is None:
        audio_layout = SimpleNamespace(
            name="1 channels",
            channels=[SimpleNamespace(name="NONE", description="none")],
        )
        audio_stream = FakeAudioStream(
            codec_context=SimpleNamespace(
                name="aac",
                sample_rate=16000,
                channels=1,
                layout=audio_layout,
            ),
            layout=audio_layout,
        )
        audio_streams = [audio_stream]

    if packets is None:
        frame = FakeFrame(160, 120)
        packets = [FakePacket(size=100, frames=[frame, frame, frame])]

    return FakeContainer(
        format_name=format_name,
        video_streams=video_streams,
        audio_streams=audio_streams,
        duration=duration,
        packets=packets,
    )


def test_validate_video_filename_valid():
    for ext in SUPPORTED_VIDEO_EXTENSIONS:
        result = validate_video_filename(f"test{ext}")
        assert result == ext


def test_validate_video_filename_invalid():
    with pytest.raises(InvalidVideoFilenameError):
        validate_video_filename(None)
    with pytest.raises(InvalidVideoFilenameError):
        validate_video_filename("")
    with pytest.raises(InvalidVideoFilenameError):
        validate_video_filename("a" * 256)
    with pytest.raises(InvalidVideoFilenameError):
        validate_video_filename("test.mp4/")
    with pytest.raises(InvalidVideoFilenameError):
        validate_video_filename("test.mp4\x00")
    with pytest.raises(InvalidVideoFilenameError):
        validate_video_filename(".mp4")
    with pytest.raises(UnsupportedVideoError):
        validate_video_filename("test.xyz")
    with pytest.raises(InvalidVideoFilenameError):
        validate_video_filename("test.mp4\x7f")


def test_validate_video_policy_valid():
    policy = make_policy()
    result = validate_video_policy(policy)
    assert result == policy


def test_validate_video_policy_missing():
    with pytest.raises(VideoConfigurationError):
        validate_video_policy(None)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("max_file_size_bytes", 0, "file size"),
        ("max_file_size_bytes", -1, "file size"),
        ("max_file_size_bytes", True, "file size"),
        ("max_frame_count", 0, "frame count"),
        ("max_dimension", 0, "dimension"),
        ("max_pixels", 0, "pixels"),
        ("max_duration_seconds", 0, "duration"),
        ("max_duration_seconds", -1, "duration"),
        ("max_duration_seconds", math.inf, "duration"),
        ("max_duration_seconds", math.nan, "duration"),
    ],
)
def test_validate_video_policy_invalid_numeric(field, value, message):
    with pytest.raises(VideoConfigurationError, match=message):
        validate_video_policy(make_policy(**{field: value}))


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("allowed_containers", frozenset(), "containers"),
        ("allowed_video_codecs", frozenset(), "video codecs"),
        ("allowed_audio_codecs", frozenset(), "audio codecs"),
        ("allowed_containers", frozenset([""]), "non-empty"),
        ("allowed_video_codecs", frozenset([""]), "non-empty"),
        ("allowed_audio_codecs", frozenset([""]), "non-empty"),
        ("allowed_containers", ["mov"], "frozenset"),
        ("allowed_video_codecs", ["h264"], "frozenset"),
        ("allowed_audio_codecs", ["aac"], "frozenset"),
    ],
)
def test_validate_video_policy_invalid_sets(field, value, message):
    with pytest.raises(VideoConfigurationError, match=message):
        validate_video_policy(make_policy(**{field: value}))


def test_validate_video_valid_container_and_streams(monkeypatch):
    container = make_valid_video_container()
    monkeypatch.setattr(
        "backend.app.services.video_validation.av.open",
        lambda *_args, **_kwargs: container,
    )
    source = io.BytesIO(b"fake video data")
    result = validate_video(source, "test.mp4", make_policy())
    assert isinstance(result, VideoValidationResult)
    assert result.container_format == "mov,mp4,m4a,3gp,3g2,mj2"
    assert isinstance(result.video_stream, VideoStreamInfo)
    assert result.video_stream.codec == "h264"
    assert result.video_stream.width == 160
    assert result.video_stream.height == 120
    assert result.video_stream.frame_count == 5
    assert isinstance(result.audio_stream, AudioStreamInfo)
    assert result.audio_stream.codec == "aac"
    assert result.audio_stream.channel_layout == "mono"
    assert result.file_size_bytes == len(b"fake video data")
    assert source.tell() == 0


def test_validate_video_file_size_limit(monkeypatch):
    container = make_valid_video_container()
    monkeypatch.setattr(
        "backend.app.services.video_validation.av.open",
        lambda *_args, **_kwargs: container,
    )
    source = io.BytesIO(b"fake video data")
    with pytest.raises(VideoLimitExceededError, match="size limit"):
        validate_video(source, "test.mp4", make_policy(max_file_size_bytes=5))


def test_validate_video_duration_limit(monkeypatch):
    container = make_valid_video_container()
    monkeypatch.setattr(
        "backend.app.services.video_validation.av.open",
        lambda *_args, **_kwargs: container,
    )
    source = io.BytesIO(b"fake video data")
    with pytest.raises(VideoLimitExceededError, match="duration"):
        validate_video(source, "test.mp4", make_policy(max_duration_seconds=0.001))


def test_validate_video_dimension_limit(monkeypatch):
    container = make_valid_video_container()
    monkeypatch.setattr(
        "backend.app.services.video_validation.av.open",
        lambda *_args, **_kwargs: container,
    )
    source = io.BytesIO(b"fake video data")
    with pytest.raises(VideoLimitExceededError, match="dimension"):
        validate_video(source, "test.mp4", make_policy(max_dimension=100))


def test_validate_video_pixel_limit(monkeypatch):
    container = make_valid_video_container()
    monkeypatch.setattr(
        "backend.app.services.video_validation.av.open",
        lambda *_args, **_kwargs: container,
    )
    source = io.BytesIO(b"fake video data")
    with pytest.raises(VideoLimitExceededError, match="pixel"):
        validate_video(source, "test.mp4", make_policy(max_pixels=100))


def test_validate_video_frame_count_limit(monkeypatch):
    container = make_valid_video_container()
    monkeypatch.setattr(
        "backend.app.services.video_validation.av.open",
        lambda *_args, **_kwargs: container,
    )
    source = io.BytesIO(b"fake video data")
    with pytest.raises(VideoLimitExceededError, match="frame count"):
        validate_video(source, "test.mp4", make_policy(max_frame_count=4))


def test_validate_video_invalid_container(monkeypatch):
    container = make_valid_video_container(format_name="avi")
    monkeypatch.setattr(
        "backend.app.services.video_validation.av.open",
        lambda *_args, **_kwargs: container,
    )
    source = io.BytesIO(b"fake video data")
    with pytest.raises(UnsupportedVideoError, match="container"):
        validate_video(source, "test.avi", make_policy())


def test_validate_video_invalid_video_codec(monkeypatch):
    container = make_valid_video_container()
    container.streams.video[0].codec_context.name = "hevc"
    container.streams.video[0].name = "hevc"
    monkeypatch.setattr(
        "backend.app.services.video_validation.av.open",
        lambda *_args, **_kwargs: container,
    )
    source = io.BytesIO(b"fake video data")
    with pytest.raises(UnsupportedVideoError, match="video codec"):
        validate_video(source, "test.mp4", make_policy())


def test_validate_video_invalid_audio_codec(monkeypatch):
    container = make_valid_video_container()
    container.streams.audio[0].codec_context.name = "mp3"
    container.streams.audio[0].name = "mp3"
    monkeypatch.setattr(
        "backend.app.services.video_validation.av.open",
        lambda *_args, **_kwargs: container,
    )
    source = io.BytesIO(b"fake video data")
    with pytest.raises(UnsupportedVideoError, match="audio codec"):
        validate_video(source, "test.mp4", make_policy())


def test_validate_video_no_video_stream(monkeypatch):
    container = make_valid_video_container(video_streams=[])
    monkeypatch.setattr(
        "backend.app.services.video_validation.av.open",
        lambda *_args, **_kwargs: container,
    )
    source = io.BytesIO(b"fake video data")
    with pytest.raises(InvalidVideoError, match="exactly one video"):
        validate_video(source, "test.mp4", make_policy())


def test_validate_video_multiple_video_streams(monkeypatch):
    video1 = FakeVideoStream()
    video2 = FakeVideoStream()
    container = make_valid_video_container(video_streams=[video1, video2])
    monkeypatch.setattr(
        "backend.app.services.video_validation.av.open",
        lambda *_args, **_kwargs: container,
    )
    source = io.BytesIO(b"fake video data")
    with pytest.raises(InvalidVideoError, match="exactly one video"):
        validate_video(source, "test.mp4", make_policy())


def test_validate_video_multiple_audio_streams(monkeypatch):
    audio_layout = SimpleNamespace(
        name="1 channels",
        channels=[SimpleNamespace(name="NONE", description="none")],
    )
    audio1 = FakeAudioStream(codec_context=SimpleNamespace(name="aac", layout=audio_layout), layout=audio_layout)
    audio2 = FakeAudioStream(codec_context=SimpleNamespace(name="opus", layout=audio_layout), layout=audio_layout)
    container = make_valid_video_container(audio_streams=[audio1, audio2])
    monkeypatch.setattr(
        "backend.app.services.video_validation.av.open",
        lambda *_args, **_kwargs: container,
    )
    source = io.BytesIO(b"fake video data")
    with pytest.raises(InvalidVideoError, match="at most one audio"):
        validate_video(source, "test.mp4", make_policy())


def test_validate_video_unsupported_stream_type(monkeypatch):
    subtitle_stream = SimpleNamespace(type="subtitle")
    video_stream = FakeVideoStream()
    audio_stream = FakeAudioStream()
    container = make_valid_video_container(
        video_streams=[video_stream],
        audio_streams=[audio_stream],
    )
    # Add subtitle stream by replacing the stream container
    container.streams = FakeStreamContainer(
        video_streams=[video_stream],
        audio_streams=[audio_stream],
    )
    # Manually add the subtitle stream to the internal list
    container.streams._all.append(subtitle_stream)
    monkeypatch.setattr(
        "backend.app.services.video_validation.av.open",
        lambda *_args, **_kwargs: container,
    )
    source = io.BytesIO(b"fake video data")
    with pytest.raises(InvalidVideoError, match="unsupported non-media"):
        validate_video(source, "test.mp4", make_policy())


def test_validate_video_decode_failure(monkeypatch):
    container = make_valid_video_container(packets=[FakePacket(size=0)])
    monkeypatch.setattr(
        "backend.app.services.video_validation.av.open",
        lambda *_args, **_kwargs: container,
    )
    source = io.BytesIO(b"fake video data")
    with pytest.raises(VideoDecodeError, match="could not be decoded"):
        validate_video(source, "test.mp4", make_policy())


def test_validate_video_frame_dimension_mismatch(monkeypatch):
    container = make_valid_video_container()
    # Replace the first frame with one that has different dimensions
    container._packets[0]._frames[0] = FakeFrame(320, 240)
    monkeypatch.setattr(
        "backend.app.services.video_validation.av.open",
        lambda *_args, **_kwargs: container,
    )
    source = io.BytesIO(b"fake video data")
    with pytest.raises(InvalidVideoError, match="dimensions do not match"):
        validate_video(source, "test.mp4", make_policy())


def test_validate_video_no_audio_stream(monkeypatch):
    container = make_valid_video_container(audio_streams=[])
    monkeypatch.setattr(
        "backend.app.services.video_validation.av.open",
        lambda *_args, **_kwargs: container,
    )
    source = io.BytesIO(b"fake video data")
    result = validate_video(source, "test.mp4", make_policy())
    assert result.audio_stream is None


def test_validate_video_preserves_caller_position(monkeypatch):
    container = make_valid_video_container()
    monkeypatch.setattr(
        "backend.app.services.video_validation.av.open",
        lambda *_args, **_kwargs: container,
    )
    source = io.BytesIO(b"fake video data")
    source.seek(5)
    result = validate_video(source, "test.mp4", make_policy())
    assert source.tell() == 5


def test_validate_video_preserves_caller_position_on_error(monkeypatch):
    def bad_open(*_args, **_kwargs):
        raise OSError("simulated failure")

    monkeypatch.setattr(
        "backend.app.services.video_validation.av.open",
        bad_open,
    )
    source = io.BytesIO(b"fake video data")
    source.seek(3)
    with pytest.raises(VideoDecodeError):
        validate_video(source, "test.mp4", make_policy())
    assert source.tell() == 3


def test_validate_video_empty_file(monkeypatch):
    container = make_valid_video_container()
    monkeypatch.setattr(
        "backend.app.services.video_validation.av.open",
        lambda *_args, **_kwargs: container,
    )
    source = io.BytesIO(b"")
    with pytest.raises(InvalidVideoError, match="empty"):
        validate_video(source, "test.mp4", make_policy())


def test_validate_video_invalid_channel_count(monkeypatch):
    container = make_valid_video_container()
    container.streams.audio[0].codec_context.channels = 3
    container.streams.audio[0].channels = 3
    monkeypatch.setattr(
        "backend.app.services.video_validation.av.open",
        lambda *_args, **_kwargs: container,
    )
    source = io.BytesIO(b"fake video data")
    with pytest.raises(UnsupportedVideoError, match="channel"):
        validate_video(source, "test.mp4", make_policy())


def test_validate_video_audio_sample_rate_zero(monkeypatch):
    container = make_valid_video_container()
    container.streams.audio[0].codec_context.sample_rate = 0
    container.streams.audio[0].rate = 0
    monkeypatch.setattr(
        "backend.app.services.video_validation.av.open",
        lambda *_args, **_kwargs: container,
    )
    source = io.BytesIO(b"fake video data")
    with pytest.raises(InvalidVideoError, match="sample rate"):
        validate_video(source, "test.mp4", make_policy())