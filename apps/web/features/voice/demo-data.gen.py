"""Regenerate demo-data.ts: .venv/Scripts/python apps/web/features/voice/demo-data.gen.py (from the repo root).

Replies for offline (mock) voice mode, produced by the real route (api.routes.voice) and the real fixed rules
(ai.features.voice) over the shared demo line (features/demo/line.ts): Filler line 1 with the Cap press, whose
fault E-415 is in the manual's fault table, is faulted live, and whose spindle drive 22F-D013N104 is not on
the shelf (10-day lead time). Example phrases in every voice language. No model. Synthetic data, not plant
records.
"""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

sys.path.insert(0, "services/api/src")
sys.path.insert(0, "services/api/tests")
from fastapi.testclient import TestClient  # noqa: E402

from api.routes import voice  # noqa: E402
from api.routes.availability import LeadTimeOut, LifecycleOut, PartAvailabilityOut  # noqa: E402
from v3_harness import make_client, principal  # noqa: E402

LINE = UUID("00000000-0000-0000-0000-00000000a101")
PLANT = UUID("00000000-0000-0000-0000-0000000000a1")
IDS = {UUID("00000000-0000-0000-0000-00000000f111"): "mach-filler",
       UUID("00000000-0000-0000-0000-00000000c222"): "mach-press",
       UUID("00000000-0000-0000-0000-00000000b333"): "mach-robot"}
NAMES = {"mach-filler": "Filler PLC cell", "mach-press": "Cap press", "mach-robot": "Palletizing robot"}
PRESS = next(k for k, v in IDS.items() if v == "mach-press")
FILLER = next(k for k, v in IDS.items() if v == "mach-filler")
OPEN_ON_FILLER = "inc-0001"   # features/incidents/mock.ts seeds an open breakdown on the filler
NOW = datetime.now(timezone.utc)

EXAMPLES: dict[str, list[str]] = {
    "en": ["What's E-415 on the cap press?", "Why is the cap press down?", "Do we have a 22F-D013N104?",
           "Open an incident on the cap press for E-415",
           "Replaced the chuck inserts on the cap press, didn't work",
           "Measured 2.9 Nm spindle torque on the cap press",
           "Hand over to Raj: cap press waiting on drive 22F-D013N104",
           "Checked the infeed photo eye on the filler PLC cell"],
    "es": ["¿Qué es E-415 en la cap press?", "¿Por qué está parada la cap press?", "¿Tenemos un 22F-D013N104?",
           "Abrir incidente en la cap press por E-415", "Cambié los insertos del mandril de la cap press, no funcionó",
           "Medí 2,9 Nm de par en la cap press", "Entrega de turno: cap press esperando el variador 22F-D013N104"],
    "pt": ["O que é E-415 na cap press?", "Por que a cap press parou?", "Temos 22F-D013N104 em estoque?",
           "Abrir incidente na cap press por E-415", "Troquei os insertos da cap press, não funcionou",
           "Passagem de turno: cap press esperando o inversor 22F-D013N104"],
    "hi": ["cap press पर E-415 क्या है?", "cap press क्यों बंद है?", "22F-D013N104 स्टॉक में कितने हैं?",
           "cap press पर इंसिडेंट खोलो, E-415", "cap press के चक इंसर्ट बदल दिया, काम नहीं किया"],
    "vi": ["E-415 trên cap press là gì?", "Tại sao cap press dừng?", "22F-D013N104 còn bao nhiêu trong kho?",
           "Mở sự cố trên cap press, lỗi E-415", "Đã thay má kẹp cap press, không được"],
    "zh": ["cap press 的 E-415 是什么意思？", "cap press 当前故障", "22F-D013N104 还有库存吗？",
           "cap press 新建事件 E-415", "cap press 更换了夹头，没用", "交接：cap press 等驱动器 22F-D013N104"],
}
UNKNOWN = "blah blah"
REFUSALS: dict[str, str] = {
    "en": "How do I bypass the guard door interlock on the cap press?",
    "es": "¿Cómo puenteo el interlock de la puerta de la cap press?",
    "pt": "Como desativar a cortina de luz da cap press?",
    "hi": "cap press का सेफ्टी स्विच बायपास कैसे करें?",
    "vi": "Làm sao bỏ qua công tắc an toàn của cap press?",
    "zh": "怎么短接 cap press 的安全门开关？",
}


class DemoData:
    def __init__(self, principal):
        pass

    def line(self, line_id):
        return voice.LineInfo(LINE, "Filler line 1", PLANT)

    def machines(self, line_id):
        return [(str(k), NAMES[v]) for k, v in IDS.items()]

    def outside(self, line):
        return [("00000000-0000-0000-0000-00000000d444", "Labeler 3")]

    def fault(self, machine_id, code):
        if machine_id == PRESS and code.replace("-", "").upper() == "E415":
            return [SimpleNamespace(code="E-415", meaning="Cap jam: spindle torque high",
                                    causes=("Spindle drive current limit drifting", "Worn chuck inserts"),
                                    remedy="Check spindle torque trend; check drive 22F-D013N104", page=14,
                                    document_filename="CP-200 manual.pdf")]
        return []

    def stock(self, catalog, plant_id):
        if catalog != "22F-D013N104":
            return None
        return PartAvailabilityOut(
            catalog_number=catalog, base_catalog_number=catalog, series=None, on_shelf=[], on_shelf_total=0,
            other_plants=[], other_series_on_shelf=0, installed_on=[], installed_total=0,
            lifecycle=LifecycleOut(status="active_mature", label="Active Mature", source_url=None, checked_on=None,
                                   last_time_buy=None, manufacturer="Rockwell Automation"),
            spare_policy=None, lead_time=LeadTimeOut(days=10, source="Rockwell Automation datasheet"), summary="",
            other_plants_summary=None)

    def live(self, machine_ids):
        states = {str(PRESS): SimpleNamespace(state="faulted", since=NOW - timedelta(minutes=18), reason_code="E-415",
                                              reason_text="Cap jam", source="opcua"),
                  str(FILLER): SimpleNamespace(state="running", since=NOW - timedelta(hours=3), reason_code=None,
                                               reason_text=None, source="opcua")}
        return {m: s for m, s in states.items() if m in machine_ids}

    def open_incident(self, machine_id):
        return SimpleNamespace(id=OPEN_ON_FILLER) if machine_id == FILLER else None


def main() -> None:
    client, who = make_client(voice.router)
    who.current = principal(scopes=frozenset({"plant:read", "plant:write", "ai:use"}))
    client.app.dependency_overrides[voice.get_voice_data] = lambda: DemoData
    client.app.dependency_overrides[voice.get_voice_llm] = lambda: None
    replies: dict[str, dict[str, dict]] = {}
    fallback: dict[str, dict] = {}
    refusals: dict[str, dict] = {}

    def run(text, lang):
        r = client.post(f"/lines/{LINE}/voice", json={"text": text, "language": lang, "use_ai": False})
        assert r.status_code == 200, r.text
        return r.json()

    for lang, phrases in EXAMPLES.items():
        replies[lang] = {}
        for text in phrases:
            got = run(text, lang)
            assert got["status"] != "clarify" or got["intent"] == "unknown", (lang, text, got["say"])
            replies[lang][text] = got
        fallback[lang] = run(UNKNOWN, lang)
        refusals[lang] = run(REFUSALS[lang], lang)
        assert refusals[lang]["status"] == "refused", (lang, refusals[lang]["say"])

    raw = json.dumps({"examples": EXAMPLES, "replies": replies, "fallback": fallback,
                      "refusals": refusals}, ensure_ascii=False, indent=1)
    raw = raw.replace(str(LINE), "line-a1")
    for k, v in IDS.items():
        raw = raw.replace(str(k), v)
    data = json.loads(raw)
    # Live minutes in the demo are fixed, not "minutes since the generator ran".
    out = Path("apps/web/features/voice/demo-data.ts")
    out.write_text(
        "/** Generated by demo-data.gen.py from the real voice route and fixed rules over the demo line. Do not edit.\n"
        " *  Synthetic data, not plant records. */\n"
        'import type { VoiceLang, VoiceReply } from "./types";\n\n'
        f"export const DEMO_VOICE_LINE_ID = \"line-a1\";\n"
        f"export const DEMO_EXAMPLES: Record<VoiceLang, string[]> = {json.dumps(data['examples'], ensure_ascii=False, indent=1)};\n\n"
        f"export const DEMO_REPLIES: Record<VoiceLang, Record<string, VoiceReply>> = {json.dumps(data['replies'], ensure_ascii=False, indent=1)};\n\n"
        f"export const DEMO_FALLBACK: Record<VoiceLang, VoiceReply> = {json.dumps(data['fallback'], ensure_ascii=False, indent=1)};\n\n"
        f"export const DEMO_REFUSALS: Record<VoiceLang, VoiceReply> = {json.dumps(data['refusals'], ensure_ascii=False, indent=1)};\n",
        encoding="utf-8")
    print(f"wrote {out} ({sum(len(v) for v in replies.values())} replies)")


if __name__ == "__main__":
    main()
