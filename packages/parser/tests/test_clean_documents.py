"""Brief 332: location and author data in pictures inside PDF, Word, Excel and PowerPoint files are removed, and the
file still opens the same. The Office files in fixtures/office_332 were written by python-docx, openpyxl and
python-pptx around a synthetic photo with a GPS position, an author, a comment and a quarter-turn orientation."""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from parser.core import clean_document, clean_upload

FIXTURES = Path(__file__).parent / "fixtures" / "office_332"
OFFICE = ["sample.docx", "sample.xlsx", "sample.pptx"]
HIDDEN = (b"Sample Author 332", b"Sample comment 332")


def read(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def gps(image_bytes: bytes) -> dict:
    return dict(Image.open(io.BytesIO(image_bytes)).getexif().get_ifd(0x8825))


def pixels(image_bytes: bytes) -> bytes:
    return Image.open(io.BytesIO(image_bytes)).convert("RGB").tobytes()


def members(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert z.testzip() is None
        return {n: z.read(n) for n in z.namelist()}


@pytest.mark.parametrize("name", OFFICE)
def test_pictures_inside_office_files_lose_their_hidden_data(name):
    before = members(read(name))
    media = [n for n in before if before[n][:3] == b"\xff\xd8\xff" or before[n][:4] == b"\x89PNG"]
    assert any(gps(before[n]) for n in media if not n.endswith(".png"))        # the fixture really carries GPS
    after = members(clean_document(read(name)))
    assert list(after) == list(before)
    for n in before:
        if n not in media:
            assert after[n] == before[n], n                                    # not one byte of the document
            continue
        assert not any(h in after[n] for h in HIDDEN) and not gps(after[n])
        assert pixels(after[n]) == pixels(before[n])                           # the same picture, not re-compressed
        assert Image.open(io.BytesIO(after[n])).getexif().get(0x0112) == Image.open(io.BytesIO(before[n])).getexif().get(0x0112)


def test_a_clean_file_comes_back_as_it_was():
    for name in OFFICE:
        once = clean_document(read(name))
        assert clean_document(once) is once


def test_a_signed_office_file_is_left_alone():
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(read("sample.docx"))) as src, zipfile.ZipFile(out, "w") as z:
        for n in src.namelist():
            z.writestr(n, src.read(n))
        z.writestr("_xmlsignatures/sig1.xml", "<Signature/>")
    assert clean_document(out.getvalue()) == out.getvalue()


def pdf_with_photo() -> bytes:
    from reportlab import rl_config
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    old, rl_config.useA85 = rl_config.useA85, 0          # the photo's own bytes in the file, as scanners write them
    try:
        buf = io.BytesIO()
        c = canvas.Canvas(buf, invariant=1)
        c.drawString(72, 720, "Sample page with a photo")
        c.drawImage(ImageReader(io.BytesIO(read("photo.jpg"))), 72, 500, 128, 96)
        c.save()
    finally:
        rl_config.useA85 = old
    return buf.getvalue()


def test_a_photo_inside_a_pdf_loses_its_hidden_data_and_the_pdf_opens_the_same():
    import pypdfium2 as pdfium
    from pypdf import PdfReader

    def look(data):
        doc = pdfium.PdfDocument(data)
        drawn = doc[0].render(scale=1.5).to_pil().tobytes()
        doc.close()
        reader = PdfReader(io.BytesIO(data), strict=True)
        return drawn, reader.pages[0].extract_text(), reader.pages[0]["/Resources"]["/XObject"]

    before = pdf_with_photo()
    assert b"Sample Author 332" in before
    after = clean_document(before)
    assert len(after) == len(before)                     # every offset in the file still points where it did
    assert not any(h in after for h in HIDDEN)
    stream = next(iter(look(after)[2].values())).get_object()._data
    assert stream[:3] == b"\xff\xd8\xff" and not gps(stream)
    assert look(after)[:2] == look(before)[:2]
    assert clean_document(after) is after


def test_a_signed_pdf_is_left_alone():
    signed = pdf_with_photo() + b"\n% /Type /Sig /ByteRange [0 1 2 3]\n"
    assert clean_document(signed) == signed


@pytest.mark.parametrize("data", [b"%PDF-1.7\nstream\n\xff\xd8\xff\xe1\x00", b"PK\x03\x04not a zip", b"<L5X/>", b""])
def test_what_cannot_be_understood_is_not_touched(data):
    assert clean_document(data) == data


def test_clean_upload_does_pictures_and_documents():
    assert not gps(clean_upload(read("photo.jpg")))
    assert b"Sample Author 332" not in b"".join(members(clean_upload(read("sample.xlsx"))).values())
