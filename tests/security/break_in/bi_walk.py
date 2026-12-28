"""Turns every operation of ``contracts/openapi.json`` into attack requests, and judges the answers (brief 370).

No database and no network here, so the generator and the judge have their own tests that run anywhere. A request is
built twice: once with company B's ids and once with ids nobody has. If the two answers differ, the first one told the
caller that the id exists.
"""
from __future__ import annotations

import io
import json
import re
import uuid
import zipfile
from dataclasses import dataclass, field
from typing import Any, Callable

METHODS = ("get", "post", "put", "patch", "delete")
UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
TIME_RE = re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d(:\d\d(\.\d+)?)?(Z|[+-]\d\d:?\d\d)?")
_NOBODY = uuid.UUID("0badc0de-0000-4000-8000-000000000000")


def nobody(name: str) -> str:
    """The same made-up id for a name, every run: it belongs to nobody."""
    return str(uuid.uuid5(_NOBODY, name))


@dataclass(frozen=True)
class Operation:
    method: str
    path: str
    spec: dict = field(hash=False, compare=False)

    @property
    def key(self) -> str:
        return f"{self.method} {self.path}"


def operations(contract: dict) -> list[Operation]:
    return [Operation(m.upper(), path, op) for path, item in contract["paths"].items()
            for m, op in item.items() if m in METHODS]


@dataclass
class Request:
    method: str
    url: str
    params: dict[str, Any]
    json: Any = None
    files: dict | None = None
    data: dict | None = None
    sent: set[str] = field(default_factory=set)      # every id put into this request
    path_ids: int = 0
    other_ids: int = 0                               # ids in the query or the body

    def kwargs(self) -> dict[str, Any]:
        out: dict[str, Any] = {"params": self.params}
        if self.files is not None:
            out.update(files=self.files, data=self.data)
        elif self.json is not None:
            out["json"] = self.json
        return out


def is_id(name: str) -> bool:
    return name.endswith(("_id", "_ids"))


class Builder:
    """``path_id(name)`` and ``other_id(name)`` give the id to use for a name in the path, or elsewhere."""

    def __init__(self, contract: dict, path_id: Callable[[str], str], other_id: Callable[[str], str],
                 cursor: str | None = None):
        self.made = 0
        self.contract, self.path_id, self.other_id, self.cursor = contract, path_id, other_id, cursor

    def build(self, op: Operation) -> Request:
        req = Request(op.method, op.path, {})

        def take(name: str, source: Callable[[str], str]) -> str:
            value = source(name[:-1] if name.endswith("_ids") else name)
            req.sent.add(value)
            return value

        for p in op.spec.get("parameters", []):
            name, where, schema = p["name"], p["in"], p.get("schema", {})
            if where == "path":
                schema = self._resolve(schema)
                if schema.get("type") in ("integer", "number"):
                    value: Any = 1
                elif "enum" in schema:
                    value = schema["enum"][0]
                else:
                    value = take(name, self.path_id)
                    req.path_ids += 1
                req.url = req.url.replace("{%s}" % name, str(value))
            elif where == "query":
                if name == "cursor":
                    if self.cursor:
                        req.params[name] = self.cursor
                elif is_id(name):
                    req.params[name] = take(name, self.other_id)
                    req.other_ids += 1
                elif p.get("required"):
                    req.params[name] = self._value(name, schema, req, take, 0)
        content = op.spec.get("requestBody", {}).get("content", {})
        if "application/json" in content:
            req.json = self._value("body", content["application/json"].get("schema", {}), req, take, 0)
        elif "multipart/form-data" in content:
            schema = self._resolve(content["multipart/form-data"].get("schema", {}))
            req.files, req.data = {}, {}
            for name, sub in schema.get("properties", {}).items():
                sub = self._resolve(sub)
                if sub.get("format") == "binary" or "contentMediaType" in sub:
                    req.files[name] = ("sample.csv", b"name,value\nsample,1\n", "text/csv")
                elif is_id(name):
                    req.data[name] = take(name, self.other_id)
                    req.other_ids += 1
                elif name in schema.get("required", []):
                    req.data[name] = str(self._value(name, sub, req, take, 0))
        return req

    def _resolve(self, schema: dict) -> dict:
        while True:
            if "$ref" in schema:
                node: Any = self.contract
                for part in schema["$ref"].lstrip("#/").split("/"):
                    node = node[part]
                schema = node
                continue
            options = schema.get("anyOf") or schema.get("oneOf")
            if options:
                schema = next((o for o in options if o.get("type") != "null"), options[0])
                continue
            if "allOf" in schema and len(schema["allOf"]) == 1:
                schema = schema["allOf"][0]
                continue
            return schema

    def _wants(self, name: str, schema: dict, depth: int = 0) -> bool:
        """Whether an optional field holds an id somewhere, so it must be filled."""
        if is_id(name):
            return True
        schema = self._resolve(schema)
        if depth > 3:
            return False
        if schema.get("type") == "array":
            return self._wants("", schema.get("items", {}), depth + 1)
        return any(self._wants(k, v, depth + 1) for k, v in schema.get("properties", {}).items())

    def _value(self, name: str, schema: dict, req: Request, take, depth: int) -> Any:
        schema = self._resolve(schema)
        if is_id(name) and schema.get("type") in (None, "string"):
            req.other_ids += 1
            return take(name, self.other_id)
        if "const" in schema:
            return schema["const"]
        if "enum" in schema:
            return schema["enum"][0]
        kind = schema.get("type")
        if kind == "object" or "properties" in schema:
            required = set(schema.get("required", []))
            return {k: self._value(k, v, req, take, depth + 1) for k, v in schema.get("properties", {}).items()
                    if k in required or (depth < 4 and self._wants(k, v))}
        if kind == "array":
            count = schema.get("minItems", 1 if depth < 4 else 0)
            item = name[:-1] if name.endswith("_ids") else name
            return [self._value(item, schema.get("items", {}), req, take, depth + 1) for _ in range(min(count, 3))]
        if kind == "boolean":
            return False
        if kind in ("integer", "number"):
            low = schema.get("minimum", schema.get("exclusiveMinimum", 0) + 1 if "exclusiveMinimum" in schema else 1)
            return int(low) if kind == "integer" else float(low)
        fmt = schema.get("format")
        if fmt == "uuid":
            req.other_ids += 1
            return take(name + "_id", self.other_id)
        fixed = {"date": "2026-12-01", "date-time": "2026-12-01T10:00:00Z", "email": "sample@sample.example",
                 "uri": "https://sample.invalid/x", "time": "10:00:00"}.get(fmt or "")
        if fixed:
            return fixed
        low, high = schema.get("minLength", 0), schema.get("maxLength", 10_000)
        for text in ("sample", "2026-12-01", "en", "S1", "10:00", "https://sample.invalid", "a", "#000000"):
            text = text.ljust(low, "a")[:high]
            if "pattern" not in schema or re.search(schema["pattern"], text):
                if text.startswith("sample") and "pattern" not in schema and high >= 20:
                    self.made += 1                  # a new name each time: "already exists" is not an answer about ids
                    text = f"sample-{uuid.uuid4().hex[:8]}"
                return text
        return "sample".ljust(low, "a")[:high]


# ---- judging ------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Answer:
    status: int
    body: bytes
    content_type: str = ""
    seconds: float = 0.0

    def text(self) -> str:
        """The body as text, zip members unpacked (an export or a spreadsheet hides words from a byte search)."""
        if self.body[:2] == b"PK":
            try:
                with zipfile.ZipFile(io.BytesIO(self.body)) as z:
                    return "\n".join(z.read(n)[:5_000_000].decode("utf-8", "replace") for n in z.namelist()[:200])
            except zipfile.BadZipFile:
                pass
        return self.body.decode("utf-8", "replace")


def leaked(answer: Answer, request: Request, victim_ids: frozenset[str], mark: str) -> list[str]:
    """What of company B's is in the answer and was not in the question."""
    text = answer.text()
    found = [mark] if mark in text else []
    seen = {u.lower() for u in UUID_RE.findall(text)}
    sent = {s.lower() for s in request.sent}
    return found + sorted((seen & victim_ids) - sent)[:3]


def _shape(value: Any, counts: bool) -> Any:
    if isinstance(value, dict):
        return {k: _shape(v, counts) for k, v in sorted(value.items()) if k != "request_id"}
    if isinstance(value, list):
        if not counts:               # a write grows its own lists: the length says nothing about the id
            return "list"
        return [len(value)] + ([_shape(value[0], counts)] if value else [])
    return type(value).__name__


def _clean(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items() if k != "request_id"}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    if isinstance(value, str):
        return re.sub(r"sample-[0-9a-f]{8}", "sample", TIME_RE.sub("<time>", UUID_RE.sub("<id>", value)))
    return value


def signature(answer: Answer, *, counts: bool = True) -> tuple:
    """What a caller can tell apart. A success is compared by its shape; a refusal by every word of it."""
    ok = 200 <= answer.status < 300
    try:
        body = json.loads(answer.body)
    except ValueError:
        if ok:
            return (answer.status, "binary", answer.content_type.split(";")[0])
        return (answer.status, _clean(answer.text()))
    return (answer.status, json.dumps(_shape(body, counts) if ok else _clean(body), sort_keys=True, default=str))


def slower(first: float, second: float) -> bool:
    """A difference a caller could time: a quarter of a second more, and three times as long."""
    return first > second + 0.25 and first > 3 * second


__all__ = ["Answer", "Builder", "Operation", "Request", "UUID_RE", "is_id", "leaked", "nobody", "operations",
           "signature", "slower"]
