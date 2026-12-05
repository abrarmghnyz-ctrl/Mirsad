from __future__ import annotations

import math
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Literal

import lingua
import numpy as np
import wordfreq
from faster_whisper import WhisperModel
from faster_whisper.vad import VadOptions, get_speech_timestamps

from backend.app.services.audio_formats import MODEL_SAMPLE_RATE
from backend.app.services.audio_formats import ProcessableAudio, process_audio_file
from backend.app.services.audio_validation import AudioValidationPolicy
from backend.app.services.audio_content_analysis import (
    AudioContentAnalysisResult,
    analyze_audio_transcript,
)


SpeechStatus = Literal[
    "processed",
    "silence",
    "no_speech",
    "unintelligible",
    "unsupported_language",
    "undetermined",
]
NoiseStatus = Literal[
    "significant_noise",
    "not_significant",
    "undetermined",
]

SUPPORTED_SPEECH_LANGUAGES = frozenset({"ar", "en"})
_DEFAULT_LOCAL_MODEL_NAMES = ("small", "base")
_MIN_LANGUAGE_PROBABILITY = 0.60
_MIN_AVERAGE_LOG_PROBABILITY = -1.0
_MAX_MEAN_COMPRESSION_RATIO = 2.6
_MIN_HIGH_NO_SPEECH_PROBABILITY = 0.85
_SILENCE_PEAK_THRESHOLD = 0.0001
_MIN_BACKGROUND_SAMPLES = MODEL_SAMPLE_RATE // 4
_NOISE_RMS_THRESHOLD = 0.0158
_NOISE_SNR_THRESHOLD_DB = 12.0
_LOW_SNR_THRESHOLD_DB = 8.0
_QUIET_RMS_THRESHOLD = 0.00316
_MIN_CLEAN_SNR_DB = 15.0
_MIN_MODERATE_CLEAN_SNR_DB = 20.0
_MIN_LINGUA_OVERRIDE_CHARS = 25
_MIN_LINGUA_OVERRIDE_CONFIDENCE = 0.85


class AudioAnalysisUnavailableError(RuntimeError):
    """Local audio analysis could not be initialized or completed."""


@dataclass(frozen=True)
class AudioAnalysisResult:
    speech_status: SpeechStatus
    noise_status: NoiseStatus
    language_code: str | None
    transcript: str | None


@dataclass(frozen=True)
class CompletedAudioAnalysis:
    audio_format: str
    codec: str
    sample_rate: int
    channel_count: int
    channel_layout: str
    decoded_samples_per_channel: int
    duration_seconds: float
    file_size_bytes: int
    data_bytes: int | None
    speech_status: SpeechStatus
    noise_status: NoiseStatus
    language_code: str | None
    transcript: str | None
    content_analysis: AudioContentAnalysisResult | None


_MODELS: dict[str, WhisperModel] = {}
_MODEL_LOCK = threading.Lock()
_LANGUAGE_DETECTOR = None


def _get_language_detector():
    global _LANGUAGE_DETECTOR
    if _LANGUAGE_DETECTOR is None:
        with _MODEL_LOCK:
            if _LANGUAGE_DETECTOR is None:
                _LANGUAGE_DETECTOR = (
                    lingua.LanguageDetectorBuilder.from_all_languages().build()
                )
    return _LANGUAGE_DETECTOR


def _load_local_whisper_model(model_id_or_path: str) -> WhisperModel:
    return WhisperModel(
        model_id_or_path,
        device="cpu",
        compute_type="int8",
        cpu_threads=2,
        num_workers=1,
        local_files_only=True,
    )


def _get_model(model_path: str | None) -> WhisperModel:
    if model_path is None:
        with _MODEL_LOCK:
            for model_name in _DEFAULT_LOCAL_MODEL_NAMES:
                cache_key = f"cached:{model_name}"
                cached = _MODELS.get(cache_key)
                if cached is not None:
                    return cached
            for model_name in _DEFAULT_LOCAL_MODEL_NAMES:
                cache_key = f"cached:{model_name}"
                try:
                    model = _load_local_whisper_model(model_name)
                except (OSError, RuntimeError, ValueError, TypeError):
                    continue
                _MODELS[cache_key] = model
                return model
        raise AudioAnalysisUnavailableError(
            "The local speech model is unavailable."
        )

    if not isinstance(model_path, str) or not model_path.strip():
        raise AudioAnalysisUnavailableError(
            "The local speech model is not configured."
        )

    try:
        resolved_path = Path(model_path).expanduser().resolve(strict=True)
    except (OSError, RuntimeError, ValueError) as exc:
        raise AudioAnalysisUnavailableError(
            "The local speech model is unavailable."
        ) from exc
    if not resolved_path.is_dir():
        raise AudioAnalysisUnavailableError(
            "The local speech model is unavailable."
        )

    key = str(resolved_path)
    with _MODEL_LOCK:
        model = _MODELS.get(key)
        if model is not None:
            return model
        try:
            model = _load_local_whisper_model(key)
        except (OSError, RuntimeError, ValueError, TypeError) as exc:
            raise AudioAnalysisUnavailableError(
                "The local speech model is unavailable."
            ) from exc
        _MODELS[key] = model
        return model


def _range_energy(
    audio: np.ndarray,
    start: int,
    end: int,
) -> tuple[float, int]:
    if end <= start:
        return 0.0, 0
    samples = audio[start:end]
    return float(np.dot(samples, samples)), int(samples.size)


def estimate_noise_status(
    audio: np.ndarray,
    speech_ranges: list[dict[str, int]],
) -> NoiseStatus:
    if audio.size == 0 or not speech_ranges:
        return "undetermined"

    speech_energy = 0.0
    speech_samples = 0
    background_energy = 0.0
    background_samples = 0
    cursor = 0

    for speech_range in speech_ranges:
        start = max(0, min(audio.size, int(speech_range["start"])))
        end = max(start, min(audio.size, int(speech_range["end"])))
        energy, count = _range_energy(audio, start, end)
        speech_energy += energy
        speech_samples += count
        energy, count = _range_energy(audio, cursor, start)
        background_energy += energy
        background_samples += count
        cursor = max(cursor, end)

    energy, count = _range_energy(audio, cursor, int(audio.size))
    background_energy += energy
    background_samples += count

    if speech_samples <= 0 or background_samples < _MIN_BACKGROUND_SAMPLES:
        return "undetermined"

    speech_rms = math.sqrt(speech_energy / speech_samples)
    background_rms = math.sqrt(background_energy / background_samples)
    if speech_rms <= 0:
        return "undetermined"

    snr_db = 20 * math.log10(max(speech_rms, 1e-12) / max(background_rms, 1e-12))
    if (
        (background_rms >= _NOISE_RMS_THRESHOLD and snr_db <= _NOISE_SNR_THRESHOLD_DB)
        or (background_rms > _QUIET_RMS_THRESHOLD and snr_db <= _LOW_SNR_THRESHOLD_DB)
    ):
        return "significant_noise"
    if (
        (background_rms <= _QUIET_RMS_THRESHOLD and snr_db >= _MIN_CLEAN_SNR_DB)
        or (background_rms < _NOISE_RMS_THRESHOLD and snr_db >= _MIN_MODERATE_CLEAN_SNR_DB)
    ):
        return "not_significant"
    return "undetermined"


def _detect_speech(audio: np.ndarray) -> list[dict[str, int]]:
    try:
        ranges = get_speech_timestamps(
            audio,
            vad_options=VadOptions(
                threshold=0.5,
                min_speech_duration_ms=250,
                max_speech_duration_s=30.0,
                min_silence_duration_ms=350,
                speech_pad_ms=100,
            ),
            sampling_rate=MODEL_SAMPLE_RATE,
        )
    except (OSError, RuntimeError, ValueError, TypeError) as exc:
        raise AudioAnalysisUnavailableError(
            "Local speech detection is unavailable."
        ) from exc
    return [
        {"start": int(item["start"]), "end": int(item["end"])}
        for item in ranges
    ]


def _is_understandable_transcript(
    transcript: str,
    language_code: str,
    text_segments: list,
) -> bool:
    if not transcript:
        return False

    log_probabilities = [
        float(segment.avg_logprob)
        for segment in text_segments
        if isinstance(getattr(segment, "avg_logprob", None), (int, float))
        and math.isfinite(float(segment.avg_logprob))
    ]
    if not log_probabilities:
        return False
    mean_logprob = sum(log_probabilities) / len(log_probabilities)
    if mean_logprob < _MIN_AVERAGE_LOG_PROBABILITY:
        return False

    compression_ratios = [
        float(segment.compression_ratio)
        for segment in text_segments
        if isinstance(getattr(segment, "compression_ratio", None), (int, float))
        and math.isfinite(float(segment.compression_ratio))
    ]
    if (
        compression_ratios
        and sum(compression_ratios) / len(compression_ratios) > _MAX_MEAN_COMPRESSION_RATIO
        and mean_logprob < -0.5
    ):
        return False

    no_speech_probs = [
        float(segment.no_speech_prob)
        for segment in text_segments
        if isinstance(getattr(segment, "no_speech_prob", None), (int, float))
        and math.isfinite(float(segment.no_speech_prob))
    ]
    if (
        no_speech_probs
        and min(no_speech_probs) >= _MIN_HIGH_NO_SPEECH_PROBABILITY
        and mean_logprob < -0.6
    ):
        return False

    tokens = [
        token
        for token in wordfreq.tokenize(transcript, language_code)
        if any(char.isalpha() for char in token)
    ]
    if len(tokens) >= 4 and all(
        wordfreq.zipf_frequency(token, language_code) <= 0.0 for token in tokens
    ):
        return False

    return True


def _detect_unsupported_language_override(transcript: str) -> str | None:
    alpha_count = sum(1 for char in transcript if char.isalpha())
    if alpha_count < _MIN_LINGUA_OVERRIDE_CHARS:
        return None

    confidences = _get_language_detector().compute_language_confidence_values(
        transcript
    )
    if not confidences:
        return None
    top = confidences[0]
    top_iso = top.language.iso_code_639_1.name.lower()
    if top_iso in SUPPORTED_SPEECH_LANGUAGES or top.value < _MIN_LINGUA_OVERRIDE_CONFIDENCE:
        return None

    supported_confidence = sum(
        item.value
        for item in confidences
        if item.language.iso_code_639_1.name.lower() in SUPPORTED_SPEECH_LANGUAGES
    )
    if supported_confidence >= 0.20:
        return None
    return top_iso


def analyze_pcm_audio(
    pcm_s16le_16khz_mono: bytearray,
    model_path: str | None,
) -> AudioAnalysisResult:
    if not pcm_s16le_16khz_mono or len(pcm_s16le_16khz_mono) % 2:
        raise AudioAnalysisUnavailableError(
            "The local audio analysis input is invalid."
        )

    audio = (
        np.frombuffer(pcm_s16le_16khz_mono, dtype="<i2")
        .astype(np.float32)
        / 32768.0
    )
    if audio.size == 0:
        raise AudioAnalysisUnavailableError(
            "The local audio analysis input is empty."
        )

    speech_ranges = _detect_speech(audio)
    if not speech_ranges:
        status: SpeechStatus = (
            "silence"
            if float(np.max(np.abs(audio))) <= _SILENCE_PEAK_THRESHOLD
            else "no_speech"
        )
        return AudioAnalysisResult(
            speech_status=status,
            noise_status="undetermined",
            language_code=None,
            transcript=None,
        )

    noise_status = estimate_noise_status(audio, speech_ranges)
    model = _get_model(model_path)
    try:
        segments, info = model.transcribe(
            audio,
            task="transcribe",
            beam_size=3,
            vad_filter=True,
            condition_on_previous_text=False,
        )
        decoded_segments = list(segments)
    except (OSError, RuntimeError, ValueError, TypeError) as exc:
        raise AudioAnalysisUnavailableError(
            "Local speech recognition is unavailable."
        ) from exc

    language_code = getattr(info, "language", None)
    language_probability = getattr(info, "language_probability", None)
    if (
        not isinstance(language_code, str)
        or not isinstance(language_probability, (int, float))
        or not math.isfinite(float(language_probability))
        or float(language_probability) < _MIN_LANGUAGE_PROBABILITY
    ):
        return AudioAnalysisResult(
            speech_status="undetermined",
            noise_status=noise_status,
            language_code=None,
            transcript=None,
        )

    if language_code not in SUPPORTED_SPEECH_LANGUAGES:
        return AudioAnalysisResult(
            speech_status="unsupported_language",
            noise_status=noise_status,
            language_code=language_code,
            transcript=None,
        )

    text_segments = [
        segment
        for segment in decoded_segments
        if isinstance(getattr(segment, "text", None), str)
        and segment.text.strip()
    ]
    transcript = " ".join(segment.text.strip() for segment in text_segments)
    if not _is_understandable_transcript(transcript, language_code, text_segments):
        return AudioAnalysisResult(
            speech_status="unintelligible",
            noise_status=noise_status,
            language_code=language_code,
            transcript=None,
        )

    override_language = _detect_unsupported_language_override(transcript)
    if override_language is not None:
        return AudioAnalysisResult(
            speech_status="unsupported_language",
            noise_status=noise_status,
            language_code=override_language,
            transcript=None,
        )

    return AudioAnalysisResult(
        speech_status="processed",
        noise_status=noise_status,
        language_code=language_code,
        transcript=transcript,
    )


def analyze_audio_file(
    file_obj: BinaryIO,
    filename: str | None,
    policy: AudioValidationPolicy,
    model_path: str | None,
) -> CompletedAudioAnalysis:
    decoded: ProcessableAudio = process_audio_file(file_obj, filename, policy)
    try:
        analysis = analyze_pcm_audio(
            decoded.pcm_s16le_16khz_mono,
            model_path,
        )
    finally:
        decoded.pcm_s16le_16khz_mono.clear()

    content_analysis = None
    if analysis.transcript:
        content_analysis = analyze_audio_transcript(analysis.transcript)

    return CompletedAudioAnalysis(
        audio_format=decoded.audio_format,
        codec=decoded.codec,
        sample_rate=decoded.sample_rate,
        channel_count=decoded.channel_count,
        channel_layout=decoded.channel_layout,
        decoded_samples_per_channel=decoded.decoded_samples_per_channel,
        duration_seconds=decoded.duration_seconds,
        file_size_bytes=decoded.file_size_bytes,
        data_bytes=decoded.data_bytes,
        speech_status=analysis.speech_status,
        noise_status=analysis.noise_status,
        language_code=analysis.language_code,
        transcript=analysis.transcript,
        content_analysis=content_analysis,
    )
