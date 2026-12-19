"""Brief 275 end to end: a real OPC UA server, then the kit's whole path with no human in the loop.

browse the address space -> map a whole line by name pattern -> preview values -> read the health reasons -> make the
diagnostic bundle. Read-only throughout: the server's tags are unchanged at the end. Synthetic data only.
Needs asyncua (pip install asyncua cryptography); skipped without it.
"""
import asyncio
import io
import sys
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

pytest.importorskip("asyncua")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "packages/integrations/plantkit/tests"))
rig = pytest.importorskip("rig")
from integrations.plantkit import (  # noqa: E402
    ConnectionFacts, OpcuaTarget, ReadOnlyOpcua, Rule, SignalFacts, build_bundle, bulk_map, estimate_skew_seconds,
    scan_for_secrets, stale_reason,
)


def test_browse_map_preview_health_bundle_on_a_real_server():
    async def go():
        r = await rig.start_rig()
        try:
            async with ReadOnlyOpcua(OpcuaTarget(r.endpoint)) as k:
                tags = await k.browse()
                props, problems = bulk_map(tags, [Rule("**/State", "run_state"), Rule("**/GoodCount", "good_count"),
                                                  Rule("**/RejectCount", "reject_count"), Rule("**/FaultCode", "fault_code")])
                assert problems == [] and len(props) == 16
                addrs = [p.address for p in props if p.role in ("run_state", "good_count")]
                prev = await k.preview(addrs, seconds=0.6, every=0.3)
                assert all(len(v) >= 2 and all(s.good for s in v) for v in prev.values())
                await r.set("Line1.Filler.State", 1, source_ts=datetime.now(timezone.utc) - timedelta(minutes=3))
                skew = estimate_skew_seconds(await k.read([r.nid("Line1.Filler.State")]))
                assert await k.writable([p.address for p in props]) == []        # the mapped tags are read-only
            now = datetime.now(timezone.utc)
            why = stale_reason(SignalFacts("a", "run_state", "1", now - timedelta(minutes=20)),
                               ConnectionFacts(collector_last_seen=now, clock_skew_s=skew), now)
            assert why and why.code == "clock_skew" and "3 minutes behind" in why.text
            z = build_bundle(connection={"endpoint": r.endpoint, "password": "hunter2-plant-pass"},
                             signals=[{"address": "a", "reason": why.text}], events=[], versions={"kit": "275"})
            body = "".join(zipfile.ZipFile(io.BytesIO(z)).read(n).decode() for n in zipfile.ZipFile(io.BytesIO(z)).namelist())
            assert "hunter2" not in body and scan_for_secrets(body) == []
            assert (await r.nodes["Line1.Filler.GoodCount"].read_value()) == 100       # nothing was written
        finally:
            await r.stop()

    asyncio.run(asyncio.wait_for(go(), 60))
