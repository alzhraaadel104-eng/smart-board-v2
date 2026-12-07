# Test Plan — Sketchflow (Smart Sketch to Code)

Course: Software Testing — Unit 1 (fundamentals, techniques, strategy, planning, defect reporting)
Project: smart-board / Sketchflow — upload a hand-drawn screen, get a working front-end page
Document owner: Alzhraa Adel
Version: 1.0 — 8 December 2026
Status: baseline for the rebuilt pipeline

---

## 1. Objectives

1. **Verification** — confirm the product is built right: every requirement in the table below is
   implemented and every defect found during the rebuild is closed.
2. **Validation** — confirm the right product is built: a student or a client can sign in, upload
   an image of their own sketch, and get a page that looks like a real website and runs in a browser.
3. Give the grader evidence for each claim: a manual test case table, an automated suite that runs
   in CI, and a defect log with real before/after behaviour.

## 2. Scope

### In scope

| # | Requirement |
|---|---|
| R1 | A new user can register, and is signed in immediately. |
| R2 | An existing user can sign in with email or username plus password. |
| R3 | A signed-out visitor cannot reach the workspace or the analysis API. |
| R4 | A signed-in user can upload a PNG, JPEG, WEBP or BMP image up to 12 MB. |
| R5 | The app detects shapes and reads labels from the sketch with no configuration from the user. |
| R6 | The app produces a complete page: HTML, CSS and JavaScript, plus a single-file build. |
| R7 | The generated page is a real responsive layout (not a pixel tracing) with labelled fields, a
title and a primary action. |
| R8 | The generated page runs: the preview renders it, form validation works, nothing crashes. |
| R9 | The user can download the site as a zip or as one HTML file. |
| R10 | Bad input (wrong type, corrupt file, empty file, oversized file, no session) is rejected with a
readable message instead of a crash or a blank page. |

### Out of scope

- Model accuracy benchmarking. `dataset/ocr_evaluation_cases.json` stays a checklist, not a claim.
- The optional OpenAI / Gemini upgrade path against a live provider (no keys in the test
  environment); only its configuration and error handling are tested.
- Load, stress and penetration testing.
- Deployment to a hosting provider, HTTPS cookie behaviour, and multi-server session storage.

## 3. Test strategy and approach

**Strategy.** Risk-based, with the highest weight on the flow the user actually performs (sign in →
upload → generated page → download), because that flow is what the project is judged on. Depth
follows risk: the analysis pipeline and the code generator get the most cases, static sign-in
screens get the least.

**Approach.**

| Level | Technique | Where |
|---|---|---|
| Unit | Equivalence partitioning, boundary value analysis, error guessing | `backend/tests/test_generator.py`, `test_pipeline.py` (TC-G10, TC-G11) |
| Integration | Interface and API testing with a real FastAPI test client | `test_api.py`, `test_pipeline.py` (TC-U*, TC-A*) |
| System | End-to-end manual runs on real sketches, both manual and automated | `TESTING/test-cases.md` |
| Acceptance | Visual review of the generated page in a real browser at three widths | TC-M01 to TC-M05 |

**Manual vs automation.** Everything with a stable, checkable outcome (status codes, generated
markup, escaping, file contents) is automated in pytest and runs in CI. Everything that needs a
human eye (does the page look professional, does the layout survive a phone width, does real
handwriting work) stays manual. Each manual case states whether an automated equivalent exists.

**Black box vs white box.** Cases are written black box: they describe inputs and observable
outputs. The one white box exception is TC-G10, which checks the detector's internal rejection
rule for a filled blob, because that rule is what fixed the original duplicate-shape defect.

## 4. Test environment

| Item | Value |
|---|---|
| Backend | Python 3.11, FastAPI, OpenCV, EasyOCR (CPU) |
| Frontend | Node.js 22, React 19, Vite 8 |
| Browser | Chrome (headless for automated screenshots, desktop for manual runs) |
| Database | SQLite at `data/users.db`, recreated per test run |
| CI | GitHub Actions: `npm ci && npm run build`, then `pytest -c backend/pytest.ini` |
| Test data | `dataset/ocr_samples/login_form.png`, `dataset/sample_login.json`, `dataset/sample_hard_cases.json`, plus synthetic sketches for landing, contact and dashboard layouts |

## 5. Entry and exit criteria

**Entry** — the backend starts, `GET /health` returns `{"status":"ok"}`, the frontend builds, and the
pytest suite runs green before a change is made.

**Exit** — all of the following hold:
1. Every automated case passes (currently 61 tests).
2. No open defect of severity Critical or Major.
3. Every requirement R1–R10 has at least one passing case.
4. The main flow has been run end to end on a fresh clone, on a machine that never ran the project.

## 6. Risks and mitigations

| # | Risk | Impact | Mitigation |
|---|---|---|---|
| 1 | EasyOCR is heavy; the first run downloads a model and can run out of memory | Analysis fails on a normal laptop | OCR input capped at 1280 px; OCR failure degrades to shape-only output with a warning (TC-U10) |
| 2 | Handwriting and photos are much harder than printed sketches | Bad detection on a real user's image | Shapes still produce a page; warnings tell the user why; weak cases documented |
| 3 | The generator is heuristic, so an unusual sketch can produce a strange page | Ugly but valid output | Every output is valid HTML with escaped text; empty input still renders a readable page (TC-G07) |
| 4 | The repo is owned by a teammate; a wrong push could break their branch | Lost work | All work delivered as a patch against `418eb58`; nothing pushed |
| 5 | Optional vision providers change their API | Upgrade path breaks | Provider keys are optional; the app is fully functional without them (TC-U08 asserts `local`) |
| 6 | Test data drifts from the code (a case claims behaviour the code no longer has) | Grader finds a contradiction | Case ids are used as pytest test names, so a behaviour change breaks a named test |

## 7. Defect reporting

Every defect is logged in `TESTING/defect-log.md` with: id, title, severity, the case that caught it,
steps to reproduce, expected vs actual, root cause, the fix, and the case that now guards it.
Severity scale: **Critical** (data loss, security, nothing works), **Major** (a core requirement
fails), **Minor** (wrong but usable), **Trivial** (cosmetic).
