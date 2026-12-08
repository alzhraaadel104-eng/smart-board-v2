"""Compose typed elements into a page structure a renderer can lay out.

The generated site is only as good as this step. A flat list of boxes with
pixel coordinates can be reproduced literally, but a literal reproduction looks
like a wireframe. This module recovers the *structure* of the sketch instead:
which shapes sit inside which, what forms a row, what the page title is, and
whether the sketch is a sign-in card, a form, a landing page or a dashboard.
"""

from __future__ import annotations

import re

from app.vision.classifier import input_type_for_label, slugify

FULL_PAGE_AREA_RATIO = 0.94
MEDIA_MIN_AREA_RATIO = 0.035
ROW_OVERLAP = 0.5
HEADING_HEIGHT_BOOST = 1.12
BAND_GAP_RATIO = 0.045
BAND_GAP_MIN = 28
HEADER_TOP_RATIO = 0.11
HEADER_HEIGHT_RATIO = 0.17
FOOTER_TOP_RATIO = 0.84
FOOTER_HEIGHT_RATIO = 0.2
MAX_HEADING_JOIN = 90


def _area(bbox):
    return max(0, bbox[2] - bbox[0]) * max(0, bbox[3] - bbox[1])


def _height(bbox):
    return max(0, bbox[3] - bbox[1])


def _width(bbox):
    return max(0, bbox[2] - bbox[0])


def _union(first, second):
    return [
        min(first[0], second[0]),
        min(first[1], second[1]),
        max(first[2], second[2]),
        max(first[3], second[3]),
    ]


def _contains_bbox(outer, inner):
    return (
        outer[0] <= inner[0] + 1
        and outer[1] <= inner[1] + 1
        and outer[2] >= inner[2] - 1
        and outer[3] >= inner[3] - 1
    )


def _vertical_overlap(first, second):
    return max(0, min(first[3], second[3]) - max(first[1], second[1]))


def _build_tree(elements, page_area):
    """Attach each element to its smallest containing container."""
    containers = [
        index for index, element in enumerate(elements)
        if element["type"] == "container" and _area(element["bbox"]) < page_area * FULL_PAGE_AREA_RATIO
    ]
    parents = [None] * len(elements)
    for index, element in enumerate(elements):
        best = None
        best_area = None
        for candidate in containers:
            if candidate == index:
                continue
            outer = elements[candidate]["bbox"]
            if not _contains_bbox(outer, element["bbox"]):
                continue
            if _area(outer) == _area(element["bbox"]):
                continue
            area = _area(outer)
            if best_area is None or area < best_area:
                best, best_area = candidate, area
        parents[index] = best
    children = {index: [] for index in range(len(elements))}
    roots = []
    for index, parent in enumerate(parents):
        if parent is None:
            roots.append(index)
        else:
            children[parent].append(index)
    return parents, children, roots


def _group_rows(indices, elements):
    """Group sibling elements that share a horizontal band into rows."""
    ordered = sorted(indices, key=lambda index: (elements[index]["bbox"][1], elements[index]["bbox"][0]))
    rows = []
    for index in ordered:
        bbox = elements[index]["bbox"]
        height = _height(bbox)
        placed = False
        for row in rows:
            row_bbox = row["bbox"]
            row_height = _height(row_bbox)
            overlap = _vertical_overlap(row_bbox, bbox)
            if overlap <= 0:
                continue
            if overlap < min(row_height, height) * ROW_OVERLAP:
                continue
            # A sidebar or a hero block is its own row; it is not a column that
            # sits beside the short elements that happen to share its height.
            if row_height > height * 2.8 or height > row_height * 2.8:
                continue
            row["items"].append(index)
            row["bbox"] = _union(row_bbox, bbox)
            placed = True
            break
        if not placed:
            rows.append({"bbox": list(bbox), "items": [index]})
    rows.sort(key=lambda row: row["bbox"][1])
    for row in rows:
        row["items"].sort(key=lambda index: elements[index]["bbox"][0])
    return rows


def _group_bands(indices, elements, image_height):
    """Group elements that sit close together vertically into one band."""
    ordered = sorted(indices, key=lambda index: (elements[index]["bbox"][1], elements[index]["bbox"][0]))
    threshold = max(BAND_GAP_MIN, image_height * BAND_GAP_RATIO)
    bands = []
    for index in ordered:
        bbox = elements[index]["bbox"]
        if bands:
            last = bands[-1]
            gap = bbox[1] - last["bbox"][3]
            overlap = min(last["bbox"][2], bbox[2]) - max(last["bbox"][0], bbox[0])
            if gap <= threshold and (overlap > 0 or gap <= 0):
                last["items"].append(index)
                last["bbox"] = _union(last["bbox"], bbox)
                continue
        bands.append({"bbox": list(bbox), "items": [index]})
    return bands


def _text_like(element):
    return element["type"] == "text" and element.get("text")


def _split_links(text):
    """"Register | Lost your password?" is two links, not one sentence."""
    return [piece.strip() for piece in re.split(r"[|¦·•]", str(text or "")) if piece.strip()]


def _pick_title(indices, elements):
    """The most title-like text among siblings."""
    candidates = [index for index in indices if _text_like(elements[index])]
    if not candidates:
        return None
    candidates.sort(key=lambda index: -_height(elements[index]["bbox"]))
    best = candidates[0]
    text = elements[best]["text"]
    if len(text) > 70:
        return None
    if len(candidates) > 1:
        runner_up = _height(elements[candidates[1]]["bbox"])
        if _height(elements[best]["bbox"]) < runner_up * HEADING_HEIGHT_BOOST:
            return None
    return best


def _merge_headings(blocks):
    """Join stacked headings ("Build your idea" / "in minutes") into one title."""
    merged = []
    for block in blocks:
        if (
            merged
            and block["kind"] == "heading"
            and merged[-1]["kind"] == "heading"
            and merged[-1].get("level") == block.get("level")
            and len(merged[-1]["text"]) + len(block["text"]) + 1 <= MAX_HEADING_JOIN
        ):
            merged[-1]["text"] = f"{merged[-1]['text']} {block['text']}".strip()
            continue
        merged.append(block)
    return merged


def _merge_paragraphs(blocks):
    """A sentence the sketch wrapped over two lines is one paragraph."""
    merged = []
    for block in blocks:
        if merged and block["kind"] == "paragraph" and merged[-1]["kind"] == "paragraph":
            previous = merged[-1]["text"].rstrip()
            joiner = " " if not previous.endswith(("-", "–")) else ""
            merged[-1]["text"] = f"{previous}{joiner}{block['text'].lstrip()}".strip()
            continue
        merged.append(block)
    return merged


class _Composer:
    def __init__(self, elements, image_width, image_height):
        self.elements = elements
        self.width = image_width
        self.height = image_height
        self.page_area = float(image_width * image_height)
        self.warnings = []
        self._field_counter = 0

    # -- blocks ---------------------------------------------------------
    def block_for(self, index, level):
        element = self.elements[index]
        if element["type"] == "checkbox":
            label = (element.get("label") or element.get("text") or "").strip()
            if not label:
                return {"kind": "spacer"}
            return {
                "kind": "checkbox",
                "label": label,
                "name": slugify(label, "checkbox"),
                "checked": False,
            }
        if element["type"] == "button":
            label = (element.get("text") or "").strip() or "Continue"
            return {"kind": "button", "label": label, "variant": "primary"}
        if element["type"] == "input":
            self._field_counter += 1
            label = (element.get("label") or element.get("text") or "").strip()
            input_type = element.get("input_type") or input_type_for_label(label) or "text"
            if not label:
                label = f"Field {self._field_counter}"
            return {
                "kind": "field",
                "label": label,
                "input_type": input_type,
                "placeholder": element.get("placeholder") or "",
                "required": True,
                "name": slugify(label, f"field-{self._field_counter}"),
            }
        if element["type"] == "image":
            return {"kind": "media", "caption": (element.get("text") or "").strip()}
        if _text_like(element):
            role = element.get("role") or "body"
            text = element["text"].strip()
            if role == "heading":
                return {"kind": "heading", "text": text, "level": min(3, max(1, level))}
            return {"kind": "paragraph", "text": text}
        return self.group_block(index, level)

    def group_block(self, index, level):
        element = self.elements[index]
        child_indices = self.children.get(index, [])
        if not child_indices:
            area_ratio = _area(element["bbox"]) / self.page_area
            text = (element.get("text") or "").strip()
            if area_ratio >= MEDIA_MIN_AREA_RATIO and _width(element["bbox"]) >= self.width * 0.12:
                return {"kind": "media", "caption": text}
            if text:
                role = element.get("role")
                if role == "card-title":
                    return {"kind": "heading", "text": text, "level": min(3, max(1, level))}
                return {"kind": "paragraph", "text": text}
            return {"kind": "spacer"}
        blocks, layout = self.compose_blocks(child_indices, level + 1)
        blocks = _merge_paragraphs(_merge_headings(blocks))
        own_text = (element.get("text") or "").strip() if element.get("role") == "card-title" else ""
        title_index = _pick_title(child_indices, self.elements)
        title = own_text or (self.elements[title_index]["text"] if title_index is not None else "")
        if title_index is not None:
            blocks = [
                block for block in blocks
                if not (block["kind"] == "heading" and block["text"] == title)
            ]
        return {
            "kind": "group",
            "title": title,
            "blocks": blocks,
            "layout": layout,
            "width_ratio": round(_width(element["bbox"]) / self.width, 3),
            "height_ratio": round(_height(element["bbox"]) / self.height, 3),
        }

    def compose_blocks(self, indices, level):
        blocks = []
        columns = 1
        for row in _group_rows(indices, self.elements):
            if len(row["items"]) == 1:
                block = self.block_for(row["items"][0], level)
                if block["kind"] != "spacer":
                    blocks.append(block)
                continue
            row_blocks = []
            for index in row["items"]:
                block = self.block_for(index, level)
                if block["kind"] != "spacer":
                    row_blocks.append(block)
            if not row_blocks:
                continue
            if len(row_blocks) == 1:
                blocks.append(row_blocks[0])
                continue
            columns = max(columns, len(row_blocks))
            entry = {"kind": "row", "columns": len(row_blocks), "blocks": row_blocks}
            kinds = {block["kind"] for block in row_blocks}
            if "checkbox" in kinds and "button" in kinds:
                # A checkbox on the left and its action on the right read as one
                # line, not as two equal columns.
                entry["style"] = "split"
            blocks.append(entry)
        return blocks, ("grid" if columns > 1 else "stack")
    # -- chrome ---------------------------------------------------------
    def _header_from_band(self, band):
        items = sorted(band["items"], key=lambda index: self.elements[index]["bbox"][0])
        brand = ""
        links = []
        cta = ""
        for index in items:
            element = self.elements[index]
            text = (element.get("text") or element.get("label") or "").strip()
            if element["type"] == "button":
                cta = text or cta
                continue
            if not text:
                continue
            if not brand and len(text.split()) <= 3 and _width(element["bbox"]) < self.width * 0.3:
                brand = text
                continue
            if len(text) <= 28:
                links.append(text)
        if not brand and links:
            brand = links.pop(0)
        return {"brand": brand, "links": links[:6], "cta": cta}

    def _footer_from_band(self, band):
        texts = []
        for index in sorted(band["items"], key=lambda index: self.elements[index]["bbox"][0]):
            element = self.elements[index]
            text = (element.get("text") or element.get("label") or "").strip()
            if text and text not in texts:
                texts.append(text)
        return {"text": " · ".join(texts[:3])}

    def _sidebar_from(self, index):
        element = self.elements[index]
        title = (element.get("text") or "").strip() if element.get("role") == "card-title" else ""
        children = sorted(self.children.get(index, []), key=lambda child: self.elements[child]["bbox"][1])
        links = []
        for child in children:
            text = (self.elements[child].get("text") or self.elements[child].get("label") or "").strip()
            if text and len(text) <= 28 and text not in links:
                links.append(text)
        if not title and links:
            title = links.pop(0)
        return {"title": title or "Menu", "links": links[:8]}

    # -- page -----------------------------------------------------------
    def _subtree(self, index):
        found = [index]
        for child in self.children.get(index, []):
            found.extend(self._subtree(child))
        return found

    def _first_button_label(self, block):
        if block.get("kind") == "button" and block.get("label"):
            return block["label"]
        for child in block.get("blocks", []):
            label = self._first_button_label(child)
            if label:
                return label
        return ""

    def _form_section(self, card_root):
        """Build the form card plus the links that sit underneath it.

        A drawn card outline is a gift, not a requirement: when the sketch has
        no outline the controls themselves define the form.
        """
        control_types = {"input", "button", "checkbox"}
        margin = self.height * 0.03
        if card_root is not None:
            section = self.group_block(card_root, 2)
            region = list(self.elements[card_root]["bbox"])
            inside = set(self._subtree(card_root))
        else:
            region = None
            for index, element in enumerate(self.elements):
                if element["type"] not in control_types:
                    continue
                bbox = element["bbox"]
                region = list(bbox) if region is None else _union(region, bbox)
            indices = []
            if region is not None:
                for index in self.roots:
                    bbox = self.elements[index]["bbox"]
                    center_x = (bbox[0] + bbox[2]) / 2
                    center_y = (bbox[1] + bbox[3]) / 2
                    if not region[0] - margin <= center_x <= region[2] + margin:
                        continue
                    if not region[1] - margin <= center_y <= region[3] + margin:
                        continue
                    indices.append(index)
            blocks, layout = self.compose_blocks(indices, 2)
            section = {
                "kind": "form-card",
                "title": "",
                "blocks": _merge_paragraphs(_merge_headings(blocks)),
                "layout": layout,
            }
            inside = set(indices)
        aux = []
        if region is not None:
            for index in self.roots:
                if index in inside:
                    continue
                element = self.elements[index]
                if element["type"] != "text":
                    continue
                text = (element.get("text") or "").strip()
                if not text or element["bbox"][1] < region[3] - margin:
                    continue
                for piece in _split_links(text):
                    if piece not in [item["label"] for item in aux]:
                        aux.append({"label": piece, "href": "#", "x": element["bbox"][0]})
        aux.sort(key=lambda item: item["x"])
        for item in aux:
            item.pop("x", None)
        return section, aux

    def build(self):
        self.parents, self.children, roots = _build_tree(self.elements, self.page_area)
        if not self.elements:
            return {
                "title": "Generated page",
                "archetype": "empty",
                "sections": [],
                "header": None,
                "footer": None,
                "sidebar": None,
                "warnings": ["Nothing was detected in this image."],
            }

        inputs = [e for e in self.elements if e["type"] == "input"]
        buttons = [e for e in self.elements if e["type"] == "button"]
        has_password = any((e.get("input_type") == "password") for e in inputs)
        self.roots = list(roots)

        # A tall, narrow, left-hand box is a sidebar: the rest of the sketch is
        # the content area, not a column beside it.
        sidebar = None
        sidebar_index = None
        for index in roots:
            element = self.elements[index]
            if element["type"] != "container" or not self.children.get(index):
                continue
            tall = _height(element["bbox"]) / self.height >= 0.45
            narrow = _width(element["bbox"]) / self.width <= 0.45
            if tall and narrow:
                if sidebar_index is None or element["bbox"][0] < self.elements[sidebar_index]["bbox"][0]:
                    sidebar_index = index
        if sidebar_index is not None:
            sidebar = self._sidebar_from(sidebar_index)
            roots = [index for index in roots if index != sidebar_index]
            self.roots = list(roots)

        card_root = None
        for index in roots:
            element = self.elements[index]
            if element["type"] != "container":
                continue
            width_ratio = _width(element["bbox"]) / self.width
            height_ratio = _height(element["bbox"]) / self.height
            if 0.2 <= width_ratio <= 0.94 and 0.15 <= height_ratio <= 0.97:
                if self.children.get(index):
                    if card_root is None or _area(self.elements[card_root]["bbox"]) < _area(element["bbox"]):
                        card_root = index

        header = None
        footer = None
        bands = _group_bands(roots, self.elements, self.height)

        # Two fields, or any password field, is a form whatever outline the
        # sketch happens to draw around it.
        form_like = bool(inputs) and (has_password or len(inputs) >= 2 or (card_root is not None and bool(buttons)))
        if form_like:
            archetype = "auth" if has_password else "form"
        elif sidebar is not None:
            archetype = "app"
        elif len(bands) >= 3:
            archetype = "landing"
        elif card_root is not None:
            archetype = "card"
        else:
            archetype = "generic"

        if archetype in {"auth", "form"}:
            section, aux = self._form_section(card_root)
            section["kind"] = "form-card"
            title = section.get("title") or ""
            if not title:
                title = self._first_button_label(section) or ("Sign in" if has_password else "Form")
            section["title"] = title
            if aux:
                section["aux"] = aux
            sections = [section]
        else:
            if bands:
                first = bands[0]
                if (first["bbox"][1] <= self.height * HEADER_TOP_RATIO
                        and _height(first["bbox"]) <= self.height * HEADER_HEIGHT_RATIO
                        and _width(first["bbox"]) >= self.width * 0.5):
                    header = self._header_from_band(bands.pop(0))
            if bands:
                last = bands[-1]
                if (last["bbox"][1] >= self.height * FOOTER_TOP_RATIO
                        and _height(last["bbox"]) <= self.height * FOOTER_HEIGHT_RATIO):
                    footer = self._footer_from_band(bands.pop())

            sections = []
            for band in bands:
                blocks, layout = self.compose_blocks(band["items"], 1)
                blocks = _merge_headings(blocks)
                title = ""
                if blocks and blocks[0]["kind"] == "heading":
                    title = blocks.pop(0)["text"]
                if not blocks and not title:
                    continue
                sections.append({
                    "kind": "section",
                    "title": title,
                    "blocks": blocks,
                    "layout": layout,
                })
            title = ""
            for section in sections:
                if section["title"]:
                    title = section["title"]
                    break
            if not title and sidebar:
                title = sidebar.get("title") or ""
            if not title and header:
                title = header.get("brand") or ""
            if not title:
                for element in self.elements:
                    if element.get("role") == "heading" and element.get("text"):
                        title = element["text"]
                        break
        if not title:
            title = "Generated page"

        if not any((element.get("text") or element.get("label")) for element in self.elements):
            self.warnings.append(
                "No readable text was found, so field labels and the page title are placeholders."
            )
        if not inputs and not buttons and not sections:
            self.warnings.append(
                "Only shapes were detected. The page was built from their arrangement."
            )

        return {
            "title": title,
            "archetype": archetype,
            "header": header,
            "footer": footer,
            "sidebar": sidebar,
            "sections": sections,
            "warnings": self.warnings,
            "slug": slugify(title),
        }


def build_page(elements, image_width, image_height):
    """Compose a page model from classified elements."""
    if not isinstance(image_width, (int, float)) or not isinstance(image_height, (int, float)):
        raise ValueError("image size is required")
    if image_width <= 0 or image_height <= 0:
        raise ValueError("image size must be positive")
    composer = _Composer(elements or [], image_width, image_height)
    return composer.build()
