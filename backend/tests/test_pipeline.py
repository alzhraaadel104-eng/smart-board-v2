"""Tests for the rebuilt pipeline, mapped to the manual case ids in TESTING/.

Each test name carries the id of the matching row in TESTING/test-cases.md, so a
grader can move between the manual table and this file.
"""
import base64
import hashlib
import hmac
import json
from io import BytesIO
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.main import app
from app.layout.structure import build_page
from app.vision.classifier import classify_layout
from app.vision.detector import detect_rectangles
from app.generator.site import render_site, render_single_file

client = TestClient(app)
SECRET = "test-session-secret-that-is-at-least-32-characters"


def _png(size=(480, 360), draw=None):
    image = Image.new("RGB", size, "white")
    if draw:
        draw(ImageDraw.Draw(image))
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def _sketch_png():
    def draw(pen):
        pen.rectangle((60, 40, 420, 320), outline="black", width=3)
        pen.rectangle((100, 120, 380, 170), outline="black", width=3)
        pen.rectangle((100, 200, 380, 250), outline="black", width=3)
        pen.rectangle((160, 270, 320, 305), outline="black", width=3)
    return _png(draw=draw)


def _register(monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", SECRET)
    suffix = uuid4().hex[:12]
    response = client.post("/api/auth/register", json={
        "username": f"user_{suffix}",
        "email": f"{suffix}@example.com",
        "password": "test-password-123",
    })
    assert response.status_code == 200
    return response


LOGIN_TEXT = [
    {"text": "Login", "bbox": [190, 70, 280, 108], "confidence": 0.99},
    {"text": "Email", "bbox": [104, 96, 170, 122], "confidence": 0.99},
    {"text": "Password", "bbox": [104, 176, 220, 202], "confidence": 0.99},
    {"text": "Sign in", "bbox": [190, 278, 290, 308], "confidence": 0.98},
]

LOGIN_BOXES = [
    (60, 40, 360, 290),
    (100, 120, 280, 50),
    (100, 200, 280, 50),
    (160, 270, 160, 35),
]


# ---------------------------------------------------------------- auth (TC-A)
def test_TC_A01_register_with_valid_data_signs_in(monkeypatch):
    response = _register(monkeypatch)
    body = response.json()
    assert body["authenticated"] is True
    assert "smart_sketch_session" in response.cookies


def test_TC_A02_duplicate_username_is_rejected(monkeypatch):
    _register(monkeypatch)
    suffix = uuid4().hex[:12]
    client.post("/api/auth/register", json={
        "username": f"dup_{suffix}", "email": f"a{suffix}@example.com", "password": "test-password-123",
    })
    response = client.post("/api/auth/register", json={
        "username": f"dup_{suffix}", "email": f"b{suffix}@example.com", "password": "test-password-123",
    })
    assert response.status_code == 409


def test_TC_A03_invalid_username_is_rejected(monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", SECRET)
    response = client.post("/api/auth/register", json={
        "username": "bad name!", "email": "x@example.com", "password": "test-password-123",
    })
    assert response.status_code == 422


def test_TC_A04_short_password_is_rejected(monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", SECRET)
    response = client.post("/api/auth/register", json={
        "username": "shortpw", "email": "short@example.com", "password": "short",
    })
    assert response.status_code == 422


def test_TC_A05_login_with_correct_password(monkeypatch):
    response = _register(monkeypatch)
    username = response.json()["username"]
    client.post("/api/auth/logout")
    login = client.post("/api/auth/login", json={"username": username, "password": "test-password-123"})
    assert login.status_code == 200
    assert login.json()["authenticated"] is True


def test_TC_A06_login_with_wrong_password(monkeypatch):
    response = _register(monkeypatch)
    username = response.json()["username"]
    client.post("/api/auth/logout")
    login = client.post("/api/auth/login", json={"username": username, "password": "not-the-password"})
    assert login.status_code == 401


def test_TC_A07_me_without_session(monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", SECRET)
    client.post("/api/auth/logout")
    assert client.get("/api/auth/me").status_code == 401


def test_TC_A08_me_with_session(monkeypatch):
    _register(monkeypatch)
    response = client.get("/api/auth/me")
    assert response.status_code == 200
    assert response.json()["authenticated"] is True


def test_TC_A09_logout_ends_the_session(monkeypatch):
    _register(monkeypatch)
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/auth/me").status_code == 401


def test_TC_A10_tampered_session_cookie_is_rejected(monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", SECRET)
    payload = base64.urlsafe_b64encode(json.dumps({"uid": 1, "exp": 9999999999}).encode()).decode().rstrip("=")
    signature = base64.urlsafe_b64encode(
        hmac.new(SECRET.encode(), payload.encode(), hashlib.sha256).digest()
    ).decode().rstrip("=")
    client.cookies.set("smart_sketch_session", f"{payload}.{signature[:-2]}xx")
    assert client.get("/api/auth/me").status_code == 401
    client.cookies.clear()


def test_TC_A11_expired_session_is_rejected(monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", SECRET)
    payload = base64.urlsafe_b64encode(json.dumps({"uid": 1, "exp": 1}).encode()).decode().rstrip("=")
    signature = base64.urlsafe_b64encode(
        hmac.new(SECRET.encode(), payload.encode(), hashlib.sha256).digest()
    ).decode().rstrip("=")
    client.cookies.set("smart_sketch_session", f"{payload}.{signature}")
    assert client.get("/api/auth/me").status_code == 401
    client.cookies.clear()


# ------------------------------------------------------- upload (TC-U)
def test_TC_U01_analyze_requires_a_session(monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", SECRET)
    client.post("/api/auth/logout")
    response = client.post("/api/analyze", files={"file": ("s.png", _sketch_png(), "image/png")})
    assert response.status_code == 401


def test_TC_U02_non_image_content_type_is_rejected(monkeypatch):
    _register(monkeypatch)
    response = client.post("/api/analyze", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert response.status_code == 400


def test_TC_U03_corrupt_image_bytes_are_rejected(monkeypatch):
    _register(monkeypatch)
    response = client.post("/api/analyze", files={"file": ("bad.png", b"not an image", "image/png")})
    assert response.status_code == 400


def test_TC_U04_unsupported_image_format_is_rejected(monkeypatch):
    _register(monkeypatch)
    stream = BytesIO()
    Image.new("RGB", (40, 40), "white").save(stream, format="GIF")
    response = client.post("/api/analyze", files={"file": ("a.gif", stream.getvalue(), "image/gif")})
    assert response.status_code == 400


def test_TC_U05_empty_file_is_rejected(monkeypatch):
    _register(monkeypatch)
    response = client.post("/api/analyze", files={"file": ("empty.png", b"", "image/png")})
    assert response.status_code == 400


def test_TC_U06_oversized_file_is_rejected(monkeypatch):
    _register(monkeypatch)
    big = b"\x89PNG\r\n\x1a\n" + b"0" * (12 * 1024 * 1024 + 10)
    response = client.post("/api/analyze", files={"file": ("big.png", big, "image/png")})
    assert response.status_code == 413


def test_TC_U07_valid_sketch_returns_generated_site(monkeypatch):
    _register(monkeypatch)
    monkeypatch.setattr("app.main.recognize_text", lambda image: list(LOGIN_TEXT))
    response = client.post("/api/analyze", files={"file": ("s.png", _sketch_png(), "image/png")})
    assert response.status_code == 200
    body = response.json()
    assert "<!DOCTYPE html>" in body["html"]
    assert 'href="style.css"' in body["html"]
    assert 'src="script.js"' in body["html"]
    assert body["css"] and body["javascript"]


def test_TC_U08_response_reports_structure_and_warnings(monkeypatch):
    _register(monkeypatch)
    monkeypatch.setattr("app.main.recognize_text", lambda image: list(LOGIN_TEXT))
    body = client.post("/api/analyze", files={"file": ("s.png", _sketch_png(), "image/png")}).json()
    assert body["structure"]["archetype"] in {"auth", "form"}
    assert isinstance(body["warnings"], list)
    assert body["analysis_provider"] == "local"


def test_TC_U09_unknown_provider_is_rejected(monkeypatch):
    _register(monkeypatch)
    response = client.post(
        "/api/analyze",
        files={"file": ("s.png", _sketch_png(), "image/png")},
        data={"provider": "banana"},
    )
    assert response.status_code == 400


def test_TC_U10_ocr_failure_still_generates_a_page(monkeypatch):
    _register(monkeypatch)

    def boom(image):
        raise RuntimeError("EasyOCR is not installed.")

    monkeypatch.setattr("app.main.recognize_text", boom)
    response = client.post("/api/analyze", files={"file": ("s.png", _sketch_png(), "image/png")})
    assert response.status_code == 200
    body = response.json()
    assert any("Text recognition is unavailable" in warning for warning in body["warnings"])
    assert "<!DOCTYPE html>" in body["html"]


# ------------------------------------------------ generated code (TC-G)
def _page_from(boxes, text, width, height):
    return build_page(classify_layout(boxes, text, width, height), width, height)


def test_TC_G01_login_sketch_becomes_a_sign_in_card():
    page = _page_from(LOGIN_BOXES, LOGIN_TEXT, 480, 360)
    assert page["archetype"] == "auth"
    fields = [block for section in page["sections"] for block in section["blocks"] if block["kind"] == "field"]
    assert [field["label"] for field in fields] == ["Email", "Password"]
    assert [field["input_type"] for field in fields] == ["email", "password"]
    site = render_site(page)
    assert 'type="email"' in site["html"] and 'type="password"' in site["html"]


def test_TC_G02_generated_html_escapes_user_text():
    boxes = [(40, 40, 300, 60)]
    text = [{"text": "<script>alert(1)</script>", "bbox": [60, 45, 280, 65], "confidence": 0.9}]
    site = render_site(_page_from(boxes, text, 480, 360))
    assert "<script>alert(1)</script>" not in site["html"]


def test_TC_G03_every_input_has_a_matching_label():
    site = render_site(_page_from(LOGIN_BOXES, LOGIN_TEXT, 480, 360))
    html = site["html"]
    for field_id in ("email", "password"):
        assert f'<label for="{field_id}">' in html
        assert f'id="{field_id}"' in html


def test_TC_G04_generated_css_does_not_pin_elements_with_absolute_positions():
    site = render_site(_page_from(LOGIN_BOXES, LOGIN_TEXT, 480, 360))
    assert "position: absolute" not in site["css"]
    assert "@media (max-width: 780px)" in site["css"]


def test_TC_G05_generated_css_keeps_the_page_shell_class():
    site = render_site(_page_from(LOGIN_BOXES, LOGIN_TEXT, 480, 360))
    assert ".sketch-canvas" in site["css"]
    assert 'class="sketch-canvas"' in site["html"]


def test_TC_G06_side_by_side_shapes_become_a_grid_row():
    boxes = [(20, 20, 140, 100), (170, 20, 140, 100), (320, 20, 140, 100)]
    page = _page_from(boxes, [], 480, 360)
    rows = [block for section in page["sections"] for block in section["blocks"] if block["kind"] == "row"]
    assert rows and rows[0]["columns"] == 3


def test_TC_G07_empty_input_renders_a_readable_page():
    page = build_page([], 100, 100)
    assert page["archetype"] == "empty"
    site = render_site(page)
    assert "<!DOCTYPE html>" in site["html"]
    assert "Nothing was detected" in site["html"]


def test_TC_G08_single_file_build_inlines_css_and_js():
    site = render_site(_page_from(LOGIN_BOXES, LOGIN_TEXT, 480, 360))
    single = render_single_file(site)
    assert "<style>" in single and 'href="style.css"' not in single
    assert "<script>" in single and 'src="script.js"' not in single


def test_TC_G09_zip_export_returns_the_three_files(monkeypatch):
    import zipfile

    _register(monkeypatch)
    response = client.post("/api/site/export", json={
        "filename": "login page", "html": "<!DOCTYPE html><html></html>", "css": "body{}", "javascript": "1;",
    })
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    archive = zipfile.ZipFile(BytesIO(response.content))
    assert set(archive.namelist()) == {"index.html", "style.css", "script.js", "README.md"}


def test_TC_G10_detector_keeps_outlines_and_drops_filled_blobs():
    def draw(pen):
        pen.rectangle((40, 40, 300, 120), outline="black", width=3)
        pen.rectangle((40, 200, 220, 218), fill="black")
    boxes = detect_rectangles(_decode(_png((360, 260), draw)))
    assert any(box[1] < 60 for box in boxes), "the drawn outline should be detected"
    assert not any(box[1] >= 190 for box in boxes), "a dense short blob is a word, not a control"


def test_TC_G11_label_above_a_field_binds_to_that_field():
    elements = classify_layout(
        [(60, 90, 260, 40)],
        [{"text": "Email", "bbox": [64, 60, 130, 84], "confidence": 0.9}],
        400, 300,
    )
    assert elements[0]["type"] == "input"
    assert elements[0]["label"] == "Email"
    assert elements[0]["input_type"] == "email"


def _decode(png_bytes):
    import numpy as np

    return np.array(Image.open(BytesIO(png_bytes)).convert("RGB"))


# ------------------------------------ a clean UI screenshot (TC-H)
# A real 720x574 login screenshot: thin grey lines, a filled blue button, a
# checkbox, and OCR that split "Log In" in two. These are the coordinates the
# detector and the OCR engine return for it, frozen here so the fixes that
# made that page readable cannot silently regress.
SHOT_BOXES = [
    (116, 112, 488, 77),    # Username field
    (114, 257, 490, 79),    # Password field
    (488, 361, 116, 57),    # filled "Log In" button
    (116, 368, 25, 25),     # Remember Me checkbox
    (270, 372, 32, 19),     # a glyph contour inside the words "Remember Me"
]

SHOT_TEXT = [
    {"text": "Username", "bbox": [112, 74, 240, 102], "confidence": 0.99},
    {"text": "Password", "bbox": [112, 220, 232, 248], "confidence": 0.99},
    {"text": "Remember Me", "bbox": [150, 366, 304, 392], "confidence": 0.97},
    {"text": "Log !", "bbox": [504, 371, 561, 410], "confidence": 0.30},
    {"text": "In", "bbox": [552, 376, 582, 400], "confidence": 0.99},
    {"text": "Register", "bbox": [112, 546, 204, 574], "confidence": 0.98},
    {"text": "Lost your password?", "bbox": [220, 543, 448, 572], "confidence": 0.79},
]


def _shot_elements():
    return classify_layout(SHOT_BOXES, SHOT_TEXT, 720, 574)


def test_TC_H01_words_split_by_ocr_are_joined_again():
    elements = _shot_elements()
    button = [element for element in elements if element["bbox"][0] == 488]
    assert button, "the filled button should be detected"
    assert button[0]["type"] == "button"
    assert button[0]["text"] == "Log In"


def test_TC_H02_a_glyph_inside_a_word_is_not_a_control():
    bboxes = [element["bbox"] for element in _shot_elements()]
    assert [270, 372, 302, 391] not in bboxes


def test_TC_H03_a_square_with_a_word_beside_it_is_a_checkbox():
    checkboxes = [element for element in _shot_elements() if element["type"] == "checkbox"]
    assert len(checkboxes) == 1
    assert checkboxes[0]["label"] == "Remember Me"
    assert checkboxes[0]["bbox"] == [116, 368, 141, 393]


def test_TC_H04_login_screenshot_becomes_a_working_login_page():
    page = build_page(_shot_elements(), 720, 574)
    assert page["archetype"] == "auth"
    section = page["sections"][0]
    fields = [block for block in section["blocks"] if block["kind"] == "field"]
    assert [block["label"] for block in fields] == ["Username", "Password"]
    assert [block["input_type"] for block in fields] == ["text", "password"]
    assert [item["label"] for item in section["aux"]] == ["Register", "Lost your password?"]
    site = render_site(page)
    assert "<form" in site["html"]
    assert 'type="checkbox"' in site["html"] and "Remember Me" in site["html"]
    assert 'class="form-aux"' in site["html"]
    assert "<title>Log In</title>" in site["html"]


def test_TC_H05_generated_css_never_breaks_words_or_pins_type_in_pixels():
    css = render_site(build_page(_shot_elements(), 720, 574))["css"]
    assert "overflow-wrap: anywhere" not in css
    assert "word-break" not in css
    assert "clamp(" in css
    assert ".field .field-error" in css
