from pathlib import Path
from threading import Lock

import pytesseract
from PIL import Image
from pytesseract import TesseractNotFoundError

from backend.app.config import DEFAULT_TESSERACT_LANGUAGES, get_backend_settings


class ImageOcrError(RuntimeError):
    pass


class TesseractUnavailableError(ImageOcrError):
    pass


_pytesseract_lock = Lock()


def extract_text_from_image(image: Image.Image) -> str:
    settings = get_backend_settings()
    executable = settings.tesseract_executable

    if not executable or not Path(executable).is_file():
        raise TesseractUnavailableError("Tesseract executable is unavailable.")

    languages = settings.tesseract_languages or DEFAULT_TESSERACT_LANGUAGES

    with _pytesseract_lock:
        previous_executable = pytesseract.pytesseract.tesseract_cmd
        pytesseract.pytesseract.tesseract_cmd = executable

        try:
            try:
                return pytesseract.image_to_string(image, lang=languages)
            except TesseractNotFoundError as exc:
                raise TesseractUnavailableError(
                    "Tesseract executable is unavailable."
                ) from exc
            except Exception as exc:
                raise ImageOcrError("Image OCR failed.") from exc
        finally:
            pytesseract.pytesseract.tesseract_cmd = previous_executable
