"""Brief 139 (pilot rehearsal break): a machine name a person confirmed on the day-one report (brief 118) is used
when the CMMS export is imported, so the pilot baseline sees those work orders without matching them row by row.
Real Postgres with RLS; skipped without a database."""
from __future__ import annotations

import uuid

from store import lines, machines, plants
from store import failure_codes as fc
from store import work_orders as wo

CSV = ("WONUM,DESCRIPTION,ASSETNUM,WORKTYPE,REPORTDATE,ACTFINISH,FAILURECODE\n"
       "{p}-1,Bottle jam infeed,L2-FILLER,CM,2026-12-06 07:10,2026-12-06 08:45,F201\n"
       "{p}-2,Carton jam,L2-CASEPACKER,CM,12/14/2026 3:15 AM,12/14/2026 4:35 AM,CP31\n"
       "{p}-3,Unknown asset,L9-MYSTERY,CM,2026-12-15 10:00,2026-12-15 11:00,X1\n")


def test_confirmed_alias_matches_on_import_and_on_re_import(a):
    tag = uuid.uuid4().hex[:6]
    with a() as s:
        p = plants.create(s, f"Alias import plant {tag}")
        ln = lines.create(s, p.id, f"Line 2 {tag}")
        filler, packer = (machines.create(s, ln.id, n) for n in (f"Filler {tag}", f"Case Packer {tag}"))
        data = CSV.format(p=f"WO-{tag}").encode()

        before = wo.import_csv(s, data, "export.csv")
        assert before.matched_rows == 0                     # "L2-FILLER" is not close enough to "Filler <tag>"

        fc.save_alias(s, ln.id, filler.id, "L2-FILLER")      # a person settles the review list once
        fc.save_alias(s, ln.id, packer.id, "l2 casepacker")  # any spelling of the same name
        after = wo.import_csv(s, data, "export.csv")         # the same export again: rows upsert, not duplicate
        assert (after.imported_rows, after.matched_rows) == (3, 2)
        by_id = {w.external_id: w for w in wo.list_by_machine(s, filler.id, None, 50).items}
        w = by_id[f"WO-{tag}-1"]
        assert (w.match_status, w.match_method) == ("matched", "alias")
        assert "confirmed" in w.match_reason
        assert [x.external_id for x in wo.list_by_machine(s, packer.id, None, 50).items] == [f"WO-{tag}-2"]
        assert f"WO-{tag}-3" in {x.external_id for x in wo.list_unmatched(s, None, 200).items}
