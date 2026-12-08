"""Detect rectangular UI regions in a sketch image with OpenCV.

The detector only finds geometry. Turning a rectangle into a button, a field or
a card is the job of :mod:`app.vision.classifier`.

Design notes
------------
Sketches are messy: lines wobble, strokes fade, photos are slightly skewed and
handwriting produces blobs that look like small rectangles. The rules below are
tuned so that a *drawn outline* survives and a *word* does not:

* contours are scored by how close their perimeter is to the perimeter of their
  minimum area rectangle, which rejects text blobs and filled shapes,
* a candidate must have visible ink along its own border,
* a candidate whose interior is packed with ink but that is only a couple of
  percent of the page tall is a word, not a control,
* near-duplicate boxes (the same shape found twice, once inside the other) are
  merged, while genuine nesting is kept.
"""

from __future__ import annotations

import cv2
import numpy as np

# Work on a normalized copy: detection quality should not depend on whether the
# upload is a phone photo or a small screenshot.
MAX_ANALYSIS_SIDE = 1600
MIN_ANALYSIS_SIDE = 320

MIN_BORDER_SUPPORT = 0.045
MAX_TEXT_BLOB_DENSITY = 0.22
MAX_TEXT_BLOB_HEIGHT_RATIO = 0.06
SOLID_BAR_DENSITY = 0.5
SOLID_BAR_ASPECT = 4.0
MIN_RECTANGLE_RATIO = 0.90
MAX_RECTANGLE_RATIO = 1.55
MAX_SKEW_DEGREES = 12.0
DUPLICATE_IOU = 0.62
DUPLICATE_CONTAINMENT = 0.88
DUPLICATE_AREA_RATIO = 0.55


def _intersection_over_union(first, second):
    ax, ay, aw, ah = first
    bx, by, bw, bh = second
    left = max(ax, bx)
    top = max(ay, by)
    right = min(ax + aw, bx + bw)
    bottom = min(ay + ah, by + bh)
    intersection = max(0, right - left) * max(0, bottom - top)
    union = aw * ah + bw * bh - intersection
    return intersection / union if union else 0.0


def _containment(inner, outer):
    """Fraction of ``inner`` that sits inside ``outer``."""
    ax, ay, aw, ah = inner
    bx, by, bw, bh = outer
    left = max(ax, bx)
    top = max(ay, by)
    right = min(ax + aw, bx + bw)
    bottom = min(ay + ah, by + bh)
    intersection = max(0, right - left) * max(0, bottom - top)
    area = aw * ah
    return intersection / area if area else 0.0


def _is_duplicate(candidate, kept):
    """True when two boxes describe the same drawn outline."""
    iou = _intersection_over_union(candidate, kept)
    if iou >= DUPLICATE_IOU:
        return True
    area_candidate = candidate[2] * candidate[3]
    area_kept = kept[2] * kept[3]
    smaller, larger = sorted((area_candidate, area_kept))
    if not larger:
        return False
    if smaller / larger < DUPLICATE_AREA_RATIO:
        return False
    return (
        _containment(candidate, kept) >= DUPLICATE_CONTAINMENT
        or _containment(kept, candidate) >= DUPLICATE_CONTAINMENT
    )


def _suppress_duplicates(boxes, threshold=DUPLICATE_IOU):
    del threshold  # kept for backwards compatibility with older callers
    kept = []
    for box in sorted(boxes, key=lambda item: item[2] * item[3], reverse=True):
        if all(not _is_duplicate(box, existing) for existing in kept):
            kept.append(box)
    return kept


def _resize_for_analysis(image_rgb):
    height, width = image_rgb.shape[:2]
    longest = max(width, height)
    if longest <= MAX_ANALYSIS_SIDE and min(width, height) >= MIN_ANALYSIS_SIDE:
        return image_rgb, 1.0
    scale = min(MAX_ANALYSIS_SIDE / longest, 1.0)
    if min(width, height) * scale < MIN_ANALYSIS_SIDE:
        scale = min(1.0, MIN_ANALYSIS_SIDE / min(width, height))
    resized = cv2.resize(
        image_rgb,
        (max(1, int(round(width * scale))), max(1, int(round(height * scale)))),
        interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC,
    )
    return resized, scale


def _masks(image_rgb):
    gray = cv2.cvtColor(image_rgb, cv2.COLOR_RGB2GRAY)
    gray = cv2.medianBlur(gray, 3)
    _, ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    # A photo of a page has uneven lighting; a local threshold recovers faint
    # pencil strokes that the global Otsu pass drops.
    adaptive = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 9
    )
    ink = cv2.bitwise_or(ink, adaptive)
    ink = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    edges = cv2.Canny(gray, 40, 130)
    edges = cv2.dilate(edges, np.ones((2, 2), np.uint8), iterations=1)
    # Canny misses a thin low-contrast line, which is exactly what a clean UI
    # screenshot is made of. The ink mask catches it, so both are used together.
    strokes = cv2.bitwise_or(edges, ink)
    strokes = cv2.dilate(strokes, np.ones((2, 2), np.uint8), iterations=1)
    return ink, strokes


def _border_support(edge_mask, x, y, width, height):
    """Mean stroke density along the four borders of a candidate box."""
    thickness = max(2, int(round(min(width, height) * 0.06)))
    height_px, width_px = edge_mask.shape[:2]
    x2, y2 = min(x + width, width_px), min(y + height, height_px)
    strips = [
        edge_mask[y:min(y + thickness, y2), x:x2],
        edge_mask[max(y2 - thickness, y):y2, x:x2],
        edge_mask[y:y2, x:min(x + thickness, x2)],
        edge_mask[y:y2, max(x2 - thickness, x):x2],
    ]
    densities = [float(strip.mean()) / 255.0 for strip in strips if strip.size]
    if not densities:
        return 0.0
    covered = sum(1 for density in densities if density >= MIN_BORDER_SUPPORT * 0.6)
    return sum(densities) / len(densities) if covered >= 3 else 0.0


def _interior_ink(ink_mask, x, y, width, height, shrink=0.18):
    height_px, width_px = ink_mask.shape[:2]
    x1 = int(x + width * shrink)
    x2 = int(x + width * (1 - shrink))
    y1 = int(y + height * shrink)
    y2 = int(y + height * (1 - shrink))
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(width_px, x2), min(height_px, y2)
    if x2 <= x1 or y2 <= y1:
        return 0.0
    return float(ink_mask[y1:y2, x1:x2].mean()) / 255.0


def _normalized_skew(rect):
    angle = rect[2]
    if angle > 45:
        angle -= 90
    if angle < -45:
        angle += 90
    return abs(angle)


def detect_rectangles(image_rgb):
    """Return detected rectangles as ``(x, y, width, height)`` pixel boxes.

    Boxes are ordered top to bottom, then left to right, and nested boxes are
    kept: a field inside a card is returned as well as the card itself.
    """
    if not isinstance(image_rgb, np.ndarray) or image_rgb.ndim != 3 or image_rgb.shape[2] != 3:
        raise ValueError("image_rgb must be an RGB image array.")
    if image_rgb.size == 0:
        raise ValueError("image_rgb cannot be empty.")

    original_height, original_width = image_rgb.shape[:2]
    working, scale = _resize_for_analysis(image_rgb)
    height, width = working.shape[:2]
    ink, edges = _masks(working)

    combined = cv2.bitwise_or(edges, ink)
    closed = cv2.morphologyEx(combined, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8), iterations=1)
    contours, _ = cv2.findContours(closed, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)

    image_area = width * height
    minimum_area = max(200.0, image_area * 0.0006)
    maximum_area = image_area * 0.94
    minimum_side = max(8, int(round(min(width, height) * 0.012)))

    candidates = []
    for contour in contours:
        contour_area = cv2.contourArea(contour)
        if contour_area < minimum_area:
            continue
        x, y, box_width, box_height = cv2.boundingRect(contour)
        if box_width < minimum_side or box_height < minimum_side:
            continue
        area = box_width * box_height
        if area < minimum_area or area > maximum_area:
            continue
        aspect_ratio = box_width / box_height if box_height else 0
        if not 0.08 <= aspect_ratio <= 14.0:
            continue

        rect = cv2.minAreaRect(contour)
        (_, _), (rect_width, rect_height), _ = rect
        if rect_width <= 0 or rect_height <= 0:
            continue
        if _normalized_skew(rect) > MAX_SKEW_DEGREES:
            continue
        rectangle_perimeter = 2 * (rect_width + rect_height)
        perimeter_ratio = cv2.arcLength(contour, True) / rectangle_perimeter
        if not MIN_RECTANGLE_RATIO <= perimeter_ratio <= MAX_RECTANGLE_RATIO:
            continue

        if _border_support(edges, x, y, box_width, box_height) <= 0:
            continue

        # A word or a paragraph drawn on the page looks like a dense little box.
        density = _interior_ink(ink, x, y, box_width, box_height)
        if (density > MAX_TEXT_BLOB_DENSITY
                and box_height < height * MAX_TEXT_BLOB_HEIGHT_RATIO
                and aspect_ratio >= 2.0):
            # Wide, short and packed with ink: a word, not a drawn control.
            continue
        if density > SOLID_BAR_DENSITY and aspect_ratio >= SOLID_BAR_ASPECT:
            # A long, thin, solid bar is a rule line or a scribbled word. A
            # filled button is squarer than this, so it survives.
            continue

        candidates.append((int(x), int(y), int(box_width), int(box_height)))

    boxes = _suppress_duplicates(candidates)
    boxes.sort(key=lambda box: (box[1], box[0], -(box[2] * box[3])))

    if scale != 1.0:
        inverse = 1.0 / scale
        boxes = [
            (
                int(round(x * inverse)),
                int(round(y * inverse)),
                max(1, int(round(box_width * inverse))),
                max(1, int(round(box_height * inverse))),
            )
            for x, y, box_width, box_height in boxes
        ]
        boxes = [
            (x, y, min(box_width, original_width - x), min(box_height, original_height - y))
            for x, y, box_width, box_height in boxes
            if x < original_width and y < original_height
        ]
    return boxes


def containment_parent(box, boxes):
    """Index of the smallest box that fully contains ``box`` (or ``None``)."""
    x, y, width, height = box
    best_index = None
    best_area = None
    for index, other in enumerate(boxes):
        ox, oy, ow, oh = other
        if (ow, oh) == (width, height) and (ox, oy) == (x, y):
            continue
        if ox > x or oy > y or ox + ow < x + width or oy + oh < y + height:
            continue
        area = ow * oh
        if best_area is None or area < best_area:
            best_area, best_index = area, index
    return best_index
