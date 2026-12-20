import pytest

import restore_drill as rd

S = {"a": {"rows": 3, "md5": "x"}, "b": {"rows": 0, "md5": ""}}


def test_compare_clean():
    assert rd.compare(S, {k: dict(v) for k, v in S.items()}) == []


def test_compare_finds_missing_rows_checksum_and_tables():
    dst = {"a": {"rows": 2, "md5": "x"}, "c": {"rows": 1, "md5": "z"}}
    out = rd.compare(S, dst)
    assert "a: rows 3 -> 2" in out and "b: missing after restore" in out and "c: appeared from nowhere" in out
    assert rd.compare(S, {"a": {"rows": 3, "md5": "DIFF"}, "b": S["b"]}) == ["a: same row count, different contents (checksum)"]


def test_refuses_unsafe_scratch():
    with pytest.raises(SystemExit):
        rd.check_safe("postgresql://h/prod", "postgresql://h/postgres", "prod")
    with pytest.raises(SystemExit):
        rd.check_safe("postgresql://h/prod", "postgresql://h/postgres", "other")
    rd.check_safe("postgresql://h/prod", "postgresql://h/postgres", "restore_drill_1")


def test_url_helpers_and_report():
    assert rd.with_database("postgresql://u:p@h:5/postgres?sslmode=require", "x") == "postgresql://u:p@h:5/x?sslmode=require"
    text = rd.report({"pg_restore": 1.5}, S, S, [], 2_097_152)
    assert "PASS" in text and "2.0 MB" in text and "| a | 3 | 3 | ok |" in text
    assert "FAIL" in rd.report({}, S, {}, ["a: missing after restore"], 0)
