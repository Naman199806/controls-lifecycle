"""Pictures inside PDF, Word, Excel and PowerPoint files carry no hidden data (brief 332).

Unlike an uploaded photo (``parser.core.images``), a picture inside a document is not drawn again: only the records
beside the pixels are removed, so the document looks exactly as it did.

* Office files (.docx .xlsx .pptx): every JPEG and PNG in the package loses EXIF (location, author, camera), XMP,
  comments and text records. A JPEG's orientation is kept, because it changes how the picture is shown. Nothing else
  in the package changes.
* PDF: a JPEG stored as it is (the usual case for scans and inserted photos) has those records blanked in place,
  so every offset in the file stays where it was. PDF viewers do not use a JPEG's orientation.

Left as they are, and said so on the security page: signed files (a change breaks the signature), password-protected
or encrypted PDFs, pictures a PDF has compressed a second time or in another format, GIF, TIFF, EMF and WMF pictures,
files embedded inside files, the old .doc .xls .ppt formats, and the document's own properties (its author, not a
picture's). Anything that cannot be read is returned untouched.
"""
from __future__ import annotations

import io
import re
import struct
import zipfile
import zlib

from .images import clean_image

MAX_UNPACKED = 200 * 1024 * 1024
MAX_MEMBERS = 5000
_JPEG_IN_PDF = re.compile(rb"stream\r?\n(?=\xff\xd8\xff)")
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PNG_DROP = {b"eXIf", b"tEXt", b"iTXt", b"zTXt", b"tIME"}


def _keep(marker: int, body: bytes) -> bool:
    """True for a JPEG segment needed to draw the picture."""
    if marker == 0xFE:                                  # comment
        return False
    if not 0xE0 <= marker <= 0xEF:
        return True
    return ((marker == 0xE0 and body[:5] == b"JFIF\x00" and body[12:14] == b"\x00\x00")
            or (marker == 0xE2 and body[:12] == b"ICC_PROFILE\x00")
            or (marker == 0xEE and body[:5] == b"Adobe"))


def _segments(d: bytes, start: int):
    """(marker, at, end) of each segment of the JPEG that starts at ``start``; ``end`` of the last is the picture's."""
    i = start + 2
    while True:
        if d[i] != 0xFF:
            raise ValueError("not a segment")
        while d[i + 1] == 0xFF:
            i += 1
        marker = d[i + 1]
        if marker == 0xD9:
            yield marker, i, i + 2
            return
        size = int.from_bytes(d[i + 2:i + 4], "big")
        if size < 2 or i + 2 + size > len(d):
            raise ValueError("cut short")
        yield marker, i, i + 2 + size
        i += 2 + size
        if marker == 0xDA:                              # past the compressed pixels to the next marker
            while True:
                i = d.index(b"\xff", i)
                if d[i + 1] != 0x00 and not 0xD0 <= d[i + 1] <= 0xD7 and d[i + 1] != 0xFF:
                    break
                i += 1


def _orientation(body: bytes) -> int:
    """The EXIF orientation in an APP1 body, 1 when there is none."""
    if body[:6] != b"Exif\x00\x00":
        return 1
    tiff = body[6:]
    order = {b"II": "<", b"MM": ">"}.get(tiff[:2])
    if order is None:
        return 1
    try:
        first = struct.unpack_from(order + "I", tiff, 4)[0]
        for n in range(struct.unpack_from(order + "H", tiff, first)[0]):
            tag, _, _, value = struct.unpack_from(order + "HHIH", tiff, first + 2 + 12 * n)
            if tag == 0x0112:
                return value if 1 <= value <= 8 else 1
    except struct.error:
        return 1
    return 1


def _orientation_segment(value: int) -> bytes:
    body = b"Exif\x00\x00MM\x00*" + struct.pack(">IHHHIHHI", 8, 1, 0x0112, 3, 1, value, 0, 0)
    return b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body


def _strip_jpeg(d: bytes) -> bytes:
    found = list(_segments(d, 0))
    out, turn = bytearray(b"\xff\xd8"), 1
    for n, (marker, at, end) in enumerate(found):
        body = d[at + 4:end]
        if marker == 0xE1 and turn == 1:
            turn = _orientation(body)
        if marker == 0xD9:
            out += b"\xff\xd9"                          # and nothing a camera appended after it
        elif _keep(marker, body):
            out += d[at:found[n + 1][1]]                  # a scan header takes its pixels with it
    if turn != 1:
        at = 2
        if out[2:4] == b"\xff\xe0":                        # after the JFIF header, which must come first
            at = 4 + int.from_bytes(out[4:6], "big")
        out[at:at] = _orientation_segment(turn)
    return bytes(out)


def _strip_png(d: bytes) -> bytes:
    out, i = bytearray(d[:8]), 8
    while i + 12 <= len(d):
        size, kind = int.from_bytes(d[i:i + 4], "big"), d[i + 4:i + 8]
        chunk = d[i:i + 12 + size]
        if len(chunk) != 12 + size or zlib.crc32(chunk[4:-4]) != int.from_bytes(chunk[-4:], "big"):
            raise ValueError("broken PNG")
        if kind not in _PNG_DROP:
            out += chunk
        i += 12 + size
        if kind == b"IEND":
            return bytes(out)
    raise ValueError("PNG has no end")


def _strip_picture(data: bytes) -> bytes:
    try:
        if data[:3] == b"\xff\xd8\xff":
            return _strip_jpeg(data)
        if data[:8] == _PNG_SIGNATURE:
            return _strip_png(data)
    except (ValueError, IndexError):
        return data
    return data


def _blank_jpeg(buf: bytearray, start: int) -> None:
    """Zero the hidden records of the JPEG at ``start`` without moving a byte."""
    for marker, at, end in list(_segments(buf, start)):
        body = bytes(buf[at + 4:end])
        if marker == 0xD9 or _keep(marker, body):
            continue
        if marker == 0xE0 and body[:5] == b"JFIF\x00":
            buf[at + 16:end] = bytes(end - at - 16)     # a thumbnail: its size and its pixels
        else:
            buf[at + 4:end] = bytes(end - at - 4)


def _clean_pdf(data: bytes) -> bytes:
    if b"/ByteRange" in data or b"/Encrypt" in data:
        return data
    buf = None
    for match in _JPEG_IN_PDF.finditer(data):
        start = match.end()
        stop = data.find(b"endstream", start)
        while 0 <= start < stop:                        # a phone photo may hold a second picture after the first
            if buf is None:
                buf = bytearray(data)
            try:
                _blank_jpeg(buf, start)
                after = [end for marker, _, end in _segments(data, start) if marker == 0xD9][0]
            except (ValueError, IndexError):
                break
            start = data.find(b"\xff\xd8\xff", after, stop)
            if start < 0 and data[after:stop].strip():
                buf[after:stop] = b" " * (stop - after)     # anything else a camera appended
    if buf is None or buf == data:
        return data
    return bytes(buf)


def _clean_office(data: bytes) -> bytes:
    with zipfile.ZipFile(io.BytesIO(data)) as src:
        infos = src.infolist()
        names = [i.filename for i in infos]
        if ("[Content_Types].xml" not in names or any(n.startswith("_xmlsignatures/") for n in names)
                or len(infos) > MAX_MEMBERS or sum(i.file_size for i in infos) > MAX_UNPACKED
                or any(i.flag_bits & 1 for i in infos)):
            return data
        changed: dict[str, bytes] = {}
        for info in infos:
            with src.open(info) as member:
                head = member.read(8)
            if head[:3] == b"\xff\xd8\xff" or head == _PNG_SIGNATURE:
                picture = src.read(info)
                clean = _strip_picture(picture)
                if clean != picture:
                    changed[info.filename] = clean
        if not changed:
            return data
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as dst:
            for info in infos:
                dst.writestr(info, changed.get(info.filename) or src.read(info))
    return out.getvalue()


def clean_document(data: bytes) -> bytes:
    """``data`` with the hidden data of the pictures inside it removed. Anything else comes back unchanged (the
    same object), and so does a document this cannot safely change."""
    try:
        if data[:1024].lstrip(b"\x00\t\r\n\f ").startswith(b"%PDF-"):
            return _clean_pdf(data)
        if data[:4] == b"PK\x03\x04":
            return _clean_office(data)
    except (zipfile.BadZipFile, ValueError, KeyError, IndexError, OSError, NotImplementedError, RuntimeError,
            zlib.error):
        return data
    return data


def clean_upload(data: bytes) -> bytes:
    """What every uploaded file goes through before it is stored: pictures are written again from their pixels
    (``clean_image``, which raises ``ImageRefused``), pictures inside documents lose their hidden records."""
    return clean_document(clean_image(data))


__all__ = ["clean_document", "clean_upload"]
