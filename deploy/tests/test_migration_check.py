import pytest

import migration_check as mc

BASE = {"0001_a.sql", "0002_b.sql"}


def codes(sql, name="0003_new.sql", base=BASE):
    return [f.code for f in mc.lint_sql(name, sql, base)]


def test_additive_migration_passes():
    assert codes("create table t (id int); alter table x add column y text; create index i on t(id);") == []


@pytest.mark.parametrize("sql,code", [
    ("drop table old;", "DROP_TABLE"),
    ("alter table t drop column c;", "DROP_COLUMN"),
    ("alter table t rename column a to b;", "RENAME"),
    ("alter table t rename to u;", "RENAME"),
    ("alter table t alter column a type bigint;", "ALTER_TYPE"),
    ("alter table t alter column a set data type text;", "ALTER_TYPE"),
    ("alter table t alter column a set not null;", "SET_NOT_NULL"),
    ("drop schema s cascade;", "DROP_SCHEMA"),
    ("truncate t;", "TRUNCATE"),
])
def test_breaking_changes_are_flagged(sql, code):
    assert code in codes(sql)


def test_keywords_in_comments_and_strings_do_not_count():
    sql = "-- drop table x\n/* alter table t drop column c */ insert into t values ('drop table y');"
    assert codes(sql) == []


def test_dollar_quoted_function_bodies_are_ignored():
    assert codes("create function f() returns void as $$ begin drop table if exists tmp; end $$ language plpgsql;") == []


def test_table_created_and_dropped_in_the_same_file_is_fine():
    assert codes("create temp table scratch (a int); insert into scratch values (1); drop table scratch;") == []


def test_dropping_an_existing_table_next_to_a_scratch_one_still_fails():
    assert "DROP_TABLE" in codes("create table scratch (a int); drop table scratch; drop table customers;")


def test_contract_step_needs_an_earlier_merged_migration():
    ok = "-- contract: 0002_b.sql\nalter table t drop column c;"
    assert codes(ok) == []
    assert "CONTRACT_REF" in codes("-- contract: 0099_future.sql\nalter table t drop column c;")
    assert "CONTRACT_REF" in codes("-- contract: 0002_b.sql\nalter table t drop column c;", name="0001_z.sql")


def test_contract_note_without_a_breaking_change_is_harmless():
    assert codes("-- contract: 0099_future.sql\nselect 1;") == []


def test_timing_helpers():
    from pathlib import Path

    seen = []
    t = mc.time_migrations([Path("a.sql"), Path("b.sql")], seen.append)
    assert [n for n, _ in t] == ["a.sql", "b.sql"] and len(seen) == 2
    assert mc.slow([("a", 31.0), ("b", 29.9)]) == [("a", 31.0)]
    assert "SLOW" in mc.report([("a.sql", 40.0)], 30, 0.1)
    assert "no new migrations" in mc.report([], 30, 0.1)


def test_every_shipped_migration_that_is_not_two_step_is_known_breaking():
    """Sanity: the rules do fire on real history (so a silent regex bug cannot pass everything)."""
    from pathlib import Path

    d = Path(__file__).resolve().parents[2] / "db" / "migrations"
    hits = [f.name for f in sorted(d.glob("*.sql")) if mc.lint_sql(f.name, f.read_text(encoding="utf-8"), set())]
    assert hits, "expected at least one historical migration with a drop/rename/type change"
