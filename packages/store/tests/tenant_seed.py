"""Seed one synthetic row in EVERY tenant table, straight from the database schema (brief 303).

A tenant table is any table in ``public`` with a ``tenant_id`` column (``job_status`` and ``job_idempotency`` call it
``tenant``). Nothing is listed by hand: a new table is picked up by the next run, and if it cannot be seeded the test
fails and names it, so no table ships without somebody looking at how it is exported and deleted. Values are read off
the column types, the foreign keys and the check constraints; ``OVERRIDES`` holds the few the schema cannot tell.
All data is synthetic sample data.
"""
from __future__ import annotations

import itertools
import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from store.tenant_export import tenant_tables

NOW: datetime   # set by seed(): the clock is read when a test seeds, never at import (brief 320)
_counter = itertools.count(1)

def _hex64(ctx, tenant):
    return uuid.uuid4().hex + uuid.uuid4().hex


def _other_user(ctx, tenant):
    return str(uuid.UUID(int=uuid.UUID(str(ctx["user"][tenant])).int ^ 1))


def _fresh(ctx, tenant):
    return str(uuid.uuid4())


def _parent(table: str, column: str = "id"):
    return lambda ctx, tenant: ctx["rows"][(table, tenant)][column]


#: these point at a SECOND row of their parent (from/to), which is not seeded; their foreign keys are not checked here
LOOSE_PARENTS = {"layout_link", "plc_change", "one_on_one"}

_SOURCES = json.dumps([{"kind": "electrical", "description": "Sample", "isolation_point": "Panel 1"}])

#: table -> column -> value (or a callable taking the seeding context). Only what the schema cannot say by itself.
OVERRIDES: dict[str, dict[str, Any]] = {
    "access_link": {"token_hash": _hex64},
    "api_key": {"hash": _hex64},
    "change_request_item": {"sha256": _hex64},
    "contribution_note": {"period": "2026-Q4"},
    "embed_token": {"scope": "line", "machine_id": None, "token_hash": _hex64},
    "fault_fix": {"cause": "Sample cause"},
    "hmi_view_token": {"token_hash": _hex64},
    "integration": {"secret_ref": None, "status": "disconnected"},
    "kpi_custom": {"definition": "A synthetic sample definition.", "key": lambda ctx, t: "custom_" + uuid.uuid4().hex[:10]},
    "layout_link": {"from_item": _parent("layout_item"), "to_item": _fresh},
    "line_area": {"areas": "[]"},
    "line_view": {"position": "{0,1,2}", "target": "{0,0,0}"},
    "machine_part_place": {"x": 0, "y": 0, "z": 0},
    "line_draft_layout": {"order_entries": "[]", "sizes": "[]"},
    "library_item": {"scope": "line", "scope_id": _parent("line"), "line_id": _parent("line"), "machine_id": None},
    "library_revision": {"sha256": _hex64},
    "loss_fault_map": {"machine_id": _parent("machine"), "model": None},
    "loto_record": {"energy_sources": _SOURCES},
    "loto_template": {"energy_sources": _SOURCES},
    "manual_passage": {"embedding": "[1,0,0]"},
    "machine_tag": {"token": lambda ctx, t: uuid.uuid4().hex},
    "moc_link": {"plc_change_id": None, "parameter_id": None, "library_revision_id": None,
                 "project_id": _parent("project")},
    "moc_request": {"ref": "MOC-0001"},
    "notification_delivery": {"oem_org_id": None},
    "one_on_one": {"leader_id": lambda ctx, t: str(ctx["user"][t]), "report_id": _other_user},
    "partner_connection": {"secret_ref": None, "status": "disconnected"},
    "partner_object_link": {"object_kind": "material", "machine_id": None, "storeroom_item_id": _parent("storeroom_item")},
    "partner_revision": {"url": None},
    "pilot_criteria": {"position": 1},
    "plan_quote": {"lines": 1, "number": lambda ctx, t: "Q-20260101-" + uuid.uuid4().hex[:6].upper()},
    "plc_change": {"from_version_id": _parent("plc_version"), "to_version_id": _fresh},
    "plc_change_link": {"incident_id": _parent("incident"), "problem_report_id": None},
    "pm_recommendation": {"rule_id": "PM-R1"},
    "process_event": {"rule_id": "nelson_1"},
    "round_trend_link": {"ticket_id": _parent("ticket"), "project_id": None},
    "routing_rule": {"kinds": lambda ctx, t: ["work_order"]},
    "sandbox_session": {"token_hash": _hex64, "created_at": lambda ctx, t: NOW,
                        "expires_at": lambda ctx, t: NOW + timedelta(hours=1)},
    "suggestion": {"action": json.dumps({"href": "/home", "label": "Open"})},
    "table_mapping": {"signature": lambda ctx, t: uuid.uuid4().hex},
    "tenant_invite": {"token_hash": _hex64},
    "weekly_review_snapshot": {"window_from": lambda ctx, t: NOW - timedelta(days=7),
                               "window_to": lambda ctx, t: NOW},
}


class Schema:
    def __init__(self, conn) -> None:
        self.tables = tenant_tables(conn)                     # name -> tenant column
        self.columns: dict[str, list[Any]] = {}
        for r in conn.execute(text("""
            select c.relname as tbl, a.attname as name, format_type(a.atttypid, a.atttypmod) as type,
                   a.attnotnull as notnull, (a.atthasdef or a.attidentity <> '') as has_default,
                   a.attgenerated <> '' as generated
              from pg_attribute a join pg_class c on c.oid = a.attrelid join pg_namespace n on n.oid = c.relnamespace
             where n.nspname = 'public' and a.attnum > 0 and not a.attisdropped and c.relkind in ('r', 'p')
             order by c.relname, a.attnum""")):
            self.columns.setdefault(r.tbl, []).append(r)
        self.fks: dict[str, list[tuple[list[str], str, list[str]]]] = {}
        for r in conn.execute(text("""
            select k.conrelid::regclass::text as tbl, k.confrelid::regclass::text as ref,
                   (select array_agg(a.attname order by u.o) from unnest(k.conkey) with ordinality u(n, o)
                      join pg_attribute a on a.attrelid = k.conrelid and a.attnum = u.n) as cols,
                   (select array_agg(a.attname order by u.o) from unnest(k.confkey) with ordinality u(n, o)
                      join pg_attribute a on a.attrelid = k.confrelid and a.attnum = u.n) as refcols
              from pg_constraint k where k.contype = 'f' and k.conparentid = 0
               and k.connamespace = 'public'::regnamespace""")):
            self.fks.setdefault(r.tbl, []).append((list(r.cols), r.ref, list(r.refcols)))
        self.checks: dict[str, str] = {}
        for r in conn.execute(text("""
            select conrelid::regclass::text as tbl, string_agg(pg_get_constraintdef(oid), ' ; ') as d
              from pg_constraint where contype = 'c' and connamespace = 'public'::regnamespace group by 1""")):
            self.checks[r.tbl] = r.d

    def order(self) -> list[str]:
        """Parents before children. A cycle is broken at a nullable foreign key."""
        done: list[str] = []
        seen: set[str] = set()

        def needs(t: str) -> set[str]:
            nullable = {c.name for c in self.columns[t] if not c.notnull}
            return {ref for cols, ref, _ in self.fks.get(t, [])
                    if ref in self.tables and ref != t and not set(cols) - {self.tables[t]} <= nullable}

        def visit(t: str, stack: tuple[str, ...]) -> None:
            if t in seen or t in stack:
                return
            soft = {ref for _, ref, _ in self.fks.get(t, []) if ref in self.tables and ref != t}
            for ref in sorted(needs(t)) + sorted(soft - needs(t)):
                visit(ref, stack + (t,))
            seen.add(t)
            done.append(t)

        for t in sorted(self.tables):
            visit(t, ())
        return done


def _allowed(check: str, col: str) -> list[str]:
    """Values a check constraint allows for ``col``: ``col = ANY (ARRAY['a', ...])`` or ``col = 'a'``."""
    out: list[str] = []
    for m in re.finditer(rf"\(?\b{col}\b\)?(?:::\w+)? = ANY \(\(?ARRAY\[(.*?)\]", check):
        out += re.findall(r"'((?:[^']|'')*)'", m.group(1))
    out += re.findall(rf"\(\b{col}\b = '([^']*)'::text\)", check)
    return list(dict.fromkeys(out))


def _value(schema: Schema, table: str, col, attempt: int, ctx: dict) -> Any:
    n = next(_counter)
    kind = col.type
    check = schema.checks.get(table, "")
    allowed = _allowed(check, col.name)
    if allowed:
        return allowed[attempt % len(allowed)]
    if kind.endswith("[]"):
        base = kind[:-2]
        if base.startswith("uuid"):
            return [str(uuid.uuid4())]
        if base in ("integer", "smallint", "bigint"):
            return [1]
        m = re.search(rf"{col.name} <@ ARRAY\['([^']*)'", check)
        return [m.group(1)] if m else ["sample"]
    if kind == "uuid":
        return str(uuid.uuid4())
    if kind in ("integer", "smallint", "bigint") or kind.startswith("numeric"):
        low = re.search(rf"\b{col.name}\b >= \(?'?(-?\d+)", check)
        base = max(int(low.group(1)), 1) if low else 1
        return [base, 0, base + 1, 7, 30, 400, 1000][attempt % 7]
    if kind == "double precision" or kind == "real":
        return [1.0, 0.0, 2.0][attempt % 3]
    if kind == "boolean":
        return attempt % 2 == 1
    if kind.startswith("timestamp"):
        later = re.search(r"(end|until|expires|to_|finish|done|closed|resolved)", col.name)
        return NOW + timedelta(days=8) if later else NOW - timedelta(minutes=(attempt % 3) + 1)
    if kind == "date":
        return (NOW + timedelta(days=1)).date() if re.search(r"(end|until|to)", col.name) else (
            NOW - timedelta(days=NOW.weekday())).date()
    if kind.startswith("time"):
        return "06:00" if "start" in col.name else "14:00"
    if kind in ("jsonb", "json"):
        return json.dumps([] if f"jsonb_typeof({col.name}) = 'array'" in check else {})
    if kind == "bytea":
        return b"sample"
    if kind.startswith("vector"):
        return None
    if kind == "interval":
        return "1 hour"
    if kind in ("inet", "cidr"):
        return "10.0.0.1"
    shapes = [f"sample {n}", f"sample-{n}", f"sample_{n}", "a" * 64, f"{n:08d}", "a" * 8, f"s{n}.example.com",
              f"https://example.com/{n}", f"sample{n}@example.com", "sha256:" + "a" * 64, "en", "UTC", "#112233",
              "image/png", f"SAMPLE-{n}", "env:CHAT_SAMPLE", "1.0.0", "USD", "06:00", "2026-W01", "a.b"]
    return shapes[attempt % len(shapes)]


def _row(schema: Schema, table: str, tenant: uuid.UUID, attempt: int, fill_all: bool, ctx: dict) -> dict[str, Any]:
    cols = {c.name: c for c in schema.columns[table] if not c.generated}
    tcol = schema.tables[table]
    row: dict[str, Any] = {tcol: str(tenant)}
    for fk_cols, ref, ref_cols in schema.fks.get(table, []):
        wanted = [c for c in fk_cols if c != tcol]
        if not wanted or ref == "tenant":
            continue
        required = any(cols[c].notnull and not cols[c].has_default for c in wanted)
        if not required and not fill_all:
            continue
        if ref == "auth.users":
            for c in wanted:
                row[c] = str(ctx["user"][tenant])
            continue
        parent = ctx["rows"].get((ref, tenant)) or ctx["shared"].get(ref)
        if parent is None:
            continue
        for c, rc in zip(fk_cols, ref_cols):
            if c != tcol:
                row[c] = parent.get(rc)
    for name, col in cols.items():
        if name in row:
            continue
        if (col.notnull and not col.has_default) or (fill_all and not col.notnull and not col.has_default
                                                       and not any(name in f[0] for f in schema.fks.get(table, []))):
            row[name] = _value(schema, table, col, attempt, ctx)
    for name, v in OVERRIDES.get(table, {}).items():
        row[name] = v(ctx, tenant) if callable(v) else v
    return row


def _insert(conn, schema: Schema, table: str, row: dict[str, Any]) -> dict[str, Any]:
    types = {c.name: c.type for c in schema.columns[table]}
    names = ", ".join(f'"{k}"' for k in row)
    marks = ", ".join(f"cast(:p{i} as {types[k]})" for i, k in enumerate(row))
    params = {f"p{i}": v for i, v in enumerate(row.values())}
    got = conn.execute(text(f'insert into "{table}" ({names}) values ({marks}) returning *'), params).one()
    return {k: (str(v) if isinstance(v, uuid.UUID) else v) for k, v in got._mapping.items()}


def seed(engine, tenants: list[tuple[uuid.UUID, uuid.UUID]]) -> tuple[Schema, dict[str, str]]:
    """One row per tenant table per tenant. ``tenants`` = [(tenant_id, owner_id)] that already exist.
    Returns the schema and {table: last error} for tables that could not be seeded."""
    global NOW
    NOW = datetime.now(timezone.utc).replace(microsecond=0)
    failed: dict[str, str] = {}
    with engine.begin() as conn:
        schema = Schema(conn)
        ctx: dict[str, Any] = {"rows": {}, "shared": {}, "user": dict(tenants)}
        for tenant, owner in tenants:
            got = conn.execute(text("select * from tenant_member where tenant_id = :t and user_id = :u"),
                               {"t": tenant, "u": owner}).one()
            ctx["rows"][("tenant_member", tenant)] = {k: str(v) for k, v in got._mapping.items()}
        for ref in ("manufacturer", "catalog_part", "firmware_version", "machine_profile", "oem_org", "oem_product",
                    "oem_publication", "oem_publication_version"):
            table = ref
            for attempt in range(60):
                sp = conn.begin_nested()
                try:
                    cols = [c for c in schema.columns[table] if not c.generated and c.notnull and not c.has_default]
                    row = {}
                    for fk_cols, parent, ref_cols in schema.fks.get(table, []):
                        src = ctx["shared"].get(parent)
                        for c, rc in zip(fk_cols, ref_cols):
                            if src and any(x.name == c for x in cols):
                                row[c] = src[rc]
                    for c in cols:
                        row.setdefault(c.name, _value(schema, table, c, attempt, ctx))
                    ctx["shared"][table] = _insert(conn, schema, table, row)
                    sp.commit()
                    break
                except Exception as e:  # noqa: BLE001
                    sp.rollback()
                    failed[table] = str(e).splitlines()[0]
            if table in ctx["shared"]:
                failed.pop(table, None)
        # the seeded times lie a few minutes back or 8 days on (_value): at a month's edge that is another partition
        span = {"a": NOW - timedelta(days=1), "b": NOW + timedelta(days=9)}
        conn.execute(text("select ts_ensure_minute_partitions(:a, :b)"), span)
        conn.execute(text("select ts_ensure_partitions(:a, :b)"), span)
        for table in schema.order():
            for tenant, _ in tenants:
                have = conn.execute(text(f'select * from "{table}" where "{schema.tables[table]}" = :t limit 1'),
                                    {"t": str(tenant)}).first()
                if have is not None:           # the fixture, or a trigger, already put a row there
                    ctx["rows"][(table, tenant)] = {k: (str(v) if isinstance(v, uuid.UUID) else v)
                                                    for k, v in have._mapping.items()}
                    continue
                error = ""
                if table in LOOSE_PARENTS:
                    conn.execute(text("set local session_replication_role = replica"))
                for attempt in range(48):
                    sp = conn.begin_nested()
                    try:
                        row = _row(schema, table, tenant, attempt, fill_all=attempt >= 24, ctx=ctx)
                        ctx["rows"][(table, tenant)] = _insert(conn, schema, table, row)
                        sp.commit()
                        break
                    except Exception as e:  # noqa: BLE001 - try the next shape; the last error is reported
                        sp.rollback()
                        error = str(getattr(e, "orig", e)).splitlines()[0]
                else:
                    failed[table] = error
                conn.execute(text("set local session_replication_role = origin"))
    return schema, failed
