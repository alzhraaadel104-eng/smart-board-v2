# Sketchflow — Smart Sketch to Code

**Team**
- Alzhraa Adel
- Mennatullah Ahmed
- Mostafa El-Mahdy
- Heba Mohamed
- Doaa Mahmoud

Upload a hand-drawn screen and get a finished, responsive page: a live preview plus the
`index.html`, `style.css` and `script.js` behind it.

The pipeline is OpenCV shape detection → English OCR (EasyOCR) → layout understanding →
page composition → site generation → FastAPI → React dashboard with a server-validated sign-in.

There is one automatic path. You upload an image, the app does the rest; you never pick an
engine or a model. If an `OPENAI_API_KEY` or `GEMINI_API_KEY` is configured on the server, a
vision model is used internally as an upgrade and its labels override the geometric guess.
With no key at all the app still works.

## What it does

1. **Detect** (`backend/app/vision/detector.py`): finds drawn rectangles, including the thin
   low-contrast lines of a screenshot (the stroke mask is Canny *or* ink, not Canny alone),
   rejects words, glyph contours and long thin solid bars, keeps filled buttons, merges
   duplicate outlines and keeps genuine nesting.
2. **Classify** (`backend/app/vision/classifier.py`): joins words the OCR engine split apart
   (`"Log !"` + `"In"` → `Log In`), binds a label above a field to that field, pairs a small
   square with the word beside it as a checkbox, infers the input type from the label and
   separates titles, labels and buttons.
3. **Compose** (`backend/app/layout/structure.py`): builds the containment tree, groups rows
   and vertical bands, finds the page title, detects sidebars, and names the page type
   (sign-in card, form, landing page, app dashboard, single card). A form is recognised from
   its controls even when the sketch draws no card outline around them, and links drawn under
   the form (`Register | Lost your password?`) stay links under the form.
4. **Render** (`backend/app/generator/site.py`): writes a semantic, responsive page with a
   small design system, real `<label>` elements, `autocomplete`, focus states and inline form
   validation. No absolute positioning: the page reflows instead of tracing the sketch.
5. **Serve** (`backend/app/main.py`): one endpoint returns the site, the structure it inferred
   and any warnings.

The older absolute-positioned renderer is still in `backend/app/generator/` and is used for
the **Layout map** tab, which shows where each detected shape sits in the sketch.

## Requirements

- Python 3.11 (3.12 should work)
- Node.js 22
- EasyOCR downloads its English model the first time analysis runs, so the first request
  needs an internet connection.

## Run it

Backend:

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .\.venv\Scripts\Activate.ps1
python -m pip install -r backend/requirements.txt
cp .env.example .env               # optional: add a provider key
python -m uvicorn main:app --reload --reload-dir backend
```

Frontend (second terminal):

```bash
cd frontend
npm install
npm run dev                        # http://localhost:5173, proxies /api to port 8000
```

Production build, served by FastAPI at `/`:

```bash
cd frontend && npm run build && cd ..
python -m uvicorn main:app --host 0.0.0.0 --port 8000
```

## Accounts

Register with a username, email and a password of at least 8 characters. Passwords are stored
as PBKDF2-SHA256 hashes in `data/users.db`; the session is an HMAC-signed HTTP-only cookie.
Set `SESSION_SECRET` (32+ characters) and `COOKIE_SECURE=true` when hosting over HTTPS.

## API

- `GET /health` — liveness.
- `POST /api/auth/register`, `POST /api/auth/login`, `GET /api/auth/me`, `POST /api/auth/logout`.
- `POST /api/analyze` — requires a session, multipart field `file`, PNG/JPEG/WEBP/BMP up to
  12 MB. Returns `elements`, `recognized_text`, `structure`, `html`, `css`, `javascript`,
  `single_file` (one self-contained HTML file), `wireframe`, `warnings` and `analysis_provider`.
  The optional `provider` form field (`auto` by default) exists for server-side configuration
  only; the dashboard always sends `auto`.
- `POST /api/site/export` — returns a zip with `index.html`, `style.css`, `script.js`.

## Reference case

The acceptance case is a real 720×574 login screenshot (thin grey lines, a filled blue button,
a checkbox): Username and Password fields, Remember Me, a Log In button and a
`Register | Lost your password?` row. It must come out as a centred sign-in card with a real
form, working validation and those two links, at any viewport width. `TC-H01`–`TC-H05` replay
that image's exact boxes and words, so the behaviour is guarded by tests rather than by eye.

Generated type is sized in `rem` and `clamp()` and the stylesheet never sets
`overflow-wrap: anywhere` or `word-break`, so a label can never break mid-word however narrow
the viewport gets.

## Tests

```bash
python -m pip install -r backend/requirements.txt
python -m pytest -c backend/pytest.ini
```

`backend/tests/` holds the automated suite; `TESTING/` holds the test plan, the manual test
case table (the same case ids appear in both), and the defect log for this rebuild.

## Project layout

```text
backend/app/main.py                FastAPI API, auth endpoints, zip export
backend/app/vision/detector.py     OpenCV rectangle detection
backend/app/vision/ocr.py          EasyOCR with a bounded input size
backend/app/vision/classifier.py   Shapes + words → typed UI elements
backend/app/layout/structure.py    Elements → page structure
backend/app/generator/site.py      Page structure → HTML, CSS, JavaScript
backend/app/generator/*.py         Wireframe renderer used by the Layout map tab
backend/app/auth.py                SQLite users and signed sessions
backend/tests/                     pytest suite
frontend/src/                      React dashboard
dataset/                           Sample layouts and an OCR sample sketch
TESTING/                           Test plan, test cases, defect log
```
