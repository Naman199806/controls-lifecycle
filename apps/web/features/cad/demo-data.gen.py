"""Regenerate demo-data.ts: .venv/Scripts/python apps/web/features/cad/demo-data.gen.py (from the repo root).

Offline (mock) mode data for the CAD page, made by the real code: the template list and default checks from the
cad package, three demo parts shaped by the real API mapping (api.routes.cad.part_out), and small GLB previews
built by build123d (coarse tessellation to keep the file small). The AI suggestion is a canned sample; the
part titles and the link to the demo proposal are synthetic sample data. Needs the cad build extra.
"""
import base64
import json
import sys
import tempfile
import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, "services/api/src")
import cad  # noqa: E402
from cad.templates.base import bd  # noqa: E402
from store.cad_parts import Part, params_hash  # noqa: E402
from api.routes import cad as r  # noqa: E402

OUT = Path("apps/web/features/cad/demo-data.ts")
T0 = datetime(2026, 12, 7, 9, 10, tzinfo=timezone.utc)
USER = uuid.UUID("00000000-0000-0000-0000-00000000aaaa")
PROPOSAL = "00000000-0000-0000-0000-000000007801"       # "Add a fallen-bottle sensor..." (features/proposals)


def glb(template: str, params: dict) -> str:
    b = bd()
    part = cad.get_template(template).build(params)
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "p.glb"
        b.export_gltf(part, str(path), binary=True, linear_deflection=0.3, angular_deflection=0.5)
        return base64.b64encode(path.read_bytes()).decode()


def part(n, title, template, params, *, origin="manual", status="draft", built=True, proposal=None,
         machine=None, reasons=None, request=None):
    e = cad.evaluate(template, params)
    h = params_hash(template, e.template.version, e.params)
    pid = uuid.UUID(int=0x8300 + n)
    files = {k: {"ref": f"demo/{k}", "bytes": 0, "sha256": ""} for k in cad.FILE_KINDS} if built else {}
    p = Part(id=pid, title=title, template=template, template_version=e.template.version, parameters=e.params,
             quantity=e.params["quantity"], process=e.params["process"], material=e.params["material"],
             checks=[c.to_dict() for c in e.checks], checks_version=cad.CHECKS_VERSION, checks_passed=e.passed,
             status="draft", origin=origin, request=request, ai_reasons=reasons or {},
             model="claude-sonnet-5-5" if origin == "ai" else None, proposal_id=uuid.UUID(proposal) if proposal else None,
             proposal_title="Add a fallen-bottle sensor before the star wheel" if proposal else None,
             machine_id=None, machine_name=machine, build_state="ready" if built else "none", build_job_id=None,
             build_error_code=None, build_error=None, built_params_hash=h if built else None, files=files,
             build_info={}, approved_by=None, approved_at=None, approval_note=None, created_by=USER,
             created_at=T0 + timedelta(minutes=n), updated_at=T0 + timedelta(minutes=n + 3))
    if built:
        out = cad.build_outputs(template, e.params)
        p = replace(p, build_info={"volume_mm3": out.volume_mm3, "bbox_mm": list(out.bbox_mm)},
                    files={k: {"ref": f"demo/{k}", "bytes": len(v), "sha256": ""} for k, v in out.files.items()})
    if status == "approved":
        p = replace(p, status="approved", approved_by=USER, approved_at=T0 + timedelta(minutes=n + 9),
                    approval_note="Checked against the drawing; fits the 30x30 profile")
    out = json.loads(r.part_out(p).model_dump_json())
    out["machine_href"] = "/machines/mach-filler" if machine else None
    return out, (glb(template, e.params) if built else None)


BRACKET = {"sensor_thread": "M18", "standoff": 40, "width": 50, "thickness": 3, "base_length": 50,
           "mount_bolt": "M6", "slot_length": 15, "adjustment_needed": 10, "quantity": 2}
REASONS = {"sensor_thread": "M18 prox named in the proposal", "standoff": "40 mm standoff asked for",
           "mount_bolt": "30x30 profile takes M6 T-nuts", "slot_length": "Covers the 10 mm adjustment asked for",
           "quantity": "One per infeed lane"}
parts, previews = [], {}
for args, kw in (
    ((1, "Star wheel fallen-bottle prox bracket", "sensor_bracket", BRACKET),
     dict(origin="ai", status="approved", proposal=PROPOSAL, machine="Filler PLC cell", reasons=REASONS,
          request="Bracket for an M18 prox, 40 mm standoff, bolt to 30x30 profile")),
    ((2, "Infeed side guard panel", "guard_panel", {"width": 400, "height": 500, "holes": 4}), dict()),
    ((3, "Cap chute photo-eye clamp", "sensor_clamp", {"slit_width": 0.4, "bore_diameter": 18.2, "mount_offset": 15,
                                                       "width": 44, "height": 40, "bore_height": 18}),
     dict(built=False)),
):
    p, g = part(*args, **kw)
    parts.append(p)
    if g:
        previews[p["id"]] = g

templates = json.loads(r.TemplateList(**{
    "items": [r.TemplateOut(**t.to_dict()) for t in cad.TEMPLATES.values()], "checks_version": cad.CHECKS_VERSION,
    "rules": [r.RuleOut(id=x.id, title=x.title, source=x.source) for x in cad.RULES.values()],
    "geometry_available": True}).model_dump_json())
defaults = {k: json.loads(r._result(cad.evaluate(k, {})).model_dump_json()) for k in cad.TEMPLATES}
suggest_vals = [{"name": k, "value": BRACKET[k], "reason": v} for k, v in REASONS.items()]
suggestion = {"ai_status": "ok", "message": None, "label": r.AI_LABEL, "model": "claude-sonnet-5-5",
              "template": "sensor_bracket", "template_reason": "A cylindrical M18 proximity sensor on an L-bracket",
              "values": suggest_vals,
              "dropped": [{"name": "thickness", "reason": "reason claims safety or compliance; only a qualified person "
                                                         "judges that"}],
              "result": json.loads(r._result(cad.evaluate("sensor_bracket", BRACKET)).model_dump_json())}

ts = ("/* Generated by demo-data.gen.py from the real cad package and API mapping. Do not edit by hand. */\n"
      'import type { CadPart, CheckResult, SuggestResult, TemplateList } from "./types";\n\n'
      f"export const DEMO_TEMPLATES: TemplateList = {json.dumps(templates, ensure_ascii=False)};\n\n"
      f"export const DEMO_DEFAULT_CHECKS: Record<string, CheckResult> = {json.dumps(defaults, ensure_ascii=False)};\n\n"
      f"export const DEMO_PARTS: CadPart[] = {json.dumps(parts, ensure_ascii=False, indent=1)};\n\n"
      f"export const DEMO_SUGGESTION: SuggestResult = {json.dumps(suggestion, ensure_ascii=False)};\n\n"
      "/** Small GLB previews (base64), keyed by demo part id. */\n"
      f"export const DEMO_GLB: Record<string, string> = {json.dumps(previews)};\n")
OUT.write_text(ts, encoding="utf-8")
print(f"wrote {OUT} ({len(ts) // 1024} KB)")
