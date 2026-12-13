"""python -m plantsim list | run --scenario NAME|all [--report out/] | soak --opcua URL [--mqtt host:port] --minutes N"""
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
    a = p.parse_args(argv)
    if a.cmd == "list":
        for n in scenario_names():
            sc = get_scenario(n)
            print(f"{n:28} {sc.title}")
        return 0
    return _run(a) if a.cmd == "run" else _soak(a)


if __name__ == "__main__":
    sys.exit(main())
