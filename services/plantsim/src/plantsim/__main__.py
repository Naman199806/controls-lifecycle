"""python -m plantsim list | run --scenario NAME|all [--report out/] | soak --opcua URL [--mqtt host:port] --minutes N
| rehearse --setup FILE | --api URL --plant ID [--upload] [--report out/]   (go-live rehearsal, brief 207)"""
from __future__ import annotations

import argparse
import asyncio
import sys

from plantsim import report as rp
from plantsim.scenario import get_scenario, scenario_names


def _run(args) -> int:
    from plantsim.rig import Rig

    names = scenario_names() if args.scenario == "all" else args.scenario.split(",")
    results = []
    for n in names:
        sc = get_scenario(n)
        print(f"== {sc.name}: {sc.title}", flush=True)
        r = asyncio.run(Rig(sc).run())
        for c in r.checks:
            print(f"   {'PASS' if c.ok else 'FAIL'}  {c.name}: {c.detail}")
        if r.error:
            print(f"   ERROR {r.error}")
        print(f"   -> {'PASS' if r.ok else 'FAIL'} in {r.seconds:.0f} s", flush=True)
        results.append(rp.scenario_result(r))
    doc = rp.to_json(rp.SIM_LABEL, results)
    if args.report:
        md, js = rp.write(doc, args.report)
        print(f"report: {md}  {js}")
    print(f"{doc['passed']}/{doc['total']} scenarios passed ({rp.SIM_LABEL})")
    return 0 if doc["passed"] == doc["total"] else 1


def _soak(args) -> int:
    from plantsim.soak import run_soak

    if not (args.opcua or args.mqtt):
        print("give --opcua opc.tcp://host:4840 and/or --mqtt host:1883", file=sys.stderr)
        return 2
    doc = run_soak(opcua=args.opcua, mqtt=args.mqtt, minutes=args.minutes, username=args.username,
                   password=args.password)
    if args.report:
        md, js = rp.write(doc, args.report, "soak-report")
        print(f"report: {md}  {js}")
    for r in doc["scenarios"]:
        print(f"{r['name']}: {'PASS' if r['ok'] else 'FAIL'}")
        for c in r["checks"]:
            print(f"   {'PASS' if c['ok'] else 'FAIL'}  {c['name']}: {c['detail']}")
        if r["error"]:
            print(f"   ERROR {r['error']}")
    print(f"{doc['passed']}/{doc['total']} sources passed ({rp.SOAK_LABEL})")
    return 0 if doc["passed"] == doc["total"] else 1


def _http(method: str, url: str, body: dict | None = None) -> dict:
    """One JSON call to the Racklore API. Credentials only from the environment, never printed."""
    import json
    import os
    import urllib.request

    headers = {"Content-Type": "application/json"}
    if os.environ.get("RACKLORE_API_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["RACKLORE_API_TOKEN"]
    elif os.environ.get("RACKLORE_API_KEY"):
        headers["X-API-Key"] = os.environ["RACKLORE_API_KEY"]
    req = urllib.request.Request(url, method=method, headers=headers, data=None if body is None else json.dumps(body).encode())
    with urllib.request.urlopen(req, timeout=30) as r:   # noqa: S310  (the operator's own API URL)
        return json.loads(r.read().decode() or "{}")


def _rehearse(args) -> int:
    import json
    from pathlib import Path

    from plantsim import rehearse as rh

    if args.setup:
        setup = json.loads(Path(args.setup).read_text(encoding="utf-8"))
    elif args.api and args.plant:
        setup = _http("GET", f"{args.api.rstrip('/')}/go-live/plants/{args.plant}/rehearsal-setup")
    else:
        print("give --setup setup.json, or --api URL --plant PLANT_ID", file=sys.stderr)
        return 2
    rep = rh.rehearse(setup, seed=args.seed, hours=args.hours)
    print(f"== {rep['label']}")
    for c in rep["checks"]:
        print(f"   {'PASS' if c['ok'] else 'FAIL'}  {c['name']}: {c['detail']}")
    for st in rep["stations"]:
        print(f"   {'PASS' if st['ok'] else 'FAIL'}  station {st['name']}: {st['detail']}")
    print(f"{rep['passed']}/{rep['total']} checks passed (SIMULATED)")
    if args.report:
        d = Path(args.report)
        d.mkdir(parents=True, exist_ok=True)
        (d / "rehearsal-report.json").write_text(json.dumps(rep, indent=2), encoding="utf-8")
        (d / "rehearsal-report.md").write_text(rh.to_markdown(rep), encoding="utf-8")
        print(f"report: {d / 'rehearsal-report.md'}  {d / 'rehearsal-report.json'}")
    if args.upload:
        if not (args.api and (args.plant or rep["plant_id"])):
            print("--upload needs --api URL", file=sys.stderr)
            return 2
        _http("POST", f"{args.api.rstrip('/')}/go-live/plants/{args.plant or rep['plant_id']}/rehearsal", rep)
        print("uploaded: the go-live page now shows this report, labelled simulated")
    return 0 if rep["passed"] == rep["total"] else 1


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="plantsim", description="Plant in a box: break the collector here before a plant does.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list the scenarios")
    r = sub.add_parser("run", help="play scenarios against a simulated line")
    r.add_argument("--scenario", default="all", help="a name, a comma list, or all")
    r.add_argument("--report", help="folder for the Markdown and JSON report")
    s = sub.add_parser("soak", help="read-only soak against your own demo equipment")
    s.add_argument("--opcua")
    s.add_argument("--mqtt", help="host:port of an MQTT broker (Sparkplug or JSON)")
    s.add_argument("--minutes", type=float, default=60.0)
    s.add_argument("--username")
    s.add_argument("--password")
    s.add_argument("--report")
    h = sub.add_parser("rehearse", help="go-live rehearsal: one simulated shift on a plant's own stations and mapped tags")
    h.add_argument("--setup", help="the plant's line setup as JSON (GET /go-live/plants/{id}/rehearsal-setup)")
    h.add_argument("--api", help="Racklore API URL: read the setup from it, and --upload the report to it")
    h.add_argument("--plant", help="plant id (with --api)")
    h.add_argument("--upload", action="store_true", help="store the report on the go-live page (labelled simulated)")
    h.add_argument("--seed", type=int, default=1)
    h.add_argument("--hours", type=float, default=8.0)
    h.add_argument("--report", help="folder for the Markdown and JSON report")
    a = p.parse_args(argv)
    if a.cmd == "list":
        for n in scenario_names():
            sc = get_scenario(n)
            print(f"{n:28} {sc.title}")
        return 0
    if a.cmd == "rehearse":
        return _rehearse(a)
    return _run(a) if a.cmd == "run" else _soak(a)


if __name__ == "__main__":
    sys.exit(main())
