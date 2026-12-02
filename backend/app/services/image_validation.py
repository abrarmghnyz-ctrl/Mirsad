import io
from warnings import catch_warnings, simplefilter

from PIL import Image, UnidentifiedImageError
from PIL import features

from backend.app.config import get_backend_settings


ALLOWED_IMAGE_FORMATS = {
    "PNG",
    "JPEG",
    "WEBP",
    "BMP",
    "TIFF",
    "GIF",
    "AVIF",
}


class ImageValidationError(ValueError):
    pass


class UnsupportedImageFormatError(ImageValidationError):
    pass


class OversizedImageError(ImageValidationError):
    pass


class InvalidImageError(ImageValidationError):
    pass


class ImageConfigurationError(ImageValidationError):
    pass


def _validate_configuration(settings) -> None:
    limits = (
        ("maximum upload bytes", settings.max_image_upload_bytes),
        ("maximum pixel count", settings.max_image_pixels),
        ("maximum image dimension", settings.max_image_dimension),
    )
    for name, value in limits:
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            raise ImageConfigurationError(
                f"Invalid image configuration: {name} must be a positive integer."
            )


def decode_and_validate_image(image_bytes: bytes) -> Image.Image:
    settings = get_backend_settings()
    _validate_configuration(settings)

    if not isinstance(image_bytes, bytes):
        raise InvalidImageError("Image content must be provided as bytes.")
    if len(image_bytes) > settings.max_image_upload_bytes:
        raise OversizedImageError("Image upload exceeds the maximum allowed size.")
    if not image_bytes:
        raise InvalidImageError("Image content is empty.")

    buffer = io.BytesIO(image_bytes)
    image = None
    normalized = None

    try:
        with catch_warnings():
            simplefilter("error", Image.DecompressionBombWarning)

            try:
                image = Image.open(buffer)
            except (
                UnidentifiedImageError,
                OSError,
                SyntaxError,
                EOFError,
            ) as exc:
                raise InvalidImageError("Image content is not a supported valid image.") from exc

            actual_format = (image.format or "").upper()
            if actual_format in {"HEIF", "HEIC"}:
                raise UnsupportedImageFormatError(
                    "HEIC/HEIF images are not supported."
                )

            if actual_format not in ALLOWED_IMAGE_FORMATS:
                raise UnsupportedImageFormatError(
                    "This image format is not supported."
                )

            if actual_format == "JPEG" and not features.check("jpg"):
                raise UnsupportedImageFormatError(
                    "JPEG decoding is unavailable."
                )
            if actual_format == "WEBP" and not features.check("webp"):
                raise UnsupportedImageFormatError(
                    "WebP decoding is unavailable."
                )
            if actual_format == "TIFF" and not features.check("libtiff"):
                raise UnsupportedImageFormatError(
                    "TIFF decoding is unavailable."
                )
            if actual_format == "AVIF" and not features.check("avif"):
                raise UnsupportedImageFormatError(
                    "AVIF decoding is unavailable."
                )

            try:
                image.seek(0)
                width, height = image.size
            except (OSError, SyntaxError, EOFError, ValueError) as exc:
                raise InvalidImageError("Image dimensions could not be read.") from exc

            if width <= 0 or height <= 0:
                raise InvalidImageError("Image dimensions are invalid.")
            if width > settings.max_image_dimension or height > settings.max_image_dimension:
                raise OversizedImageError(
                    "Image dimension exceeds the maximum allowed size."
                )
            if width * height > settings.max_image_pixels:
                raise OversizedImageError(
                    "Image pixel count exceeds the maximum allowed size."
                )

            try:
                normalized = image.convert("RGB")
                normalized.load()
            except (
                UnidentifiedImageError,
                OSError,
                SyntaxError,
                EOFError,
                ValueError,
            ) as exc:
                raise InvalidImageError("Image content could not be decoded.") from exc

            return normalized.copy()
    except Image.DecompressionBombWarning as exc:
        raise OversizedImageError("Image exceeds the safe decoding limits.") from exc
    except Image.DecompressionBombError as exc:
        raise OversizedImageError("Image exceeds the safe decoding limits.") from exc
    finally:
        if normalized is not None:
            normalized.close()
        if image is not None:
            image.close()
        buffer.close()
