import io
import json

import pytest
from PIL import Image

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, ToolCall
from api.deps import get_llm_dep
from api.main import app

CSV = (
    b"Part Number,Description,Mfr,On Hand,Bin,Min,Unit Cost\n"
    b"1756-IB16/A,16pt DC input,Allen-Bradley,2,A-01-02,1,$450.00\n"
    b"1756-L61/B,ControlLogix,Rockwell Automation,0,A-02-01,1,\n"
    b"1756-PA72,power supply,Rockwell,abc,A-03-01,,\n"
)

def _picture(fmt: str) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (2, 2), (9, 9, 9)).save(out, fmt)
    return out.getvalue()


PNG = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x02'
       b'\x08\x02\x00\x00\x00\xfd\xd4\x9as\x00\x00\x00\x12IDATx\x9cc\xe4\xe4\xe4d'
       b'```b\x00\x03\x00\x01n\x00\x1fP\x98V\xb5\x00\x00\x00\x00IEND\xae'
       b'B`\x82')  # a real 2x2 picture: a broken one is refused
JPEG = _picture("JPEG")
WEBP = (b'RIFF$\x00\x00\x00WEBPVP8 \x18\x00\x00\x000\x01\x00\x9d'
       b'\x01*\x02\x00\x02\x00\x01@&%\xa4\x00\x03p\x00\xfe\xfc\xca\xb0\x00')

DEVICE = {
    "name": "Slot1_DI", "catalog_number": "1756-IB16", "series": "A",
    "raw_catalog_number": "1756-IB16/A", "vendor": "Rockwell Automation", "firmware": None,
    "parent": "Local", "slot": 1, "address": None, "keying": None,
    "inhibited": False, "is_controller": False,
}
ITEM = {
    "catalog_number": "1756-IB16", "series": "A", "raw_catalog_number": "1756-IB16/A",
    "description": "16pt DC input", "manufacturer": "Rockwell Automation", "qty_on_hand": 2,
    "bin_location": "A-01-02", "min_qty": 1, "unit_cost": "450.00",
}


@pytest.fixture
def fake_llm():
    def install(responses):
        llm = FakeLLM(responses)
        app.dependency_overrides[get_llm_dep] = lambda: llm
        return llm
    yield install
    app.dependency_overrides.pop(get_llm_dep, None)


# ---------- /storeroom/import ----------

def _csv(client, headers, name="stock.csv", data=CSV):
    return client.post("/storeroom/import", headers=headers, files={"file": (name, data, "text/csv")})


def test_storeroom_happy(client, headers):
    r = _csv(client, headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert [i["catalog_number"] for i in body["items"]] == ["1756-IB16", "1756-L61"]
    first = body["items"][0]
    assert first["series"] == "A" and first["qty_on_hand"] == 2 and first["unit_cost"] == "450.00"
    assert body["items"][1]["unit_cost"] is None
    assert body["rejected"] == [{"row": 4, "reason": body["rejected"][0]["reason"]}]
    assert isinstance(body["rejected"][0]["reason"], str) and body["rejected"][0]["reason"]


def test_storeroom_requires_auth(client):
    assert _csv(client, {}).status_code == 401


def test_storeroom_wrong_extension_415(client, headers):
    assert _csv(client, headers, name="stock.xlsx").status_code == 415


def test_storeroom_empty_or_bad_headers_422(client, headers):
    assert _csv(client, headers, data=b"").status_code == 422
    assert _csv(client, headers, data=b"foo,bar\n1,2\n").status_code == 422


def test_storeroom_no_multipart_400(client, headers):
    assert client.post("/storeroom/import", headers=headers, json={}).status_code == 400


def test_storeroom_too_large_413(client, headers):
    big = b"Part Number,On Hand\n" + b"1756-IB16,1\n" * (25 * 1024 * 1024 // 12 + 10)
    assert _csv(client, headers, data=big).status_code == 413


# ---------- /match ----------

def test_match_exact_and_no_spare(client, headers):
    other = dict(DEVICE, name="Slot2", catalog_number="1756-OB16E", raw_catalog_number="1756-OB16E/A")
    r = client.post("/match", headers=headers, json={"devices": [DEVICE, other], "items": [ITEM]})
    assert r.status_code == 200, r.text
    m = r.json()["matches"]
    assert [x["match_type"] for x in m] == ["exact", "no_spare"]
    assert m[0]["device_name"] == "Slot1_DI" and m[0]["qty_available"] == 2 and m[0]["bins"] == ["A-01-02"]
    assert set(m[0]) == {"device_name", "catalog_number", "series", "match_type", "qty_available",
                         "bins", "mismatch_series", "mismatch_qty", "mismatch_bins"}


def test_match_series_mismatch(client, headers):
    dev = dict(DEVICE, series="B", raw_catalog_number="1756-IB16/B")
    m = client.post("/match", headers=headers, json={"devices": [dev], "items": [ITEM]}).json()["matches"][0]
    assert m["match_type"] == "series_mismatch" and m["qty_available"] == 0
    assert m["mismatch_series"] == ["A"] and m["mismatch_qty"] == 2


def test_match_accepts_null_vendor_and_bad_body(client, headers):
    dev = dict(DEVICE, vendor=None)
    assert client.post("/match", headers=headers, json={"devices": [dev], "items": []}).status_code == 200
    r = client.post("/match", headers=headers, json={"devices": "nope", "items": []})
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)


def test_match_auth_and_cap(client, headers):
    assert client.post("/match", json={"devices": [], "items": []}).status_code == 401
    devs = [DEVICE] * 5001
    assert client.post("/match", headers=headers, json={"devices": devs, "items": []}).status_code == 422


# ---------- /nameplate ----------

REPLY = {
    "manufacturer": "Allen-Bradley", "catalog_number": "1756-IB16/A", "product_type": "plc_module",
    "serial_number": "ABC123", "field_confidence": {"catalog_number": 0.9}, "overall_confidence": 0.85,
    "unreadable_fields": ["firmware"], "notes": "label scuffed",
}


def _np(client, headers, data=PNG, name="plate.png", ctype="image/png", form=None):
    return client.post("/nameplate", headers=headers, data=form or {}, files={"file": (name, data, ctype)})


def test_nameplate_happy(client, headers, fake_llm):
    llm = fake_llm([LLMResponse(text=json.dumps(REPLY))])
    r = _np(client, headers, form={"hint": "ControlLogix rack"})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["catalog_number"] == "1756-IB16/A" and b["catalog_number_normalized"] == "1756-IB16"
    assert b["series"] == "A" and b["manufacturer"] == "Rockwell Automation"
    assert b["confidence"] == {"catalog_number": 0.9}
    assert b["overall_confidence"] == 0.85 and b["unreadable_fields"] == ["firmware"]
    assert b["notes"] == ["label scuffed"]
    assert "ControlLogix rack" in llm.calls[0]["messages"][0].text
    assert llm.calls[0]["messages"][0].images[0].media_type == "image/png"


def test_nameplate_accepts_jpeg_and_webp(client, headers, fake_llm):
    llm = fake_llm([LLMResponse(text=json.dumps(REPLY)), LLMResponse(text=json.dumps(REPLY))])
    assert _np(client, headers, JPEG, "a.jpg", "image/jpeg").status_code == 200
    assert _np(client, headers, WEBP, "a.webp", "image/webp").status_code == 200
    assert [c["messages"][0].images[0].media_type for c in llm.calls] == ["image/jpeg", "image/webp"]


def test_nameplate_warnings_go_to_notes(client, headers, fake_llm):
    bad = dict(REPLY, manufacturer="Siemens", notes=None)
    fake_llm([LLMResponse(text=json.dumps(bad))])
    notes = _np(client, headers).json()["notes"]
    assert notes and "disagrees" in notes[0]


def test_nameplate_null_fields(client, headers, fake_llm):
    fake_llm([LLMResponse(text=json.dumps({"overall_confidence": 0.1, "notes": None}))])
    b = _np(client, headers).json()
    assert b["catalog_number"] is None and b["notes"] == [] and b["confidence"] == {}


def test_nameplate_not_an_image_415(client, headers, fake_llm):
    fake_llm([])
    assert _np(client, headers, b"hello world", "plate.png", "image/png").status_code == 415
    assert _np(client, headers, _picture("GIF"), "plate.gif", "image/gif").status_code == 415


def test_nameplate_too_large_413(client, headers, fake_llm):
    fake_llm([])
    assert _np(client, headers, PNG + b"\x00" * (10 * 1024 * 1024)).status_code == 413


def test_nameplate_auth_and_missing_file(client, fake_llm):
    fake_llm([])
    assert client.post("/nameplate", files={"file": ("a.png", PNG, "image/png")}).status_code == 401
    r = client.post("/nameplate", headers={"X-API-Key": "secret"}, data={"hint": "x"})
    assert r.status_code == 400


def test_nameplate_model_garbage_502(client, headers, fake_llm):
    fake_llm([LLMResponse(text="nope"), LLMResponse(text="still nope")])
    r = _np(client, headers)
    assert r.status_code == 502 and isinstance(r.json()["detail"], str)


def test_nameplate_503_when_unconfigured(client, headers, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("OPENAI_API_KEY missing")
    monkeypatch.setattr("api.deps.get_llm", boom)
    r = _np(client, headers)
    assert r.status_code == 503 and r.json()["detail"] == "AI provider not configured"


# ---------- /copilot/ask ----------

def test_copilot_happy_with_tool_call(client, headers, fake_llm):
    llm = fake_llm([
        LLMResponse(text="", tool_calls=[ToolCall("t1", "get_device", {"name": "Slot1_DI"})]),
        LLMResponse(text="Slot1_DI is a 1756-IB16/A."),
    ])
    r = client.post("/copilot/ask", headers=headers, json={
        "question": "What is Slot1_DI?", "devices": [DEVICE], "items": [ITEM],
        "history": [{"role": "user", "text": "hi"}, {"role": "assistant", "text": "hello"}],
    })
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["text"] == "Slot1_DI is a 1756-IB16/A."
    assert b["tool_calls_made"] == ["get_device"]
    assert isinstance(b["citations"], list) and all(isinstance(c, str) for c in b["citations"])
    first = llm.calls[0]["messages"]
    assert [m.role for m in first[:2]] == ["user", "assistant"] and first[0].text == "hi"


def test_copilot_minimal_body(client, headers, fake_llm):
    fake_llm([LLMResponse(text="ok")])
    r = client.post("/copilot/ask", headers=headers, json={"question": "hi", "devices": []})
    assert r.status_code == 200 and r.json()["tool_calls_made"] == []


def test_copilot_validation(client, headers, fake_llm):
    fake_llm([])
    url = "/copilot/ask"
    assert client.post(url, headers=headers, json={"question": "x" * 2001, "devices": []}).status_code == 422
    assert client.post(url, headers=headers, json={"question": "", "devices": []}).status_code == 422
    assert client.post(url, headers=headers, json={"devices": []}).status_code == 422
    big = {"question": "q", "devices": [DEVICE] * 5001}
    assert client.post(url, headers=headers, json=big).status_code == 422
    bad_hist = {"question": "q", "devices": [], "history": [{"role": "system", "text": "x"}]}
    assert client.post(url, headers=headers, json=bad_hist).status_code == 422


def test_copilot_auth(client, fake_llm):
    fake_llm([])
    assert client.post("/copilot/ask", json={"question": "q", "devices": []}).status_code == 401


def test_copilot_503_when_unconfigured(client, headers, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no provider")
    monkeypatch.setattr("api.deps.get_llm", boom)
    r = client.post("/copilot/ask", headers=headers, json={"question": "q", "devices": []})
    assert r.status_code == 503 and r.json()["detail"] == "AI provider not configured"


def test_copilot_llm_failure_is_500_without_trace(client, headers, fake_llm):
    fake_llm([])  # FakeLLM raises AssertionError when it runs dry
    r = client.post("/copilot/ask", headers=headers, json={"question": "q", "devices": []})
    assert r.status_code == 500 and r.json()["detail"] == "Internal error"


def test_validation_errors_are_detail_strings(client, headers):
    app.dependency_overrides[get_llm_dep] = lambda: FakeLLM([])
    try:
        r = client.post("/copilot/ask", headers=headers, json={"devices": []})
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)
