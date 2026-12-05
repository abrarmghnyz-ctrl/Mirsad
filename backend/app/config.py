import os
from dataclasses import dataclass


DEFAULT_TESSERACT_EXECUTABLE = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
DEFAULT_TESSERACT_LANGUAGES = "ara+eng"
DEFAULT_MAX_IMAGE_UPLOAD_BYTES = 10 * 1024 * 1024
DEFAULT_MAX_IMAGE_PIXELS = 12_000_000
DEFAULT_MAX_IMAGE_DIMENSION = 6000
DEFAULT_MAX_AUDIO_UPLOAD_BYTES = 32 * 1024 * 1024
DEFAULT_MAX_AUDIO_REQUEST_BODY_BYTES = 34 * 1024 * 1024
DEFAULT_MAX_AUDIO_DURATION_SECONDS = 180.0
DEFAULT_MAX_AUDIO_DECODED_SAMPLES_PER_CHANNEL = 8_640_000
DEFAULT_MAX_AUDIO_RIFF_CHUNK_COUNT = 64
DEFAULT_MAX_AUDIO_PACKET_COUNT = 75_000
DEFAULT_MAX_AUDIO_METADATA_CHUNK_BYTES = 256 * 1024
DEFAULT_MAX_AUDIO_TOTAL_METADATA_BYTES = 1024 * 1024
DEFAULT_ALLOWED_AUDIO_SAMPLE_RATES = frozenset(
    {8000, 16000, 22050, 24000, 32000, 44100, 48000}
)
DEFAULT_ALLOWED_AUDIO_CHANNEL_COUNTS = frozenset({1, 2})
DEFAULT_ALLOWED_AUDIO_CHANNEL_LAYOUTS = frozenset({"mono", "stereo"})
DEFAULT_MAX_VIDEO_UPLOAD_BYTES = 100 * 1024 * 1024
DEFAULT_MAX_VIDEO_REQUEST_BODY_BYTES = 105 * 1024 * 1024
DEFAULT_MAX_VIDEO_DURATION_SECONDS = 300.0
DEFAULT_MAX_VIDEO_FRAME_COUNT = 10000
DEFAULT_MAX_VIDEO_DIMENSION = 3840
DEFAULT_MAX_VIDEO_PIXELS = 8_000_000
DEFAULT_ALLOWED_VIDEO_CONTAINERS = frozenset(
    {"mov", "mp4", "m4v", "3gp", "3g2", "mj2", "matroska", "webm", "avi", "flv"}
)
DEFAULT_ALLOWED_VIDEO_CODECS = frozenset(
    {"h264", "hevc", "vp8", "vp9", "av1", "mpeg4", "msmpeg4", "theora"}
)
DEFAULT_ALLOWED_VIDEO_AUDIO_CODECS = frozenset(
    {"aac", "mp3", "opus", "vorbis", "flac", "pcm_s16le", "pcm_s24le", "alac"}
)
DEFAULT_MAX_FILE_UPLOAD_BYTES = 10 * 1024 * 1024
DEFAULT_ALLOWED_TEXT_EXTENSIONS = frozenset(
    {
        "txt",
        "md",
        "log",
        "csv",
        "json",
        "xml",
        "html",
        "htm",
        "rtf",
        "ini",
        "conf",
        "yaml",
        "yml",
        "toml",
    }
)
DEFAULT_ALLOWED_IMAGE_EXTENSIONS = frozenset(
    {"png", "jpg", "jpeg", "webp", "bmp", "tiff", "tif", "gif", "avif"}
)
DEFAULT_ALLOWED_FILE_EXTENSIONS = DEFAULT_ALLOWED_TEXT_EXTENSIONS | DEFAULT_ALLOWED_IMAGE_EXTENSIONS


@dataclass(frozen=True)
class BackendSettings:
    tesseract_executable: str
    tesseract_languages: str
    max_image_upload_bytes: int
    max_image_pixels: int
    max_image_dimension: int
    max_audio_upload_bytes: int
    max_audio_request_body_bytes: int
    max_audio_duration_seconds: float
    max_audio_decoded_samples_per_channel: int
    max_audio_riff_chunk_count: int
    max_audio_packet_count: int
    max_audio_metadata_chunk_bytes: int
    max_audio_total_metadata_bytes: int
    allowed_audio_sample_rates: frozenset[int]
    allowed_audio_channel_counts: frozenset[int]
    allowed_audio_channel_layouts: frozenset[str]
    audio_model_path: str | None
    max_video_upload_bytes: int
    max_video_request_body_bytes: int
    max_video_duration_seconds: float
    max_video_frame_count: int
    max_video_dimension: int
    max_video_pixels: int
    allowed_video_containers: frozenset[str]
    allowed_video_codecs: frozenset[str]
    allowed_video_audio_codecs: frozenset[str]
    max_file_upload_bytes: int
    allowed_file_extensions: frozenset[str]


def get_backend_settings() -> BackendSettings:
    return BackendSettings(
        tesseract_executable=os.environ.get(
            "MIRSAD_TESSERACT_EXECUTABLE",
            DEFAULT_TESSERACT_EXECUTABLE,
        ),
        tesseract_languages=os.environ.get(
            "MIRSAD_TESSERACT_LANGUAGES",
            DEFAULT_TESSERACT_LANGUAGES,
        ),
        max_image_upload_bytes=int(
            os.environ.get(
                "MIRSAD_MAX_IMAGE_UPLOAD_BYTES",
                str(DEFAULT_MAX_IMAGE_UPLOAD_BYTES),
            )
        ),
        max_image_pixels=int(
            os.environ.get(
                "MIRSAD_MAX_IMAGE_PIXELS",
                str(DEFAULT_MAX_IMAGE_PIXELS),
            )
        ),
        max_image_dimension=int(
            os.environ.get(
                "MIRSAD_MAX_IMAGE_DIMENSION",
                str(DEFAULT_MAX_IMAGE_DIMENSION),
            )
        ),
        max_audio_upload_bytes=int(
            os.environ.get(
                "MIRSAD_MAX_AUDIO_UPLOAD_BYTES",
                str(DEFAULT_MAX_AUDIO_UPLOAD_BYTES),
            )
        ),
        max_audio_request_body_bytes=int(
            os.environ.get(
                "MIRSAD_MAX_AUDIO_REQUEST_BODY_BYTES",
                str(DEFAULT_MAX_AUDIO_REQUEST_BODY_BYTES),
            )
        ),
        max_audio_duration_seconds=float(
            os.environ.get(
                "MIRSAD_MAX_AUDIO_DURATION_SECONDS",
                str(DEFAULT_MAX_AUDIO_DURATION_SECONDS),
            )
        ),
        max_audio_decoded_samples_per_channel=int(
            os.environ.get(
                "MIRSAD_MAX_AUDIO_DECODED_SAMPLES_PER_CHANNEL",
                str(DEFAULT_MAX_AUDIO_DECODED_SAMPLES_PER_CHANNEL),
            )
        ),
        max_audio_riff_chunk_count=int(
            os.environ.get(
                "MIRSAD_MAX_AUDIO_RIFF_CHUNK_COUNT",
                str(DEFAULT_MAX_AUDIO_RIFF_CHUNK_COUNT),
            )
        ),
        max_audio_packet_count=int(
            os.environ.get(
                "MIRSAD_MAX_AUDIO_PACKET_COUNT",
                str(DEFAULT_MAX_AUDIO_PACKET_COUNT),
            )
        ),
        max_audio_metadata_chunk_bytes=int(
            os.environ.get(
                "MIRSAD_MAX_AUDIO_METADATA_CHUNK_BYTES",
                str(DEFAULT_MAX_AUDIO_METADATA_CHUNK_BYTES),
            )
        ),
        max_audio_total_metadata_bytes=int(
            os.environ.get(
                "MIRSAD_MAX_AUDIO_TOTAL_METADATA_BYTES",
                str(DEFAULT_MAX_AUDIO_TOTAL_METADATA_BYTES),
            )
        ),
        allowed_audio_sample_rates=DEFAULT_ALLOWED_AUDIO_SAMPLE_RATES,
        allowed_audio_channel_counts=DEFAULT_ALLOWED_AUDIO_CHANNEL_COUNTS,
        allowed_audio_channel_layouts=DEFAULT_ALLOWED_AUDIO_CHANNEL_LAYOUTS,
        audio_model_path=os.environ.get("MIRSAD_AUDIO_MODEL_PATH"),
        max_video_upload_bytes=int(
            os.environ.get(
                "MIRSAD_MAX_VIDEO_UPLOAD_BYTES",
                str(DEFAULT_MAX_VIDEO_UPLOAD_BYTES),
            )
        ),
        max_video_request_body_bytes=int(
            os.environ.get(
                "MIRSAD_MAX_VIDEO_REQUEST_BODY_BYTES",
                str(DEFAULT_MAX_VIDEO_REQUEST_BODY_BYTES),
            )
        ),
        max_video_duration_seconds=float(
            os.environ.get(
                "MIRSAD_MAX_VIDEO_DURATION_SECONDS",
                str(DEFAULT_MAX_VIDEO_DURATION_SECONDS),
            )
        ),
        max_video_frame_count=int(
            os.environ.get(
                "MIRSAD_MAX_VIDEO_FRAME_COUNT",
                str(DEFAULT_MAX_VIDEO_FRAME_COUNT),
            )
        ),
        max_video_dimension=int(
            os.environ.get(
                "MIRSAD_MAX_VIDEO_DIMENSION",
                str(DEFAULT_MAX_VIDEO_DIMENSION),
            )
        ),
        max_video_pixels=int(
            os.environ.get(
                "MIRSAD_MAX_VIDEO_PIXELS",
                str(DEFAULT_MAX_VIDEO_PIXELS),
            )
        ),
        allowed_video_containers=DEFAULT_ALLOWED_VIDEO_CONTAINERS,
        allowed_video_codecs=DEFAULT_ALLOWED_VIDEO_CODECS,
        allowed_video_audio_codecs=DEFAULT_ALLOWED_VIDEO_AUDIO_CODECS,
        max_file_upload_bytes=int(
            os.environ.get(
                "MIRSAD_MAX_FILE_UPLOAD_BYTES",
                str(DEFAULT_MAX_FILE_UPLOAD_BYTES),
            )
        ),
        allowed_file_extensions=DEFAULT_ALLOWED_FILE_EXTENSIONS,
    )
