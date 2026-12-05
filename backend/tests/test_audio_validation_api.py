import asyncio
import struct
import threading
from types import SimpleNamespace

import httpx
import pytest
from starlette.datastructures import UploadFile

from backend.app.api.routes import audio_validation as audio_route
from backend.app.main import app
from backend.app.services.audio_analysis import AudioAnalysisUnavailableError
from backend.app.services.audio_validation import AudioDecodeError
from backend.tests.test_audio_formats import encode_audio_bytes


API_PATH = "/api/v1/analyze/media/audio"
TEST_SETTINGS = {
    "max_audio_upload_bytes": 32 * 1024 * 1024,
    "max_audio_request_body_bytes": 34 * 1024 * 1024,
    "max_audio_duration_seconds": 180.0,
    "max_audio_decoded_samples_per_channel": 8_640_000,
    "max_audio_riff_chunk_count": 64,
    "max_audio_packet_count": 75_000,
    "max_audio_metadata_chunk_bytes": 256 * 1024,
    "max_audio_total_metadata_bytes": 1024 * 1024,
    "allowed_audio_sample_rates": frozenset(
        {8000, 16000, 22050, 24000, 32000, 44100, 48000}
    ),
    "allowed_audio_channel_counts": frozenset({1, 2}),
    "allowed_audio_channel_layouts": frozenset({"mono", "stereo"}),
    "audio_model_path": None,
}


def make_wav(*, channels=1, samples=8, sample_rate=8000, format_tag=1):
    bits_per_sample = 16
    block_align = channels * (bits_per_sample // 8)
    byte_rate = sample_rate * block_align
    fmt = struct.pack(
        "<HHIIHH",
        format_tag,
        channels,
        sample_rate,
        byte_rate,
        block_align,
        bits_per_sample,
    )
    data = b"\x00\x00" * samples * channels
    chunks = b"fmt " + struct.pack("<I", len(fmt)) + fmt
    chunks += b"data" + struct.pack("<I", len(data)) + data
    body = b"WAVE" + chunks
    return b"RIFF" + struct.pack("<I", len(body)) + body


def make_multipart_body(file_bytes, *, boundary="audio-test-boundary"):
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="sample.wav"\r\n'
        "Content-Type: audio/wav\r\n\r\n"
    ).encode() + file_bytes
    body += f"\r\n--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


async def body_fragments(body, fragment_size=17):
    for offset in range(0, len(body), fragment_size):
        yield body[offset : offset + fragment_size]


async def request(path=API_PATH, **kwargs):
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:
        return await client.post(path, **kwargs)


def set_audio_settings(monkeypatch, **overrides):
    settings = SimpleNamespace(**{**TEST_SETTINGS, **overrides})
    monkeypatch.setattr(audio_route, "get_backend_settings", lambda: settings)
    return settings


def test_valid_mono_wav_returns_experimental_validation_metadata():
    response = asyncio.run(
        request(files={"file": ("sample.wav", make_wav(), "audio/wav")})
    )

    assert response.status_code == 200
    body = response.json()
    assert body["feature"] == "audio_security_analysis"
    assert body["status"] == "completed"
    assert "technical_validation" in body
    assert "content_analysis" in body
    assert "authenticity" in body

    tech = body["technical_validation"]
    assert tech["format"] == "WAV"
    assert tech["codec"] == "pcm_s16le"
    assert tech["sample_rate_hz"] == 8000
    assert tech["channel_count"] == 1
    assert tech["channel_layout"] == "mono"
    assert tech["duration_seconds"] == 8 / 8000
    assert tech["samples_per_channel"] == 8
    assert tech["data_bytes"] == 16
    assert tech["file_size_bytes"] == len(make_wav())
    assert tech["speech_status"] == "silence"
    assert tech["noise_status"] == "undetermined"
    assert tech["language_code"] is None
    assert tech["transcript"] is None

    content = body["content_analysis"]
    assert content["analysis_status"] == "insufficient_data"
    assert content["risk_level"] == "insufficient_data"
    assert content["risk_score"] is None


def test_valid_stereo_wav_returns_canonical_layout():
    wav_bytes = make_wav(channels=2, sample_rate=16000)
    response = asyncio.run(
        request(files={"file": ("stereo.wav", wav_bytes, "audio/wav")})
    )

    assert response.status_code == 200
    body = response.json()
    tech = body["technical_validation"]
    assert tech["channel_count"] == 2
    assert tech["channel_layout"] == "stereo"
    assert tech["sample_rate_hz"] == 16000
    assert tech["samples_per_channel"] == 8


def test_missing_file_returns_stable_bad_request():
    response = asyncio.run(request())

    assert response.status_code == 400
    assert response.json() == {
        "detail": "Provide exactly one supported audio file and no additional fields."
    }


@pytest.mark.parametrize(
    "kwargs",
    [
        {
            "files": [
                ("file", ("one.wav", make_wav(), "audio/wav")),
                ("file", ("two.wav", make_wav(), "audio/wav")),
            ]
        },
        {
            "files": {"file": ("one.wav", make_wav(), "audio/wav")},
            "data": {"unexpected": "field"},
        },
    ],
)
def test_multiple_files_and_unexpected_fields_are_rejected(kwargs):
    response = asyncio.run(request(**kwargs))

    assert response.status_code == 400
    assert response.json() == {
        "detail": "Provide exactly one supported audio file and no additional fields."
    }


def test_invalid_wav_content_returns_safe_unprocessable_response():
    response = asyncio.run(
        request(files={"file": ("bad.wav", b"not a wav", "audio/wav")})
    )

    assert response.status_code == 422
    assert response.json() == {
        "detail": "Audio file is invalid, corrupted, or incomplete."
    }
    assert "not a wav" not in response.text


@pytest.mark.parametrize(
    ("filename", "wav_bytes"),
    [
        ("float.wav", make_wav(format_tag=3)),
        ("rf64.wav", b"RF64" + make_wav()[4:]),
    ],
)
def test_unsupported_wav_variants_return_safe_response(filename, wav_bytes):
    response = asyncio.run(
        request(files={"file": (filename, wav_bytes, "audio/wav")})
    )

    assert response.status_code == 415
    assert response.json() == {
        "detail": "Audio format is not supported or does not match the filename."
    }


def test_file_size_limit_is_enforced_by_validator(monkeypatch):
    wav_bytes = make_wav()
    set_audio_settings(monkeypatch, max_audio_upload_bytes=len(wav_bytes) - 1)

    response = asyncio.run(
        request(files={"file": ("large.wav", wav_bytes, "audio/wav")})
    )

    assert response.status_code == 413
    assert response.json() == {"detail": "Audio file exceeds allowed limits."}


def test_body_limit_accepts_exact_fragmented_request_boundary(monkeypatch):
    wav_bytes = make_wav()
    body, content_type = make_multipart_body(wav_bytes)
    set_audio_settings(monkeypatch, max_audio_request_body_bytes=len(body))

    response = asyncio.run(
        request(
            content=body_fragments(body),
            headers={"Content-Type": content_type},
        )
    )

    assert response.status_code == 200
    assert response.json()["status"] == "completed"


@pytest.mark.parametrize("content_length", [None, "1"])
def test_body_limit_counts_fragmented_bytes_not_content_length(
    monkeypatch, content_length
):
    body, content_type = make_multipart_body(make_wav())
    set_audio_settings(monkeypatch, max_audio_request_body_bytes=len(body) - 1)
    headers = {"Content-Type": content_type}
    if content_length is not None:
        headers["Content-Length"] = content_length

    response = asyncio.run(
        request(
            content=body_fragments(body),
            headers=headers,
        )
    )

    assert response.status_code == 413
    assert response.json() == {"detail": "Audio request body is too large."}


@pytest.mark.parametrize("invalid", [False, True])
def test_upload_is_closed_after_success_and_validation_failure(monkeypatch, invalid):
    closed_files = []
    original_close = UploadFile.close

    async def tracked_close(upload):
        closed_files.append(upload)
        await original_close(upload)

    monkeypatch.setattr(UploadFile, "close", tracked_close)
    if invalid:
        monkeypatch.setattr(
            audio_route,
            "analyze_audio_file",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(
                AudioDecodeError("private decoder detail")
            ),
        )

    response = asyncio.run(
        request(files={"file": ("sample.wav", make_wav(), "audio/wav")})
    )

    assert len(closed_files) == 1
    assert closed_files[0].file.closed
    if invalid:
        assert response.status_code == 422
        assert response.json() == {
            "detail": "Audio file is invalid, corrupted, or incomplete."
        }
        assert "private decoder detail" not in response.text
    else:
        assert response.status_code == 200


def test_concurrent_decode_is_rejected_without_queueing_and_permit_releases(
    monkeypatch,
):
    started = threading.Event()
    continue_decode = threading.Event()
    real_validator = audio_route.analyze_audio_file

    def blocking_validator(file_obj, filename, policy, model_path):
        started.set()
        if not continue_decode.wait(timeout=5):
            raise RuntimeError("test decode timed out")
        return real_validator(file_obj, filename, policy, model_path)

    monkeypatch.setattr(audio_route, "analyze_audio_file", blocking_validator)

    async def run_requests():
        first = asyncio.create_task(
            request(files={"file": ("first.wav", make_wav(), "audio/wav")})
        )
        assert await asyncio.to_thread(started.wait, 2)
        second = await request(
            files={"file": ("second.wav", make_wav(), "audio/wav")}
        )
        continue_decode.set()
        first_response = await first
        third = await request(
            files={"file": ("third.wav", make_wav(), "audio/wav")}
        )
        return first_response, second, third

    try:
        first, second, third = asyncio.run(run_requests())
    finally:
        continue_decode.set()

    assert first.status_code == 200
    assert second.status_code == 503
    assert second.json() == {"detail": "Audio processing is busy. Try again shortly."}
    assert third.status_code == 200


def test_validation_failure_releases_decode_permit(monkeypatch):
    real_validator = audio_route.analyze_audio_file
    calls = 0

    def fail_once(file_obj, filename, policy, model_path):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise AudioDecodeError("private decoder detail")
        return real_validator(file_obj, filename, policy, model_path)

    monkeypatch.setattr(audio_route, "analyze_audio_file", fail_once)
    failed = asyncio.run(
        request(files={"file": ("invalid.wav", make_wav(), "audio/wav")})
    )
    succeeded = asyncio.run(
        request(files={"file": ("valid.wav", make_wav(), "audio/wav")})
    )

    assert failed.status_code == 422
    assert failed.json() == {
        "detail": "Audio file is invalid, corrupted, or incomplete."
    }
    assert succeeded.status_code == 200


@pytest.mark.parametrize("bad_filename", [".wav", "..mp3", "   ", "track."])
def test_invalid_filename_returns_400_without_leaking_name(bad_filename):
    response = asyncio.run(
        request(files={"file": (bad_filename, make_wav(), "audio/wav")})
    )

    assert response.status_code == 400
    assert response.json() == {"detail": "Provide a valid audio filename."}
    assert bad_filename not in response.text


def test_unsupported_extension_and_content_mismatch_return_415():
    mp3_bytes = encode_audio_bytes(container_format="mp3", codec="libmp3lame")
    wav_bytes = make_wav(samples=1600, sample_rate=16000)

    unsupported_ext = asyncio.run(
        request(files={"file": ("clip.exe", wav_bytes, "application/octet-stream")})
    )
    assert unsupported_ext.status_code == 415

    wav_as_mp3 = asyncio.run(
        request(files={"file": ("spoofed.mp3", wav_bytes, "audio/mpeg")})
    )
    assert wav_as_mp3.status_code == 415

    mp3_as_wav = asyncio.run(
        request(files={"file": ("spoofed.wav", mp3_bytes, "audio/wav")})
    )
    assert mp3_as_wav.status_code == 415


@pytest.mark.parametrize(
    ("filename", "container_format", "codec", "expected_format"),
    [
        ("clip.mp3", "mp3", "libmp3lame", "MP3"),
        ("clip.flac", "flac", "flac", "FLAC"),
    ],
)
def test_valid_compressed_audio_upload_returns_200(
    filename, container_format, codec, expected_format
):
    payload = encode_audio_bytes(container_format=container_format, codec=codec)
    response = asyncio.run(
        request(files={"file": (filename, payload, "application/octet-stream")})
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    tech = body["technical_validation"]
    assert tech["format"] == expected_format
    assert tech["speech_status"] == "no_speech"
    assert tech["noise_status"] == "undetermined"
    assert tech["transcript"] is None


def test_corrupted_mp3_upload_returns_422_without_leaking_details():
    mp3_bytes = bytearray(encode_audio_bytes(container_format="mp3", codec="libmp3lame"))
    mid = len(mp3_bytes) // 2
    mp3_bytes[mid : mid + 64] = b"\xff" * 64

    response = asyncio.run(
        request(files={"file": ("secret-corrupt.mp3", bytes(mp3_bytes), "audio/mpeg")})
    )

    assert response.status_code == 422
    assert response.json() == {
        "detail": "Audio file is invalid, corrupted, or incomplete."
    }
    assert "secret-corrupt" not in response.text


def test_unavailable_local_model_returns_503_safely(monkeypatch):
    monkeypatch.setattr(
        audio_route,
        "analyze_audio_file",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AudioAnalysisUnavailableError("C:/private/model/path missing")
        ),
    )

    response = asyncio.run(
        request(files={"file": ("sample.wav", make_wav(), "audio/wav")})
    )

    assert response.status_code == 503
    assert response.json() == {
        "detail": "Local audio analysis is temporarily unavailable."
    }
    assert "C:/private" not in response.text
