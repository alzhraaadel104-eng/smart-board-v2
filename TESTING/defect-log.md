# Defect Log — Sketchflow rebuild

Every entry was found by running the pipeline on real sketches during the rebuild, not by guessing.
"Before" means the behaviour of commit `418eb58`; "after" means the delivered build. Each defect
names the test case that now guards it.

Severity: **C** Critical, **M** Major, **m** minor, **t** trivial.

---

## D-01 — The same button was drawn twice

| | |
|---|---|
| **Severity** | M |
| **Found by** | TC-M02 (upload `dataset/ocr_samples/login_form.png`, open Live site) |
| **Steps** | Sign in → upload the sample sketch → inspect the result |
| **Expected** | One "Sign in" button |
| **Actual (before)** | Two nested buttons: a container box `element_005` at `[364,544,597,602]` and a button `element_006` at `[368,548,593,598]`. The page showed a double border. |
| **Root cause** | OpenCV returns both the outer and the inner contour of a drawn line. Duplicate suppression used a fixed IoU threshold of 0.88; the two boxes overlap at IoU ≈ 0.83, so both survived. |
| **Fix** | `detector._is_duplicate` now merges a box when it overlaps at IoU ≥ 0.62 **or** when it is ≥ 88 % contained in a box of similar area (≥ 55 % of it), while real nesting (a field inside a card) is kept because the area ratio is far below 0.55. |
| **After** | The sample returns exactly 4 boxes: card, email field, password field, button. |
| **Guarded by** | TC-G10, TC-M02 |

## D-02 — A recognized word was rendered as an input

| | |
|---|---|
| **Severity** | M |
| **Found by** | TC-M02 |
| **Steps** | Upload the sample sketch; look at the password row |
| **Expected** | A "Password" label above an empty password field |
| **Actual (before)** | A tiny input box containing the word "Password" (bbox `[251,410,360,428]`), and the real password field `[244,444,717,507]` stayed an empty container. |
| **Root cause** | The detector returned the word "Password" as a rectangle (its ink blob fits a quadrilateral), and role assignment turned any box that contained a field-like word into an input. |
| **Fix** | Two independent guards. (1) The detector rejects a short box whose interior is dense with ink, i.e. a word rather than a drawn outline. (2) The classifier drops a box that is essentially the same rectangle as a recognized word, so a label can never become a control. |
| **After** | The word stays a label; the field below it becomes the password input. |
| **Guarded by** | TC-G10, TC-G11, TC-G01 |

## D-03 — Labels never bound to their fields

| | |
|---|---|
| **Severity** | M |
| **Found by** | TC-G01 |
| **Steps** | Upload a sketch whose fields have labels above the box (the normal way people draw forms) |
| **Expected** | Each field keeps its label, and the input type follows the label |
| **Actual (before)** | Labels were only recognised when the text sat *inside* a box. A label above the box became a floating paragraph, the field had no name, and the input type was always `text`. |
| **Root cause** | Role assignment only considered containment. |
| **Fix** | `classifier.classify_layout` now looks for a text item directly above a shape, with vertical gap and horizontal overlap limits, and binds it as that shape's label; the label then decides `input_type` (email, password, tel, search, url, text). |
| **After** | The sample produces `Email` → `type="email"` and `Password` → `type="password"`, each with a `<label for>`. |
| **Guarded by** | TC-G11, TC-G01, TC-G03 |

## D-04 — The generated page was a wireframe, not a page

| | |
|---|---|
| **Severity** | M |
| **Found by** | TC-M02, TC-M03, TC-M04 |
| **Steps** | Upload any sketch; look at the preview |
| **Expected** | A page that looks like a real website |
| **Actual (before)** | Grey boxes pinned to the sketch's pixel coordinates, a 1 px border around every container, the title floating in the middle of the card, Arial on a grey background. |
| **Root cause** | The generator mapped each element to `position: absolute` with percentage offsets, so it reproduced the drawing instead of interpreting it. No structural model existed between detection and rendering. |
| **Fix** | New layers: `layout/structure.py` builds a containment tree, groups rows and vertical bands, finds the title and the page archetype; `generator/site.py` renders semantic HTML with a design system (tokens, cards, fields, buttons, media, responsive breakpoints). Absolute positioning is gone from the generated CSS. |
| **After** | A login sketch produces a centred card with a title, two labelled fields and a primary button; a landing sketch produces a header, hero and feature cards; a dashboard sketch produces a sidebar and a card grid. |
| **Guarded by** | TC-G04, TC-G01, TC-M02, TC-M03, TC-M04 |

## D-05 — `httpx2` in requirements.txt

| | |
|---|---|
| **Severity** | m |
| **Found by** | Static review while reading the repo (also flagged to the user) |
| **Steps** | Fresh clone, `pip install -r backend/requirements.txt`, run the tests |
| **Expected** | TestClient works |
| **Actual (before)** | Requirements listed `httpx2>=2,<3`, which nothing imports. `starlette.testclient` needs `httpx`; on a clean machine the suite fails at import. |
| **Root cause** | Typo in a dependency name. |
| **Fix** | `httpx>=0.27,<1.0` in `backend/requirements.txt`. |
| **After** | The suite installs and runs from a clean environment. |
| **Guarded by** | CI install step + the whole suite |

## D-06 — A large upload killed the analysis process

| | |
|---|---|
| **Severity** | C |
| **Found by** | TC-U07 with a 12 MP sketch |
| **Steps** | Upload a large photo (1200×1500 and above) |
| **Expected** | A generated page |
| **Actual (before)** | The Python process was killed by the out-of-memory limit; the request never answered. |
| **Root cause** | EasyOCR builds an internal canvas (`canvas_size` default 2560) from the full-resolution image, so memory grew with the upload. |
| **Fix** | `ocr.recognize_text` scales the image so its longest side is 1280 px, passes `canvas_size=1280, mag_ratio=1.0`, and scales the returned boxes back to the original coordinates. |
| **After** | 1200×1500 and 12 MP inputs complete; boxes stay in original-image pixels so the rest of the pipeline is unchanged. |
| **Guarded by** | TC-U07, TC-M06 |

## D-07 — The page title was taken from the biggest text anywhere

| | |
|---|---|
| **Severity** | m |
| **Found by** | TC-M04 (dashboard sketch) |
| **Steps** | Upload a dashboard sketch with large numbers |
| **Expected** | Title "Dashboard" |
| **Actual (before)** | Title "1,204", a stat value from a card |
| **Root cause** | The title was the first heading found, and any large text counted as a heading. |
| **Fix** | The title now comes from the first section title, then the sidebar brand, then the header brand, then the first heading in reading order. |
| **After** | "Dashboard". |
| **Guarded by** | TC-M04 |

## D-08 — Duplicate element ids in a form card

| | |
|---|---|
| **Severity** | M |
| **Found by** | Inspecting the generated HTML of the login sample |
| **Steps** | Generate the page from the login sketch, read `index.html` |
| **Expected** | `id="email"` and `<label for="email">` |
| **Actual (before)** | The form body was rendered twice while building the card, so the id allocator produced `email` and `email-2`; the label pointed at the first id, the visible input was the second. |
| **Root cause** | `_render_section` called the body renderer once for the card and once for the form-card branch. |
| **Fix** | Render the body once and reuse it. |
| **After** | One input per field, label and input ids match. |
| **Guarded by** | TC-G03 |

## D-09 — A false warning on a perfectly good sketch

| | |
|---|---|
| **Severity** | t |
| **Found by** | TC-M02 (warning banner in the result panel) |
| **Steps** | Upload the login sketch, read the warnings |
| **Expected** | No warnings |
| **Actual (before)** | "No readable text was found, so field labels and the page title are placeholders." was shown although four words had been read. |
| **Root cause** | The check counted elements of type `text`, but on a form every word is absorbed into a label or a title, so the count was zero. |
| **Fix** | The check now asks whether any element carries text or a label. |
| **After** | No warning for the login sketch; the warning still appears for a shapes-only sketch. |
| **Guarded by** | TC-U08, TC-G07 |

## D-10 — A sidebar sketch collapsed into nine cramped columns

| | |
|---|---|
| **Severity** | M |
| **Found by** | TC-M04 |
| **Steps** | Upload a dashboard sketch with a tall left sidebar |
| **Expected** | Sidebar on the left, content on the right |
| **Actual (before)** | The sidebar was treated as a column of the same row as the top bar, the stat cards, the panels and the search field: one row with nine columns, overlapping text, a mostly empty page. |
| **Root cause** | Row grouping only asked whether two elements overlap vertically, so the tallest element absorbed everything. |
| **Fix** | Row grouping skips an element whose height differs from the row by more than 2.2×; a tall narrow root box is detected as a sidebar and rendered in an app shell. |
| **After** | Sidebar with nav, four stat cards in a grid, two panels, a search field. |
| **Guarded by** | TC-G06, TC-M04 |

## D-11 — "Send message" became a text input

| | |
|---|---|
| **Severity** | M |
| **Found by** | TC-M03 with the contact sketch |
| **Steps** | Upload a contact form sketch whose button reads "Send message" |
| **Expected** | A submit button |
| **Actual (before)** | A text input labelled "Send message"; the form lost its button and the page fell back to the generic layout. |
| **Root cause** | The field-word dictionary matched the word "message" inside the button label before the action-word list was consulted. |
| **Fix** | Action words are checked first when the action is the first word of the label, and "search" was removed from the action list so a search box stays a search box. |
| **After** | A submit button; the contact sketch renders as a form card. |
| **Guarded by** | TC-M03, TC-G01 |

## D-12 — Both hero buttons rendered as primary

| | |
|---|---|
| **Severity** | t |
| **Found by** | TC-M03 (visual review of the landing page) |
| **Steps** | Upload a landing sketch with two buttons in the hero |
| **Expected** | One primary, one secondary |
| **Actual (before)** | Two identical filled buttons; the page had no visual hierarchy. |
| **Fix** | In the hero, the first action renders as `.button`, the rest as `.button-secondary`. |
| **Guarded by** | TC-M03 |

---

## Summary

| Severity | Count | Open |
|---|---|---|
| Critical | 1 (D-06) | 0 |
| Major | 8 (D-01, D-02, D-03, D-04, D-08, D-10, D-11, and the duplicate-box half of D-01) | 0 |
| Minor | 2 (D-05, D-07) | 0 |
| Trivial | 2 (D-09, D-12) | 0 |

All twelve are fixed in the delivered build and each is guarded by a named test case.
Known open gaps (not defects, recorded as risks in the test plan): real handwriting has not been
tested with a physical sample, the optional vision providers were not exercised against a live API,
and the generated page at a phone width was reviewed once at 430 px (TC-M05) but not on a physical device.

## D-13 — A thin grey line was invisible, so the form lost its fields

| | |
|---|---|
| **Severity** | C |
| **Found by** | TC-H04 (her login screenshot, 8 December 2026) |
| **Steps** | Upload the screenshot → open Live site |
| **Expected** | A sign-in card with two fields, a checkbox and a button |
| **Actual (before)** | The rebuilt pipeline returned **one** box for the whole image, classified seven loose words, called the page a landing page and titled it `Log !`. Both input fields, the card outline and the checkbox had been thrown away. |
| **Root cause** | `detector._border_support` measured support on the Canny edge mask only. A 1 px light-grey line in a clean screenshot never reaches Canny's gradient threshold, so the perimeter test rejected the fields: `border reject (117,260,484,73)`, `border reject (117,114,484,72)`. |
| **Fix** | `_masks` now returns a stroke mask that is Canny **or** the ink mask, dilated, and the perimeter test reads that. Thin low-contrast outlines count as drawn borders. |
| **After** | Both fields, the button and the checkbox are detected on her screenshot. |
| **Guarded by** | TC-H04, TC-M02 |

## D-14 — A filled button was rejected as a "solid blob"

| | |
|---|---|
| **Severity** | C |
| **Found by** | TC-H04 |
| **Steps** | Upload the screenshot; look for the blue "Log In" button |
| **Expected** | A primary button |
| **Actual (before)** | `solid reject (488,361,115,56)`. With no button on the page the archetype fell back to `landing`, so a login form was rendered as a landing page. |
| **Root cause** | The rule that drops word blobs rejected *any* densely filled box, and a filled button is exactly that. |
| **Fix** | The blob rule is now "wide, short and packed with ink" (`aspect >= 2`, height < 6 % of the page) for text, plus a narrower rule for long thin solid bars (`aspect >= 4`, density > 0.5). A filled button is squarer than that, so it survives. |
| **After** | The button is detected and the page is composed as `auth`. |
| **Guarded by** | TC-G10, TC-H04 |

## D-15 — One word, two fragments: "Log !" and "In"

| | |
|---|---|
| **Severity** | M |
| **Found by** | TC-H04 |
| **Steps** | Upload the screenshot; read the button and the page title |
| **Expected** | A button labelled "Log In" |
| **Actual (before)** | The button box took the word `In`, the fragment `Log !` became a heading, and the page title became `Log !`. |
| **Root cause** | OCR splits short UI words at random and nothing joined them back before classification. |
| **Fix** | `classifier._merge_fragments` joins items that share a line (vertical overlap ≥ 60 %, centres within 45 % of the line height, gap ≤ 0.6 × height), and `_repair_text` removes a stray punctuation mark that sits between two words. |
| **After** | One text item, `Log In`, inside the button box → a real `button`. |
| **Guarded by** | TC-H01, TC-H04 |

## D-16 — A glyph became a control, and the checkbox lost its label

| | |
|---|---|
| **Severity** | M |
| **Found by** | TC-H04 |
| **Steps** | Upload the screenshot; look at the "Remember Me" row |
| **Expected** | A checkbox with its label |
| **Actual (before)** | A stray empty 32×19 container inside the words "Remember Me", the checkbox itself kept as an empty container, and "Remember Me" rendered as a loose paragraph. |
| **Root cause** | The word filter only dropped a box when it *contained* most of a word's area; a contour drawn inside a word survived. Nothing paired a small square with the word beside it. |
| **Fix** | A box that is itself ≥ 60 % inside a word's bbox is dropped as a glyph. `_pair_checkboxes` turns a near-square small box (0.7–1.5 ratio, ≤ 9 % of the page width) with a word to its right into a `checkbox` carrying that word as its label. |
| **After** | One `checkbox` element, label `Remember Me`, rendered as `<input type="checkbox">` inside the form. |
| **Guarded by** | TC-H02, TC-H03, TC-H04 |

## D-17 — Field errors were grey, not red

| | |
|---|---|
| **Severity** | t |
| **Found by** | TC-H05 (validation screenshot of the generated login page) |
| **Steps** | Submit the generated login form empty |
| **Expected** | Red "This field is required." under each field |
| **Actual (before)** | The message rendered in muted grey: `.card p` (0,1,1) outranked `.field-error` (0,1,0). |
| **Fix** | The rule is now `.field .field-error`, which outranks the card paragraph rule. |
| **After** | Both messages render in the danger colour. |
| **Guarded by** | TC-H05 |

