"""Turn detected rectangles and OCR text into typed UI elements.

The detector answers *where the shapes are*. This module answers *what they
are*: a card, a heading, a field with its label, a button. Everything here works
from geometry plus the recognized words, so it runs with or without a vision
model.
"""

from __future__ import annotations

import re
import string

FIELD_WORDS = {
    "email": ("email", "e-mail", "email address", "mail"),
    "password": ("password", "passcode", "pass word", "pwd"),
    "tel": ("phone", "phone number", "mobile", "telephone", "tel", "whatsapp"),
    "search": ("search", "search here", "find", "filter"),
    "number": ("age", "quantity", "amount", "number", "count"),
    "url": ("website", "url", "link", "portfolio", "github"),
    "text": ("name", "full name", "username", "user name", "first name", "last name",
             "message", "comment", "notes", "note", "description", "address",
             "company", "subject", "title", "city", "country", "bio"),
}

ACTION_WORDS = (
    "login", "log in", "log-in", "sign in", "sign-in", "signin", "sign up", "sign-up",
    "signup", "register", "create account", "submit", "continue", "next", "get started",
    "start", "start free", "send", "send message", "save", "add to cart", "buy now",
    "buy", "subscribe", "download", "book", "book now", "confirm", "apply",
    "upload", "contact us", "learn more", "try it", "try for free", "explore", "view more",
)

PLACEHOLDER_HINTS = {
    "email": "you@example.com",
    "password": "Enter your password",
    "tel": "+1 555 000 1234",
    "search": "Search",
    "number": "0",
    "url": "https://example.com",
    "text": "",
}

FULL_PAGE_AREA_RATIO = 0.92


def _normalize(text):
    return " ".join(str(text or "").split()).strip()


def _key(text):
    return _normalize(text).lower().strip(" :*.-")


def _area(bbox):
    return max(0, bbox[2] - bbox[0]) * max(0, bbox[3] - bbox[1])


def _center(bbox):
    return ((bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2)


def _contains(bbox, point):
    x, y = point
    return bbox[0] <= x <= bbox[2] and bbox[1] <= y <= bbox[3]


def _vertical_overlap(first, second):
    top = max(first[1], second[1])
    bottom = min(first[3], second[3])
    return max(0, bottom - top)


def _horizontal_overlap(first, second):
    left = max(first[0], second[0])
    right = min(first[2], second[2])
    return max(0, right - left)


PUNCTUATION = set(string.punctuation)
LONE_PUNCTUATION = {"|", "!", "¦", "·", "•", "/", "\\", "~", "^", "`", "'"}


def _repair_text(text):
    """Undo the noise OCR adds to short UI labels.

    A word split by a stray mark comes back as ``"Log ! In"``; a lone ``|``
    between two links is a separator, not a word. Both are removed here so the
    label reads the way the sketch was drawn.
    """
    tokens = _normalize(text).split()
    if len(tokens) > 1:
        kept = []
        for position, token in enumerate(tokens):
            bare = token.strip(string.punctuation)
            if bare:
                kept.append(token)
                continue
            if 0 < position < len(tokens) - 1:
                continue
            if token in LONE_PUNCTUATION:
                continue
            kept.append(token)
        tokens = kept
    return " ".join(tokens).strip()


def _merge_fragments(items):
    """Join pieces of one line that OCR reported as separate words.

    EasyOCR splits short UI words at random (``"Log !"`` + ``"In"``). Merging
    them back before classification is what lets the pair be recognized as a
    button label instead of a heading plus a stray caption.
    """
    ordered = sorted(items, key=lambda item: (item["bbox"][1], item["bbox"][0]))
    merged = []
    for item in ordered:
        box = item["bbox"]
        target = None
        for candidate in merged:
            other = candidate["bbox"]
            height = max(1, other[3] - other[1])
            item_height = max(1, box[3] - box[1])
            overlap = _vertical_overlap(other, box)
            if overlap < min(height, item_height) * 0.6:
                continue
            center_gap = abs((other[1] + other[3]) / 2 - (box[1] + box[3]) / 2)
            if center_gap > max(height, item_height) * 0.45:
                continue
            gap = box[0] - other[2]
            if gap > max(6, height * 0.6):
                continue
            if box[0] < other[0] - 1:
                continue
            target = candidate
            break
        if target is None:
            merged.append({
                "text": _repair_text(item["text"]),
                "bbox": list(box),
                "confidence": item.get("confidence"),
            })
            continue
        other = target["bbox"]
        target["text"] = _repair_text(f"{target['text']} {item['text']}")
        target["bbox"] = [min(other[0], box[0]), min(other[1], box[1]),
                          max(other[2], box[2]), max(other[3], box[3])]
        if item.get("confidence") and not target.get("confidence"):
            target["confidence"] = item["confidence"]
    return [item for item in merged if item["text"]]


def _pair_checkboxes(elements, image_width):
    """A small square with a word to its right is a checkbox with a label."""
    for element in list(elements):
        if element["type"] != "container" or element.get("text"):
            continue
        box = element["bbox"]
        width = box[2] - box[0]
        height = box[3] - box[1]
        if width <= 0 or height <= 0:
            continue
        if not 0.7 <= width / height <= 1.5:
            continue
        if width > image_width * 0.09:
            continue
        best = None
        for item in elements:
            if item["type"] != "text" or not item.get("text"):
                continue
            item_box = item["bbox"]
            center_y = (item_box[1] + item_box[3]) / 2
            if not box[1] - height * 0.5 <= center_y <= box[3] + height * 0.5:
                continue
            gap = item_box[0] - box[2]
            if gap < -2 or gap > height * 2.2:
                continue
            if best is None or gap < best[0]:
                best = (gap, item)
        if best is None:
            continue
        item = best[1]
        element["type"] = "checkbox"
        element["role"] = "checkbox"
        element["label"] = item["text"]
        element["confidence"] = item.get("confidence")
        elements.remove(item)


def input_type_for_label(label):
    """Map a field label such as "Password" to an HTML input type."""
    key = _key(label)
    if not key:
        return None
    for input_type, words in FIELD_WORDS.items():
        for word in words:
            if key == word or key.startswith(word + " ") or key.endswith(" " + word):
                return input_type
        if len(key) <= 24 and word in key.split():
            return input_type
    return None


def looks_like_action(text):
    key = _key(text)
    if not key:
        return False
    if key in ACTION_WORDS:
        return True
    first_word = key.split()[0]
    return first_word in ACTION_WORDS and len(key.split()) <= 4


def _text_role(text, bbox, image_width, image_height, median_height):
    """heading / label / body for a piece of recognized text."""
    height = bbox[3] - bbox[1]
    key = _key(text)
    if not key:
        return "body"
    if height >= median_height * 1.15 and len(key) <= 60:
        return "heading"
    if height >= image_height * 0.055 and len(key) <= 60:
        return "heading"
    if len(key) <= 28 and key.endswith(":"):
        return "label"
    if height <= image_height * 0.032 and len(key) <= 28:
        return "label"
    return "body"


def classify_layout(boxes, text_items, image_width, image_height):
    """Return typed elements for a detected sketch.

    Each element keeps the historical contract (``id``, ``type``, ``text``,
    ``bbox``, ``confidence``) and adds ``role``, ``label`` and ``placeholder``
    for the layout composer.
    """
    boxes = [tuple(int(value) for value in box) for box in boxes]
    text_items = [
        {
            "text": _normalize(item.get("text")),
            "bbox": [int(value) for value in item["bbox"]],
            "confidence": item.get("confidence"),
        }
        for item in text_items
        if _normalize(item.get("text"))
    ]
    text_items = _merge_fragments(text_items)

    # A rectangle that is basically the same box as a recognized word is a word,
    # not a drawn control. Dropping it stops labels becoming empty inputs.
    filtered_boxes = []
    for box in boxes:
        box_bbox = [box[0], box[1], box[0] + box[2], box[1] + box[3]]
        is_text_shape = False
        for item in text_items:
            overlap_w = _horizontal_overlap(box_bbox, item["bbox"])
            overlap_h = _vertical_overlap(box_bbox, item["bbox"])
            if not overlap_w or not overlap_h:
                continue
            inter = overlap_w * overlap_h
            if inter / max(1, _area(item["bbox"])) > 0.7 and _area(box_bbox) <= _area(item["bbox"]) * 1.35:
                is_text_shape = True
                break
            # A contour that lives inside a word is a glyph (the bowl of an
            # "e", the gap in an "M"), not a drawn control.
            if inter / max(1, _area(box_bbox)) > 0.6:
                is_text_shape = True
                break
        if not is_text_shape:
            filtered_boxes.append(box_bbox)

    page_area = float(image_width * image_height)
    heights = sorted(item["bbox"][3] - item["bbox"][1] for item in text_items)
    median_height = heights[len(heights) // 2] if heights else image_height * 0.03

    elements = []
    for index, bbox in enumerate(filtered_boxes):
        elements.append({
            "id": f"element_{index + 1:03d}",
            "type": "container",
            "text": "",
            "bbox": bbox,
            "confidence": None,
            "role": "container",
            "label": "",
            "placeholder": "",
        })

    free_text = []
    for item in text_items:
        center = _center(item["bbox"])
        owners = [
            (i, element) for i, element in enumerate(elements)
            if _contains(element["bbox"], center) and _area(element["bbox"]) < page_area * FULL_PAGE_AREA_RATIO
        ]
        if owners:
            index, owner = min(owners, key=lambda pair: _area(pair[1]["bbox"]))
            if not owner["text"]:
                owner["text"] = item["text"]
                owner["confidence"] = item["confidence"]
                continue
        free_text.append(item)

    # Labels that sit just above a shape belong to that shape.
    remaining_text = []
    for item in free_text:
        item_height = item["bbox"][3] - item["bbox"][1]
        best = None
        for element in elements:
            box = element["bbox"]
            gap = box[1] - item["bbox"][3]
            if gap < -max(4, item_height * 0.35):
                continue
            if gap > max(18, item_height * 1.9):
                continue
            overlap = _horizontal_overlap(box, item["bbox"])
            if overlap < (item["bbox"][2] - item["bbox"][0]) * 0.4:
                continue
            if box[0] > item["bbox"][0] + item_height:
                continue
            score = (gap, -overlap)
            if best is None or score < best[0]:
                best = (score, element)
        if best is not None and not best[1]["label"] and not best[1]["text"]:
            element = best[1]
            element["label"] = item["text"]
            input_type = input_type_for_label(item["text"])
            if input_type:
                element["type"] = "input"
                element["input_type"] = input_type
                element["role"] = "field"
                element["placeholder"] = PLACEHOLDER_HINTS.get(input_type, "")
                element["confidence"] = item["confidence"]
                continue
        remaining_text.append(item)

    for item in remaining_text:
        role = _text_role(item["text"], item["bbox"], image_width, image_height, median_height)
        elements.append({
            "id": f"text_{len(elements) + 1:03d}",
            "type": "text",
            "text": item["text"],
            "bbox": item["bbox"],
            "confidence": item["confidence"],
            "role": role,
            "label": "",
            "placeholder": "",
        })

    # Text found *inside* a shape decides what that shape is.
    for element in elements:
        if element["type"] != "container":
            continue
        text = _normalize(element["text"])
        if not text:
            continue
        key = _key(text)
        box = element["bbox"]
        width = box[2] - box[0]
        height = box[3] - box[1]
        wide_and_short = width >= height * 1.8 and height <= image_height * 0.16
        input_type = input_type_for_label(text)
        if looks_like_action(text) and wide_and_short:
            element["type"] = "button"
            element["role"] = "button"
            element["placeholder"] = ""
            continue
        if input_type and wide_and_short and len(key.split()) <= 3:
            element["type"] = "input"
            element["input_type"] = input_type
            element["role"] = "field"
            element["placeholder"] = PLACEHOLDER_HINTS.get(input_type, "")
            element["label"] = element["label"] or text
            element["text"] = ""
            continue
        role = _text_role(text, box, image_width, image_height, median_height)
        element["role"] = "card-title" if role == "heading" else "container"

    _pair_checkboxes(elements, image_width)
    elements.sort(key=lambda element: (element["bbox"][1], element["bbox"][0]))
    return elements


def summarize_text(text_items):
    """Join recognized words into one line, used for page titles."""
    return " ".join(_normalize(item["text"]) for item in text_items if _normalize(item["text"])).strip()


def slugify(text, fallback="page"):
    slug = re.sub(r"[^a-z0-9]+", "-", _key(text)).strip("-")
    return slug or fallback
