"""Manual pages that are only pictures: find them, and read them with OCR in our own process (brief 332).

The engine is Tesseract (Apache 2.0), run as a local program on a picture of one page drawn by pdfium: nothing
leaves the machine and no AI model is asked. Its words are laid back into lines with columns kept apart, so the same
fixed table rules read them as read a text PDF. Nothing is corrected or completed: a word the engine is unsure of
keeps its low confidence, and every line keeps the box it was read from, so a person can compare the two.
OCR text is a proposal for a person; it never decides whether a part is safe to install.

A page that looks like a table (aligned columns or ruled lines in the picture, or a header the table rules knew) but
gave no rows is reported with why (brief 348): scanned too coarsely, tilted, handwriting or faint print.
"""
from __future__ import annotations

import io
import os
import shutil
import statistics
import subprocess
import threading
from dataclasses import dataclass
from typing import Any, Callable, Optional

from parser.core.errors import AppError
from parser.documents.pdf import MAX_PAGE_CHARS, PdfDocument, PdfPage

MIN_TEXT_CHARS = 20           # fewer letters and digits than this: the page is a picture (or empty)
LOW_CONFIDENCE = 0.80         # below this a person is told the value was hard to read
OCR_DPI = 300
MAX_RENDER_SIDE = 3600        # pixels; caps the memory of one page (about 13 MB of grayscale)
MAX_PICTURE_SIDE = 1400
MAX_CROP_BYTES = 40_000
OCR_TIMEOUT_S = 50
MIN_SCAN_DPI = 190            # a scan made at fewer dots per inch than this is "too coarse" (we ask for 200)
TILT_DEGREES = 1.5
HANDWRITING_CONFIDENCE = 0.65 # half the words read with less than this: handwriting or faint print

_PDFIUM = threading.Lock()    # pdfium is not thread safe
_BORDER = set("|[]_—–=¦")


class OcrError(AppError):
    code = "PARSER_OCR_FAILED"


class OcrUnavailable(OcrError):
    code = "PARSER_OCR_UNAVAILABLE"


@dataclass(frozen=True)
class ScanWord:
    text: str
    left: int
    top: int
    width: int
    height: int
    conf: float               # 0..1, the engine's own estimate


@dataclass(frozen=True)
class ScanLine:
    text: str
    box: tuple[int, int, int, int]        # left, top, right, bottom in pixels of the rendered page
    words: tuple[ScanWord, ...]
    starts: tuple[int, ...]               # index in ``text`` where each word begins

    @property
    def confidence(self) -> float:
        return min(w.conf for w in self.words)


@dataclass(frozen=True)
class ScanPage:
    page: PdfPage                         # the lines, numbered as in ``lines``: what the table rules read
    lines: tuple[ScanLine, ...]
    image: Any                            # the rendered page (PIL), for the pictures of the places
    dpi: Optional[float] = None           # resolution of the scanned picture in the file; None when there is none


def page_has_text(page: PdfPage) -> bool:
    return sum(c.isalnum() for c in page.text) >= MIN_TEXT_CHARS


def scan_pages(doc: PdfDocument) -> list[int]:
    """Numbers of the pages (of those read) that have no text."""
    return [p.number for p in doc.pages if not page_has_text(p)]


def ocr_available(cmd: str = "tesseract") -> bool:
    return shutil.which(cmd) is not None


def render_page(data: bytes, number: int, *, dpi: int = OCR_DPI, max_side: int = MAX_RENDER_SIDE):
    """Page ``number`` (1-based) as a grayscale PIL image, never larger than ``max_side``."""
    import pypdfium2 as pdfium

    with _PDFIUM:
        try:
            doc = pdfium.PdfDocument(data)
        except pdfium.PdfiumError as exc:
            raise OcrError("the PDF cannot be drawn") from exc
        try:
            if not 1 <= number <= len(doc):
                raise IndexError(number)
            try:
                page = doc[number - 1]
                width, height = page.get_size()
                scale = min(dpi / 72, max_side / max(width, height, 1))
                bitmap = page.render(scale=scale, grayscale=True)
                image = bitmap.to_pil().copy()
                bitmap.close()
                page.close()
            except pdfium.PdfiumError as exc:
                raise OcrError(f"page {number} cannot be drawn") from exc
        finally:
            doc.close()
    return image


def page_picture_png(data: bytes, number: int) -> bytes:
    """The page as a picture for a person to read (screen size)."""
    out = io.BytesIO()
    render_page(data, number, dpi=110, max_side=MAX_PICTURE_SIDE).save(out, "PNG", optimize=True)
    return out.getvalue()


def scan_dpi(data: bytes, number: int) -> Optional[float]:
    """Dots per inch of the largest picture on page ``number``, as placed on the page. None: no picture there."""
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw

    with _PDFIUM:
        try:
            doc = pdfium.PdfDocument(data)
        except pdfium.PdfiumError:
            return None
        try:
            page = doc[number - 1]
            best = (0.0, None)
            for obj in page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE], max_depth=3):
                left, bottom, right, top = obj.get_bounds()
                width, height = obj.get_px_size()
                area = (right - left) * (top - bottom)
                if area > best[0]:
                    # pixels per inch from the areas, so a picture placed turned is measured the same
                    best = (area, (width * height / (area / (72 * 72))) ** 0.5)
            page.close()
            return best[1]
        except (pdfium.PdfiumError, IndexError):
            return None
        finally:
            doc.close()


def _ink(image, width: int = 1000):
    """The page small and inverted: ink is white (255) on black."""
    small = image.convert("L")
    if small.width > width:
        small = small.resize((width, max(1, round(small.height * width / small.width))))
    return small.point(lambda v: 255 if v < 170 else 0)


def _means(mask, *, rows: bool) -> list[int]:
    """Mean of every row (or column) of an ink picture, 0..255."""
    from PIL import Image

    size = (1, mask.height) if rows else (mask.width, 1)
    return list(mask.resize(size, Image.Resampling.BOX).tobytes())


def skew_degrees(image) -> float:
    """How far the page is turned, within 8 degrees: the angle at which its text rows are sharpest."""
    mask = _ink(image, 700)

    def sharpness(angle: float) -> int:
        got = _means(mask.rotate(angle, fillcolor=0), rows=True)
        return sum((a - b) ** 2 for a, b in zip(got, got[1:]))

    turns = sorted((k / 2 for k in range(-16, 17)), key=abs)       # ties go to the straighter answer
    return -max(turns, key=sharpness)


def _runs(values: list[int], above: int) -> list[tuple[int, int]]:
    out, start = [], None
    for i, v in enumerate([*values, 0]):
        if v > above and start is None:
            start = i
        elif v <= above and start is not None:
            out.append((start, i))
            start = None
    return out


def looks_like_table(image) -> bool:
    """Judged from the picture, so it holds when OCR reads nothing useful: at least four long ruled lines, or
    at least three rows whose cells (apart by a wide gap) start in three shared columns."""
    from PIL import ImageDraw

    turned = skew_degrees(image)
    mask = _ink(image)
    if turned:
        mask = mask.rotate(-turned, fillcolor=0)
    w, h = mask.size
    # ink across almost half the page and thin: a ruled line, not a line of dense text
    rules = [(a, b) for a, b in _runs(_means(mask, rows=True), 115) if b - a <= 8]
    if len(rules) >= 4:
        return True
    pen = ImageDraw.Draw(mask)
    for top, bottom in rules:
        pen.rectangle((0, top, w, bottom - 1), fill=0)
    for left, right in _runs(_means(mask, rows=False), 90):  # upright table borders would join every row
        if right - left <= 8:
            pen.rectangle((left, 0, right - 1, h), fill=0)
    starts: list[list[int]] = []
    for top, bottom in _runs(_means(mask, rows=True), 0):
        tall = bottom - top
        if not 4 <= tall <= 60:
            continue
        cells: list[list[int]] = []
        for left, right in _runs(_means(mask.crop((0, top, w, bottom)), rows=False), 0):
            if cells and left - cells[-1][1] < 1.5 * tall:
                cells[-1][1] = right
            else:
                cells.append([left, right])
        if len(cells) >= 3:
            starts.append([c[0] for c in cells])
    if len(starts) < 3:
        return False
    near = 0.015 * w
    shared = [x for x in starts[0] + starts[1] + starts[2]
              if sum(any(abs(x - y) <= near for y in row) for row in starts) >= 3]
    columns: list[int] = []
    for x in sorted(shared):
        if not columns or x - columns[-1] > near:
            columns.append(x)
    return len(columns) >= 3


def why_no_rows(scanned: ScanPage, *, header_seen: bool = False) -> Optional[str]:
    """For a scanned page that gave no rows: None when it does not look like a table, else why it could not be
    read: "coarse", "tilted", "handwriting", or "unclear" when none of those shows."""
    if not (header_seen or looks_like_table(scanned.image)):
        return None
    if scanned.dpi is not None and scanned.dpi < MIN_SCAN_DPI:
        return "coarse"
    if abs(skew_degrees(scanned.image)) >= TILT_DEGREES:
        return "tilted"
    sure = [w.conf for ln in scanned.lines for w in ln.words]
    if not sure or statistics.median(sure) < HANDWRITING_CONFIDENCE:
        return "handwriting"
    return "unclear"


def tesseract_words(image, *, cmd: str = "tesseract", lang: str = "eng",
                    timeout: int = OCR_TIMEOUT_S) -> list[ScanWord]:
    """The words Tesseract sees on ``image``, with their boxes and confidence."""
    buf = io.BytesIO()
    image.save(buf, "PNG", compress_level=1)
    env = {**os.environ, "OMP_THREAD_LIMIT": "1"}      # one thread: predictable memory and time in a worker
    try:
        done = subprocess.run([cmd, "stdin", "stdout", "-l", lang, "--psm", "6", "--dpi", str(OCR_DPI), "tsv"],
                              input=buf.getvalue(), capture_output=True, timeout=timeout, env=env, check=True)
    except FileNotFoundError:
        raise OcrUnavailable("the OCR program is not installed") from None
    except subprocess.TimeoutExpired:
        raise OcrError("OCR took too long on this page") from None
    except (subprocess.CalledProcessError, OSError) as exc:
        raise OcrError(f"OCR failed: {type(exc).__name__}") from None
    words = []
    for row in done.stdout.decode("utf-8", "replace").splitlines()[1:]:
        f = row.split("\t")
        if len(f) != 12 or f[0] != "5" or not f[11].strip():
            continue
        conf = float(f[10])
        words.append(ScanWord(f[11].strip(), int(f[6]), int(f[7]), int(f[8]), int(f[9]), max(conf, 0.0) / 100))
    return words


def layout(words: list[ScanWord]) -> list[ScanLine]:
    """Words back into lines, top to bottom. A wide gap stays a wide gap (two or more spaces) and a word sits
    at the character column its position on the page gives, which is what the table rules read."""
    words = [w for w in words if not set(w.text) <= _BORDER]
    if not words:
        return []
    height = statistics.median(w.height for w in words)
    char = statistics.median(w.width / len(w.text) for w in words) or 1.0
    rows: list[list[ScanWord]] = []
    for w in sorted(words, key=lambda w: w.left):       # left to right: a tilted scan is followed word by word
        mid = w.top + w.height / 2
        best = min(rows, key=lambda r: abs(r[-1].top + r[-1].height / 2 - mid), default=None)
        if best is not None and abs(best[-1].top + best[-1].height / 2 - mid) <= 0.6 * height:
            best.append(w)
        else:
            rows.append([w])
    origin = min(w.left for w in words)
    column = char * 0.7       # a little narrower than a letter, so long cells do not push the next one along
    out = []
    for row in sorted(rows, key=lambda r: statistics.mean(w.top for w in r)):
        text, starts, right = "", [], None
        for w in row:
            if right is not None and w.left - right < 1.7 * char:
                text += " "
            else:
                at = round((w.left - origin) / column)
                text += " " * max(at - len(text), 0 if right is None else 2)
            starts.append(len(text))
            text += w.text
            right = w.left + w.width
        box = (min(w.left for w in row), min(w.top for w in row), max(w.left + w.width for w in row),
               max(w.top + w.height for w in row))
        out.append(ScanLine(text[:MAX_PAGE_CHARS], box, tuple(row), tuple(starts)))
    return out


def token_confidence(line: ScanLine, token: str) -> float:
    """Confidence of the words that make up ``token`` in the line (the worst of them); the line's when not found."""
    at = line.text.find(token)
    if at < 0:
        return line.confidence
    end = at + len(token)
    hit = [w.conf for w, s in zip(line.words, line.starts) if s < end and s + len(w.text) > at]
    return min(hit) if hit else line.confidence


def read_scanned_page(data: bytes, number: int, *, cmd: str = "tesseract", lang: str = "eng",
                      engine: Optional[Callable[[Any], list[ScanWord]]] = None) -> ScanPage:
    if engine is None and not ocr_available(cmd):
        raise OcrUnavailable("the OCR program is not installed")
    image = render_page(data, number)
    words = engine(image) if engine else tesseract_words(image, cmd=cmd, lang=lang)
    lines = tuple(layout(words))
    return ScanPage(page=PdfPage(number, tuple(ln.text for ln in lines)), lines=lines, image=image,
                    dpi=scan_dpi(data, number))


def crop_png(image, box: tuple[int, int, int, int], *, max_bytes: int = MAX_CROP_BYTES) -> bytes:
    """A small grayscale picture of one line and its surroundings, to show next to the value read from it."""
    left, top, right, bottom = box
    pad = max(bottom - top, 12)
    crop = image.crop((max(left - pad, 0), max(top - pad // 2, 0), min(right + pad, image.width),
                       min(bottom + pad // 2, image.height))).convert("L")
    width = min(crop.width, 1100)
    while True:
        small = crop.resize((width, max(1, round(crop.height * width / crop.width))))
        out = io.BytesIO()
        small.save(out, "PNG", optimize=True)
        if out.tell() <= max_bytes or width <= 200:
            return out.getvalue()
        width = int(width * 0.75)


__all__ = ["HANDWRITING_CONFIDENCE", "LOW_CONFIDENCE", "MIN_SCAN_DPI", "TILT_DEGREES", "looks_like_table",
           "scan_dpi", "skew_degrees", "why_no_rows", "MIN_TEXT_CHARS", "OCR_DPI", "OcrError", "OcrUnavailable", "ScanLine", "ScanPage",
           "ScanWord", "crop_png", "layout", "ocr_available", "page_has_text", "page_picture_png",
           "read_scanned_page", "render_page", "scan_pages", "tesseract_words", "token_confidence"]
