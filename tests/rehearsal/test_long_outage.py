"""Brief 362: the long outage, small enough to run everywhere. rehearsal.yml runs the whole 7 days for 60 machines."""
from __future__ import annotations

import outage


def test_a_short_outage_of_sixty_machines_comes_back_exactly(tmp_path):
    r = outage.run(tmp_path, days=0.004, machines=60)                       # about six minutes of the plant
    assert r["ok"] and r["exact_values_back"] and r["speeds_back"] == r["speeds"] and r["speeds_thinned"] == 0, r
