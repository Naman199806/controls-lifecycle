"""Synthetic data for the load test: ~100k devices across 10 tenants, written via `store` repositories.

    python -m tests.load.datagen --database-url <url>            # full size (see Spec defaults)
    python -m tests.load.datagen --database-url <url> --small    # 2 tenants, quick smoke run

Shape per tenant: 3 plants x 3 lines x 10 machines (30 machines per plant), ~110 devices per machine
(one 300-device machine per tenant for the heavy coverage case), one storeroom of 5,000 items per
plant. Every part number is synthetic. It writes tests/load/out/manifest.json for k6: per-tenant API
key, a user JWT (HS256, signed with the load-test secret) and the ids each tenant owns. The manifest
holds credentials for a throwaway local database only; tests/load/out/ is git-ignored.

Also writes the request bodies k6 posts: a 300-device risk request, a 2,000-module L5X, a verdict
request and a copilot request.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import random
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from parser import Device, StoreroomItem, normalize_catalog_number

OUT = Path(__file__).resolve().parent / "out"
_NS = uuid.UUID("4b1f0c45-0000-4000-8000-000000000045")

# Synthetic Rockwell-style catalog numbers (base, series). Real shapes, invented plant data.
CATALOG = [
    ("1756-IB16", "A"), ("1756-OB16E", "A"), ("1756-IF8", "A"), ("1756-OF8", "A"),
    ("1756-EN2T", "D"), ("1756-ENBT", "A"), ("1756-IB32", "B"), ("1756-OB32", "A"),
    ("1756-IT6I", "A"), ("1756-IR6I", "A"), ("1756-HSC", "A"), ("1756-CNB", "E"),
    ("1734-IB8", "C"), ("1734-OB8", "C"), ("1734-AENT", "B"), ("1734-IE4C", "C"),
    ("1769-IQ16", "B"), ("1769-OB16", "B"), ("1769-IF4", "B"), ("1769-L33ER", "A"),
    ("1794-IB16", "A"), ("1794-OB16", "A"), ("1794-AENT", "B"), ("1794-IE8", "B"),
    ("20G1ANC022JN0NNNNN", None), ("25B-D010N104", None), ("2198-H008-ERS", "A"),
    ("1756-PA75", "B"), ("1756-A10", "B"), ("1756-A13", "B"),
]
CONTROLLERS = [("1756-L61", "B"), ("1756-L71", "B"), ("1756-L83E", "B"), ("1769-L33ER", "A")]
VENDOR = "Rockwell Automation"

SCOPES = ["plant:read", "plant:write", "inventory:write", "rules:read", "ai:use", "ingest:write",
          "jobs:read", "review:read"]


@dataclass(frozen=True)
class Spec:
    tenants: int = 10
    plants: int = 3
    lines_per_plant: int = 3
    machines_per_line: int = 10
    devices_per_machine: int = 110
    heavy_machine_devices: int = 300
    storeroom_items: int = 5000
    seed: int = 45

    @classmethod
    def small(cls) -> "Spec":
        return cls(tenants=2, plants=1, lines_per_plant=2, machines_per_line=3, devices_per_machine=20,
                   heavy_machine_devices=300, storeroom_items=500)

    @property
    def total_devices(self) -> int:
        per_tenant = (self.plants * self.lines_per_plant * self.machines_per_line - 1) * self.devices_per_machine
        return self.tenants * (per_tenant + self.heavy_machine_devices)


def _part(rng: random.Random, pool=CATALOG) -> tuple[str, str | None]:
    return pool[rng.randrange(len(pool))]


def _raw(base: str, series: str | None) -> str:
    return f"{base}/{series}" if series else base


def machine_devices(rng: random.Random, n: int, prefix: str = "") -> list[Device]:
    """One controller in slot 0, the rest I/O, comms and drives in racks of 17 slots."""
    out: list[Device] = []
    cbase, cser = _part(rng, CONTROLLERS)
    craw = _raw(cbase, cser)
    base, ser = normalize_catalog_number(craw)
    out.append(Device(name=f"{prefix}Local", catalog_number=base, series=ser, raw_catalog_number=craw,
                      vendor=VENDOR, firmware=f"{rng.randint(20, 33)}.{rng.randint(1, 15)}",
                      parent=None, slot=0, address=None, keying="ExactMatch", is_controller=True))
    for i in range(1, n):
        pbase, pser = _part(rng)
        raw = _raw(pbase, pser)
        base, ser = normalize_catalog_number(raw)
        rack = i // 17
        out.append(Device(
            name=f"{prefix}M{i:04d}", catalog_number=base, series=ser, raw_catalog_number=raw,
            vendor=VENDOR, firmware=f"{rng.randint(1, 12)}.{rng.randint(0, 20)}",
            parent=f"{prefix}Local" if rack == 0 else f"{prefix}Rack{rack}", slot=i % 17,
            address=None, keying="CompatibleModule", inhibited=rng.random() < 0.01,
        ))
    return out


def storeroom_items(rng: random.Random, n: int) -> list[StoreroomItem]:
    """Spares: catalog parts (some with the wrong series) plus filler stock that matches nothing."""
    out: list[StoreroomItem] = []
    for i in range(n):
        r = rng.random()
        if r < 0.15:
            pbase, pser = _part(rng, CATALOG + CONTROLLERS)
        elif r < 0.20:
            pbase, _ = _part(rng)
            pser = "Z"  # series mismatch on purpose
        else:
            pbase, pser = f"SPARE-{i:05d}", None
        raw = _raw(pbase, pser)
        base, ser = normalize_catalog_number(raw)
        out.append(StoreroomItem(
            catalog_number=base, raw_catalog_number=raw, series=ser, description=f"Synthetic spare {i}",
            manufacturer=VENDOR, qty_on_hand=rng.randint(0, 6), bin_location=f"B{i % 400:03d}",
            min_qty=rng.randint(0, 2), unit_cost=Decimal(rng.randint(20, 4000)),
        ))
    return out


# ---- request bodies ------------------------------------------------------------------------

def device_json(d: Device) -> dict:
    return {"name": d.name, "catalog_number": d.catalog_number, "series": d.series,
            "raw_catalog_number": d.raw_catalog_number, "vendor": d.vendor, "firmware": d.firmware,
            "parent": d.parent, "slot": d.slot, "is_controller": d.is_controller}


def risk_body(devices: list[Device], rng: random.Random) -> dict:
    statuses = ["active", "active_mature", "discontinued", "end_of_life", None]
    matches = ["exact", "series_mismatch", "no_spare"]
    return {"items": [{
        "device": device_json(d), "lifecycle_status": statuses[i % len(statuses)],
        "match": {"match_type": matches[i % 3], "qty_available": i % 3},
        "criticality": 1 + i % 5, "downtime_cost_per_hour": 1000 + 50 * (i % 40),
        "firmware_age_years": round(rng.random() * 12, 1),
    } for i, d in enumerate(devices)]}


def verdict_body() -> dict:
    return {
        "installed": {"name": "DI_1", "catalog_number": "1756-IB16", "series": "A",
                      "raw_catalog_number": "1756-IB16/A", "vendor": VENDOR, "firmware": "3.1"},
        "candidate": {"catalog_number": "1756-IB16", "series": "B", "firmware": "3.2",
                      "manufacturer": VENDOR},
        "context": {"controller_firmware": "20.11"},
    }


def copilot_body(devices: list[Device], items: list[StoreroomItem]) -> dict:
    return {
        "question": "Which devices on this machine have no spare in stock?",
        "devices": [device_json(d) for d in devices],
        "items": [{"catalog_number": i.catalog_number, "series": i.series,
                   "raw_catalog_number": i.raw_catalog_number, "qty_on_hand": i.qty_on_hand}
                  for i in items],
    }


def l5x_document(modules: int, rng: random.Random) -> str:
    """A synthetic L5X with `modules` modules (controller + racked I/O)."""
    devs = machine_devices(rng, modules, prefix="")
    rows = []
    for d in devs:
        parent = d.parent or "Local"
        major, _, minor = (d.firmware or "1.0").partition(".")
        rows.append(
            f'      <Module Name="{d.name}" CatalogNumber="{d.raw_catalog_number}" Vendor="1" '
            f'ProductType="7" ProductCode="9" Major="{major}" Minor="{minor or 0}" ParentModule="{parent}" '
            f'ParentModPortId="1" Inhibited="{"true" if d.inhibited else "false"}" MajorFault="false">\n'
            f'        <EKey State="CompatibleModule"/>\n'
            f'        <Ports><Port Id="1" Address="{d.slot or 0}" Type="ICP" Upstream="true"/></Ports>\n'
            f'      </Module>')
    ctrl = devs[0]
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<!-- Synthetic load-test file. Not from a real plant. -->\n'
        '<RSLogix5000Content SchemaRevision="1.0" SoftwareRevision="33.01" TargetName="LoadTest" '
        'TargetType="Controller" ContainsContext="false" ExportDate="Mon Dec 07 08:00:00 2026">\n'
        f'  <Controller Use="Target" Name="LoadTest" ProcessorType="{ctrl.catalog_number}" MajorRev="33" MinorRev="1">\n'
        '    <Modules>\n' + "\n".join(rows) + '\n    </Modules>\n  </Controller>\n</RSLogix5000Content>\n')


# ---- credentials ---------------------------------------------------------------------------

def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def mint_jwt(secret: str, user_id: str, tenant_id: str, scopes: list[str], ttl_s: int = 12 * 3600) -> str:
    """HS256 Supabase-shaped access token for the load-test secret (never a real project's)."""
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    claims = {"sub": user_id, "aud": "authenticated", "role": "authenticated", "iat": now,
              "exp": now + ttl_s, "app_metadata": {"tenant_id": tenant_id, "scopes": scopes}}
    signing = f"{_b64(json.dumps(header).encode())}.{_b64(json.dumps(claims).encode())}"
    sig = hmac.new(secret.encode(), signing.encode(), hashlib.sha256).digest()
    return f"{signing}.{_b64(sig)}"


# ---- seeding -------------------------------------------------------------------------------

@dataclass
class TenantOut:
    name: str
    tenant_id: str
    user_id: str
    api_key: str = ""
    token: str = ""
    plants: list[dict] = field(default_factory=list)
    heavy_machine_id: str = ""


def _ids(spec: Spec) -> Iterator[tuple[int, uuid.UUID, uuid.UUID]]:
    for t in range(spec.tenants):
        yield t, uuid.uuid5(_NS, f"tenant-{t}"), uuid.uuid5(_NS, f"user-{t}")


def seed(engine, spec: Spec, jwt_secret: str, log=print) -> list[TenantOut]:
    """Create tenants, plants, lines, machines, devices and storerooms through store repositories.

    Not idempotent by design: run it against a fresh database (tests/load/localdb.py).
    """
    from sqlalchemy import text
    from store import (ai_switch, api_keys, devices, lines, machines, plants, service_session, storeroom,
                       tenant_session, tenants)

    rng = random.Random(spec.seed)
    out: list[TenantOut] = []
    for t, tid, uid in _ids(spec):
        t0 = time.perf_counter()
        name = f"Load Tenant {t:02d}"
        with engine.begin() as conn:  # Supabase Auth owns auth.users: the migration owner writes it
            conn.execute(text("insert into auth.users (id) values (:u) on conflict do nothing"), {"u": uid})
        with service_session(engine) as s:
            tenants.create(s, name, uid, tenant_id=tid)
            ai_switch.start_on(s, tid)  # the copilot scenario uses the canned model (new companies start off, 0323)
        to = TenantOut(name, str(tid), str(uid), token=mint_jwt(jwt_secret, str(uid), str(tid), SCOPES))
        with tenant_session(engine, tid, uid) as s:
            _, to.api_key = api_keys.create(s, "load-test", SCOPES)
        n_dev = 0
        for p in range(spec.plants):
            with tenant_session(engine, tid, uid) as s:
                plant = plants.create(s, f"Plant {p + 1}")
                room = storeroom.create(s, f"Plant {p + 1} storeroom", plant_id=plant.id)
                storeroom.replace_items(s, room.id, storeroom_items(rng, spec.storeroom_items))
            pout = {"id": str(plant.id), "storeroom_id": str(room.id), "lines": []}
            for ln in range(spec.lines_per_plant):
                with tenant_session(engine, tid, uid) as s:
                    line = lines.create(s, plant.id, f"Line {ln + 1}")
                lout = {"id": str(line.id), "machines": []}
                for m in range(spec.machines_per_line):
                    heavy = p == 0 and ln == 0 and m == 0
                    n = spec.heavy_machine_devices if heavy else spec.devices_per_machine
                    with tenant_session(engine, tid, uid) as s:
                        mach = machines.create(s, line.id, f"Machine {ln + 1}-{m + 1:02d}",
                                               criticality=1 + m % 5, downtime_cost_per_hour=500 + 100 * m)
                        rows = devices.upsert_from_ingest(s, mach.id, None, machine_devices(rng, n),
                                                          source="manual")
                    n_dev += len(rows)
                    if heavy:
                        to.heavy_machine_id = str(mach.id)
                    lout["machines"].append({"id": str(mach.id), "devices": len(rows),
                                             "device_ids": [str(r.id) for r in rows[:5]]})
                pout["lines"].append(lout)
            to.plants.append(pout)
        out.append(to)
        log(f"{name}: {n_dev} devices, {spec.plants * spec.storeroom_items} storeroom items "
            f"in {time.perf_counter() - t0:.1f}s")
    return out


def write_outputs(tenants_out: list[TenantOut], spec: Spec, out_dir: Path = OUT) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(spec.seed + 1)
    manifest = {"spec": spec.__dict__, "total_devices": spec.total_devices,
                "tenants": [t.__dict__ for t in tenants_out]}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    heavy = machine_devices(rng, 300)
    (out_dir / "risk_300.json").write_text(json.dumps(risk_body(heavy, rng)), encoding="utf-8")
    (out_dir / "verdict.json").write_text(json.dumps(verdict_body()), encoding="utf-8")
    (out_dir / "copilot.json").write_text(
        json.dumps(copilot_body(machine_devices(rng, 110), storeroom_items(rng, 500))), encoding="utf-8")
    (out_dir / "ingest_2000.L5X").write_text(l5x_document(2000, rng), encoding="utf-8")
    return out_dir / "manifest.json"


def main(argv: list[str] | None = None) -> None:
    from store import make_engine

    from .localdb import sqlalchemy_url

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--database-url", required=True)
    ap.add_argument("--jwt-secret", default="load-test-secret-not-for-prod",
                    help="must match the API's SUPABASE_JWT_SECRET for the run")
    ap.add_argument("--small", action="store_true")
    a = ap.parse_args(argv)
    spec = Spec.small() if a.small else Spec()
    engine = make_engine(sqlalchemy_url(a.database_url))
    t0 = time.perf_counter()
    out = seed(engine, spec, a.jwt_secret)
    path = write_outputs(out, spec)
    print(f"seeded {spec.total_devices} devices in {time.perf_counter() - t0:.0f}s; manifest {path}")


if __name__ == "__main__":
    main()
