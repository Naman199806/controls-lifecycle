"""The /v1 contract (brief 296): the published document is current, and v1 only ever grows.

docs/api/v1.frozen.json is the promise made to clients. Removing or retyping anything in it fails here; adding is fine.
After additive changes ship: `python docs/api/export_v1.py && python docs/api/export_v1.py --freeze`.
"""
import copy
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("export_v1", ROOT / "docs" / "api" / "export_v1.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

FROZEN = json.loads((ROOT / "docs" / "api" / "v1.frozen.json").read_text(encoding="utf-8"))
CURRENT = mod.build_spec()


def test_published_reference_is_current():
    assert mod.main(["--check"]) == 0


def test_the_frozen_promise_still_holds():
    assert mod.compat_problems(FROZEN, json.loads(mod.render(CURRENT))) == []


def test_every_v1_path_is_versioned_and_every_operation_has_a_stable_id():
    ids = []
    for path, item in CURRENT["paths"].items():
        assert path.startswith("/v1/"), path
        for op in item.values():
            assert op["operationId"].startswith("v1_") and op.get("summary"), (path, op.get("operationId"))
            ids.append(op["operationId"])
    assert len(ids) == len(set(ids))


def test_adding_is_allowed():
    new = copy.deepcopy(FROZEN)
    new["paths"]["/v1/extra"] = {"get": {"operationId": "v1_extra", "responses": {"200": {"description": "ok"}}}}
    new["components"]["schemas"]["V1StopOut"]["properties"]["new_field"] = {"type": "string"}
    new["paths"]["/v1/stops"]["get"]["parameters"].append(
        {"in": "query", "name": "extra", "required": False, "schema": {"type": "string"}})
    assert mod.compat_problems(FROZEN, new) == []


def _mutated(fn):
    new = copy.deepcopy(FROZEN)
    fn(new)
    return mod.compat_problems(FROZEN, new)


@pytest.mark.parametrize("name,change,expect", [
    ("path removed", lambda d: d["paths"].pop("/v1/stops"), "GET /v1/stops: removed"),
    ("method removed", lambda d: d["paths"]["/v1/assets"].pop("post"), "POST /v1/assets: removed"),
    ("operation renamed", lambda d: d["paths"]["/v1/stops"]["get"].update(operationId="v1_stops"), "operationId changed"),
    ("response field removed", lambda d: d["components"]["schemas"]["V1StopOut"]["properties"].pop("started_at"), "started_at: removed"),
    ("response field retyped", lambda d: d["components"]["schemas"]["V1StopOut"]["properties"]["duration_seconds"].update(type="string"), "type changed"),
    ("response field optional", lambda d: d["components"]["schemas"]["V1StopOut"]["required"].remove("started_at"), "now optional"),
    ("enum value removed", lambda d: d["components"]["schemas"]["V1HandoverOut"]["properties"]["status"]["enum"].pop(), "enum value removed"),
    ("param removed", lambda d: d["paths"]["/v1/stops"]["get"]["parameters"].pop(0), "removed"),
    ("param now required", lambda d: d["paths"]["/v1/stops"]["get"]["parameters"][0].update(required=True), "became required"),
    ("new required param", lambda d: d["paths"]["/v1/stops"]["get"]["parameters"].append(
        {"in": "query", "name": "must", "required": True, "schema": {"type": "string"}}), "new required parameter"),
    ("request field removed", lambda d: d["components"]["schemas"]["V1AssetIn"]["properties"].pop("name"), "name: removed"),
    ("new required request field", lambda d: d["components"]["schemas"]["V1AssetIn"]["required"].append("manufacturer"), "new required request field"),
])
def test_breaking_changes_are_caught(name, change, expect):
    problems = _mutated(change)
    assert any(expect in p for p in problems), (name, problems)
