import io
import logging
import math
from types import SimpleNamespace

import numpy as np
import pytest

from backend.app.services import audio_analysis
from backend.app.services.audio_analysis import (
    AudioAnalysisUnavailableError,
    SUPPORTED_SPEECH_LANGUAGES,
    _get_model,
    analyze_audio_file,
    analyze_pcm_audio,
    estimate_noise_status,
)
from backend.app.services.audio_formats import MODEL_SAMPLE_RATE, ProcessableAudio
from backend.app.services.audio_validation import AudioValidationPolicy


def _pcm_from_float(samples: np.ndarray) -> bytearray:
    clipped = np.clip(samples, -1.0, 1.0)
    return bytearray((clipped * 32767.0).astype("<i2").tobytes())


def _policy() -> AudioValidationPolicy:
    return AudioValidationPolicy(
        max_file_size_bytes=1024 * 1024,
        max_riff_chunk_count=32,
        max_audio_packet_count=5000,
        max_metadata_chunk_bytes=1024,
        max_total_metadata_bytes=4096,
        max_decoded_samples_per_channel=480_000,
        max_duration_seconds=10.0,
        allowed_sample_rates=frozenset({8000, 16000, 44100, 48000}),
        allowed_channel_counts=frozenset({1, 2}),
        allowed_channel_layouts=frozenset({"mono", "stereo"}),
    )


def test_silence_returns_silence_and_undetermined_noise():
    pcm = bytearray(b"\x00\x00" * (MODEL_SAMPLE_RATE // 2))

    result = analyze_pcm_audio(pcm, model_path=None)

    assert result.speech_status == "silence"
    assert result.noise_status == "undetermined"
    assert result.language_code is None
    assert result.transcript is None


def test_non_speech_tone_returns_no_speech_without_claiming_noise():
    t = np.arange(MODEL_SAMPLE_RATE, dtype=np.float32) / MODEL_SAMPLE_RATE
    tone = 0.3 * np.sin(2.0 * math.pi * 440.0 * t)

    result = analyze_pcm_audio(_pcm_from_float(tone), model_path=None)

    assert result.speech_status == "no_speech"
    assert result.noise_status == "undetermined"
    assert result.language_code is None
    assert result.transcript is None


def test_estimate_noise_status_distinguishes_clean_noisy_and_undetermined():
    n = MODEL_SAMPLE_RATE * 2
    speech_start, speech_end = 8000, 24000
    ranges = [{"start": speech_start, "end": speech_end}]

    # Clean speech with silent background
    clean = np.zeros(n, dtype=np.float32)
    clean[speech_start:speech_end] = 0.25
    assert estimate_noise_status(clean, ranges) == "not_significant"

    # Moderate background (below noise floor threshold) with strong speech (SNR >= 20 dB)
    moderate_clean = np.full(n, 0.008, dtype=np.float32)
    moderate_clean[speech_start:speech_end] = 0.25
    assert estimate_noise_status(moderate_clean, ranges) == "not_significant"

    # Loud background noise overlapping speech (low SNR <= 12 dB)
    rng = np.random.default_rng(42)
    noisy = rng.normal(0.0, 0.08, size=n).astype(np.float32)
    noisy[speech_start:speech_end] += 0.12
    assert estimate_noise_status(noisy, ranges) == "significant_noise"

    # Insufficient background (< 0.25s) -> undetermined
    all_speech = np.full(n, 0.2, dtype=np.float32)
    assert estimate_noise_status(all_speech, [{"start": 0, "end": n - 100}]) == "undetermined"


class _FakeSegment:
    def __init__(self, text, avg_logprob=-0.25, compression_ratio=1.1, no_speech_prob=0.05):
        self.text = text
        self.avg_logprob = avg_logprob
        self.compression_ratio = compression_ratio
        self.no_speech_prob = no_speech_prob


class _FakeModel:
    def __init__(self, segments, language, language_probability):
        self._segments = segments
        self._info = SimpleNamespace(
            language=language,
            language_probability=language_probability,
        )

    def transcribe(self, *_args, **_kwargs):
        return iter(self._segments), self._info


def _mock_speech_pipeline(monkeypatch, model):
    monkeypatch.setattr(
        audio_analysis,
        "_detect_speech",
        lambda audio: [{"start": 8000, "end": max(8001, audio.size - 8000)}],
    )
    monkeypatch.setattr(audio_analysis, "_get_model", lambda _path: model)


def _sample_speech_pcm():
    n = MODEL_SAMPLE_RATE * 2
    audio = np.zeros(n, dtype=np.float32)
    audio[8000:24000] = 0.25
    return _pcm_from_float(audio)


@pytest.mark.parametrize(
    ("lang", "text"),
    [
        ("ar", "يرجى التحقق من الحساب عبر التطبيق الرسمي"),
        ("en", "Please verify your bank account through the official app"),
    ],
)
def test_supported_arabic_and_english_speech_are_processed(monkeypatch, lang, text):
    assert lang in SUPPORTED_SPEECH_LANGUAGES
    _mock_speech_pipeline(monkeypatch, _FakeModel([_FakeSegment(text)], lang, 0.94))

    result = analyze_pcm_audio(_sample_speech_pcm(), model_path=None)

    assert result.speech_status == "processed"
    assert result.noise_status == "not_significant"
    assert result.language_code == lang
    assert result.transcript == text


def test_unsupported_language_is_reported_without_transcript(monkeypatch):
    _mock_speech_pipeline(
        monkeypatch,
        _FakeModel([_FakeSegment("Bonjour tout le monde")], "fr", 0.91),
    )

    result = analyze_pcm_audio(_sample_speech_pcm(), model_path=None)

    assert result.speech_status == "unsupported_language"
    assert result.language_code == "fr"
    assert result.transcript is None


def test_lingua_catches_unsupported_language_mislabeled_as_supported(monkeypatch):
    _mock_speech_pipeline(
        monkeypatch,
        _FakeModel(
            [_FakeSegment("Bonjour comment allez vous aujourd'hui monsieur")],
            "en",
            0.62,
        ),
    )

    result = analyze_pcm_audio(_sample_speech_pcm(), model_path=None)

    assert result.speech_status == "unsupported_language"
    assert result.language_code == "fr"
    assert result.transcript is None


def test_low_language_probability_returns_undetermined(monkeypatch):
    _mock_speech_pipeline(
        monkeypatch,
        _FakeModel([_FakeSegment("hello")], "en", 0.40),
    )

    result = analyze_pcm_audio(_sample_speech_pcm(), model_path=None)

    assert result.speech_status == "undetermined"
    assert result.language_code is None
    assert result.transcript is None


@pytest.mark.parametrize(
    "segments",
    [
        [],
        [_FakeSegment("   ")],
        [_FakeSegment("unclear words", avg_logprob=-1.5)],
        [_FakeSegment("repeat repeat repeat", avg_logprob=-0.7, compression_ratio=3.2)],
        [_FakeSegment("maybe speech", avg_logprob=-0.8, no_speech_prob=0.92)],
        [_FakeSegment("qxzpt vlmrk bncfd wqyst", avg_logprob=-0.3)],
    ],
)
def test_unintelligible_outcomes_never_falsely_claim_noise(monkeypatch, segments):
    _mock_speech_pipeline(monkeypatch, _FakeModel(segments, "en", 0.88))

    # Clean signal with unintelligible transcription must still report not_significant noise
    result = analyze_pcm_audio(_sample_speech_pcm(), model_path=None)

    assert result.speech_status == "unintelligible"
    assert result.noise_status == "not_significant"
    assert result.language_code == "en"
    assert result.transcript is None


def test_explicit_missing_model_path_and_offline_mode(monkeypatch, tmp_path):
    with pytest.raises(AudioAnalysisUnavailableError):
        _get_model("")
    with pytest.raises(AudioAnalysisUnavailableError):
        _get_model(str(tmp_path / "does_not_exist"))

    monkeypatch.setattr(
        audio_analysis,
        "_load_local_whisper_model",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("offline missing")),
    )
    monkeypatch.setattr(audio_analysis, "_MODELS", {})
    with pytest.raises(AudioAnalysisUnavailableError):
        _get_model(None)


def test_analyze_audio_file_clears_pcm_buffer_and_logs_no_private_data(monkeypatch, caplog):
    pcm_buffer = _sample_speech_pcm()
    secret_transcript = "سري للغاية 123456"
    secret_filename = "private-recording-999.wav"

    fake_decoded = ProcessableAudio(
        audio_format="WAV",
        codec="pcm_s16le",
        sample_rate=16000,
        channel_count=1,
        channel_layout="mono",
        decoded_samples_per_channel=len(pcm_buffer) // 2,
        duration_seconds=2.0,
        file_size_bytes=len(pcm_buffer) + 44,
        data_bytes=len(pcm_buffer),
        pcm_s16le_16khz_mono=pcm_buffer,
    )
    monkeypatch.setattr(audio_analysis, "process_audio_file", lambda *_args: fake_decoded)
    _mock_speech_pipeline(monkeypatch, _FakeModel([_FakeSegment(secret_transcript)], "ar", 0.95))

    with caplog.at_level(logging.DEBUG):
        result = analyze_audio_file(io.BytesIO(b"unused"), secret_filename, _policy(), None)

    assert result.speech_status == "processed"
    assert result.transcript == secret_transcript
    assert len(pcm_buffer) == 0
    assert secret_transcript not in caplog.text
    assert secret_filename not in caplog.text

    # Also clears PCM buffer when model is unavailable
    pcm_buffer_fail = _sample_speech_pcm()
    fake_decoded_fail = ProcessableAudio(
        audio_format="WAV",
        codec="pcm_s16le",
        sample_rate=16000,
        channel_count=1,
        channel_layout="mono",
        decoded_samples_per_channel=len(pcm_buffer_fail) // 2,
        duration_seconds=2.0,
        file_size_bytes=len(pcm_buffer_fail) + 44,
        data_bytes=len(pcm_buffer_fail),
        pcm_s16le_16khz_mono=pcm_buffer_fail,
    )
    monkeypatch.setattr(audio_analysis, "process_audio_file", lambda *_args: fake_decoded_fail)
    monkeypatch.setattr(
        audio_analysis,
        "_get_model",
        lambda _p: (_ for _ in ()).throw(AudioAnalysisUnavailableError("no model")),
    )
    with pytest.raises(AudioAnalysisUnavailableError):
        analyze_audio_file(io.BytesIO(b"unused"), secret_filename, _policy(), None)
    assert len(pcm_buffer_fail) == 0


def test_real_offline_cached_whisper_model_loads_if_available():
    try:
        model = _get_model(None)
    except AudioAnalysisUnavailableError:
        pytest.skip("No local cached faster-whisper model present in this environment.")

    # Verify the loaded model can transcribe locally offline without raising
    silence = np.zeros(MODEL_SAMPLE_RATE, dtype=np.float32)
    segments, info = model.transcribe(silence, task="transcribe", vad_filter=True)
    assert list(segments) == []
    assert info is not None
