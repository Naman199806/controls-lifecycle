"""Brief 394: past imports are listed per company, and reading them changes nothing."""
import pytest

from parser import import_work_orders_csv
from store import StoreNotFound, import_recheck, work_orders

CSV = b'id,opened,asset,hours\nT394-1,2026-03-05 08:00,M1,"1,5"\n'
MAP = {"external_id": "id", "opened_at": "opened", "asset_ref": "asset", "downtime_hours": "hours"}


def test_past_imports_and_their_values_stay_in_their_company(a, b):
    with a() as s:
        result = import_work_orders_csv(CSV, format="generic", column_map=MAP)
        first = work_orders.save_import(s, "t394-a.csv", result).id
        second = work_orders.save_import(s, "t394-b.csv", result).id
    with a() as s:
        page = import_recheck.list_past(s, limit=1)
        more = import_recheck.list_past(s, limit=1, cursor=page.next_cursor)
        assert {page.items[0].id, more.items[0].id} <= {first, second}
        assert page.items[0].id != more.items[0].id
        values = import_recheck.stored_values(s, "work_orders", second)
        assert values[(2, "downtime_minutes")] == 90
        for kind in ("mes", "process"):
            with pytest.raises(StoreNotFound):
                import_recheck.stored_values(s, kind, second)
    with b() as s:
        assert second not in [i.id for i in import_recheck.list_past(s, limit=100).items]
        with pytest.raises(StoreNotFound):
            import_recheck.stored_values(s, "work_orders", second)
