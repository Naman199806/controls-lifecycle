"""E2E (brief 142): a spreadsheet of plants -> conversations -> a letter of intent -> signed -> pilot -> the deck.

The founder (platform admin) imports a CSV of prospects -> records a conversation and the next action -> asks for an
AI draft of a first message (FakeLLM; shown to copy, never sent) -> prepares a letter of intent on the LOI screen
(brief 135) and links it -> marks the letter sent and then signed THROUGH THE LOI ROUTES, and the prospect's stage
follows on its own -> the pilot clock starts (brief 116) -> the deck counts and the "copy for the deck" text come
only from those records -> the CSV export lists the stages. A plant user can never reach the pipeline. In-memory
store fakes (services/api/tests), no network.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
try:
    import reports  # noqa: F401
except ImportError:  # until tests/e2e/requirements.txt installs packages/reports
    sys.path.insert(0, str(ROOT / "packages" / "reports" / "src"))

NOW = datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc)
PLAN = UUID(int=201)

SPREADSHEET = """Organisation,Type,Person,Role,City,State,Source,Notes,Next action,Next action on
Synthetic Bottling Co,Plant,Sam Ortiz,Maintenance lead,Akron,OH,Ohio MEP intro,Two filler lines,Call,2026-12-10
Synthetic Ohio MEP,MEP centre,Ana Ruiz,Program lead,Columbus,OH,Conference,,Ask for intros,2026-12-14
Synthetic Foods,Plant,,,Dayton,OH,LinkedIn,,,
"""


@pytest.fixture
def env(monkeypatch):
    from api.deps import get_llm_dep
    from api.routes import loi as loi_routes
    from api.routes import pipeline as routes
    from loi_fake import FakeLois
    from pipeline_fake import FakePipeline
    from v3_harness import make_client, principal

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("LOI_FOUNDER_NAME", "Sam Founder")
    lois = FakeLois(NOW)

    class Joined(FakePipeline):
        """The pipeline reads the LOI store, as the real join does."""

        def sync(self):
            for x in lois.rows.values():
                self.lois[x.id] = {"loi_status": x.status, "loi_sent_at": x.sent_at, "loi_signed_on": x.signed_on,
                                   "loi_label": f"{x.plant_name} · {x.contact_name}"}

    fake = Joined(NOW)
    fake.plans[PLAN] = {"plan_kind": "pilot", "plan_status": "proposed", "plan_label": "Synthetic Bottling Co · pilot"}
    monkeypatch.setattr(routes, "_repo", lambda: fake)
    monkeypatch.setattr(routes, "admin_session", fake.session)
    monkeypatch.setattr(loi_routes, "_repo", lambda: lois)
    monkeypatch.setattr(loi_routes, "admin_session", lois.session)
    c, who = make_client(routes.router, loi_routes.router)
    c.app.dependency_overrides[routes.get_pipeline_now] = lambda: NOW
    c.app.dependency_overrides[loi_routes.get_loi_now] = lambda: NOW
    who.current = principal(scopes=frozenset({"admin"}))
    return c, who, fake, principal, get_llm_dep


def test_spreadsheet_to_signed_letter_to_deck(env):
    from ai.core.fake import FakeLLM
    from ai.core.llm import LLMResponse

    c, who, fake, principal, get_llm_dep = env

    # 1. bring the list from a spreadsheet
    got = c.post("/admin/pipeline/import", json={"csv": SPREADSHEET}).json()
    assert got["created"] == 3 and got["skipped"] == []
    items = {p["organisation"]: p for p in c.get("/admin/pipeline/prospects").json()["items"]}
    plant = items["Synthetic Bottling Co"]
    assert items["Synthetic Ohio MEP"]["kind"] == "manufacturing_group"

    # 2. due this week: the call tomorrow and the MEP intro
    s = c.get("/admin/pipeline/summary").json()
    assert [p["organisation"] for p in s["due"]] == ["Synthetic Bottling Co", "Synthetic Ohio MEP"]

    # 3. an AI draft of the first message, from the record only, to copy (never sent)
    c.app.dependency_overrides[get_llm_dep] = lambda: FakeLLM([LLMResponse(text=json.dumps({
        "subject": "Stops on your filler lines",
        "body": "Hi Sam, the Ohio MEP team suggested I write about your two filler lines. Could we have a short call?"}))])
    d = c.post(f"/admin/pipeline/prospects/{plant['id']}/draft").json()
    assert d["status"] == "ok" and d["sent_by_racklore"] is False

    # 4. the call happened; next step: send the letter
    r = c.post(f"/admin/pipeline/prospects/{plant['id']}/stage", json={"stage": "conversation_held"}).json()
    assert r["stage"] == "conversation_held"

    # 5. the LOI screen (brief 135) prepares the letter; the pipeline links it
    letter = c.post("/admin/lois", json={
        "plant_name": "Synthetic Bottling Co", "contact_name": "Sam Ortiz", "contact_email": "sam@example.test",
        "line_name": "Filler line 3", "pilot_start": "2027-01-11"}).json()
    opts = c.get("/admin/pipeline/options").json()
    assert any(o["id"] == letter["id"] for o in opts["lois"])
    r = c.put(f"/admin/pipeline/prospects/{plant['id']}/links", json={"loi_id": letter["id"], "plan_id": str(PLAN)})
    assert r.json()["stage"] == "conversation_held"                          # still a draft letter

    # 6. sent and signed on the LOI screen: the pipeline follows without a click here
    assert c.post(f"/admin/lois/{letter['id']}/send").status_code == 200
    assert c.get(f"/admin/pipeline/prospects/{plant['id']}").json()["stage"] == "loi_sent"
    assert c.post(f"/admin/lois/{letter['id']}/signed",
                  json={"signed_file_ref": "drive:signed.pdf", "signed_on": "2026-12-20"}).status_code == 200
    assert c.get(f"/admin/pipeline/prospects/{plant['id']}").json()["stage"] == "loi_signed"

    # 7. the pilot clock starts (brief 116)
    fake.plans[PLAN]["plan_status"] = "active"
    assert c.get(f"/admin/pipeline/prospects/{plant['id']}").json()["stage"] == "pilot_live"

    # 8. the deck: counts from records, one plain line each
    s = c.get("/admin/pipeline/summary").json()
    assert (s["counts"]["conversations_held"], s["counts"]["lois_sent"], s["counts"]["lois_signed"],
            s["counts"]["pilots_live"], s["counts"]["case_studies_approved"]) == (1, 1, 1, 1, 0)
    assert s["deck_text"].splitlines() == [
        "1 conversation held with a plant or manufacturing group", "1 letter of intent sent",
        "1 letter of intent signed", "1 pilot live", "0 case studies approved in writing by the plants"]

    # 9. export for the spreadsheet
    text = c.get("/admin/pipeline/export.csv").content.decode("utf-8-sig")
    assert "Synthetic Bottling Co,Plant,Sam Ortiz" in text and ",Pilot live," in text

    # 10. a plant user never reaches the pipeline
    who.current = principal(scopes=frozenset({"plant:read", "plant:write", "ai:use"}))
    assert c.get("/admin/pipeline/summary").status_code == 403
    assert c.get("/admin/pipeline/prospects").status_code == 403
