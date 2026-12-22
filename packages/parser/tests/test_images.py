"""Brief 323: the one image-cleaning function. Synthetic sample pictures that really carry GPS data."""
import io

import pytest
from parser.core import (ImageRefused, ImageTooLarge, ImageUnreadable, ImageUnsupported, clean_image,
                         has_hidden_data, image_type)

Image = pytest.importorskip("PIL.Image")

GPS_IFD = 0x8825
ORIENTATION = 0x0112


def sample(fmt="JPEG", *, size=(40, 20), gps=True, orientation=None, **save) -> bytes:
    """A sample picture: left half red, right half blue, with GPS position, camera name and orientation."""
    img = Image.new("RGB", size, (200, 0, 0))
    img.paste((0, 0, 200), (size[0] // 2, 0, size[0], size[1]))
    exif = Image.Exif()
    exif[0x0110] = "SAMPLE-CAMERA"
    if orientation:
        exif[ORIENTATION] = orientation
    if gps:
        exif[GPS_IFD] = {1: "N", 2: (51.0, 30.0, 12.0), 3: "W", 4: (0.0, 7.0, 39.0)}
    out = io.BytesIO()
    img.save(out, fmt, exif=exif.tobytes(), **save)
    return out.getvalue()


def gps_of(data: bytes) -> dict:
    with Image.open(io.BytesIO(data)) as img:
        return dict(img.getexif().get_ifd(GPS_IFD))


def with_jpeg_segment(data: bytes, marker: int, payload: bytes) -> bytes:
    return data[:2] + bytes([0xFF, marker]) + (len(payload) + 2).to_bytes(2, "big") + payload + data[2:]


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_gps_and_camera_are_removed(fmt):
    raw = sample(fmt)
    assert gps_of(raw) and has_hidden_data(raw)
    out = clean_image(raw)
    assert image_type(out) == fmt.lower()
    assert not gps_of(out) and b"SAMPLE-CAMERA" not in out and b"Exif" not in out
    assert not has_hidden_data(out)


def test_rotation_is_applied_before_the_tag_is_dropped():
    out = clean_image(sample(orientation=6))  # 6: rotate 90 degrees clockwise to view
    with Image.open(io.BytesIO(out)) as img:
        assert img.size == (20, 40)
        top, bottom = img.getpixel((10, 5)), img.getpixel((10, 35))
    assert top[0] > 150 > top[2] and bottom[2] > 150 > bottom[0]  # red ends up on top, so it is upright


def test_thumbnails_comments_xmp_and_trailing_files_are_removed():
    raw = sample()
    raw = with_jpeg_segment(raw, 0xE0, b"JFXX\x00\x10SECRET-THUMB")
    raw = with_jpeg_segment(raw, 0xE1, b"http://ns.adobe.com/xap/1.0/\x00<x>SECRET-XMP</x>")
    raw = with_jpeg_segment(raw, 0xFE, b"SECRET-COMMENT")
    raw += b"SECRET-TRAILER (a second picture or a video after the end)"
    assert has_hidden_data(raw)
    assert b"SECRET" not in clean_image(raw)


def test_png_text_chunks_and_gif_comments_are_removed():
    from PIL import PngImagePlugin

    info = PngImagePlugin.PngInfo()
    info.add_text("Location", "SECRET-PLACE")
    png = sample("PNG", gps=False, pnginfo=info)
    out = io.BytesIO()
    Image.new("P", (8, 8)).save(out, "GIF", comment=b"SECRET-PLACE")
    for raw in (png, out.getvalue()):
        assert b"SECRET" in raw and has_hidden_data(raw)
        clean = clean_image(raw)
        assert b"SECRET" not in clean and not has_hidden_data(clean)


def test_transparency_and_animation_survive():
    out = io.BytesIO()
    Image.new("RGBA", (8, 8), (0, 0, 0, 0)).save(out, "PNG")
    with Image.open(io.BytesIO(clean_image(out.getvalue()))) as img:
        assert img.getpixel((0, 0))[3] == 0
    gif = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(gif, "GIF", save_all=True, append_images=[Image.new("RGB", (8, 8), "blue")],
                                         duration=100, loop=0, comment=b"SECRET")
    with Image.open(io.BytesIO(clean_image(gif.getvalue()))) as img:
        assert img.n_frames == 2


@pytest.mark.parametrize("brand", [b"heic", b"mif1", b"avif"])
def test_heic_and_avif_are_refused_in_plain_words(brand):
    raw = b"\x00\x00\x00\x18ftyp" + brand + b"\x00" * 64
    with pytest.raises(ImageUnsupported, match="JPEG") as exc:
        clean_image(raw)
    assert exc.value.code == "IMAGE_FORMAT_NOT_SUPPORTED" and isinstance(exc.value, ImageRefused)
    assert has_hidden_data(raw)


def test_tiff_is_refused():
    with pytest.raises(ImageUnsupported):
        clean_image(sample("TIFF", gps=False))


def test_a_broken_picture_is_refused_not_passed_through():
    with pytest.raises(ImageUnreadable):
        clean_image(sample()[:200])


def test_a_huge_picture_is_refused(monkeypatch):
    import parser.core.images as images

    monkeypatch.setattr(images, "MAX_PIXELS", 100)
    with pytest.raises(ImageTooLarge):
        clean_image(sample())


@pytest.mark.parametrize("data", [b"", b"%PDF-1.7 sample", b"PK\x03\x04", b"a,b\n1,2\n",
                                  b"\x00\x00\x00\x18ftypisom" + b"\x00" * 16])
def test_other_files_pass_through_untouched(data):
    assert image_type(data) is None and clean_image(data) is data and not has_hidden_data(data)
