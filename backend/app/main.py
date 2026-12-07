from io import BytesIO
import os
from pathlib import Path
import re
import zipfile

import numpy as np
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from PIL import Image, UnidentifiedImageError

from app.generator.html_generator import generate_html
from app.generator.css_generator import generate_css
from app.generator.javascript_generator import generate_javascript
from app.generator.site import render_site, render_single_file
from app.layout.structure import build_page
from app.vision.classifier import classify_layout
from app.vision.detector import detect_rectangles
from app.vision.ocr import recognize_text
from app.vision.openai_analyzer import (
    OpenAIAnalyzerConfigError,
    OpenAIAnalyzerError,
    analyze_with_openai,
)
from app.vision.gemini_analyzer import (
    GeminiAnalyzerConfigError,
    GeminiAnalyzerError,
    analyze_with_gemini,
)

MAX_UPLOAD_BYTES = 12 * 1024 * 1024
MAX_IMAGE_PIXELS = 20_000_000
ALLOWED_FORMATS = {"PNG", "JPEG", "WEBP", "BMP"}
PROVIDERS = {"auto", "openai", "gemini", "local"}

app = FastAPI(
    title="Sketchflow API",
    description="Turn a sketch into a working front-end page: upload an image, get HTML, CSS and JavaScript.",
    version="4.0.0",
)
FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
FRONTEND_DIST = FRONTEND_DIR / "dist"
PROJECT_ROOT = FRONTEND_DIR.parent
load_dotenv(PROJECT_ROOT / ".env")
from app.auth import COOKIE_NAME, SESSION_SECONDS, create_user, find_user, init_db, make_session, public_user, session_user, verify_password

init_db()


class RegisterPayload(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=8, max_length=128)


class LoginPayload(BaseModel):
    username: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class SiteExportPayload(BaseModel):
    filename: str = Field(default="site", max_length=60)
    html: str = Field(min_length=1)
    css: str = ""
    javascript: str = ""


def _current_user(request: Request):
    user = session_user(request.cookies.get(COOKIE_NAME))
    if not user:
        raise HTTPException(status_code=401, detail="Please sign in to use the workspace.")
    return user


def _set_session(response: Response, user_id: int):
    response.set_cookie(
        key=COOKIE_NAME,
        value=make_session(user_id),
        max_age=SESSION_SECONDS,
        httponly=True,
        secure=os.getenv("COOKIE_SECURE", "false").strip().lower() == "true",
        samesite="lax",
        path="/",
    )


@app.post("/api/auth/register", tags=["authentication"])
def register(payload: RegisterPayload, response: Response):
    username = payload.username.strip()
    email = payload.email.strip().lower()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,32}", username):
        raise HTTPException(status_code=422, detail="Username must be 3–32 characters using letters, numbers, dot, underscore, or hyphen.")
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise HTTPException(status_code=422, detail="Enter a valid email address.")
    user = create_user(username, email, payload.password)
    if not user:
        raise HTTPException(status_code=409, detail="That username or email is already registered.")
    _set_session(response, user["id"])
    return {"authenticated": True, "username": user["username"], "user": user}


@app.post("/api/auth/login", tags=["authentication"])
def login(payload: LoginPayload, response: Response):
    user = find_user(payload.username)
    if not user or not verify_password(payload.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Email/username or password is incorrect.")
    _set_session(response, user["id"])
    return {"authenticated": True, "username": user["username"], "user": public_user(user)}


@app.get("/api/auth/me", tags=["authentication"])
def auth_status(request: Request):
    user = _current_user(request)
    return {"authenticated": True, "username": user["username"], "user": public_user(user)}


@app.post("/api/auth/logout", tags=["authentication"])
def logout(response: Response):
    response.delete_cookie(key=COOKIE_NAME, httponly=True, samesite="lax", path="/")
    return {"authenticated": False}


@app.get("/", include_in_schema=False)
def home_page():
    index_file = FRONTEND_DIST / "index.html"
    if index_file.exists():
        return HTMLResponse(index_file.read_text(encoding="utf-8"))
    return HTMLResponse(
        "<h1>Frontend is not built</h1><p>Run <code>cd frontend; npm install; npm run dev</code>.</p>",
        status_code=503,
    )


@app.get("/health", tags=["health"])
def health_check():
    return {"status": "ok"}


def _decode_image(image_bytes):
    try:
        with Image.open(BytesIO(image_bytes)) as source:
            if source.format not in ALLOWED_FORMATS:
                raise HTTPException(status_code=400, detail="Supported formats are PNG, JPEG, WEBP, and BMP.")
            width, height = source.size
            if width <= 0 or height <= 0 or width * height > MAX_IMAGE_PIXELS:
                raise HTTPException(status_code=413, detail="The image dimensions are too large.")
            source.verify()
        with Image.open(BytesIO(image_bytes)) as source:
            rgb = source.convert("RGB")
            return np.array(rgb), rgb.width, rgb.height, source.format
    except HTTPException:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise HTTPException(status_code=400, detail="The uploaded file is not a valid supported image.")


def _select_engine(provider):
    """Pick the analysis engine. ``auto`` needs no configuration from the user."""
    provider = (provider or "auto").strip().lower()
    if provider not in PROVIDERS:
        raise HTTPException(status_code=400, detail="provider must be auto, openai, gemini, or local.")
    if provider != "auto":
        return provider
    configured = os.getenv("ANALYSIS_PROVIDER", "auto").strip().lower()
    if configured in {"openai", "gemini", "local"}:
        return configured
    if os.getenv("OPENAI_API_KEY", "").strip():
        return "openai"
    if os.getenv("GEMINI_API_KEY", "").strip():
        return "gemini"
    return "local"


def _merge_detections(boxes, text_items, image_width, image_height):
    """Backwards-compatible wrapper around the classifier."""
    return classify_layout(boxes, text_items, image_width, image_height)


def _apply_vision_shapes(elements, shapes):
    """Let a vision model override the geometry-based guess where it is sure."""
    for shape in shapes:
        bbox = shape["bbox"]
        target = None
        best = 0.0
        for element in elements:
            ex1, ey1, ex2, ey2 = element["bbox"]
            overlap = max(0, min(ex2, bbox[2]) - max(ex1, bbox[0])) * max(0, min(ey2, bbox[3]) - max(ey1, bbox[1]))
            union = (ex2 - ex1) * (ey2 - ey1) + (bbox[2] - bbox[0]) * (bbox[3] - bbox[1]) - overlap
            score = overlap / union if union else 0.0
            if score > best:
                best, target = score, element
        if target is None or best < 0.3:
            continue
        if shape["type"] in {"button", "input", "text", "image", "container"}:
            target["type"] = shape["type"]
        if shape.get("text"):
            if shape["type"] == "input":
                target["label"] = shape["text"]
            else:
                target["text"] = shape["text"]
        if shape["type"] == "input":
            target["input_type"] = shape.get("input_type") or "text"
            target["role"] = "field"
    return elements


@app.post("/api/analyze", tags=["analysis"])
async def analyze_image(
    file: UploadFile = File(...),
    provider: str = Form("auto"),
    current_user: dict = Depends(_current_user),
):
    """Analyze one sketch and return the generated site plus the layout it found.

    ``provider`` is optional and only exists for server-side configuration; the
    dashboard always sends ``auto`` and the user never picks an engine.
    """
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="Please upload an image file.")

    image_bytes = await file.read(MAX_UPLOAD_BYTES + 1)
    if not image_bytes:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    if len(image_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="The upload exceeds the 12 MB limit.")

    engine = _select_engine(provider)
    image_rgb, width, height, image_format = _decode_image(image_bytes)
    boxes = detect_rectangles(image_rgb)
    warnings = []

    try:
        text_items = None
        shapes = []
        if engine == "openai":
            ai_result = await analyze_with_openai(image_bytes, image_format, width, height, boxes)
            text_items, shapes = ai_result["recognized_text"], ai_result["shapes"]
        elif engine == "gemini":
            ai_result = await analyze_with_gemini(image_bytes, image_format, width, height, boxes)
            text_items, shapes = ai_result["recognized_text"], ai_result["shapes"]
        if text_items is None:
            text_items = recognize_text(image_rgb)
    except (OpenAIAnalyzerConfigError, GeminiAnalyzerConfigError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except (OpenAIAnalyzerError, GeminiAnalyzerError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except RuntimeError as exc:
        # Local OCR unavailable (model download blocked, package missing). The
        # page is still generated from the detected shapes.
        warnings.append(f"Text recognition is unavailable: {exc}")
        text_items = []
        engine = "local"

    elements = classify_layout(boxes, text_items, width, height)
    if shapes:
        elements = _apply_vision_shapes(elements, shapes)
    page = build_page(elements, width, height)
    site = render_site(page)
    warnings.extend(page.get("warnings", []))

    if not boxes:
        warnings.append("No rectangles were detected. Try a darker pen or a straight-on photo.")
    if not any(element["type"] in {"input", "button"} for element in elements):
        warnings.append("No controls were found, so the page is mostly text and image placeholders.")

    return {
        "status": "success",
        "image": {"width": width, "height": height},
        "elements": elements,
        "recognized_text": text_items,
        "analysis_provider": engine,
        "structure": {
            "title": page["title"],
            "archetype": page["archetype"],
            "sections": page["sections"],
            "header": page.get("header"),
            "footer": page.get("footer"),
            "sidebar": page.get("sidebar"),
        },
        "html": site["html"],
        "css": site["css"],
        "javascript": site["javascript"],
        "single_file": render_single_file(site),
        "wireframe": {
            "html": generate_html({"image_width": width, "image_height": height, "elements": elements}),
            "css": generate_css({"image_width": width, "image_height": height, "elements": elements}),
            "javascript": generate_javascript({"image_width": width, "image_height": height, "elements": elements}),
        },
        "warnings": warnings,
        "message": "Sketch analyzed. Preview the generated page, then export the three files.",
    }


@app.post("/api/site/export", tags=["export"])
def export_site(payload: SiteExportPayload, current_user: dict = Depends(_current_user)):
    """Return the generated site as a zip with index.html, style.css and script.js."""
    stem = re.sub(r"[^a-z0-9-]+", "-", payload.filename.strip().lower()).strip("-") or "site"
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("index.html", payload.html)
        archive.writestr("style.css", payload.css)
        archive.writestr("script.js", payload.javascript)
        archive.writestr(
            "README.md",
            "# Generated site\n\n"
            "Open `index.html` in a browser, or upload all three files to any static host.\n"
            "Keep `index.html`, `style.css` and `script.js` in the same folder.\n",
        )
    return Response(
        content=buffer.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{stem}.zip"'},
    )


if FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
