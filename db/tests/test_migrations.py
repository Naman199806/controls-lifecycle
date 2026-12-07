"""Static checks on the SQL migrations. No live database needed."""
import re
from pathlib import Path

import pglast
import pytest

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
FILES = sorted(MIGRATIONS.glob("*.sql"))


def _sql() -> str:
    return "\n".join(f.read_text(encoding="utf-8") for f in FILES)


def _strip_comments(sql: str) -> str:
    return re.sub(r"--[^\n]*", "", sql)


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_syntax(path):
    pglast.parse_sql(path.read_text(encoding="utf-8"))


def test_0002_exists():
    assert any(f.name.startswith("0002_machine_first") for f in FILES)


def _tenant_tables(sql: str) -> set[str]:
    tables = set()
    for m in re.finditer(r"create table (\w+)\s*\((.*?)\n\);", sql, re.S | re.I):
        if re.search(r"^\s*tenant_id\s", m.group(2), re.M):
            tables.add(m.group(1))
    return tables


def _rls_tables(sql: str) -> set[str]:
    tables = set(re.findall(r"alter table (\w+) enable row level security", sql, re.I))
    # 0001 style: foreach t in array array['a','b'] loop ... enable row level security
    for m in re.finditer(r"foreach \w+ in array array\[(.*?)\]\s*loop(.*?)end loop", sql, re.S | re.I):
        if "enable row level security" in m.group(2):
            tables |= set(re.findall(r"'(\w+)'", m.group(1)))
    return tables


def _policy_tables(sql: str) -> set[str]:
    tables = set(re.findall(r"create policy \w+ on (\w+)", sql, re.I))
    for m in re.finditer(r"foreach \w+ in array array\[(.*?)\]\s*loop(.*?)end loop", sql, re.S | re.I):
        if "create policy" in m.group(2):
            tables |= set(re.findall(r"'(\w+)'", m.group(1)))
    return tables


def test_every_tenant_table_has_rls_and_policy():
    sql = _strip_comments(_sql())
    tenant = _tenant_tables(sql)
    assert {"machine", "extraction", "evidence", "llm_call_log"} <= tenant
    assert not tenant - _rls_tables(sql), tenant - _rls_tables(sql)
    assert not tenant - _policy_tables(sql), tenant - _policy_tables(sql)


def test_new_tenant_tables_use_tenant_isolation_policy():
    sql = _strip_comments((MIGRATIONS / "0002_machine_first_and_provenance.sql").read_text(encoding="utf-8"))
    for t in ("extraction", "evidence", "llm_call_log"):
        assert re.search(rf"create policy tenant_isolation on {t}\b", sql, re.I), t


def test_machine_profile_is_read_only_shared_catalog():
    sql = _strip_comments(_sql())
    assert "machine_profile" in _rls_tables(sql)
    assert re.search(r"create policy catalog_read on machine_profile\s+for select", sql, re.I)
    assert not re.search(r"create policy \w+ on machine_profile\s+for (all|insert|update|delete)", sql, re.I)
    assert re.search(r"source_url\s+text not null", sql)


def test_llm_call_log_is_insert_only_and_stores_no_prompt():
    sql = _strip_comments((MIGRATIONS / "0002_machine_first_and_provenance.sql").read_text(encoding="utf-8"))
    m = re.search(r"create table llm_call_log\s*\((.*?)\n\);", sql, re.S)
    cols = m.group(1).lower()
    assert not re.search(r"\b(prompt|completion|response|input_text|messages)\b", cols)
    assert re.search(r"create policy tenant_isolation on llm_call_log\s+for select", sql, re.I)


def test_0001_not_modified_to_contain_0002_objects():
    sql = (MIGRATIONS / "0001_core_schema.sql").read_text(encoding="utf-8")
    assert "extraction" not in sql


def test_machine_categories():
    sql = (MIGRATIONS / "0002_machine_first_and_provenance.sql").read_text(encoding="utf-8")
    for c in ("plc_cell", "servo_press", "ultrasonic_welder", "powder_coating",
              "robot_cell", "vision_system", "conveyor", "other"):
        assert f"'{c}'" in sql
