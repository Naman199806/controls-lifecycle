"""The v1 contract (brief 296): export the OpenAPI document of /v1 and check that v1 only ever grows.

    python docs/api/export_v1.py            write docs/api/v1.openapi.json (the published reference) and its copy for the web page
    python docs/api/export_v1.py --check    fail if that file is stale, or if v1 broke a promise in v1.frozen.json
    python docs/api/export_v1.py --freeze   copy the current document to v1.frozen.json (do this when v1 changes ship)

"Breaking" means a client written against the frozen document could fail: a path, method, parameter, request or
response field removed or retyped; a response field that was always there becoming optional; an optional parameter or
request field becoming required; an enum value removed from a response; a new required parameter or request field.
Adding paths, optional parameters and response fields is fine.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
DOC = HERE / "v1.openapi.json"
WEB_COPY = HERE.parent.parent / "apps" / "web" / "features" / "developers" / "v1.openapi.json"   # the Developers page renders this
FROZEN = HERE / "v1.frozen.json"
METHODS = ("get", "post", "put", "patch", "delete")


def build_spec() -> dict[str, Any]:
    from fastapi import FastAPI

    from api.core.errors import install_error_handlers
    from api.routes.v1 import router

    app = FastAPI(title="Racklore API", version="1.0.0", description=(
        "The stable, versioned Racklore API. Authenticate with `X-API-Key: rk_live_...` (a key with `plant:read`, and "
        "`plant:write` for assets). Times are ISO 8601 UTC. Lists are cursor-paged. v1 only gains fields; it never loses "
        "or renames one."))
    install_error_handlers(app)
    app.include_router(router)
    return app.openapi()


def render(spec: dict[str, Any] | None = None) -> str:
    return json.dumps(spec or build_spec(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


# ---- compatibility ---------------------------------------------------------------------------------------------

def _resolve(doc: dict[str, Any], node: Any) -> Any:
    while isinstance(node, dict) and "$ref" in node:
        cur: Any = doc
        for part in node["$ref"].lstrip("#/").split("/"):
            cur = cur[part]
        node = cur
    return node


def _kind(doc: dict[str, Any], node: Any) -> Any:
    """What a client sees of a schema, as a comparable value (types, formats, items, nullability)."""
    node = _resolve(doc, node)
    if not isinstance(node, dict):
        return node
    if "anyOf" in node or "oneOf" in node:
        alts = [_kind(doc, a) for a in node.get("anyOf", node.get("oneOf", []))]
        return ("any", tuple(sorted(map(repr, alts))))
    out = {"type": node.get("type"), "format": node.get("format")}
    if node.get("type") == "array":
        out["items"] = _kind(doc, node.get("items", {}))
    return out


def _walk(old_doc, old, new_doc, new, where: str, *, response: bool, problems: list[str], depth: int = 0) -> None:
    old, new = _resolve(old_doc, old), _resolve(new_doc, new)
    if depth > 8 or not isinstance(old, dict) or not isinstance(new, dict):
        return
    if "anyOf" in old or "anyOf" in new:
        if _kind(old_doc, old) != _kind(new_doc, new):
            if not (response is False and _kind(old_doc, old) <= _kind(new_doc, new)):
                problems.append(f"{where}: type changed")
        return
    if old.get("type") != new.get("type") or old.get("format") != new.get("format"):
        problems.append(f"{where}: type changed from {old.get('type')}/{old.get('format')} to {new.get('type')}/{new.get('format')}")
        return
    if response and old.get("enum") and not set(old["enum"]) <= set(new.get("enum", old["enum"])):
        problems.append(f"{where}: enum value removed")
    if old.get("type") == "array":
        _walk(old_doc, old.get("items", {}), new_doc, new.get("items", {}), where + "[]", response=response,
              problems=problems, depth=depth + 1)
    op, np = old.get("properties", {}), new.get("properties", {})
    orq, nrq = set(old.get("required", [])), set(new.get("required", []))
    for name, sub in op.items():
        if name not in np:
            problems.append(f"{where}.{name}: removed")
            continue
        _walk(old_doc, sub, new_doc, np[name], f"{where}.{name}", response=response, problems=problems, depth=depth + 1)
    if response:
        for name in orq & set(op):
            if name in np and name not in nrq:
                problems.append(f"{where}.{name}: was always present, now optional")
    else:
        for name in nrq - orq:
            problems.append(f"{where}.{name}: new required request field")
        for name in orq & set(np):
            pass  # a field that was required and stays required is fine; one that became optional is fine too


def _json_schema(doc: dict[str, Any], content: dict[str, Any] | None) -> Any:
    return ((content or {}).get("application/json") or {}).get("schema")


def compat_problems(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    for path, item in old.get("paths", {}).items():
        for method in METHODS:
            if method not in item:
                continue
            tag = f"{method.upper()} {path}"
            nitem = new.get("paths", {}).get(path, {})
            if method not in nitem:
                problems.append(f"{tag}: removed")
                continue
            o, n = item[method], nitem[method]
            if o.get("operationId") != n.get("operationId"):
                problems.append(f"{tag}: operationId changed (the generated client names its methods after it)")
            oparams = {(p["in"], p["name"]): p for p in o.get("parameters", [])}
            nparams = {(p["in"], p["name"]): p for p in n.get("parameters", [])}
            for key, p in oparams.items():
                if key not in nparams:
                    problems.append(f"{tag}: parameter {key[1]} removed")
                    continue
                q = nparams[key]
                if _kind(old, p.get("schema", {})) != _kind(new, q.get("schema", {})):
                    problems.append(f"{tag}: parameter {key[1]} changed type")
                if q.get("required") and not p.get("required"):
                    problems.append(f"{tag}: parameter {key[1]} became required")
            for key, q in nparams.items():
                if key not in oparams and q.get("required"):
                    problems.append(f"{tag}: new required parameter {key[1]}")
            ob, nb = _json_schema(old, (o.get("requestBody") or {}).get("content")), _json_schema(new, (n.get("requestBody") or {}).get("content"))
            if ob is not None:
                if nb is None:
                    problems.append(f"{tag}: request body removed")
                else:
                    _walk(old, ob, new, nb, f"{tag} request", response=False, problems=problems)
            elif nb is not None and (n["requestBody"].get("required")):
                problems.append(f"{tag}: new required request body")
            for status, resp in o.get("responses", {}).items():
                if not status.startswith("2"):
                    continue
                nresp = n.get("responses", {}).get(status)
                if nresp is None:
                    problems.append(f"{tag}: response {status} removed")
                    continue
                os_, ns_ = _json_schema(old, resp.get("content")), _json_schema(new, nresp.get("content"))
                if os_ is not None:
                    if ns_ is None:
                        problems.append(f"{tag}: response {status} lost its body")
                    else:
                        _walk(old, os_, new, ns_, f"{tag} {status}", response=True, problems=problems)
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--freeze", action="store_true")
    args = ap.parse_args(argv)
    new = render()
    if args.freeze:
        FROZEN.write_text(new, encoding="utf-8", newline="\n")
        print(f"wrote {FROZEN}")
        return 0
    if args.check:
        bad = []
        for f in (DOC, WEB_COPY):
            if not f.exists() or f.read_text(encoding="utf-8") != new:
                bad.append(f"{f.relative_to(HERE.parent.parent).as_posix()} is stale: run `python docs/api/export_v1.py`")
        if FROZEN.exists():
            bad += compat_problems(json.loads(FROZEN.read_text(encoding="utf-8")), json.loads(new))
        print("\n".join(bad) if bad else "v1 contract is current and compatible")
        return 1 if bad else 0
    for f in (DOC, WEB_COPY):
        f.write_text(new, encoding="utf-8", newline="\n")
        print(f"wrote {f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
