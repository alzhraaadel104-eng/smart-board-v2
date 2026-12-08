# Test Cases — Sketchflow

Manual case table. Case ids match the automated tests in `backend/tests/test_pipeline.py`
(each automated test is named after its case id), so a row here can be traced to a test and to a
CI run. Status was recorded on 8 December 2026 against the delivered build.

Legend — Severity: C = Critical, M = Major, m = minor, t = trivial.
Status: **Pass** (observed as expected), **Fail** (open defect), **Not run** (not executed yet).

## A. Registration, sign-in and session

| ID | Title | Preconditions | Steps | Test data | Expected result | Actual result | Status | Sev |
|---|---|---|---|---|---|---|---|---|
| TC-A01 | Register with valid data | App running, no session | Open the app, choose Create an account, fill the form, submit | username `user_x1`, email `x1@example.com`, password `test-password-123` | 200, account created, user signed in immediately, session cookie set | As expected. Automated: `test_TC_A01_register_with_valid_data_signs_in` | Pass | M |
| TC-A02 | Duplicate username | One account already exists | Register again with the same username, different email | same username, `x2@example.com` | 409 "That username or email is already registered." | As expected | Pass | M |
| TC-A03 | Invalid username characters | No session | Register with a space and `!` in the username | `bad name!` | 422 with a readable rule | As expected | Pass | m |
| TC-A04 | Password too short | No session | Register with a 5-character password | `short` | 422 (minimum 8 characters) | As expected | Pass | M |
| TC-A05 | Sign in with correct password | Account exists, signed out | Enter username + password, submit | `user_x1` / `test-password-123` | 200, signed in, workspace shown | As expected | Pass | M |
| TC-A06 | Sign in with wrong password | Account exists | Enter a wrong password | `not-the-password` | 401 "Email/username or password is incorrect." | As expected | Pass | M |
| TC-A07 | Workspace requires a session | Signed out | Request `GET /api/auth/me` | — | 401 | As expected | Pass | C |
| TC-A08 | Session is recognised | Signed in | Request `GET /api/auth/me` | — | 200 with `authenticated: true` | As expected | Pass | M |
| TC-A09 | Sign out ends the session | Signed in | Click Sign out, then request `/api/auth/me` | — | 200 on logout, then 401 | As expected | Pass | M |
| TC-A10 | Tampered cookie rejected | Signed out | Send a session cookie with a modified signature | `payload.badsig` | 401, no session | As expected | Pass | C |
| TC-A11 | Expired session rejected | A token with `exp` in the past | Send that cookie | `exp: 1` | 401 | As expected | Pass | C |

## B. Upload and analysis

| ID | Title | Preconditions | Steps | Test data | Expected result | Actual result | Status | Sev |
|---|---|---|---|---|---|---|---|---|
| TC-U01 | Analysis needs a session | Signed out | `POST /api/analyze` with a valid PNG | login sketch | 401 | As expected | Pass | C |
| TC-U02 | Non-image upload rejected | Signed in | Upload a `.txt` file | `notes.txt` | 400 "Please upload an image file." | As expected | Pass | M |
| TC-U03 | Corrupt image rejected | Signed in | Upload bytes that are not an image but claim `image/png` | `b"not an image"` | 400 "not a valid supported image" | As expected | Pass | M |
| TC-U04 | Unsupported format rejected | Signed in | Upload a GIF | 40×40 GIF | 400 listing the supported formats | As expected | Pass | m |
| TC-U05 | Empty file rejected | Signed in | Upload a 0-byte PNG | empty | 400 "The uploaded file is empty." | As expected | Pass | m |
| TC-U06 | Oversized file rejected | Signed in | Upload 12 MB + 10 bytes | padded PNG | 413 "exceeds the 12 MB limit" | As expected | Pass | M |
| TC-U07 | Valid sketch returns a site | Signed in | Upload the sample sketch | `dataset/ocr_samples/login_form.png` | 200 with `html`, `css`, `javascript`, `structure`, `elements` | As expected | Pass | C |
| TC-U08 | Response reports structure | Signed in | Inspect the JSON of TC-U07 | — | `structure.archetype` is `auth`, `analysis_provider` is `local`, `warnings` is a list | As expected | Pass | M |
| TC-U09 | Unknown provider rejected | Signed in | Post `provider=banana` | — | 400 | As expected | Pass | m |
| TC-U10 | OCR failure still produces a page | Signed in, OCR unavailable | Upload a sketch; the OCR engine raises | sketch | 200, page generated from shapes, a warning explains that text recognition is unavailable | As expected | Pass | M |

## C. Generated code

| ID | Title | Preconditions | Steps | Test data | Expected result | Actual result | Status | Sev |
|---|---|---|---|---|---|---|---|---|
| TC-G01 | Login sketch becomes a sign-in card | Classified elements of a login sketch | Compose and render the page | card + 2 fields + button, labels Email / Password | `archetype = auth`; two fields labelled Email and Password with types `email` and `password`; HTML contains `type="email"` and `type="password"` | As expected | Pass | C |
| TC-G02 | Generated HTML escapes text | A sketch whose text is a script tag | Render | `<script>alert(1)</script>` | The tag appears escaped; no executable script from the sketch | As expected | Pass | C |
| TC-G03 | Every input has a label | Login sketch | Render and inspect | — | `<label for="email">` and `id="email"` both present, same for password | As expected | Pass | M |
| TC-G04 | No absolute positioning | Login sketch | Render the CSS | — | `position: absolute` absent; a mobile media query present | As expected | Pass | M |
| TC-G05 | Page shell class kept | Login sketch | Render | — | `.sketch-canvas` in CSS and `class="sketch-canvas"` in HTML | As expected | Pass | m |
| TC-G06 | Side-by-side shapes become a grid row | Three boxes on one line | Compose | 3 boxes at the same y | A row block with 3 columns | As expected | Pass | M |
| TC-G07 | Empty input renders a readable page | No elements | Compose and render | `[]` | Valid HTML with "Nothing was detected" and no crash | As expected | Pass | M |
| TC-G08 | Single-file build is self-contained | A generated site | Render the single-file build | — | Inline `<style>` and `<script>`, no `href="style.css"` or `src="script.js"` | As expected | Pass | m |
| TC-G09 | Zip export contains three files | Signed in | `POST /api/site/export` | html/css/js | `application/zip` containing `index.html`, `style.css`, `script.js`, `README.md` | As expected | Pass | M |
| TC-G10 | Detector keeps outlines, drops filled blobs | — | Run the detector on a drawn outline and a filled bar | 360×260 PNG | Outline detected; filled short bar rejected | As expected (this is the rule that fixed D-01 and D-02) | Pass | M |
| TC-G11 | Label above a field binds to it | — | Classify a box with the word "Email" above it | box + label | The box becomes `input`, `label = Email`, `input_type = email` | As expected | Pass | C |

## D. Manual and visual cases (no automated equivalent)

| ID | Title | Preconditions | Steps | Test data | Expected result | Actual result | Status | Sev |
|---|---|---|---|---|---|---|---|---|
| TC-M01 | Sign-in screen looks professional | App running, signed out | Open the app at 1440×980 and inspect | — | Split layout, no placeholder text, readable type, working show/hide password | Reviewed in a headless Chrome screenshot: two-panel layout, brand, illustration, working form | Pass | M |
| TC-M02 | Generated page renders in the preview | Signed in | Upload the login sketch, open Live site | login_form.png | A centred card with a title, two labelled fields and a primary button, rendered inside the preview | Reviewed: exactly that, no stray borders or floating text. Re-checked on her own 720×574 login screenshot (TC-H04): a centred sign-in card with a title, Username and Password, Remember Me, a Log In button and the two links under the form | Pass | C |
| TC-M03 | A landing sketch becomes a landing page | Signed in | Upload a landing sketch | synthetic landing sketch | Header with brand and nav, hero title and lede, two buttons, feature cards in a grid, footer | Reviewed: as expected, second hero button renders as a secondary button | Pass | M |
| TC-M04 | A dashboard sketch becomes an app layout | Signed in | Upload a dashboard sketch | synthetic dashboard sketch | Sidebar with nav, stat cards in a grid, content panels | Reviewed: sidebar + 4 stat cards + 2 panels + search field. The top bar renders as a card, which is acceptable but not ideal | Pass | m |
| TC-M05 | Generated page survives a phone width | A generated page | Open the preview at 390 px | login sketch | Fields full width, no horizontal scroll, button full width | Reviewed at 430 px, and again on her login screenshot at 390 px and at 320 px: no horizontal scroll, no word broken mid-word, the button drops to its own line at 320 px | Pass | M |
| TC-M06 | A real hand-drawn photo works | A photo of a real sketch on paper | Upload it | user photo | Text read correctly, page generated | No handwriting sample available in the test environment | Not run | M |
| TC-M07 | Patch applies to a clean clone | Fresh clone of the repo | `git checkout 418eb58`, then `git apply` the patch, then run the tests | patch file | Patch applies without conflicts, tests pass | Verified 8 December 2026: the patch applies to a clean `418eb58` checkout and all 66 tests pass there (one whitespace warning, no conflict) | Pass | M |

## E. A clean UI screenshot (added 8 December 2026)

She uploaded a real login screenshot (thin grey lines, filled blue button) and the page came out
unreadable. These cases freeze the fixes. The automated tests replay the exact boxes and words the
detector and OCR returned for that image, so no engine is needed to run them.

| ID | Title | Preconditions | Steps | Test data | Expected result | Actual result | Status | Sev |
|---|---|---|---|---|---|---|---|---|
| TC-H01 | Words split by OCR are joined again | — | Classify the screenshot: OCR returned "Log !" and "In" on one line inside the button | 720×574 login screenshot | One `button` element with text `Log In` | As expected | Pass | C |
| TC-H02 | A glyph inside a word is not a control | — | Classify; the detector also returned a 32×19 box inside the words "Remember Me" | same screenshot | No element at `[270,372,302,391]` | As expected | Pass | M |
| TC-H03 | A square with a word beside it is a checkbox | — | Classify the 25×25 box next to "Remember Me" | same screenshot | One `checkbox` element, `label = Remember Me` | As expected | Pass | M |
| TC-H04 | The login screenshot becomes a working login page | — | Compose and render | same screenshot | `archetype = auth`; fields Username (`text`) and Password (`password`); a checkbox; `Register` and `Lost your password?` as links under the form; a real `<form>` in the HTML | As expected | Pass | C |
| TC-H05 | Generated CSS never breaks words or pins type in pixels | A generated site | Render the CSS | login page | No `overflow-wrap: anywhere`, no `word-break`, type scales with `clamp()`, field errors styled on `.field .field-error` | As expected | Pass | C |

## Coverage summary

| Requirement | Cases | Automated |
|---|---|---|
| R1 register | TC-A01, A02, A03, A04 | yes |
| R2 sign in | TC-A05, A06 | yes |
| R3 session protection | TC-A07, A08, A09, A10, A11, TC-U01 | yes |
| R4 upload limits | TC-U02 to U06 | yes |
| R5 no configuration needed | TC-U08, U09 | yes |
| R6 complete page output | TC-U07, TC-G08, TC-G09 | yes |
| R7 real responsive layout | TC-G01, G03, G04, G05, G06, H04, H05, M02, M03 | partly (visual cases manual) |
| R8 the page runs | TC-H04, M02, M05 | partly (visual cases manual) |
| R9 download | TC-G09, TC-G08 | yes |
| R10 graceful failures | TC-U03, U04, U05, U06, U10, TC-G07 | yes |
