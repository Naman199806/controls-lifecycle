"""Regenerate demo-data.ts: .venv/Scripts/python apps/web/features/sourcing/demo-data.gen.py (from the repo root).

Builds the offline (mock mode) sourcing data by running the real API flow on in-memory stand-ins: the supplier
list, RFQs for one line, a scripted model for the quote extraction, rules.sourcing for every comparison and
api.routes.sourcing for the response shapes. Ids of the plant, line and machine are swapped for the web mock's
ids (plant-akron, line-a1, mach-filler). Synthetic sample data."""
import json
import re
import sys
from datetime import date, timedelta

sys.path.insert(0, "services/api/src")
sys.path.insert(0, "services/api/tests")
import pytest  # noqa: E402
import store  # noqa: E402
from ai.core.llm import LLMResponse, Usage  # noqa: E402
from sourcing_fake import FakeSourcing  # noqa: E402
from v3_harness import TENANT_A, USER_A, FakeSession, install_fake_store, make_client, principal  # noqa: E402

from api.routes import sourcing as routes  # noqa: E402

OUT = "apps/web/features/sourcing/demo-data.ts"
TODAY = date.today()

REPLY_PHOENIX = """Hi Sam,

Thanks for {ref}. We have the 2711P-T10C4D8 PanelView Plus 6 1000, factory refurbished, 1 available.
Price: $2,450.00 each. Lead time 5 business days, about 1 week door to door.
12 month warranty from our repair centre. Certificate of conformance and test report included.
Quote valid for 30 days.

Regards,
Jo, Phoenix Rebuild"""

REPLY_NORTH = """Sam, 1756-L61/B new: USD 2,050.00 each, qty 2, ships in 2 days, 12 months manufacturer warranty.
440R-S12R2 new: USD 240.00 each, ships in 4 days, 18 month warranty."""

REPLY_PHOENIX_CPU = """1756-L61/B - factory refurbished, 2 available. Price $1,180.00 each. Lead time 1-2 weeks.
Warranty: 2 years. Certificate of conformance supplied with each unit.
440R-S12R2 safety relay - new surplus, $95 ea, ships in 3 days. Sold as-is, no warranty."""


def f(v, q):
    return {"value": v, "quote": q}


class Scripted:
    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        p = messages[0].text
        if "2711P-T10C4D8 PanelView" in p:
            body = {"quotes": [{
                "catalog_number": f("2711P-T10C4D8", "2711P-T10C4D8 PanelView Plus 6 1000"),
                "condition": f("refurbished", "factory refurbished"), "quantity_available": f(1, "1 available"),
                "unit_price": f("2450.00", "Price: $2,450.00 each"), "currency": f("USD", "$2,450.00"),
                "lead_time_days": f(7, "about 1 week door to door"),
                "warranty_months": f(12, "12 month warranty from our repair centre"),
                "traceable": f(True, "Certificate of conformance and test report included"),
                "valid_until": f((TODAY + timedelta(days=30)).isoformat(), "Quote valid for 30 days")}]}
        elif "factory refurbished, 2 available" in p:
            body = {"quotes": [
                {"catalog_number": f("1756-L61/B", "1756-L61/B"), "condition": f("refurbished", "factory refurbished"),
                 "quantity_available": f(2, "2 available"), "unit_price": f(1180, "Price $1,180.00 each"),
                 "currency": f("USD", "$1,180.00"), "lead_time_days": f(14, "Lead time 1-2 weeks"),
                 "warranty_months": f(24, "Warranty: 2 years"),
                 "traceable": f(True, "Certificate of conformance supplied")},
                {"catalog_number": f("440R-S12R2", "440R-S12R2 safety relay"), "condition": f("surplus", "new surplus"),
                 "unit_price": f(95, "$95 ea"), "currency": f("USD", "$95 ea"),
                 "lead_time_days": f(3, "ships in 3 days"), "warranty_months": f(0, "no warranty")}]}
        else:
            body = {"quotes": [
                {"catalog_number": f("1756-L61/B", "1756-L61/B new"), "condition": f("new", "1756-L61/B new"),
                 "unit_price": f("2050.00", "USD 2,050.00 each"), "currency": f("USD", "USD 2,050.00 each"),
                 "quantity_available": f(2, "qty 2"), "lead_time_days": f(2, "ships in 2 days"),
                 "warranty_months": f(12, "12 months manufacturer warranty")},
                {"catalog_number": f("440R-S12R2", "440R-S12R2 new"), "condition": f("new", "440R-S12R2 new"),
                 "unit_price": f(240, "USD 240.00 each"), "currency": f("USD", "USD 240.00 each"),
                 "lead_time_days": f(4, "ships in 4 days"), "warranty_months": f(18, "18 month warranty")}]}
        return LLMResponse(text=json.dumps(body), model="sample-model", usage=Usage(0, 0))


mp = pytest.MonkeyPatch()
db = install_fake_store(mp)
repo = FakeSourcing(db)
mp.setattr(store, "sourcing", repo, raising=False)
c, who = make_client(routes.router)
who.current = principal(scopes=frozenset({"plant:read", "plant:write", "ai:use"}))
c.app.dependency_overrides[routes.get_sourcing_llm] = lambda: Scripted()
routes._log_usage = lambda *a, **k: None
s = FakeSession(TENANT_A, USER_A)
plant = db.insert(s, "plant", name="Akron Assembly")
line = db.insert(s, "line", plant_id=plant.id, name="Filler line 1")
for name in ("Packaging line 2", "Machining cell", "Utilities and tool crib"):
    db.insert(s, "line", plant_id=plant.id, name=name)
m = store.machines.create(s, line.id, "Filler PLC cell")


def ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json()


sup = {}
for body in ({"name": "Northline Automation", "kind": "authorized", "authorized_for": ["Rockwell Automation"],
              "email": "rfq@northline.example", "contact_name": "Dana Park", "phone": "+1 330 555 0142"},
             {"name": "Phoenix Rebuild", "kind": "refurbisher", "conditions": ["refurbished", "surplus"],
              "email": "quotes@phoenix.example", "contact_name": "Jo", "notes": "Own repair shop, 2-year warranty"},
             {"name": "Second Life Surplus", "kind": "surplus", "conditions": ["surplus", "used"],
              "phone": "+1 216 555 0199", "notes": "Phone quotes only"},
             {"name": "Lakeshore Electric Supply", "kind": "authorized", "authorized_for": ["Siemens"],
              "email": "sales@lakeshore.example"}):
    sup[body["name"]] = ok(c.post("/sourcing/suppliers", json=body), 201)["id"]
need = (TODAY + timedelta(days=14)).isoformat()

# 1) decided: an end-of-life CPU and a safety relay for the filler
a = ok(c.post("/sourcing/rfqs", json={
    "line_id": str(line.id), "machine_id": str(m.id), "source": "spares", "source_ref": "1756-L61/B",
    "title": "Spare CPU and safety relay for the filler",
    "lines": [{"catalog_number": "1756-L61/B", "quantity": 2, "need_by": need, "manufacturer": "Rockwell Automation",
               "description": "ControlLogix 5561 processor (discontinued)",
               "conditions_allowed": ["new", "refurbished", "surplus"]},
              {"catalog_number": "440R-S12R2", "quantity": 1, "need_by": need, "safety_part": True,
               "manufacturer": "Rockwell Automation", "description": "Guardmaster safety relay",
               "conditions_allowed": ["new", "surplus"]}],
    "supplier_ids": [sup["Northline Automation"], sup["Phoenix Rebuild"], sup["Second Life Surplus"]]}), 201)
for name, ch in (("Northline Automation", "email"), ("Phoenix Rebuild", "email"), ("Second Life Surplus", "phone")):
    ok(c.post(f"/sourcing/rfqs/{a['id']}/sent", json={"supplier_id": sup[name], "channel": ch}))
cpu, relay = (x["id"] for x in a["lines"])
qs = ok(c.post(f"/sourcing/rfqs/{a['id']}/quotes/extract",
               json={"supplier_id": sup["Phoenix Rebuild"], "text": REPLY_PHOENIX_CPU}), 201)["quotes"]
qs += ok(c.post(f"/sourcing/rfqs/{a['id']}/quotes/extract",
                json={"supplier_id": sup["Northline Automation"], "text": REPLY_NORTH}), 201)["quotes"]
KEYS = ("catalog_number", "condition", "unit_price", "currency", "quantity_available", "lead_time_days",
        "warranty_months", "traceable", "valid_until")
for q in qs:
    ok(c.post(f"/sourcing/quotes/{q['id']}/confirm", json={k: q[k] for k in KEYS}))
ok(c.post(f"/sourcing/rfqs/{a['id']}/quotes", json={
    "rfq_line_id": cpu, "supplier_id": sup["Second Life Surplus"], "catalog_number": "1756-L61/B",
    "condition": "surplus", "unit_price": "650", "currency": "USD", "lead_time_days": 5, "warranty_months": 3}), 201)
refurb_cpu = next(q for q in qs if q["rfq_line_id"] == cpu and q["supplier_name"] == "Phoenix Rebuild")
dist_relay = next(q for q in qs if q["rfq_line_id"] == relay and q["supplier_name"] == "Northline Automation")
ok(c.post(f"/sourcing/rfqs/{a['id']}/decisions", json={
    "rfq_line_id": cpu, "quote_id": refurb_cpu["id"], "work_order_ref": "WO-4471",
    "reason": "Refurbished with a 2-year warranty and certificate; the cheaper surplus offer has no traceability"}), 201)
ok(c.post(f"/sourcing/rfqs/{a['id']}/decisions", json={
    "rfq_line_id": relay, "quote_id": dist_relay["id"], "work_order_ref": "WO-4471",
    "reason": "Safety relay: authorized distributor only"}), 201)

# 2) quoting: an HMI, one reply read by the AI and waiting for the buyer, one typed in
b = ok(c.post("/sourcing/rfqs", json={
    "line_id": str(line.id), "machine_id": str(m.id), "source": "lifecycle", "source_ref": "2711P-T10C4D8",
    "title": "PanelView Plus 6 for the filler HMI",
    "lines": [{"catalog_number": "2711P-T10C4D8", "quantity": 1, "need_by": (TODAY + timedelta(days=21)).isoformat(),
               "manufacturer": "Rockwell Automation", "description": "PanelView Plus 6 1000 (discontinued)",
               "conditions_allowed": ["new", "refurbished"]}],
    "supplier_ids": [sup["Northline Automation"], sup["Phoenix Rebuild"], sup["Second Life Surplus"]]}), 201)
for name in ("Northline Automation", "Phoenix Rebuild"):
    ok(c.post(f"/sourcing/rfqs/{b['id']}/sent", json={"supplier_id": sup[name]}))
ok(c.post(f"/sourcing/rfqs/{b['id']}/quotes", json={
    "rfq_line_id": b["lines"][0]["id"], "supplier_id": sup["Northline Automation"], "catalog_number": "2711P-T10C4D8",
    "condition": "new", "unit_price": "4890", "currency": "USD", "lead_time_days": 42, "warranty_months": 12,
    "quantity_available": 1}), 201)
reply_b = REPLY_PHOENIX.format(ref=b["ref"])
extract_b = ok(c.post(f"/sourcing/rfqs/{b['id']}/quotes/extract",
                      json={"supplier_id": sup["Phoenix Rebuild"], "text": reply_b}), 201)

# 3) draft: just opened from the device page
d = ok(c.post("/sourcing/rfqs", json={
    "line_id": str(line.id), "machine_id": str(m.id), "source": "device", "source_ref": "1756-EN2T/D",
    "lines": [{"catalog_number": "1756-EN2T/D", "quantity": 1, "manufacturer": "Rockwell Automation",
               "need_by": (TODAY + timedelta(days=30)).isoformat(), "conditions_allowed": ["new", "refurbished"]}],
    "supplier_ids": [sup["Northline Automation"], sup["Phoenix Rebuild"]]}), 201)

rfqs = {x["id"]: ok(c.get(f"/sourcing/rfqs/{x['id']}")) for x in (a, b, d)}
messages = {x: ok(c.get(f"/sourcing/rfqs/{x}/messages")) for x in rfqs}
data = {
    "DEMO_SUPPLIERS": ok(c.get("/sourcing/suppliers"))["items"],
    "DEMO_POLICY": ok(c.get("/sourcing/policy")),
    "DEMO_RFQS": list(rfqs.values()),
    "DEMO_MESSAGES": messages,
    "DEMO_LINE": ok(c.get(f"/lines/{line.id}/sourcing")),
    "DEMO_PLANT": ok(c.get(f"/plants/{plant.id}/sourcing")),
    "DEMO_EXTRACT": extract_b,
    "DEMO_REPLY": {"rfq_id": b["id"], "supplier_id": sup["Phoenix Rebuild"], "text": reply_b},
}
text = json.dumps(data, indent=1, ensure_ascii=False)
ids = {str(plant.id): "plant-akron", str(line.id): "line-a1", str(m.id): "mach-filler"}
for row in db.visible(s, "line"):
    if str(row.id) not in ids:
        ids[str(row.id)] = {"Packaging line 2": "line-a2", "Machining cell": "line-a3",
                            "Utilities and tool crib": "line-a4"}[row.name]
for k, v in ids.items():
    text = text.replace(k, v)
data = json.loads(text)
TYPES = {"DEMO_SUPPLIERS": "Supplier[]", "DEMO_POLICY": "Policy", "DEMO_RFQS": "Rfq[]",
         "DEMO_MESSAGES": "Record<string, { items: RfqMessage[]; notice: string }>", "DEMO_LINE": "LineSourcing",
         "DEMO_PLANT": "PlantSourcing", "DEMO_EXTRACT": "ExtractResult",
         "DEMO_REPLY": "{ rfq_id: string; supplier_id: string; text: string }"}
lines = ["/* Generated by demo-data.gen.py from the real API flow (rules.sourcing, api.routes.sourcing) on in-memory",
         f" * stores. Synthetic sample data. Generated {TODAY.isoformat()}: dates are relative to that day. Do not edit. */",
         'import type { ExtractResult, LineSourcing, PlantSourcing, Policy, Rfq, RfqMessage, Supplier } from "./types";',
         ""]
for k, v in data.items():
    lines.append(f"export const {k}: {TYPES[k]} = {json.dumps(v, indent=1, ensure_ascii=False)};")
    lines.append("")
out = "\n".join(lines)
out = re.sub(r'"(\w+)":', r"\1:", out)        # unquote plain keys
open(OUT, "w", encoding="utf-8", newline="\n").write(out)
print(f"wrote {OUT}: {len(out)} bytes")
