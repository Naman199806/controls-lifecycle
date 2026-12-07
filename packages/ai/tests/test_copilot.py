import json

from ai.features.copilot import SYSTEM_PROMPT, answer
from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, ToolCall, Usage
from ai.features.copilot.tools import PlantContext, execute_tool
from parser import Device, StoreroomItem, match_installed_base


def dev(name, cat, series, slot=None, **kw):
    return Device(name=name, catalog_number=cat, series=series, raw_catalog_number=cat,
                  vendor="Rockwell Automation", firmware=None, parent=kw.get("parent"),
                  slot=slot, address=None, keying=None)


def item(cat, series, qty, bin_):
    return StoreroomItem(catalog_number=cat, raw_catalog_number=cat, series=series,
                         description=None, manufacturer="Rockwell Automation", qty_on_hand=qty,
                         bin_location=bin_, min_qty=None, unit_cost=None)


def make_ctx():
    devices = [dev("Filler_Drive_IO", "1756-IB16", "A", 3), dev("Line3_Ctrl", "1756-L61", "B", 0),
               dev("Mixer_Comm", "1756-EN2T", "D", 2)]
    items = [item("1756-IB16", "A", 2, "A-12"), item("1756-L61", "A", 1, "B-03")]
    return PlantContext(devices, items, match_installed_base(devices, items),
                        [{"device": "Filler_Drive_IO", "routine": "Main", "rung": 4}])


def tc(i, tool, **inp):
    return LLMResponse(tool_calls=[ToolCall(i, tool, inp)], stop_reason="tool_use",
                       usage=Usage(10, 2))


def final(text):
    return LLMResponse(text=text, usage=Usage(5, 5))


def test_spare_found_with_citations():
    llm = FakeLLM([tc("1", "spares_for", device_name="Filler_Drive_IO"),
                   final("Filler_Drive_IO has 2 in stock, bin A-12.")])
    out = answer(llm, "Spare for the filler drive IO?", make_ctx())
    assert "A-12" in out.text and not out.truncated
    assert out.citations == ["A-12", "Filler_Drive_IO"]
    assert [c.name for c in out.tool_calls_made] == ["spares_for"]
    assert out.usage.input_tokens == 15 and out.usage.output_tokens == 7
    # tool result fed back to the model
    last = llm.calls[1]["messages"][2]
    assert json.loads(last.tool_results[0].content)["qty_available"] == 2
    assert llm.calls[0]["system"] == SYSTEM_PROMPT


def test_series_mismatch_not_a_valid_spare():
    ctx = make_ctx()
    res = execute_tool(ctx, "spares_for", {"device_name": "Line3_Ctrl"})
    assert res["status"] == "series_mismatch" and res["valid_spare"] is False
    assert "not a valid spare" in res["note"]
    llm = FakeLLM([tc("1", "spares_for", device_name="Line3_Ctrl"),
                   final("Line3_Ctrl: stock is series A, not a valid spare for series B.")])
    out = answer(llm, "spare for Line3_Ctrl?", ctx)
    assert "not a valid spare" in out.text and "Line3_Ctrl" in out.citations


def test_no_data_case():
    ctx = make_ctx()
    assert execute_tool(ctx, "get_device", {"name": "Nope"})["found"] is False
    llm = FakeLLM([tc("1", "get_device", name="Nope"), final("That is not in the data.")])
    out = answer(llm, "What is Nope?", ctx)
    assert "not in the data" in out.text and out.citations == []


def test_unknown_tool_and_bad_input_recover():
    llm = FakeLLM([tc("1", "launch_missiles"), tc("2", "get_device", wrong=1),
                   tc("3", "get_device", name="Mixer_Comm"), final("Mixer_Comm is slot 2.")])
    out = answer(llm, "Mixer?", make_ctx())
    assert out.text == "Mixer_Comm is slot 2."
    msgs = llm.calls[-1]["messages"]  # the list is shared and grows; index the result turns
    r1, r2, r3 = (msgs[i].tool_results[0] for i in (2, 4, 6))
    assert r1.is_error and r2.is_error and r1.tool_call_id == "1"
    assert not r3.is_error
    assert len(out.tool_calls_made) == 3


def test_max_steps_cutoff():
    llm = FakeLLM([tc(str(i), "devices_without_spares") for i in range(3)])
    out = answer(llm, "?", make_ctx(), max_steps=3)
    assert out.truncated and "partial" in out.text and len(llm.calls) == 3


def test_tools_basics():
    ctx = make_ctx()
    assert execute_tool(ctx, "list_devices", {"filter": "1756-l61"})["count"] == 1
    assert execute_tool(ctx, "list_devices", {})["count"] == 3
    d = execute_tool(ctx, "get_device", {"name": "filler_drive_io"})
    assert d["logic_references"][0]["rung"] == 4
    c = execute_tool(ctx, "find_by_catalog", {"catalog_number": "1756-ib16/a"})
    assert c["installed"][0]["name"] == "Filler_Drive_IO" and c["stock"][0]["bin_location"] == "A-12"
    w = execute_tool(ctx, "devices_without_spares", {})
    assert {x["name"] for x in w["devices"]} == {"Line3_Ctrl", "Mixer_Comm"}
    json.dumps([w, c, d])


def test_system_prompt_rules():
    assert "not in the data" in SYSTEM_PROMPT and "safe to install" in SYSTEM_PROMPT
