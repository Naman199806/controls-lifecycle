"""store.extractions argument checks that need no database (brief 69)."""
from __future__ import annotations

import pytest

from store import extractions
from store.errors import StoreInvalidInput


class NoDb:
    """Any query would fail: the checks below must refuse before touching the session."""
    tenant_id = user_id = None

    def execute(self, *a, **k):  # pragma: no cover - reaching it is the failure
        raise AssertionError("query ran")


@pytest.mark.parametrize("kinds", [[], [("web_page",)], [("web_page", "lifecycle_record", "x")], ["web_page"]])
def test_bad_kinds_are_refused_before_any_query(kinds):
    with pytest.raises(StoreInvalidInput):
        extractions.list_pending(NoDb(), kinds=kinds)


def test_only_and_kinds_together_are_refused():
    with pytest.raises(StoreInvalidInput):
        extractions.list_pending(NoDb(), only=("web_page", "lifecycle_record"),
                                 kinds=[("manual_pdf", "machine_spare_part")])


def test_count_pending_with_no_kinds_is_empty_without_a_query():
    assert extractions.count_pending(NoDb(), []) == {}
    with pytest.raises(StoreInvalidInput):
        extractions.count_pending(NoDb(), [("web_page",)])


def test_cursor_name_does_not_depend_on_kind_order():
    a = extractions._pending_list_name([("manual_pdf", "machine_spare_part"), ("asset_register", "machine")])
    b = extractions._pending_list_name([("asset_register", "machine"), ("manual_pdf", "machine_spare_part")])
    assert a == b != extractions._pending_list_name(None)
    assert a != extractions._pending_list_name([("asset_register", "machine")])
