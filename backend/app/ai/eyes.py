"""Reading a photo or a scan: what is written on it, word for word.

The pages go one at a time to a small model that can see (models/presets.ini, tusome-eyes). Used by
Tusome for a learner's handwritten answer: the teacher reads the words beside the photo before any
mark is given."""

from __future__ import annotations

import base64
import io

import pymupdf
from PIL import Image, ImageOps

MODEL = "tusome-eyes"
MAX_PAGES = 6
LONG_SIDE = 960  # reads handwriting as well as 1280 did in tests, in half the time on a CPU
Image.MAX_IMAGE_PIXELS = 80_000_000

READ = ("Copy out the handwritten or typed answer in this picture, word for word, line by line. Keep the writer's own "
        "spelling and mistakes: do not correct, explain, answer or add anything. Write sums and formulas as plain text. "
        "Write [?] for a word you cannot read, and [drawing: what it shows] for a diagram. Leave out the page's printed "
        "headers. If nothing is written, write only: [blank]")


def _jpeg(im: Image.Image) -> bytes:
    im = ImageOps.exif_transpose(im).convert("RGB")
    im.thumbnail((LONG_SIDE, LONG_SIDE))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=88)
    return out.getvalue()


def pages(data: bytes) -> tuple[list[bytes], int]:
    """The pages as pictures, and how many there are in all. ValueError: not a picture or PDF."""
    try:
        if data[:5] == b"%PDF-":
            with pymupdf.open(stream=data, filetype="pdf") as doc:
                out = []
                for page in list(doc)[:MAX_PAGES]:
                    zoom = LONG_SIDE / max(page.rect.width, page.rect.height, 1)
                    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
                    out.append(_jpeg(Image.frombytes("RGB", (pix.width, pix.height), pix.samples)))
                return out, len(doc)
        with Image.open(io.BytesIO(data)) as im:
            return [_jpeg(im)], 1
    except Exception as e:  # every library here has its own errors for a broken file
        raise ValueError("That file could not be opened") from e


def question(jpeg: bytes) -> list[dict]:
    """One page and what to do with it, in the shape the model server takes"""
    url = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
    return [{"type": "image_url", "image_url": {"url": url}}, {"type": "text", "text": READ}]
