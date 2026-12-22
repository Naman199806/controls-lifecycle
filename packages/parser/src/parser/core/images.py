"""Uploaded pictures carry no hidden data (brief 323).

``clean_image`` is the one function every upload goes through before the bytes are stored or sent anywhere. A picture
is turned the right way up and written again from its pixels, so EXIF, GPS position, XMP, comments, embedded
thumbnails and anything appended after the picture are gone. Only the colour profile and transparency are kept. A file
that is not a picture is returned as it is. A picture that cannot be cleaned (HEIC, AVIF, TIFF, broken) is refused.

``has_hidden_data`` reads the file's structure and says whether there is anything to remove, so the clean-up job can
be run again without re-encoding pictures that are already clean.

Pillow is imported only when a picture is handled: installs that never see one (the collector) do not need it.
"""
from __future__ import annotations

import io
import warnings

from .errors import ImageTooLarge, ImageUnreadable, ImageUnsupported

MAX_PIXELS = 64_000_000          # a 48 MP phone photo fits; also caps the memory one upload can use
QUALITY = 90
_ISO_BRANDS = {b"heic", b"heix", b"heim", b"heis", b"hevc", b"hevx", b"hevm", b"hevs", b"mif1", b"msf1",
               b"avif", b"avis"}
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PNG_KEEP = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"iCCP", b"pHYs", b"sBIT",
             b"bKGD", b"acTL", b"fcTL", b"fdAT"}
_WEBP_KEEP = {b"VP8 ", b"VP8L", b"VP8X", b"ALPH", b"ANIM", b"ANMF", b"ICCP"}
_UNSUPPORTED = {
    "heic": "HEIC and AVIF photos are not accepted because their location data cannot be removed here. "
            "Save or send the photo as JPEG and try again.",
    "tiff": "TIFF and camera raw pictures are not accepted because their location data cannot be removed here. "
            "Save the picture as JPEG or PNG and try again.",
}


def image_type(data: bytes) -> str | None:
    """jpeg | png | webp | gif | heic (also AVIF) | tiff, from the content; None for everything else."""
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:8] == _PNG_SIGNATURE:
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[4:8] == b"ftyp":
        size = int.from_bytes(data[:4], "big")
        brands = {data[8:12]} | {data[i:i + 4] for i in range(16, min(size, len(data), 256), 4)}
        if brands & _ISO_BRANDS:
            return "heic"
    if data[:4] in (b"II*\x00", b"MM\x00*"):
        return "tiff"
    return None


def clean_image(data: bytes) -> bytes:
    """``data`` without hidden data, upright. Anything that is not a picture comes back unchanged.

    Raises ``ImageUnsupported``, ``ImageUnreadable`` or ``ImageTooLarge`` (all ``ImageRefused``)."""
    kind = image_type(data)
    if kind is None:
        return data
    if kind in _UNSUPPORTED:
        raise ImageUnsupported(_UNSUPPORTED[kind])

    from PIL import Image

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as img:
                frames = getattr(img, "n_frames", 1) if kind != "jpeg" else 1   # an MPO's extra pictures are dropped
                if img.width * img.height * frames > MAX_PIXELS:
                    raise ImageTooLarge("That picture is too large. Send a smaller one.")
                return _rewrite(img, kind, frames, data)
    except (ImageTooLarge, MemoryError):
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ImageTooLarge("That picture is too large. Send a smaller one.") from None
    except Exception:
        raise ImageUnreadable("That picture cannot be read. Take or export it again and retry.") from None


def _bare(frame):
    """A copy of one frame holding only what is needed to draw it."""
    keep = {k: v for k, v in frame.info.items() if k in ("transparency", "icc_profile", "duration", "loop")}
    out = frame.copy()
    out.info = keep
    return out


def _rewrite(img, kind: str, frames: int, data: bytes) -> bytes:
    from PIL import ImageOps

    out = io.BytesIO()
    opts: dict = {}
    if img.info.get("icc_profile"):
        opts["icc_profile"] = img.info["icc_profile"]
    if frames > 1:
        shots = []
        for i in range(frames):
            img.seek(i)
            img.load()
            shots.append(_bare(img))
        first, rest = shots[0], shots[1:]
        opts.update(save_all=True, append_images=rest, duration=[s.info.get("duration", 100) for s in shots])
        if "loop" in first.info:
            opts["loop"] = first.info["loop"]
    else:
        img.load()
        first = _bare(ImageOps.exif_transpose(img))
    if kind == "jpeg":
        if first.mode not in ("L", "RGB", "CMYK"):
            first = first.convert("RGB")
        first.save(out, "JPEG", quality=QUALITY, **opts)
    elif kind == "webp":
        first.save(out, "WEBP", quality=QUALITY, lossless=b"VP8L" in data[:64], **opts)
    else:
        first.save(out, kind.upper(), **opts)
    return out.getvalue()


def has_hidden_data(data: bytes) -> bool:
    """True when the picture holds anything besides what is needed to draw it (or cannot be shown to be clean)."""
    kind = image_type(data)
    if kind is None:
        return False
    try:
        if kind == "jpeg":
            return _jpeg_extra(data)
        if kind == "png":
            return _png_extra(data)
        if kind == "webp":
            return _webp_extra(data)
        if kind == "gif":
            return _gif_extra(data)
    except (IndexError, ValueError):
        return True
    return True                                             # HEIC, AVIF, TIFF


def _jpeg_extra(d: bytes) -> bool:
    i = 2
    while True:
        if d[i] != 0xFF:
            return True
        while d[i + 1] == 0xFF:                             # fill bytes
            i += 1
        marker = d[i + 1]
        if marker == 0xD9:
            return i + 2 != len(d)
        size = int.from_bytes(d[i + 2:i + 4], "big")
        body = d[i + 4:i + 2 + size]
        if size < 2 or len(body) != size - 2:
            return True
        if marker == 0xFE:
            return True
        if 0xE0 <= marker <= 0xEF and not (
                (marker == 0xE0 and body[:5] == b"JFIF\x00" and body[12:14] == b"\x00\x00")   # no thumbnail
                or (marker == 0xE2 and body[:12] == b"ICC_PROFILE\x00")
                or (marker == 0xEE and body[:5] == b"Adobe")):
            return True
        i += 2 + size
        if marker == 0xDA:                                  # skip the compressed pixels to the next marker
            while True:
                i = d.index(b"\xff", i)
                if d[i + 1] != 0x00 and not 0xD0 <= d[i + 1] <= 0xD7 and d[i + 1] != 0xFF:
                    break
                i += 1


def _png_extra(d: bytes) -> bool:
    i = 8
    while i + 12 <= len(d):
        size, kind = int.from_bytes(d[i:i + 4], "big"), d[i + 4:i + 8]
        if kind not in _PNG_KEEP:
            return True
        i += 12 + size
        if kind == b"IEND":
            return i != len(d)
    return True


def _webp_extra(d: bytes) -> bool:
    end = 8 + int.from_bytes(d[4:8], "little")
    if end != len(d):
        return True
    i = 12
    while i + 8 <= end:
        kind, size = d[i:i + 4], int.from_bytes(d[i + 4:i + 8], "little")
        if kind not in _WEBP_KEEP:
            return True
        i += 8 + size + (size & 1)
    return i != end


def _gif_extra(d: bytes) -> bool:
    def table(flags: int) -> int:
        return 3 * (2 << (flags & 7)) if flags & 0x80 else 0

    def skip_blocks(i: int) -> int:
        while d[i]:
            i += 1 + d[i]
        return i + 1

    i = 13 + table(d[10])
    while True:
        tag = d[i]
        if tag == 0x3B:
            return i + 1 != len(d)
        if tag == 0x2C:
            i = skip_blocks(i + 11 + table(d[i + 9]))       # descriptor, local colours, LZW minimum code size
        elif tag == 0x21:
            label = d[i + 1]
            app = d[i + 3:i + 14] if label == 0xFF else b""
            if label != 0xF9 and app not in (b"NETSCAPE2.0", b"ANIMEXTS1.0"):
                return True
            i = skip_blocks(i + 2)
        else:
            return True


__all__ = ["MAX_PIXELS", "clean_image", "has_hidden_data", "image_type"]
