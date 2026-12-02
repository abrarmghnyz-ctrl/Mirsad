from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, local
from types import SimpleNamespace

import pytesseract
from PIL import Image
from pytesseract import TesseractNotFoundError

from backend.app.services.image_ocr import (
    ImageOcrError,
    TesseractUnavailableError,
    extract_text_from_image,
)


def test_successful_extraction_returns_exact_text(monkeypatch):
    image = Image.new("RGB", (10, 10), "white")
    expected = "  مرحبا\nHello  "
    settings = SimpleNamespace(
        tesseract_executable=r"C:\Tesseract\tesseract.exe",
        tesseract_languages="ara+eng",
    )
    monkeypatch.setattr(
        "backend.app.services.image_ocr.get_backend_settings",
        lambda: settings,
    )
    monkeypatch.setattr(Path, "is_file", lambda _path: True)
    monkeypatch.setattr(
        pytesseract,
        "image_to_string",
        lambda _image, lang: expected,
    )

    assert extract_text_from_image(image) == expected


def test_configured_executable_and_languages_are_passed(monkeypatch):
    image = Image.new("RGB", (10, 10), "white")
    settings = SimpleNamespace(
        tesseract_executable=r"C:\Custom\tesseract.exe",
        tesseract_languages="eng",
    )
    captured = {}

    monkeypatch.setattr(
        "backend.app.services.image_ocr.get_backend_settings",
        lambda: settings,
    )
    monkeypatch.setattr(Path, "is_file", lambda _path: True)

    def fake_image_to_string(received_image, lang):
        captured["image"] = received_image
        captured["executable"] = pytesseract.pytesseract.tesseract_cmd
        captured["languages"] = lang
        return "OCR text"

    monkeypatch.setattr(pytesseract, "image_to_string", fake_image_to_string)

    assert extract_text_from_image(image) == "OCR text"
    assert captured == {
        "image": image,
        "executable": r"C:\Custom\tesseract.exe",
        "languages": "eng",
    }


def test_missing_tesseract_raises_unavailable_error(monkeypatch):
    image = Image.new("RGB", (10, 10), "white")
    settings = SimpleNamespace(
        tesseract_executable=r"C:\Missing\tesseract.exe",
        tesseract_languages="ara+eng",
    )
    monkeypatch.setattr(
        "backend.app.services.image_ocr.get_backend_settings",
        lambda: settings,
    )
    monkeypatch.setattr(Path, "is_file", lambda _path: False)

    try:
        extract_text_from_image(image)
    except TesseractUnavailableError:
        pass
    else:
        raise AssertionError("TesseractUnavailableError was not raised")


def test_tesseract_not_found_is_translated(monkeypatch):
    image = Image.new("RGB", (10, 10), "white")
    settings = SimpleNamespace(
        tesseract_executable=r"C:\Tesseract\tesseract.exe",
        tesseract_languages="ara+eng",
    )
    monkeypatch.setattr(
        "backend.app.services.image_ocr.get_backend_settings",
        lambda: settings,
    )
    monkeypatch.setattr(Path, "is_file", lambda _path: True)
    previous = pytesseract.pytesseract.tesseract_cmd

    def fail(_image, lang):
        raise TesseractNotFoundError()

    monkeypatch.setattr(pytesseract, "image_to_string", fail)

    try:
        extract_text_from_image(image)
    except TesseractUnavailableError:
        pass
    else:
        raise AssertionError("TesseractUnavailableError was not raised")

    assert pytesseract.pytesseract.tesseract_cmd == previous


def test_empty_configured_language_falls_back_to_ara_eng(monkeypatch):
    image = Image.new("RGB", (10, 10), "white")
    settings = SimpleNamespace(
        tesseract_executable=r"C:\Tesseract\tesseract.exe",
        tesseract_languages="",
    )
    captured = {}

    monkeypatch.setattr(
        "backend.app.services.image_ocr.get_backend_settings",
        lambda: settings,
    )
    monkeypatch.setattr(Path, "is_file", lambda _path: True)

    def fake_image_to_string(_image, lang):
        captured["languages"] = lang
        return "OCR text"

    monkeypatch.setattr(pytesseract, "image_to_string", fake_image_to_string)

    assert extract_text_from_image(image) == "OCR text"
    assert captured["languages"] == "ara+eng"


def test_other_ocr_failure_raises_image_ocr_error(monkeypatch):
    image = Image.new("RGB", (10, 10), "white")
    settings = SimpleNamespace(
        tesseract_executable=r"C:\Tesseract\tesseract.exe",
        tesseract_languages="ara+eng",
    )
    monkeypatch.setattr(
        "backend.app.services.image_ocr.get_backend_settings",
        lambda: settings,
    )
    monkeypatch.setattr(Path, "is_file", lambda _path: True)

    def fail(_image, lang):
        raise RuntimeError("service failure")

    monkeypatch.setattr(pytesseract, "image_to_string", fail)

    try:
        extract_text_from_image(image)
    except ImageOcrError as exc:
        assert type(exc) is ImageOcrError
        assert "Tesseract executable" not in str(exc)
    else:
        raise AssertionError("ImageOcrError was not raised")


def test_previous_global_command_is_restored_after_success(monkeypatch):
    image = Image.new("RGB", (10, 10), "white")
    settings = SimpleNamespace(
        tesseract_executable=r"C:\Tesseract\tesseract.exe",
        tesseract_languages="ara+eng",
    )
    previous = pytesseract.pytesseract.tesseract_cmd
    monkeypatch.setattr(
        "backend.app.services.image_ocr.get_backend_settings",
        lambda: settings,
    )
    monkeypatch.setattr(Path, "is_file", lambda _path: True)
    monkeypatch.setattr(pytesseract, "image_to_string", lambda _image, lang: "ok")

    extract_text_from_image(image)

    assert pytesseract.pytesseract.tesseract_cmd == previous


def test_previous_global_command_is_restored_after_failure(monkeypatch):
    image = Image.new("RGB", (10, 10), "white")
    settings = SimpleNamespace(
        tesseract_executable=r"C:\Tesseract\tesseract.exe",
        tesseract_languages="ara+eng",
    )
    previous = pytesseract.pytesseract.tesseract_cmd
    monkeypatch.setattr(
        "backend.app.services.image_ocr.get_backend_settings",
        lambda: settings,
    )
    monkeypatch.setattr(Path, "is_file", lambda _path: True)

    def fail(_image, lang):
        raise RuntimeError("failure")

    monkeypatch.setattr(pytesseract, "image_to_string", fail)

    try:
        extract_text_from_image(image)
    except ImageOcrError:
        pass

    assert pytesseract.pytesseract.tesseract_cmd == previous


def test_concurrent_calls_do_not_interfere(monkeypatch):
    first_settings = SimpleNamespace(
        tesseract_executable=r"C:\First\tesseract.exe",
        tesseract_languages="eng",
    )
    second_settings = SimpleNamespace(
        tesseract_executable=r"C:\Second\tesseract.exe",
        tesseract_languages="ara",
    )
    settings_by_image = {
        "first": first_settings,
        "second": second_settings,
    }
    observed = {}
    thread_settings = local()
    first_entered = Event()
    allow_first_to_finish = Event()
    second_entered = Event()
    previous = pytesseract.pytesseract.tesseract_cmd

    monkeypatch.setattr(Path, "is_file", lambda _path: True)

    def get_settings():
        return settings_by_image[thread_settings.name]

    monkeypatch.setattr(
        "backend.app.services.image_ocr.get_backend_settings",
        get_settings,
    )

    def fake_image_to_string(image, lang):
        name = "first" if image.info["name"] == "first" else "second"
        if name == "first":
            first_entered.set()
            assert allow_first_to_finish.wait(timeout=1)
        else:
            second_entered.set()

        observed[name] = (pytesseract.pytesseract.tesseract_cmd, lang)
        return name

    monkeypatch.setattr(pytesseract, "image_to_string", fake_image_to_string)

    def run(name):
        thread_settings.name = name
        image = Image.new("RGB", (10, 10), "white")
        image.info["name"] = name
        return extract_text_from_image(image)

    with ThreadPoolExecutor(max_workers=2) as executor:
        first_future = executor.submit(run, "first")
        assert first_entered.wait(timeout=1)

        second_future = executor.submit(run, "second")
        assert not second_entered.wait(timeout=0.05)

        allow_first_to_finish.set()

        results = {
            "first": first_future.result(timeout=2),
            "second": second_future.result(timeout=2),
        }
        assert second_entered.wait(timeout=1)

    assert results == {"first": "first", "second": "second"}
    assert observed == {
        "first": (r"C:\First\tesseract.exe", "eng"),
        "second": (r"C:\Second\tesseract.exe", "ara"),
    }
    assert pytesseract.pytesseract.tesseract_cmd == previous
