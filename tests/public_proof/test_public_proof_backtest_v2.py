"""Brief 164: the version 2 backtest on brief 160's synthetic PIADE fixture (no dataset file, no database)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts.public_proof import backtest_v2 as b2  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"


def test_runs_on_the_fixture_without_leaks_and_the_fast_path_equals_the_full_rule():
    r = b2.run(FIXTURES, spot=4)
    assert set(r["overall"]) == {"baseline", "v1", *b2.VARIANTS}
    for name, leaks in r["leaks"].items():
        assert all(v == 0 for v in leaks.values()), name
    assert r["spot_check"]["stops"] == 8 and r["spot_check"]["different"] == []
    # every method is scored on the same stops
    sizes = {name: v["all"]["stops"] for name, v in r["overall"].items()}
    assert len(set(sizes.values())) == 1 and next(iter(sizes.values())) > 0
    assert set(r["by_machine"]) == {"s_1", "s_2"}
    assert r["sample"]["seed"] == "racklore-public-proof-160"
    json.dumps(r)


def test_verdict_needs_both_numbers():
    def row(err, cov):
        return {"all": {"median_abs_error_minutes": err, "upper_bound_coverage": cov}}
    win = b2.verdict({"v2": row(0.39, 0.80), "baseline": row(0.45, 0.747), "v1": row(0.43, 0.728)})
    assert win["replaces_v1"]
    lose_err = b2.verdict({"v2": row(0.46, 0.80), "baseline": row(0.45, 0.747), "v1": row(0.43, 0.728)})
    assert not lose_err["replaces_v1"] and lose_err["wins_on_coverage"]
    too_wide = b2.verdict({"v2": row(0.39, 0.95), "baseline": row(0.45, 0.747), "v1": row(0.43, 0.728)})
    assert not too_wide["wins_on_coverage"]          # 95% is further from the 80% target than 74.7%
    too_low = b2.verdict({"v2": row(0.39, 0.70), "baseline": row(0.45, 0.747), "v1": row(0.43, 0.728)})
    assert not too_low["wins_on_coverage"]
