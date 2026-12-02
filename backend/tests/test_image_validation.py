import io
import warnings
from types import SimpleNamespace

import pytest
from PIL import Image, features

from backend.app.services.image_validation import (
    InvalidImageError,
    ImageConfigurationError,
    OversizedImageError,
    UnsupportedImageFormatError,
    decode_and_validate_image,
)


DEFAULT_SETTINGS = SimpleNamespace(
    max_image_upload_bytes=10 * 1024 * 1024,
    max_image_pixels=12_000_000,
    max_image_dimension=6000,
)


def set_settings(monkeypatch, **overrides):
    values = {
        "max_image_upload_bytes": DEFAULT_SETTINGS.max_image_upload_bytes,
        "max_image_pixels": DEFAULT_SETTINGS.max_image_pixels,
        "max_image_dimension": DEFAULT_SETTINGS.max_image_dimension,
    }
    values.update(overrides)
    monkeypatch.setattr(
        "backend.app.services.image_validation.get_backend_settings",
        lambda: SimpleNamespace(**values),
    )


def generate_image_bytes(
    image_format,
    size=(32, 24),
    color=(180, 40, 20),
    frames=None,
):
    buffer = io.BytesIO()
    if frames is not None:
        base = Image.new("RGB", size, frames[0])
        remaining = [Image.new("RGB", size, frame) for frame in frames[1:]]
        save_kwargs = {}
        if image_format == "GIF":
            save_kwargs["save_all"] = True
            base.save(buffer, format=image_format, append_images=remaining, **save_kwargs)
        elif image_format == "TIFF":
            save_kwargs["save_all"] = True
            base.save(buffer, format=image_format, append_images=remaining, **save_kwargs)
        else:
            base.save(buffer, format=image_format)
    else:
        image = Image.new("RGB", size, color)
        image.save(buffer, format=image_format)
    return buffer.getvalue()


def has_decoder(image_format):
    feature = {
        "JPEG": "jpg",
        "WEBP": "webp",
        "TIFF": "libtiff",
        "AVIF": "avif",
    }.get(image_format)
    return feature is None or bool(features.check(feature))


@pytest.mark.parametrize(
    ("image_format", "size"),
    [
        ("PNG", (32, 24)),
        ("JPEG", (31, 23)),
        ("WEBP", (30, 22)),
        ("BMP", (29, 21)),
        ("TIFF", (28, 20)),
        ("GIF", (27, 19)),
        ("AVIF", (26, 18)),
    ],
)
def test_valid_generated_formats(monkeypatch, image_format, size):
    if not has_decoder(image_format):
        pytest.skip(f"{image_format} decoder unavailable")

    set_settings(monkeypatch)
    image_bytes = generate_image_bytes(image_format, size=size)
    with Image.open(io.BytesIO(image_bytes)) as source:
        assert source.format == image_format
        assert source.size == size

    result = decode_and_validate_image(image_bytes)
    try:
        assert result.format is None
        assert result.mode == "RGB"
        assert result.size == size
        assert result.getpixel((0, 0))[0] >= 0
    finally:
        result.close()


@pytest.mark.parametrize("actual_format", ["HEIF", "HEIC"])
def test_heic_heif_is_rejected(monkeypatch, actual_format):
    set_settings(monkeypatch)

    class FakeImage:
        format = actual_format

        def close(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

    monkeypatch.setattr(
        "backend.app.services.image_validation.Image.open",
        lambda _buffer: FakeImage(),
    )

    with pytest.raises(UnsupportedImageFormatError):
        decode_and_validate_image(b"heic-or-heif-content")


def test_unknown_actual_format_is_rejected(monkeypatch):
    set_settings(monkeypatch)

    class FakeImage:
        format = "UNKNOWN"

        def close(self):
            pass

    monkeypatch.setattr(
        "backend.app.services.image_validation.Image.open",
        lambda _buffer: FakeImage(),
    )

    with pytest.raises(UnsupportedImageFormatError):
        decode_and_validate_image(b"unknown-image-content")


def test_format_is_detected_from_content_not_filename_or_mime(monkeypatch):
    set_settings(monkeypatch)
    image_bytes = generate_image_bytes("PNG", size=(16, 16))
    result = decode_and_validate_image(image_bytes)
    try:
        assert result.mode == "RGB"
        assert result.size == (16, 16)
    finally:
        result.close()


def test_upload_size_limit(monkeypatch):
    set_settings(monkeypatch, max_image_upload_bytes=10)

    with pytest.raises(OversizedImageError):
        decode_and_validate_image(b"x" * 11)


def test_pixel_count_limit(monkeypatch):
    set_settings(monkeypatch, max_image_pixels=100)
    image_bytes = generate_image_bytes("PNG", size=(11, 10))
    convert_called = False

    original_convert = Image.Image.convert

    def reject_convert(_image, *args, **kwargs):
        nonlocal convert_called
        convert_called = True
        return original_convert(_image, *args, **kwargs)

    monkeypatch.setattr(Image.Image, "convert", reject_convert)

    with pytest.raises(OversizedImageError):
        decode_and_validate_image(image_bytes)
    assert not convert_called


def test_dimension_limit(monkeypatch):
    set_settings(monkeypatch, max_image_dimension=20)
    image_bytes = generate_image_bytes("PNG", size=(21, 10))
    convert_called = False

    original_convert = Image.Image.convert

    def reject_convert(_image, *args, **kwargs):
        nonlocal convert_called
        convert_called = True
        return original_convert(_image, *args, **kwargs)

    monkeypatch.setattr(Image.Image, "convert", reject_convert)

    with pytest.raises(OversizedImageError):
        decode_and_validate_image(image_bytes)
    assert not convert_called


@pytest.mark.parametrize(
    "corrupt_bytes",
    [
        b"",
        b"not an image",
        b"\x89PNG\r\n\x1a\ntruncated",
    ],
)
def test_corrupt_and_truncated_data(monkeypatch, corrupt_bytes):
    set_settings(monkeypatch)

    with pytest.raises(InvalidImageError):
        decode_and_validate_image(corrupt_bytes)


@pytest.mark.parametrize("exception_type", [OSError, SyntaxError, EOFError])
def test_decoder_exceptions_are_translated(monkeypatch, exception_type):
    set_settings(monkeypatch)

    def fail_open(_buffer):
        raise exception_type("decoder failure")

    monkeypatch.setattr(
        "backend.app.services.image_validation.Image.open",
        fail_open,
    )

    with pytest.raises(InvalidImageError):
        decode_and_validate_image(b"corrupt")


def test_decompression_bomb_warning(monkeypatch):
    set_settings(monkeypatch)

    class FakeSource:
        format = "PNG"
        size = (10, 10)

        def seek(self, _frame):
            pass

        def convert(self, _mode):
            return FakeNormalized()

        def close(self):
            pass

    class FakeNormalized:
        def load(self):
            warnings.warn(
                "decompression bomb",
                Image.DecompressionBombWarning,
            )

        def close(self):
            pass

    monkeypatch.setattr(
        "backend.app.services.image_validation.Image.open",
        lambda _buffer: FakeSource(),
    )

    with pytest.raises(OversizedImageError):
        decode_and_validate_image(b"bomb")


def test_decompression_bomb_error(monkeypatch):
    set_settings(monkeypatch)

    class FakeSource:
        format = "PNG"
        size = (10, 10)

        def seek(self, _frame):
            pass

        def convert(self, _mode):
            raise Image.DecompressionBombError("decompression bomb")

        def close(self):
            pass

    monkeypatch.setattr(
        "backend.app.services.image_validation.Image.open",
        lambda _buffer: FakeSource(),
    )

    with pytest.raises(OversizedImageError):
        decode_and_validate_image(generate_image_bytes("PNG"))


def test_gif_uses_only_first_frame(monkeypatch):
    set_settings(monkeypatch)
    image_bytes = generate_image_bytes(
        "GIF",
        size=(20, 20),
        frames=((255, 0, 0), (0, 0, 255)),
    )
    with Image.open(io.BytesIO(image_bytes)) as source:
        assert getattr(source, "n_frames", 1) == 2

    result = decode_and_validate_image(image_bytes)
    try:
        assert result.getpixel((0, 0)) == (255, 0, 0)
    finally:
        result.close()


def test_multi_frame_tiff_uses_only_first_frame(monkeypatch):
    if not has_decoder("TIFF"):
        pytest.skip("TIFF decoder unavailable")
    set_settings(monkeypatch)
    image_bytes = generate_image_bytes(
        "TIFF",
        size=(20, 20),
        frames=((255, 0, 0), (0, 0, 255)),
    )
    with Image.open(io.BytesIO(image_bytes)) as source:
        assert getattr(source, "n_frames", 1) == 2

    result = decode_and_validate_image(image_bytes)
    try:
        assert result.getpixel((0, 0)) == (255, 0, 0)
    finally:
        result.close()


def test_returned_image_is_detached_and_usable(monkeypatch):
    set_settings(monkeypatch)
    image_bytes = generate_image_bytes("PNG", size=(12, 8))
    result = decode_and_validate_image(image_bytes)

    assert result.mode == "RGB"
    assert result.size == (12, 8)
    assert result.getpixel((5, 4))[0] >= 0
    result.close()


def test_internal_source_normalized_image_and_buffer_are_closed(monkeypatch):
    set_settings(monkeypatch)
    resource_state = {"source_closed": False, "normalized_closed": False, "buffer_closed": False}

    class TrackingBuffer:
        def close(self):
            resource_state["buffer_closed"] = True

    class TrackingNormalized:
        def load(self):
            pass

        def copy(self):
            return Image.new("RGB", (8, 6), (100, 150, 200))

        def close(self):
            resource_state["normalized_closed"] = True

    class TrackingSource:
        format = "PNG"
        size = (8, 6)

        def seek(self, _frame):
            pass

        def convert(self, _mode):
            return TrackingNormalized()

        def close(self):
            resource_state["source_closed"] = True

    tracking_buffer = TrackingBuffer()
    monkeypatch.setattr(
        "backend.app.services.image_validation.io.BytesIO",
        lambda _bytes: tracking_buffer,
    )
    monkeypatch.setattr(
        "backend.app.services.image_validation.Image.open",
        lambda _buffer: TrackingSource(),
    )

    result = decode_and_validate_image(b"png")
    try:
        assert result.mode == "RGB"
        assert result.getpixel((0, 0)) == (100, 150, 200)
    finally:
        result.close()

    assert resource_state == {
        "source_closed": True,
        "normalized_closed": True,
        "buffer_closed": True,
    }


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("max_image_upload_bytes", 0),
        ("max_image_pixels", -1),
        ("max_image_dimension", True),
        ("max_image_upload_bytes", "1024"),
    ],
)
def test_invalid_configuration_values(monkeypatch, name, value):
    set_settings(monkeypatch, **{name: value})

    with pytest.raises(ImageConfigurationError):
        decode_and_validate_image(b"anything")


def test_memory_error_is_not_swallowed(monkeypatch):
    set_settings(monkeypatch)

    def raise_memory_error(_buffer):
        raise MemoryError("allocation failed")

    monkeypatch.setattr(
        "backend.app.services.image_validation.Image.open",
        raise_memory_error,
    )

    with pytest.raises(MemoryError):
        decode_and_validate_image(b"memory")
