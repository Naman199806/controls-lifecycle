"""Two sample companies on a throwaway database, and the people and keys that attack one of them (brief 370).

Company B (the target) is the seeded demo tenant. Company A (the attacker) is made here. Every company B text that may
be marked carries ``MARK``, so any of it showing up in an answer to someone else is found by looking for one word. A
row is made for company B in each table a route id can point at, so "another company's id" is a real id, not a
made-up one. Everything is synthetic. Test-only: it writes to the database directly, as the server's superuser.
"""
from __future__ import annotations

import json
import re
import time
import uuid
from dataclasses import dataclass, field

import psycopg
from psycopg.types.json import Jsonb

MARK = "ZZVICTIM"
NS = uuid.UUID("37000000-0000-4000-8000-000000000370")

#: path or field name -> table(s) that hold such an id. A name not listed here is looked up as a table of the same name.
TABLES: dict[str, tuple[str, ...]] = {
    "link_id": ("access_link", "partner_object_link", "project_link"),
    "loi_id": ("design_partner_loi",), "prospect_id": ("pipeline_prospect",), "mute_id": ("alert_mute",),
    "answer_id": ("answer_record",), "key_id": ("api_key",),
    "import_id": ("asset_import", "mes_import", "work_order_import"),
    "ack_id": ("book_ack",), "change_id": ("book_change", "loss_change", "plc_change"),
    "page_id": ("book_page",), "section_id": ("book_section", "round_schedule"), "batch_id": ("bulk_batch", "ticket_batch"),
    "match_id": ("bulletin_match",), "part_id": ("cad_part", "machine_part"), "study_id": ("case_study", "doe_study"),
    "cr_id": ("change_request",), "install_id": ("chat_install",), "collector_id": ("fleet_collector",),
    "diagnostics_id": ("fleet_diagnostics",),
    "request_id": ("fleet_diagnostics", "onboarding_change_request", "deletion_request"),
    "person_id": ("skill_person", "org_person"), "connection_id": ("connection", "partner_connection"),
    "token_id": ("embed_token", "hmi_view_token"), "entry_id": ("failure_code_map",), "log_id": ("floor_log",),
    "period_id": ("goal_period",), "action_id": ("incident_action", "meeting_action", "review_action"),
    "handover_id": ("shift_handover", "handover"), "job_id": ("job_status",),
    "suggestion_id": ("knowledge_suggestion", "suggestion"), "item_id": ("library_item", "pfmea_item", "project_item"),
    "revision_id": ("library_revision",), "member_id": ("line_member",),
    "document_id": ("document", "machine_record_document"), "view_id": ("line_view", "project_view", "ticket_view"),
    "record_id": ("loto_record",), "alias_id": ("machine_alias",), "fault_code_id": ("machine_record_fault_code",),
    "row_id": ("alarm_map",), "delivery_id": ("notification_delivery", "webhook_delivery"),
    "project_id": ("project", "migration_project"), "moc_id": ("moc_request",), "department_id": ("org_department",),
    "publication_id": ("oem_publication",), "position_id": ("org_position",), "result_id": ("pilot_result",),
    "question_id": ("it_review_question",), "version_id": ("plc_version",), "rec_id": ("pm_recommendation",),
    "task_id": ("pm_task",), "report_id": ("problem_report", "shift_report"), "parameter_id": ("process_parameter",),
    "milestone_id": ("project_milestone",), "proposal_id": ("improvement_proposal",), "quote_id": ("plan_quote", "quote"),
    "story_id": ("reference_story",), "repair_id": ("repair_answer",), "send_id": ("report_send",),
    "subscription_id": ("report_subscription", "webhook_subscription"), "default_id": ("report_default",),
    "meeting_id": ("review_meeting",), "scenario_id": ("roadmap_scenario",), "run_id": ("sim_run",),
    "decision_id": ("sourcing_decision",), "reservation_id": ("spare_reservation",), "stock_id": ("spare_stock",),
    "stop_id": ("downtime_event",), "mapping_id": ("table_mapping",), "export_id": ("export_request",),
    "invite_id": ("tenant_invite",), "attachment_id": ("ticket_attachment",), "comment_id": ("ticket_event",),
    "signoff_id": ("ticket_signoff",), "asset_id": ("machine",), "webhook_id": ("webhook_subscription",),
    "work_order_id": ("work_order",), "summary_id": ("job_summary",), "tag_id": ("machine_tag",),
    "pfmea_item_id": ("pfmea_item",), "extraction_id": ("extraction",), "rfq_id": ("rfq",),
    "storeroom_id": ("storeroom",), "walkdown_id": ("walkdown",), "integration_id": ("integration",),
    "collector_connection_id": ("connection",), "machine_test_id": ("machine_test",), "source_id": ("ticket", "live_source"),
}
#: Names that are a person: the company member.
PEOPLE = {"user_id", "leader_id", "owner_id", "assignee_id", "manager_id", "approver_id", "steward_id", "lead_id"}


class Filler:
    """Makes one plausible row of a table for a company, following the foreign keys it must. Best effort: a table it
    cannot fill is reported, never guessed around."""

    def __init__(self, conn: psycopg.Connection):
        self.conn = conn
        self.mark = MARK             # the text a made row carries: only company B's may carry MARK
        self.mark = MARK             # the text a made row carries: only company B's may carry MARK
        self.columns: dict[str, list[tuple]] = {}
        for table, col, typ, udt, nullable, default, gen in conn.execute(
                "select table_name, column_name, data_type, udt_name, is_nullable, column_default, "
                "is_generated <> 'NEVER' or is_identity = 'YES' from information_schema.columns "
                "where table_schema = 'public' order by table_name, ordinal_position"):
            self.columns.setdefault(table, []).append((col, typ, udt, nullable == "NO", default, gen))
        self.fks: dict[str, list[tuple[list[str], str, list[str]]]] = {}
        for table, cols, ftable, fcols in conn.execute(
                "select c.conrelid::regclass::text, "
                "(select array_agg(a.attname::text order by k.n) from unnest(c.conkey) with ordinality k(a, n) "
                " join pg_attribute a on a.attrelid = c.conrelid and a.attnum = k.a), "
                "c.confrelid::regclass::text, "
                "(select array_agg(a.attname::text order by k.n) from unnest(c.confkey) with ordinality k(a, n) "
                " join pg_attribute a on a.attrelid = c.confrelid and a.attnum = k.a) "
                "from pg_constraint c where c.contype = 'f' and c.connamespace = 'public'::regnamespace"):
            self.fks.setdefault(table.removeprefix("public."), []).append((cols, ftable.removeprefix("public."), fcols))
        self.checks: dict[str, list[str]] = {}
        for table, definition in conn.execute(
                "select conrelid::regclass::text, pg_get_constraintdef(oid) from pg_constraint "
                "where contype = 'c' and connamespace = 'public'::regnamespace"):
            self.checks.setdefault(table.removeprefix("public."), []).append(definition)
        self.why_not: dict[str, str] = {}

    def has(self, table: str) -> bool:
        return table in self.columns

    def names(self, table: str) -> list[str]:
        return [c[0] for c in self.columns[table]]

    def row(self, table: str, tenant: str, user: str, seen: frozenset[str] = frozenset()) -> dict | None:
        """A row of ``table`` belonging to ``tenant``: one that exists, else one made now."""
        if table == "tenant":
            return {"id": tenant}
        if table not in self.columns:
            return None
        cols = self.names(table)
        where = "where tenant_id = %s" if "tenant_id" in cols else ""
        cur = self.conn.execute(f'select * from "{table}" {where} limit 1', (tenant,) if where else ())
        got = cur.fetchone()
        if got is not None:
            return dict(zip([d.name for d in cur.description], got))
        if table in seen or len(seen) > 6:
            return None
        return self.insert(table, tenant, user, seen)

    def insert(self, table: str, tenant: str, user: str, seen: frozenset[str] = frozenset(), **fixed) -> dict | None:
        values: dict[str, object] = dict(fixed)
        cols = self.columns[table]
        required = {c for c, _t, _u, notnull, default, gen in cols if notnull and default is None and not gen}
        if "tenant_id" in self.names(table):
            values["tenant_id"] = tenant
        for fk_cols, ftable, fcols in self.fks.get(table, []):
            if not (set(fk_cols) - {"tenant_id"}) & required or all(c in values for c in fk_cols):
                continue
            if ftable.startswith("auth."):
                values.update({c: user for c in fk_cols})
                continue
            parent = self.row(ftable, tenant, user, seen | {table})
            if parent is None:
                self.why_not[table] = f"needs a row of {ftable}"
                return None
            for c, f in zip(fk_cols, fcols):
                values.setdefault(c, parent[f])
        error = ""
        for attempt in range(6):
            trial = dict(values)
            for name, typ, udt, notnull, default, gen in cols:
                if name in trial or gen or default is not None:
                    continue
                if notnull or name in ("name", "title", "label"):
                    trial[name] = self._value(table, name, typ, udt, user, attempt)
            try:
                with self.conn.transaction():
                    cur = self.conn.execute(
                        f'insert into "{table}" ({", ".join(chr(34) + k + chr(34) for k in trial)}) '
                        f'values ({", ".join(["%s"] * len(trial))}) returning *', list(trial.values()))
                    got = cur.fetchone()
                    return dict(zip([d.name for d in cur.description], got))
            except psycopg.Error as e:
                error = str(e).splitlines()[0]
        self.why_not[table] = error
        return None

    def _value(self, table: str, name: str, typ: str, udt: str, user: str, attempt: int):
        allowed: list[str] = []
        for definition in self.checks.get(table, []):
            if re.search(rf"\b{name}\b", definition) and "ARRAY[" in definition:
                allowed = re.findall(r"'((?:[^']|'')*)'::", definition)
        if typ == "ARRAY":
            return []
        if allowed:
            return allowed[attempt % len(allowed)]
        if typ == "uuid":
            return user if re.search(r"(_by|user_id)$", name) else str(uuid.uuid4())
        if typ in ("text", "character varying", "character"):
            if "hash" in name or "sha256" in name:
                return uuid.uuid4().hex + uuid.uuid4().hex
            options = [f"{self.mark} {name}", f"{self.mark.lower()}-{uuid.uuid4().hex[:8]}",
                       uuid.uuid4().hex + uuid.uuid4().hex, "sample@sample.example", "https://sample.invalid/x", "en"]
            return options[attempt % len(options)]
        if typ == "boolean":
            return False
        if typ in ("integer", "smallint", "bigint", "numeric", "double precision", "real"):
            return [1, 1001, 0, 5, 100, 2][attempt % 6]
        if typ.startswith("timestamp"):
            later = [c[0] for c in self.columns[table]].index(name)     # an end column comes after its start
            return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + later * 60 + attempt * 3600))
        if typ == "date":
            return "2026-12-%02d" % (1 + [c[0] for c in self.columns[table]].index(name) % 28)
        if typ.startswith("time"):
            return "0%d:00" % attempt
        if typ in ("jsonb", "json"):
            return Jsonb([] if attempt % 2 else {})
        if typ == "bytea":
            return uuid.uuid4().bytes * 2
        return None


@dataclass
class Person:
    user_id: str
    tenant_id: str
    scopes: tuple[str, ...]


@dataclass
class World:
    a: Person                      # attacker: owner of company A, every scope a company owner can hold
    b: Person                      # owner of company B
    operator: Person               # company B, the operator job
    ids_a: dict[str, str] = field(default_factory=dict)

    @property
    def a_staff(self) -> Person:
        """Company A's owner holding "admin" too, for the company features that ask for it."""
        return Person(self.a.user_id, self.a.tenant_id, (*self.a.scopes, "admin"))
    ids_b: dict[str, str] = field(default_factory=dict)
    victim_ids: frozenset[str] = frozenset()
    unfilled: dict[str, str] = field(default_factory=dict)
    values: dict[str, str] = field(default_factory=dict)   # company B's non-id path values (kpi key, type key, ...)


def names_in_contract(spec: dict) -> set[str]:
    """Every name in the contract that holds an id."""
    found = set(re.findall(r"\{(\w+)\}", " ".join(spec["paths"])))
    found |= set(re.findall(r'"(\w+_ids?)"', json.dumps(spec)))
    return {n[:-1] if n.endswith("_ids") else n for n in found}


def table_of(name: str) -> tuple[str, ...]:
    return TABLES.get(name) or ((name[:-3],) if name.endswith("_id") else ())


def _user(conn, label: str) -> str:
    u = str(uuid.uuid5(NS, label))
    conn.execute("insert into auth.users (id) values (%s) on conflict do nothing", (u,))
    return u


def mark_victim(conn: psycopg.Connection, filler: Filler, tenant: str, prefix: str = "") -> None:
    """Put MARK (and, for the upload tests, a spreadsheet-formula start) on company B's names and titles."""
    for table, cols in filler.columns.items():
        if "tenant_id" not in [c[0] for c in cols]:
            continue
        for name, typ, *_ in cols:
            if name in ("name", "title", "label", "reason_text", "note", "notes", "description", "body") and typ == "text":
                try:
                    with conn.transaction():
                        conn.execute(f'update "{table}" set "{name}" = %s || "{name}" || %s '
                                     f'where tenant_id = %s and "{name}" not like %s',
                                     (prefix, f" {MARK}", tenant, f"%{MARK}%"))
                except psycopg.Error:
                    pass      # a unique or check constraint: that column stays unmarked


def build(dsn: str, demo_tenant: str, demo_user: str, spec: dict, scopes: tuple[str, ...]) -> World:
    with psycopg.connect(dsn, autocommit=True) as conn:
        filler = Filler(conn)
        a_user, operator = _user(conn, "attacker"), _user(conn, "victim-operator")
        a_tenant = str(uuid.uuid5(NS, "attacker-tenant"))
        conn.execute("insert into tenant (id, name) values (%s, 'Sample Attacker Co.') on conflict do nothing", (a_tenant,))
        conn.execute("insert into tenant_member (tenant_id, user_id, role) values (%s, %s, 'owner') "
                     "on conflict do nothing", (a_tenant, a_user))
        conn.execute("insert into tenant_member (tenant_id, user_id, role) values (%s, %s, 'member') "
                     "on conflict do nothing", (demo_tenant, operator))
        conn.execute("insert into member_profile (tenant_id, user_id, persona, job) values (%s, %s, 'maintenance', "
                     "'operator') on conflict (tenant_id, user_id) do update set job = 'operator'", (demo_tenant, operator))

        company = tuple(s for s in scopes if s != "admin")          # "admin" is our own staff's scope, not a plant's
        world = World(a=Person(a_user, a_tenant, company), b=Person(demo_user, demo_tenant, scopes),
                      operator=Person(operator, demo_tenant, company))
        for tenant, user, ids in ((a_tenant, a_user, world.ids_a), (demo_tenant, demo_user, world.ids_b)):
            filler.mark = MARK if tenant == demo_tenant else "Sample"
            for name in ["plant_id", "line_id", "machine_id", *sorted(names_in_contract(spec))]:
                if name in PEOPLE or name == "person_user_id":
                    ids[name] = user
                    continue
                if name == "tenant_id":
                    ids[name] = tenant
                    continue
                for table in table_of(name):
                    if not filler.has(table):
                        continue
                    got = filler.row(table, tenant, user)
                    if got is not None and "tenant_id" in filler.names(table):
                        key = got.get("id") or got.get(name)
                        if key is not None:
                            ids[name] = str(key)
                            break
                    elif got is None and tenant == demo_tenant:
                        world.unfilled[name] = filler.why_not.get(table, "no row")
        mark_victim(conn, filler, demo_tenant)
        world.victim_ids = victim_ids(conn, filler, demo_tenant, a_tenant) - {demo_user}
    return world


def victim_ids(conn, filler: Filler, victim: str, other: str) -> frozenset[str]:
    """Every uuid that is company B's alone. Ids both companies share (catalog rows, built-in keys) are left out."""
    mine, theirs = {victim}, set()
    for table, cols in filler.columns.items():
        uuids = [c[0] for c in cols if c[1] == "uuid" and not re.search(r"(_by|user_id)$", c[0])]
        if not uuids:
            continue
        columns = ", ".join(chr(34) + c + chr(34) for c in uuids)
        owned = "tenant_id" in [c[0] for c in cols]
        for tenant, out in ((victim, mine), (other, theirs)) if owned else ((None, theirs),):
            where = "where tenant_id = %s" if owned else ""
            for row in conn.execute(f'select {columns} from "{table}" {where}', (tenant,) if owned else ()):
                out.update(str(v) for v in row if v is not None)
    return frozenset(mine - theirs)


#: Tables a request may write about itself (who called, what was refused): they are not company data.
BOOKKEEPING = ("audit_log", "usage_reading", "usage_meter")


def snapshot(dsn: str, tenant: str) -> dict[str, str]:
    """One fingerprint per table of a company's rows. ``api_key.last_used_at`` moves on every use, so it is left out."""
    with psycopg.connect(dsn, autocommit=True) as conn:
        tables = [r[0] for r in conn.execute(
            "select c.table_name from information_schema.columns c join information_schema.tables t "
            "using (table_schema, table_name) where c.table_schema = 'public' and c.column_name = 'tenant_id' "
            "and t.table_type = 'BASE TABLE'")]
        out = {}
        for t in tables:
            if t in BOOKKEEPING:
                continue
            row = "to_jsonb(x) - 'last_used_at'" if t == "api_key" else "to_jsonb(x)"
            out[t] = conn.execute(f'select coalesce(md5(string_agg(({row})::text, \',\' order by ({row})::text)), \'\') '
                                  f'from "{t}" x where tenant_id = %s', (tenant,)).fetchone()[0]
        return out


def rows_pointing_at(dsn: str, tenant: str, ids: frozenset[str]) -> dict[str, int]:
    """Rows of ``tenant`` that hold one of another company's ids: a link stored across the wall."""
    pattern = "|".join(sorted(ids))
    out = {}
    with psycopg.connect(dsn, autocommit=True) as conn:
        for t in snapshot(dsn, tenant):
            n = conn.execute(f'select count(*) from "{t}" x where tenant_id = %s and to_jsonb(x)::text ~ %s',
                             (tenant, pattern)).fetchone()[0]
            if n:
                out[t] = n
    return out


__all__ = ["Filler", "MARK", "Person", "World", "build", "mark_victim", "names_in_contract", "rows_pointing_at",
           "snapshot", "table_of"]


if __name__ == "__main__":   # pragma: no cover - a look at what the world builder does, for debugging a CI run
    print(json.dumps(TABLES, indent=1))
