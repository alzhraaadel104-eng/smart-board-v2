"""Lazy, CPU-friendly English OCR using EasyOCR."""

from functools import lru_cache

import cv2
import numpy as np

# EasyOCR builds an internal canvas before it runs the recognizer. Very large
# uploads (a 12 megapixel phone photo) make that canvas enormous, so the image is
# scaled down first and the boxes are scaled back afterwards. Recognition quality
# is unchanged for UI lettering, and peak memory drops by an order of magnitude.
MAX_OCR_SIDE = 1280
CANVAS_SIZE = 1280


@lru_cache(maxsize=1)
def _reader():
    try:
        import easyocr
    except ImportError as exc:
        raise RuntimeError(
            "EasyOCR is not installed. Install backend/requirements.txt and retry."
        ) from exc
    return easyocr.Reader(["en"], gpu=False, verbose=False)


def recognize_text(image_rgb, minimum_confidence=0.2):
    """Return recognized text with pixel-space axis-aligned boxes and confidence."""
    if not isinstance(image_rgb, np.ndarray) or image_rgb.ndim != 3:
        raise ValueError("image_rgb must be an RGB image array.")
    if image_rgb.size == 0:
        raise ValueError("image_rgb cannot be empty.")

    reader = _reader()
    height, width = image_rgb.shape[:2]
    scale = min(1.0, MAX_OCR_SIDE / float(max(height, width)))
    if scale < 1.0:
        working = cv2.resize(
            image_rgb,
            (max(1, int(round(width * scale))), max(1, int(round(height * scale)))),
            interpolation=cv2.INTER_AREA,
        )
    else:
        working = image_rgb

    detections = reader.readtext(
        working,
        detail=1,
        paragraph=False,
        canvas_size=CANVAS_SIZE,
        mag_ratio=1.0,
    )
    inverse = 1.0 / scale
    items = []
    for polygon, text, confidence in detections:
        text = str(text).strip()
        confidence = float(confidence)
        if not text or confidence < minimum_confidence:
            continue
        points = np.asarray(polygon, dtype=float) * inverse
        items.append({
            "text": text,
            "bbox": [
                max(0, int(np.floor(points[:, 0].min()))),
                max(0, int(np.floor(points[:, 1].min()))),
                min(width, int(np.ceil(points[:, 0].max()))),
                min(height, int(np.ceil(points[:, 1].max()))),
            ],
            "confidence": round(confidence, 4),
        })
    return items
