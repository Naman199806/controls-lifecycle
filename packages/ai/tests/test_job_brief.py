"""Job brief and job summary (brief 155): fixed selection, cited lines, safety text, drafts. FakeLLM only."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from ai.features.job_brief import (
    SLOTS, BackUpTime, Bin, FaultMeaning, JobContext, LogEvent, LotoProcedure, PartUse, PastStop, StopFacts,
    draft_summary, fault_key, past_stops, select_records, template_draft, write_brief,
)

NOW = datetime(2026, 12, 10, 2, 0, tzinfo=timezone.utc)
STOP = StopFacts(ref="incident:open-1", machine_id="m-filler", machine="Filler 1", fault_code="F-231",
                 started_at=NOW, title="Filler stopped: infeed jam")


def past(i: int, days: int, fix: str = "Replaced the infeed photo-eye", **kw) -> PastStop:
    d = dict(ref=f"incident:past-{i}", href=f"/incidents/past-{i}", machine_id="m-filler", fault_code="f231",
             started_at=NOW - timedelta(days=days), title=f"Infeed jam {i}", fix_text=fix, status="resolved")
    d.update(kw)
    return PastStop(**d)


HISTORY = [
    past(1, 3, parts=(PartUse(catalog="42EF-D2MPAK-F4", qty=1, event_id="ev-9"),)),
    past(2, 20),
    past(3, 40, fix="Cleaned the reflector"),
    past(4, 400),                                                   # outside the 12-month window
    past(5, 5, machine_id="m-capper"),                              # other machine
    past(6, 6, fault_code="F-232"),                                 # other fault
    past(7, 7, status="open"),                                      # not closed
]
MEANING = FaultMeaning(ref="fault_code:fc1", href="/machines/m-filler/troubleshoot?code=F-231", code="F-231",
                       meaning="Infeed photo-eye blocked", page=42, source="filler-manual.pdf")
BINS = {"42EF-D2MPAK-F4": Bin(ref="storeroom_item:s1", href="/storeroom?q=42EF-D2MPAK-F4", catalog="42EF-D2MPAK-F4",
                              bin="A-03-2", on_hand=2)}
LOTO = LotoProcedure(ref="loto_template:t1", href="/machines/m-filler/loto", energy_sources=2,
                     kinds=("electrical", "pneumatic"))
BACK = BackUpTime(ref="back_up_time:m-filler:F231", href="/incidents/open-1#back-up",
                  sentence="Usually running again in about 40 min (6 past stops, 25 to 55 min).", count=6)


def records(**kw):
    d = dict(meanings=[MEANING], bins=BINS, loto=LOTO, back_up=BACK)
    d.update(kw)
    return select_records(STOP, HISTORY, **d)


def reply(lines, key="lines"):
    return LLMResponse(text=json.dumps({key: lines}), model="fake-1", usage=Usage(300, 60))


def label_of(recs, ref):
    ai = [r for r in recs if r.slot != "safety"]
    return f"R{[r.ref for r in ai].index(ref) + 1}"


# ---- selection (fixed rule) -------------------------------------------------------------------

def test_fault_key_ignores_case_and_punctuation():
    assert fault_key("f-231") == fault_key("F 231") == "F231" and fault_key("  ") is None


def test_past_stops_same_machine_same_fault_closed_in_window_newest_first():
    got = past_stops(STOP, HISTORY)
    assert [p.ref for p in got] == ["incident:past-1", "incident:past-2", "incident:past-3"]
    assert past_stops(StopFacts(ref="x", machine_id=None, machine=None, fault_code="F-231", started_at=NOW), HISTORY) == []
    assert past_stops(StopFacts(ref="x", machine_id="m-filler", machine=None, fault_code=None, started_at=NOW), HISTORY) == []


def test_the_stop_is_never_its_own_history_and_at_most_20():
    many = [past(100 + i, 1 + i) for i in range(30)] + [past(0, 0, ref="incident:open-1")]
    got = past_stops(STOP, many)
    assert len(got) == 20 and all(p.ref != "incident:open-1" for p in got)


def test_select_records_fills_each_slot_from_its_own_records():
    recs = records()
    by = {s: [r.ref for r in recs if r.slot == s] for s in SLOTS}
    assert by["meaning"] == ["fault_code:fc1", "incident:past-1"]
    assert by["fixes"] == ["incident:past-1", "incident:past-3"]       # same fix grouped; newest first
    assert next(r for r in recs if r.slot == "fixes").facts["times"] == 2
    assert by["part"] == ["incident:past-1", "storeroom_item:s1"]
    assert by["back_up"] == ["back_up_time:m-filler:F231"] and by["safety"] == ["loto_template:t1"]
    part = next(r for r in recs if r.slot == "part")
    assert part.href.endswith("#event-ev-9") and part.facts["catalog"] == "42EF-D2MPAK-F4"
    assert select_records(STOP, HISTORY, meanings=[MEANING], bins=BINS, loto=LOTO, back_up=BACK) == recs


def test_a_confirmed_summary_wins_over_the_raw_fix_and_links_to_line_main():
    h = [past(1, 3, confirmed_summary="Photo-eye PE-12 dirty: cleaned and realigned.", summary_href="/library/lib-1")]
    fix = next(r for r in select_records(STOP, h) if r.slot == "fixes")
    assert fix.facts["fix"].startswith("Photo-eye PE-12") and fix.href == "/library/lib-1" and fix.facts["confirmed"]


def test_no_history_no_records_beyond_safety():
    recs = select_records(STOP, [], loto=LOTO)
    assert [r.slot for r in recs] == ["safety"]
    assert select_records(STOP, []) == []
    assert select_records(STOP, [], loto=LotoProcedure(ref="loto_template:t0", href="/x", energy_sources=0)) == []


# ---- brief: no record, no line; never cites what it was not given -------------------------------

def test_brief_without_ai_writes_every_line_from_templates_and_cites_records():
    recs = records()
    r = write_brief(None, STOP, recs)
    assert r.ai_status == "not_configured" and len(r.lines) == 5
    assert [l.slot for l in r.lines] == list(SLOTS) and all(l.origin == "rules" for l in r.lines)
    given = {x.ref for x in recs}
    assert all(l.cites and set(l.cites) <= given for l in r.lines)
    part = next(l for l in r.lines if l.slot == "part")
    assert "42EF-D2MPAK-F4" in part.text and "A-03-2" in part.text and "2 on the shelf" in part.text
    assert "Usually running again in about 40 min" in next(l for l in r.lines if l.slot == "back_up").text
    assert "LOTO" in next(l for l in r.lines if l.slot == "safety").text


def test_no_records_means_no_lines():
    r = write_brief(FakeLLM([]), STOP, [])
    assert r.lines == () and r.ai_status == "no_records" and "No past record" in (r.message or "")


def test_ai_lines_are_kept_only_when_they_cite_given_records_of_their_slot():
    recs = records()
    fake = FakeLLM([reply([
        {"slot": "meaning", "text": "F-231 is the infeed photo-eye blocked; last time it was an infeed jam.",
         "cites": [label_of(recs, "fault_code:fc1"), label_of(recs, "incident:past-1")]},
        {"slot": "fixes", "text": "Replacing the infeed photo-eye fixed it twice.", "cites": ["R99", "incident:past-9"]},
        {"slot": "part", "text": "Swap 42EF-D2MPAK-F4 from bin A-03-2.",
         "cites": [label_of(recs, "fault_code:fc1")]},                                  # cites another slot's record
        {"slot": "back_up", "text": "Usually back in about 40 minutes.", "cites": [label_of(recs, BACK.ref)]},
    ])])
    r = write_brief(fake, STOP, recs)
    origin = {l.slot: l.origin for l in r.lines}
    assert origin == {"meaning": "ai", "fixes": "rules", "part": "rules", "back_up": "ai", "safety": "rules"}
    given = {x.ref for x in recs}
    for line in r.lines:
        assert line.cites and set(line.cites) <= given, line
    assert any("cites no record" in d for d in r.dropped)
    assert "R99" not in json.dumps([l.cites for l in r.lines])
    # the model saw short ids only, never the safety record, and the language rule
    prompt = fake.calls[0]["messages"][0].text
    assert "[R1]" in prompt and "loto_template" not in prompt and "English" in fake.calls[0]["system"]


def test_ai_line_naming_a_part_not_in_its_records_is_dropped():
    recs = records()
    fake = FakeLLM([reply([{"slot": "part", "text": "Swap 1756-IF16 from bin A-03-2.",
                            "cites": [label_of(recs, "incident:past-1"), label_of(recs, "storeroom_item:s1")]}])])
    r = write_brief(fake, STOP, recs)
    part = next(l for l in r.lines if l.slot == "part")
    assert part.origin == "rules" and "1756-IF16" not in part.text
    assert any("1756-IF16" in d for d in r.dropped)


@pytest.mark.parametrize("text", ["The 42EF-D2MPAK-F4 is compatible, swap it.",
                                  "Bypass the infeed interlock to keep running.",
                                  "Download the fix to the PLC."])
def test_unsafe_ai_lines_are_dropped(text):
    recs = records()
    fake = FakeLLM([reply([{"slot": "fixes", "text": text, "cites": [label_of(recs, "incident:past-1")]}])])
    r = write_brief(fake, STOP, recs)
    assert next(l for l in r.lines if l.slot == "fixes").origin == "rules" and r.dropped


def test_provider_failure_and_bad_json_fall_back_to_templates():
    class Boom:
        def complete(self, *a, **k):
            raise TimeoutError("provider down")

    r = write_brief(Boom(), STOP, records())
    assert r.ai_status == "failed" and len(r.lines) == 5 and all(l.origin == "rules" for l in r.lines)
    bad = LLMResponse(text="not json", model="fake-1", usage=Usage(1, 1))
    r2 = write_brief(FakeLLM([bad, bad]), STOP, records())
    assert r2.ai_status == "failed" and len(r2.lines) == 5


def test_safety_only_brief_does_not_call_the_model():
    fake = FakeLLM([])
    r = write_brief(fake, STOP, select_records(STOP, [], loto=LOTO))
    assert [l.slot for l in r.lines] == ["safety"] and fake.calls == [] and r.ai_status == "ok"


# ---- Spanish (brief 131) ----------------------------------------------------------------------

def test_spanish_brief_asks_for_spanish_and_keeps_part_numbers():
    recs = records()
    fake = FakeLLM([reply([{"slot": "part", "text": "Cambie 42EF-D2MPAK-F4, ubicación A-03-2.",
                            "cites": [label_of(recs, "incident:past-1"), label_of(recs, "storeroom_item:s1")]}])])
    r = write_brief(fake, STOP, recs, "es-MX")
    assert r.language == "es" and "Spanish" in fake.calls[0]["system"]
    assert next(l for l in r.lines if l.slot == "part").text == "Cambie 42EF-D2MPAK-F4, ubicación A-03-2."
    assert "Arreglos" not in r.lines[1].text and "Lo que lo arregló antes" in r.lines[1].text


def test_spanish_safety_text_carries_the_english_source():
    r = write_brief(None, STOP, records(), "es")
    safety = next(l for l in r.lines if l.slot == "safety")
    assert "bloqueo y etiquetado" in safety.text and safety.source_text and "lock out" in safety.source_text
    assert write_brief(None, STOP, records(), "en").lines[-1].source_text is None
    assert write_brief(None, STOP, records(), "fr").language == "en"


# ---- summary: drafts cite the log; template fallback -------------------------------------------

T0 = NOW - timedelta(hours=1)
LOG = (
    LogEvent(id="ev-open", ts=T0, kind="status_change", text="Opened"),
    LogEvent(id="ev-obs", ts=T0 + timedelta(minutes=2), kind="observation", text="Bottles falling at infeed"),
    LogEvent(id="ev-try", ts=T0 + timedelta(minutes=8), kind="action", text="Reset the star wheel clutch",
             result="did_not_work"),
    LogEvent(id="ev-part", ts=T0 + timedelta(minutes=30), kind="part_used", detail="42EF-D2MPAK-F4 x1"),
    LogEvent(id="ev-photo", ts=T0 + timedelta(minutes=31), kind="photo", text="photo of the eye"),
    LogEvent(id="ev-res", ts=T0 + timedelta(minutes=45), kind="status_change",
             text="Resolved: Replaced the infeed photo-eye"),
)
JOB = JobContext(title="Filler stopped: infeed jam", machine="Filler 1", fault_code="F-231", started_at=T0,
                 resolved_at=T0 + timedelta(minutes=45), fix_text="Replaced the infeed photo-eye", events=LOG)


def test_template_draft_has_two_to_four_cited_sentences():
    s = template_draft(JOB)
    assert 2 <= len(s) <= 4 and all(x.cites for x in s)
    assert "fixed by Replaced the infeed photo-eye" in s[0].text and s[0].cites == ("ev-res",)
    assert "42EF-D2MPAK-F4" in s[1].text and "Reset the star wheel clutch" in s[2].text
    short = JobContext(title="Capper stop", machine="Capper", fault_code=None, started_at=T0,
                       resolved_at=T0 + timedelta(minutes=12), fix_text="Reset",
                       events=(LOG[0], LogEvent(id="r", ts=T0 + timedelta(minutes=12), kind="status_change",
                                                text="Resolved: Reset")))
    got = template_draft(short)
    assert len(got) == 2 and "down 12 min" in got[1].text
    assert "lo arregló" in template_draft(JOB, "es")[0].text


def test_ai_draft_keeps_cited_sentences_and_never_sees_photos():
    fake = FakeLLM([reply([
        {"text": "Bottles were falling at the infeed and the filler stopped.", "cites": ["E2"]},
        {"text": "Replacing the infeed photo-eye 42EF-D2MPAK-F4 fixed it.", "cites": ["E4", "E5"]},
        {"text": "Resetting the star wheel clutch did not help.", "cites": ["E3"]},
        {"text": "Swapping the 1756-IF16 card worked.", "cites": ["E4"]},                  # invented part
        {"text": "Cleaned the reflector.", "cites": ["E42"]},                              # unknown id
    ], key="sentences")])
    d = draft_summary(fake, JOB)
    assert d.origin == "ai" and len(d.sentences) == 3 and d.ai_status == "ok"
    assert d.sentences[1].cites == ("ev-part", "ev-res")
    assert len(d.dropped) == 2 and "photo of the eye" not in fake.calls[0]["messages"][0].text
    assert d.text.count(".") >= 3 and d.body()["origin"] == "ai"


def test_ai_draft_that_says_a_failed_try_worked_is_dropped_then_template():
    fake = FakeLLM([reply([{"text": "Resetting the clutch worked.", "cites": ["E3"]},
                           {"text": "Bottles fell at the infeed.", "cites": ["E2"]}], key="sentences")])
    d = draft_summary(fake, JOB)
    assert d.origin == "rules" and len(d.dropped) == 1 and 2 <= len(d.sentences) <= 4


def test_summary_without_provider_or_log():
    d = draft_summary(None, JOB, "es")
    assert d.ai_status == "not_configured" and d.origin == "rules" and d.language == "es" and len(d.sentences) >= 2
    empty = JobContext(title="x", machine=None, fault_code=None, started_at=T0, resolved_at=None, fix_text=None,
                       events=())
    assert draft_summary(FakeLLM([]), empty).ai_status == "no_events"
