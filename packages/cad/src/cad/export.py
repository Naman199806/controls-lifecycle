"""Build a template's solid and export it: STEP and STL for the shop, GLB for the 3D preview, and a one-page
PDF drawing (three projected views, key dimensions, material, process, quantity, fixed notes).

Needs the ``build`` extra (build123d, reportlab). Exports go through a private temp folder that is removed
afterwards; only bytes come back.
"""
from __future__ import annotations

import hashlib
import io
import tempfile
import warnings
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional

from cad.core.materials import MATERIALS, PROCESSES
from cad.errors import CadBuildFailed, CadBuildUnavailable
from cad.templates import Template
from cad.templates.base import bd

MAX_EDGE_POINTS = 48
FILE_KINDS = ("step", "stl", "glb", "pdf")
MEDIA_TYPES = {"step": "application/step", "stl": "model/stl", "glb": "model/gltf-binary", "pdf": "application/pdf"}


@dataclass(frozen=True)
class BuildOutputs:
    files: dict[str, bytes]
    volume_mm3: float
    bbox_mm: tuple[float, float, float]
    sha256: dict[str, str] = field(default_factory=dict)


def _solid(template: Template, params: Mapping[str, Any]):
    try:
        part = template.build(params)
    except CadBuildUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001 - kernel errors carry no customer data; keep the class only
        raise CadBuildFailed(f"The geometry could not be built ({type(exc).__name__})",
                             details={"template": template.key}) from None
    valid = getattr(part, "is_valid", True)
    valid = valid() if callable(valid) else valid
    if part is None or not valid or part.volume <= 0:
        raise CadBuildFailed("The geometry kernel returned an empty or invalid solid",
                             details={"template": template.key})
    return part


def build_outputs(template: Template, params: Mapping[str, Any], *, title: str = "",
                  part_id: Optional[str] = None, now: Optional[datetime] = None) -> BuildOutputs:
    """STEP, STL, GLB and PDF bytes for validated parameters."""
    b = bd()
    part = _solid(template, params)
    files: dict[str, bytes] = {}
    with tempfile.TemporaryDirectory(prefix="cad-") as tmp:
        d = Path(tmp)
        try:
            b.export_step(part, str(d / "part.step"))
            b.export_stl(part, str(d / "part.stl"), tolerance=0.02, angular_tolerance=0.2)
            # glTF is Y-up and in metres by convention: the kernel exports mm as-is, the viewer scales.
            b.export_gltf(part, str(d / "part.glb"), binary=True, linear_deflection=0.05, angular_deflection=0.3)
        except Exception as exc:  # noqa: BLE001
            raise CadBuildFailed(f"Export failed ({type(exc).__name__})", details={"template": template.key}) from None
        for kind in ("step", "stl", "glb"):
            files[kind] = (d / f"part.{kind}").read_bytes()
    bb = part.bounding_box()
    size = (round(bb.size.X, 2), round(bb.size.Y, 2), round(bb.size.Z, 2))
    files["pdf"] = drawing_pdf(template, params, part, title=title, part_id=part_id, size=size, now=now)
    return BuildOutputs(files=files, volume_mm3=round(part.volume, 1), bbox_mm=size,
                        sha256={k: hashlib.sha256(v).hexdigest() for k, v in files.items()})


# ---- drawing ------------------------------------------------------------------------------------

VIEWS = (("Front", (0, -1000, 0), (0, 0, 1)), ("Top", (0, 0, 1000), (0, 1, 0)), ("Right", (1000, 0, 0), (0, 0, 1)))


def _polylines(part, origin, up) -> tuple[list[list[tuple[float, float]]], list[list[tuple[float, float]]]]:
    with warnings.catch_warnings():       # renamed in newer build123d; same hidden-line projection
        warnings.simplefilter("ignore", DeprecationWarning)
        visible, hidden = part.project_to_viewport(origin, up)

    def pts(edges):
        out = []
        for e in edges:
            n = 2 if e.geom_type.name == "LINE" else MAX_EDGE_POINTS
            out.append([(v.X, v.Y) for v in (e.position_at(i / (n - 1)) for i in range(n))])
        return out

    return pts(visible), pts(hidden)


def drawing_pdf(template: Template, params: Mapping[str, Any], part, *, title: str, part_id: Optional[str],
                size: tuple[float, float, float], now: Optional[datetime] = None) -> bytes:
    try:
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.pdfgen import canvas
    except ImportError:  # pragma: no cover
        raise CadBuildUnavailable("reportlab is not installed: install the worker's cad extra") from None
    W, H = landscape(A4)
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(W, H), invariant=1, pageCompression=0)
    c.setTitle(title or template.label)
    c.setAuthor("Controls Lifecycle (draft drawing)")
    m = 28
    c.setLineWidth(1.2)
    c.rect(m, m, W - 2 * m, H - 2 * m)

    # views: three boxes across the top two thirds
    box_w, box_h = (W - 2 * m - 40) / 3, H * 0.52
    y0 = H - m - 30 - box_h
    projected = []
    for name, origin, up in VIEWS:
        try:
            projected.append((name, *_polylines(part, origin, up)))
        except Exception:  # noqa: BLE001 - a view that cannot be projected is left out, the rest still prints
            projected.append((name, [], []))
    spans = []
    for _, vis, hid in projected:
        xs = [x for line in vis + hid for x, _ in line] or [0]
        ys = [y for line in vis + hid for _, y in line] or [0]
        spans.append(max(max(xs) - min(xs), 1.0) / box_w)
        spans.append(max(max(ys) - min(ys), 1.0) / box_h)
    scale = 0.85 / max(spans)                     # one scale for all three views
    for i, (name, vis, hid) in enumerate(projected):
        bx = m + 10 + i * (box_w + 10)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(bx, y0 + box_h + 6, f"{name} view")
        xs = [x for line in vis + hid for x, _ in line] or [0]
        ys = [y for line in vis + hid for _, y in line] or [0]
        cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        ox, oy = bx + box_w / 2, y0 + box_h / 2

        def tr(x, y):
            return ox + (x - cx) * scale, oy + (y - cy) * scale

        c.setDash(3, 2)
        c.setLineWidth(0.4)
        for line in hid:
            p = c.beginPath()
            p.moveTo(*tr(*line[0]))
            for pt in line[1:]:
                p.lineTo(*tr(*pt))
            c.drawPath(p, stroke=1, fill=0)
        c.setDash()
        c.setLineWidth(0.9)
        for line in vis:
            p = c.beginPath()
            p.moveTo(*tr(*line[0]))
            for pt in line[1:]:
                p.lineTo(*tr(*pt))
            c.drawPath(p, stroke=1, fill=0)
    c.setFont("Helvetica", 7)
    c.drawString(m + 10, y0 - 12, f"Views at one common scale (1 mm = {scale * 25.4 / 72:.2f} mm on A4 landscape). Do not scale from the drawing: use the dimensions and the STEP file. Dimensions in mm.")

    # key dimensions (left) and title block (right)
    ty = y0 - 34
    c.setFont("Helvetica-Bold", 10)
    c.drawString(m + 10, ty, "Key dimensions")
    c.setFont("Helvetica", 9)
    for k, dim in enumerate(template.dimensions(dict(params))):
        c.drawString(m + 10, ty - 14 - k * 12, f"{dim.label}: {dim.text()}")
    bx = W / 2 + 20
    mat = MATERIALS[params["material"]].label
    proc = PROCESSES[params["process"]].label
    rows = [("Part", title or template.label), ("Template", f"{template.label} (v{template.version})"),
            ("Material", mat), ("Process", proc), ("Quantity", str(params["quantity"])),
            ("Envelope", f"{size[0]:g} x {size[1]:g} x {size[2]:g} mm"),
            ("Generated", (now or datetime.now(timezone.utc)).strftime("%Y-%m-%d %H:%M UTC"))]
    if part_id:
        rows.append(("Part id", part_id))
    c.setFont("Helvetica-Bold", 10)
    c.drawString(bx, ty, "Title block")
    for k, (label, value) in enumerate(rows):
        c.setFont("Helvetica-Bold", 8)
        c.drawString(bx, ty - 14 - k * 12, label)
        c.setFont("Helvetica", 8)
        c.drawString(bx + 60, ty - 14 - k * 12, value[:70])
    ny = m + 14
    c.setFont("Helvetica-Bold", 9)
    for note in reversed(template.all_notes()):
        for line in reversed(_wrap(note, 150)):
            c.drawString(m + 10, ny, line)
            ny += 11
        ny += 2
    c.showPage()
    c.save()
    return buf.getvalue()


def _wrap(text: str, width: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return lines


__all__ = ["FILE_KINDS", "MEDIA_TYPES", "BuildOutputs", "build_outputs", "drawing_pdf"]
