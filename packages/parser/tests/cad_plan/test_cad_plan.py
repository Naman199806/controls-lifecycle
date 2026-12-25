"""CAD floor-plan import (brief 308). Every drawing here is synthetic, built in memory with ezdxf."""
from __future__ import annotations

import io
import struct
import zlib

import pytest

ezdxf = pytest.importorskip("ezdxf")

from parser.cad_plan import (CadPlanError, CadPlanTooLarge, SAMPLE_MACHINES, calibrate, preview_plan, read_dxf,  # noqa: E402
                             to_draft, write_sample_floor_plan)
from parser.cad_plan import reader  # noqa: E402

MACHINES = [(f"m{i}", n) for i, n in enumerate(SAMPLE_MACHINES)]


def dxf_bytes(build, insunits: int | None = 4) -> bytes:
    doc = ezdxf.new("R2010")
    if insunits is not None:
        doc.header["$INSUNITS"] = insunits
    build(doc, doc.modelspace())
    out = io.StringIO()
    doc.write(out)
    return out.getvalue().encode("utf-8")


def box(msp, x, y, w, h, layer):
    msp.add_lwpolyline([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], close=True, dxfattribs={"layer": layer})


def span(item):
    xs, ys = [p[0] for p in item["footprint_mm"]], [p[1] for p in item["footprint_mm"]]
    return round(max(xs) - min(xs)), round(max(ys) - min(ys))


@pytest.mark.parametrize("insunits,scale,name", [(4, 1.0, "mm"), (1, 25.4, "in"), (6, 1000.0, "m")])
def test_footprints_are_in_mm_whatever_the_drawing_units(insunits, scale, name):
    def build(doc, msp):
        box(msp, 0, 0, 2000 / scale, 1000 / scale, "MACHINES")
        msp.add_text("Filler", height=100 / scale, dxfattribs={"layer": "TEXT"}).set_placement((500 / scale, 500 / scale))

    out = preview_plan(dxf_bytes(build, insunits), "plan.dxf", MACHINES)
    assert out["units"]["name"] == name and out["units"]["source"] == "drawing"
    [item] = out["items"]
    assert span(item) == (2000, 1000)
    assert (item["machine_name"], item["match"], item["score"]) == ("Filler", "exact", 1.0)


def test_unknown_units_must_be_chosen():
    data = dxf_bytes(lambda d, m: box(m, 0, 0, 100, 50, "MACHINES"), insunits=0)
    out = preview_plan(data, "p.dxf", MACHINES)
    assert out["needs"] == ["units"] and out["units"]["source"] == "assumed"
    chosen = preview_plan(data, "p.dxf", MACHINES, units="in")
    assert chosen["needs"] == [] and span(chosen["items"][0]) == (2540, 1270)


def test_missing_machine_layers_still_proposes_blocks_and_says_so():
    def build(doc, msp):
        blk = doc.blocks.new("CAPPER")
        box(blk, 0, 0, 1000, 1000, "0")
        msp.add_blockref("CAPPER", (100, 100), dxfattribs={"layer": "STUFF", "rotation": 90})
        box(msp, 5000, 0, 1000, 1000, "STUFF")

    out = preview_plan(dxf_bytes(build), "p.dxf", MACHINES)
    [item] = out["items"]                                        # the loose box is not on a machine layer
    assert (item["block"], item["machine_name"], item["match"]) == ("CAPPER", "Capper", "normalised")
    assert item["rotation_deg"] == 270                           # CCW in the drawing, clockwise with y down
    assert any("machine layer" in w for w in out["warnings"])
    renamed = preview_plan(dxf_bytes(build), "p.dxf", MACHINES, machine_layers=["stuff"])
    assert len(renamed["items"]) == 2


def test_fuzzy_match_has_a_score_and_never_crosses_numbers():
    def build(doc, msp):
        box(msp, 0, 0, 1000, 1000, "EQUIP")
        msp.add_mtext("Labeller", dxfattribs={"layer": "TEXT", "insert": (500, 500)})
        box(msp, 9000, 0, 1000, 1000, "EQUIP")
        msp.add_text("Press 2", dxfattribs={"layer": "TEXT"}).set_placement((9500, 500))

    out = preview_plan(dxf_bytes(build), "p.dxf", [("a", "Labeler"), ("b", "Press 1")])
    by = {i["name"]: i for i in out["items"]}
    assert by["Labeller"]["match"] == "fuzzy" and 0.7 < by["Labeller"]["score"] < 0.95
    assert by["Press 2"]["machine_id"] is None
    assert out["machines_unmatched"] == ["Press 1"]


def test_open_conveyor_becomes_a_footprint_with_its_path():
    def build(doc, msp):
        msp.add_lwpolyline([(0, 0), (3000, 0), (3000, 2000)], dxfattribs={"layer": "CONVEYORS"})

    [c] = preview_plan(dxf_bytes(build), "p.dxf", [])["items"]
    assert c["kind"] == "conveyor" and len(c["path_mm"]) == 3 and span(c) == (3250, 2250)


def test_background_has_walls_and_escapes_text():
    def build(doc, msp):
        msp.add_line((0, 0), (10000, 0), dxfattribs={"layer": "WALLS"})
        msp.add_line((0, 0), (0, 5000), dxfattribs={"layer": "WALLS"})
        msp.add_text("<script>alert(1)</script>", dxfattribs={"layer": "NOTES"}).set_placement((100, 4000))
        msp.add_circle((5000, 2500), 200, dxfattribs={"layer": "COLUMNS"})

    out = preview_plan(dxf_bytes(build), "p.dxf", [])
    svg = out["background_svg"]
    assert svg.startswith("<svg ") and 'viewBox="0 0 10000 5000"' in svg and "class=\"wall\"" in svg
    assert "<script" not in svg and "&lt;script&gt;" in svg
    assert (out["width_mm"], out["height_mm"], out["items"]) == (10000, 5000, [])


def test_refuses_what_it_should(monkeypatch):
    with pytest.raises(CadPlanError) as dwg:
        read_dxf(b"AC1032" + b"\x00" * 100)
    assert dwg.value.code == "PARSER_CAD_DWG" and "DXF" in dwg.value.message
    with pytest.raises(CadPlanError):
        read_dxf(b"this is not a drawing\nat all\n")
    with pytest.raises(CadPlanError):
        read_dxf(b"AutoCAD Binary DXF\r\n\x1a\x00rest")
    data = dxf_bytes(lambda d, m: [m.add_line((0, i), (1, i)) for i in range(50)])
    monkeypatch.setattr(reader, "MAX_ENTITIES", 40)
    with pytest.raises(CadPlanTooLarge):
        read_dxf(data)
    monkeypatch.setattr(reader, "MAX_BYTES", 100)
    with pytest.raises(CadPlanTooLarge):
        read_dxf(data)


def test_a_block_bomb_stays_bounded():
    def build(doc, msp):
        leaf = doc.blocks.new("B0")
        leaf.add_line((0, 0), (10, 10))
        for level in range(1, 8):                                # 20**7 = 1.28 billion lines if expanded
            blk = doc.blocks.new(f"B{level}")
            for i in range(20):
                blk.add_blockref(f"B{level - 1}", (i * 10, 0))
        msp.add_blockref("B7", (0, 0), dxfattribs={"layer": "WALLS"})
        msp.add_blockref("B7", (0, 0), dxfattribs={"layer": "MACHINES"})

    out = preview_plan(dxf_bytes(build), "p.dxf", [])
    assert len(out["background_svg"]) <= 4_000_000 and len(out["items"]) == 1
    assert any("too much detail" in w for w in out["warnings"])


def test_external_references_are_not_followed(tmp_path):
    def build(doc, msp):
        doc.add_xref_def(str(tmp_path / "secret.dxf"), "XR")
        msp.add_blockref("XR", (0, 0), dxfattribs={"layer": "MACHINES"})
        box(msp, 0, 0, 500, 500, "MACHINES")

    out = preview_plan(dxf_bytes(build), "p.dxf", [])
    assert len(out["items"]) == 1 and any("external reference" in w for w in out["warnings"])


def test_sample_plan_has_five_machines_proposed_and_matched(tmp_path):
    truth = write_sample_floor_plan(tmp_path)
    out = preview_plan((tmp_path / "L3_floor_plan.dxf").read_bytes(), "L3_floor_plan.dxf", MACHINES)
    machines = [i for i in out["items"] if i["kind"] == "machine"]
    assert sorted(i["machine_name"] for i in machines) == sorted(truth["machines"]) == sorted(SAMPLE_MACHINES)
    assert all(i["match"] == "exact" and i["suggested"] for i in machines)
    assert sum(i["kind"] == "conveyor" for i in out["items"]) == truth["conveyors"]
    assert "SAMPLE" in out["background_svg"] and out["units"]["name"] == "mm"


def test_an_outline_with_too_many_corners_becomes_its_box():
    def build(doc, msp):
        msp.add_lwpolyline([(i * 10, (i % 2) * 5) for i in range(80)] + [(790, 900), (0, 900)], close=True,
                           dxfattribs={"layer": "MACHINES"})

    out = preview_plan(dxf_bytes(build), "p.dxf", [])
    assert len(out["items"][0]["footprint_mm"]) == 4 and any("bounding box" in w for w in out["warnings"])


def png(width, height) -> bytes:
    def chunk(tag, body):
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body))

    head = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IEND", b"")


def test_an_image_is_a_background_with_two_point_calibration():
    first = preview_plan(png(800, 600), "scan.png", MACHINES)
    assert first["source"] == "image" and first["needs"] == ["calibration"] and first["items"] == []
    done = preview_plan(png(800, 600), "scan.png", MACHINES, calibration=((100, 100), (500, 100), 8000))
    assert (done["mm_per_unit"], done["width_mm"], done["height_mm"], done["needs"]) == (20, 16000, 12000, [])
    jpg = b"\xff\xd8\xff\xc0\x00\x11\x08" + struct.pack(">HH", 30, 40) + b"\x03" + b"\x00" * 9 + b"\xff\xd9"
    assert preview_plan(jpg, "a.jpg", [])["size_units"] == [40, 30]
    with pytest.raises(CadPlanError):
        calibrate((1, 1), (2, 2), 1000)                          # points too close
    with pytest.raises(CadPlanError):
        calibrate((0, 0), (100, 0), -5)
    with pytest.raises(CadPlanError):
        preview_plan(b"MZ...", "plan.exe", [])


def test_a_pdf_page_is_a_background():
    from pypdf import PdfWriter

    w = PdfWriter()
    w.add_blank_page(width=600, height=400)
    buf = io.BytesIO()
    w.write(buf)
    out = preview_plan(buf.getvalue(), "plan.pdf", [], calibration=((0, 0), (600, 0), 30000))
    assert (out["source"], out["width_mm"], out["height_mm"]) == ("pdf", 30000, 20000)


def test_draft_holds_only_what_a_person_confirmed():
    footprint = [[0, 0], [100, 0], [100, 100], [0, 100]]
    draft = to_draft(1000, 800, [{"kind": "machine", "machine_id": "m1", "label": "Filler", "footprint_mm": footprint},
                                 {"kind": "machine", "machine_id": None, "label": "Spare", "footprint_mm": footprint}])
    assert draft.units == "mm" and [i.kind for i in draft.items] == ["machine", "zone"]
    assert draft.items[1].z == 1 and set(draft.to_dict()) == {"units", "width_mm", "depth_mm", "items"}
    assert set(draft.to_dict()["items"][0]) == {"id", "kind", "machine_id", "label", "footprint", "height_mm", "rotation_deg", "z", "part"}
    for bad in ([{"kind": "machine", "machine_id": "m1", "footprint_mm": footprint}] * 2,
                [{"kind": "zone", "footprint_mm": footprint[:2]}],
                [{"kind": "zone", "footprint_mm": [[0, 0], [2000, 0], [0, 5]]}],
                [{"kind": "tank", "footprint_mm": footprint}]):
        with pytest.raises(CadPlanError):
            to_draft(1000, 800, bad)


def test_the_drawing_behind_says_which_lines_are_walls_columns_doors_aisles_and_guards():
    layers = ("A-WALL", "S-COLUMN", "A-DOOR", "AISLES", "SAFETY-FENCE", "MACHINE-GUARD", "NOTES")

    def build(doc, msp):
        for i, layer in enumerate(layers):
            msp.add_line((0, i * 1000), (4000, i * 1000), dxfattribs={"layer": layer})

    svg = preview_plan(dxf_bytes(build), "p.dxf", [], machine_layers=["EQUIP"])["background_svg"]
    classes = [part.split('class="')[1].split('"')[0] for part in svg.split("<path ")[1:] if 'class="' in part]
    assert sorted(classes) == ["aisle", "column", "door", "guard", "guard", "wall"]
    assert svg.count("<path ") == len(layers)


def test_a_wall_or_area_that_says_what_it_is_keeps_it_as_its_part():
    """Brief 352: floor parts end to end, from a confirmed floor plan."""
    box = [[0, 0], [500, 0], [500, 500], [0, 500]]
    draft = to_draft(5000, 5000, [{"kind": "wall", "label": "Column B4", "footprint_mm": box},
                                  {"kind": "item", "label": "Safety fence", "footprint_mm": box},
                                  {"kind": "item", "label": "Filling area", "footprint_mm": box}])
    assert [i.part for i in draft.items] == ["column", "guard", None]
