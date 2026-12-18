"""Search documents (brief 263): the org rule for who may be found. The SQL reads are covered over real Postgres in
tests/e2e/test_search_answers.py (row-level security, other companies, restricted tickets, cited alternates)."""
from store import search_docs


def test_everyone_when_the_caller_sees_all():
    assert search_docs.visible(None, "u1") is True


def test_only_people_in_the_callers_branch():
    seen = ("me", "report-1")
    assert search_docs.visible(seen, "me") is True
    assert search_docs.visible(seen, "report-1") is True
    assert search_docs.visible(seen, "colleague") is False
    assert search_docs.visible((), "me") is False


def test_a_vacant_seat_is_a_role_anyone_may_find():
    assert search_docs.visible(("me",), None) is True


def test_ids_compare_as_text():
    import uuid

    u = uuid.uuid4()
    assert search_docs.visible((str(u),), u) is True
