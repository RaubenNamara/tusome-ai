"""Reads the words off a picture of a page (a book page whose text is part of the picture).

RapidOCR runs on the CPU, offline. One engine is loaded on first use and shared; a lock lets one
page be read at a time, so the model server is not starved.
"""
from __future__ import annotations

import base64
import binascii
import io
import threading

MAX_BYTES = 6 * 1024 * 1024
MAX_SIDE = 1800
# The running header and footer bands of a page (subject name, publisher, page number)
HEADER, FOOTER = 0.07, 0.93
MIN_CONFIDENCE = 0.6

_engine = None
_lock = threading.Lock()


class PageImageError(ValueError):
    pass


def decode(data_url: str):
    """A data: URL of a JPEG or PNG, as an RGB numpy array no bigger than MAX_SIDE."""
    import numpy as np
    from PIL import Image

    head, _, b64 = data_url.partition(",")
    if not head.startswith("data:image/") or ";base64" not in head or head[11:].split(";")[0] not in ("jpeg", "jpg", "png"):
        raise PageImageError("The page picture must be a JPEG or PNG")
    try:
        raw = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError) as e:
        raise PageImageError("The page picture could not be read") from e
    if len(raw) > MAX_BYTES:
        raise PageImageError("The page picture is too big")
    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
    except Exception as e:  # PIL raises several kinds
        raise PageImageError("The page picture could not be read") from e
    img = img.convert("RGB")
    if max(img.size) > MAX_SIDE:
        img.thumbnail((MAX_SIDE, MAX_SIDE))
    return np.asarray(img)


def read_lines(img) -> list[tuple[float, str]]:
    """(top of line, text) for each line found, top to bottom."""
    global _engine
    with _lock:
        if _engine is None:
            from rapidocr_onnxruntime import RapidOCR

            _engine = RapidOCR()
        result, _ = _engine(img)
    lines = [(float(box[0][1]), str(text)) for box, text, conf in (result or []) if float(conf) >= MIN_CONFIDENCE]
    return sorted(lines, key=lambda x: x[0])


def page_text(data_url: str) -> str:
    """The words on the page, without its header and footer bands."""
    img = decode(data_url)
    height = img.shape[0]
    lines = [t for top, t in read_lines(img) if HEADER * height < top < FOOTER * height]
    return "\n".join(lines).strip()
