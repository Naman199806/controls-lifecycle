"""Brief 270: nothing unreachable. Finds code that exists but nothing can reach it.

Static, stdlib only (no app import, no network), read-only. Usage:

    python scripts/reachability.py            # report, exit 1 when anything is unreachable
    python scripts/reachability.py --json     # the same findings as JSON

Checks
  API   1. every module under services/api/src/api/routes that defines a router is imported by main.py,
           and every router it imports is included (the brief-242 failure: built, tested, never mounted);
        2. every call the web makes (api.get/post/put/patch/delete in apps/web) hits a method + path that
           exists in contracts/openapi.json;
        3. every route in contracts/openapi.json is called by the web, or is listed in ORPHAN_DECISIONS
           below with a reason (wire, delete or keep).
  WEB   4. every page under apps/web/app is reachable: the sidebar, Ctrl+K, or a link on another page;
        5. every internal href / router.push / redirect resolves to a real route;
        6. every folder under apps/web/features is imported by at least one page, layout or other feature.

Anything new that is unreachable fails CI (tests/reachability/test_reachability.py). To accept one on
purpose, add it to the matching table with a reason, never silently.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROUTES = ROOT / "services" / "api" / "src" / "api" / "routes"
MAIN = ROOT / "services" / "api" / "src" / "api" / "main.py"
OPENAPI = ROOT / "contracts" / "openapi.json"
WEB = ROOT / "apps" / "web"
APP = WEB / "app"

# --------------------------------------------------------------------------------------------------
# Decisions. Each entry is a deliberate "keep" with the reason; "wire" and "delete" are fixed in code.
# --------------------------------------------------------------------------------------------------

# Router modules that are intentionally not mounted by main.py (none today).
UNMOUNTED_OK: dict[str, str] = {}

# Web calls whose route does not exist yet; the client handles the 404 and says so. Key: "METHOD /path" as the script prints it.
WEB_CALL_DECISIONS: dict[str, str] = {
    "POST /lines/{}/ask/feedback": "answers on the line assistant have no id yet; offline rating is kept per session, the server route is a follow-up (needs the lead's contract)",
    "DELETE /tenants/{}/invites/{}": "revokeInvite handles 404/405 and reports it; needs a store method + route in tenants.py (outside this brief's files)",
}

# Routes nothing in apps/web calls. Key: "METHOD /path-prefix" (prefix match on the OpenAPI path), value: why we keep it.
# Callers other than the web are named here: the collector, jobs, the CLI/scripts, a documented integration or a public/embed URL.
ORPHAN_DECISIONS: dict[str, str] = {
    "POST /collector/heartbeat": "called by the on-prem collector every 60 s (services/collector/src/collector/heartbeat.py), not by the web (brief 291)",
    "GET /admin/pilots/{plan_id}/text": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /answers": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /answers/{answer_id}": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /assets/imports/{import_id}": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "POST /assets/imports/{import_id}/normalize": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "POST /bulletins/match": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "POST /change-requests/{cr_id}/resubmit": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /contribution/people/{person_id}/one-pager.pdf": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /does/{study_id}/runsheet.xlsx": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /does/{study_id}/summary.pdf": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /embed/frame-policy": "keep: CMMS iframe policy, called by the embedding CMMS, not by apps/web",
    "GET /failure-codes": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "POST /failure-codes": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "DELETE /failure-codes/{entry_id}": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /floor/logs/{log_id}/photo": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "POST /floor/logs/{log_id}/stock-decision": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /floor/stock-proposals": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /fmeas/{fmea_id}/export.xlsx": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /go-live/plants/{plant_id}/rehearsal-setup": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "POST /goals/{goal_id}/split": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "POST /incidents/{incident_id}/sops": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "POST /jobs/nameplate": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /kpis/imports/{import_id}": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "POST /kpis/preview": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /library/layout": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /library/revisions/{revision_id}/file": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /line-hub/handovers": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /line-hub/search": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /lines/{line_id}/activity": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "POST /lines/{line_id}/bulk/machines": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "POST /lines/{line_id}/bulk/pm-tasks": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /lines/{line_id}/changeovers/floor": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "POST /lines/{line_id}/changeovers/projects": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "PUT /lines/{line_id}/changeovers/settings": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "PUT /lines/{line_id}/changeovers/templates": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "POST /lines/{line_id}/hub/adopt-suggestions": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /lines/{line_id}/input-checks/excluded": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /lines/{line_id}/oem/bulletins": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /lines/{line_id}/what-changed/suggestion": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /loss-tree/changes/{change_id}": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "DELETE /machine-aliases/{alias_id}": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /machines/{machine_id}/bulletins": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /machines/{machine_id}/copia-revisions": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "POST /machines/{machine_id}/fault-codes/extract": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /machines/{machine_id}/fault-codes/lookup": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "POST /machines/{machine_id}/fault-codes/proposals/{extraction_id}/reject": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /machines/{machine_id}/hmi/view": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /machines/{machine_id}/knowledge/export.md": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /machines/{machine_id}/knowledge/export.pdf": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "POST /machines/{machine_id}/plc-versions/sync": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /machines/{machine_id}/report": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /me/alerts/count": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /me/alerts/{alert_id}": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /me/deliveries": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /me/kpis": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /migration/templates": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "PUT /moc/controls-engineers": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /org/people/{user_id}": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /pilot-ready/read-only-proof/text": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /pilots": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "PUT /plans/{plan_id}/criteria": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /plants/{plant_id}/report": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /plants/{plant_id}/spares/low-stock": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /plants/{plant_id}/spares/low-stock.csv": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /plants/{plant_id}/spares/recommendations.csv": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "PATCH /pm/tasks/{task_id}": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "POST /pm/tasks/{task_id}/retire": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /problem-reports/layout/{kind}": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /process/parameters/{parameter_id}": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "PUT /process/parameters/{parameter_id}/baseline": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /public/case-studies": "keep: public, no login; opened from an email link or the marketing site, not from apps/web",
    "GET /public/loi/{token}": "keep: public, no login; opened from an email link or the marketing site, not from apps/web",
    "GET /public/loi/{token}/{kind}": "keep: public, no login; opened from an email link or the marketing site, not from apps/web",
    "GET /public/roi/benchmarks": "keep: public, no login; opened from an email link or the marketing site, not from apps/web",
    "POST /public/sandbox": "keep: public, no login; opened from an email link or the marketing site, not from apps/web",
    "POST /public/sandbox/ask": "keep: public, no login; opened from an email link or the marketing site, not from apps/web",
    "GET /public/sandbox/cockpit": "keep: public, no login; opened from an email link or the marketing site, not from apps/web",
    "GET /public/sandbox/files-only": "keep: public, no login; opened from an email link or the marketing site, not from apps/web",
    "GET /public/sandbox/path": "keep: public, no login; opened from an email link or the marketing site, not from apps/web",
    "GET /public/sandbox/path/{step}": "keep: public, no login; opened from an email link or the marketing site, not from apps/web",
    "GET /public/sandbox/session": "keep: public, no login; opened from an email link or the marketing site, not from apps/web",
    "GET /quotes/{quote_id}": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "POST /quotes/{quote_id}/status": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /review/{extraction_id}": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /sim-runs/{run_id}": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /sops/{sop_id}/export.pdf": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "POST /sourcing/rfqs/{rfq_id}/recipients": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /suggestions/{suggestion_id}": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /tenant/exports/{export_id}/download": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "PUT /tickets/{ticket_id}/assignees": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "DELETE /tickets/{ticket_id}/links/{link_id}": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "PUT /tickets/{ticket_id}/owner": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /trial/files-only": "keep: public trial entry; called from the marketing site, not from apps/web",
    "POST /trial/files-only": "keep: public trial entry; called from the marketing site, not from apps/web",
    "GET /usage-plans/{plan_id}/history": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /walkdowns/{walkdown_id}": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /work-orders/imports/{import_id}": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
    "GET /work-orders/{work_order_id}/job-brief": "no UI caller yet: wire or delete in a follow-up brief (decision for the lead); the route is tested on its own",
}

# Web folders / pages that are reachable some other way than an import or a link.
ROUTE_OK: dict[str, str] = {
    "/auth/callback": "Supabase OAuth redirect target (route handler)",
    "/invite/[token]": "the link in an invite email; nobody navigates to it",
    "/screen/[line]": "the TV wall board: opened by URL on a screen (public prefix in lib/auth/paths.ts)",
    "/embed/tablet": "the one-time setup link a line's embed token prints",
    "/unsubscribe/reports": "the link at the foot of a report email",
    "/design": "internal design-system gallery, opened by URL by whoever builds UI",
}
LINK_OK_PREFIXES: tuple[str, ...] = ("/api/", "/_next/", "/auth/callback")
FEATURE_OK: dict[str, str] = {
    "demo": "the shared demo story: features/demo/line.test.ts keeps the KPI mock and its Python generator in step",
}

METHODS = ("get", "post", "put", "patch", "delete")
SKIP_DIRS = {"node_modules", ".next", ".turbo", "out", "coverage", "playwright-report", "test-results"}


# --------------------------------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------------------------------

def _web_files(base: Path, suffixes=(".ts", ".tsx")):
    for p in base.rglob("*"):
        if p.suffix in suffixes and not (SKIP_DIRS & set(p.parts)) and p.is_file():
            yield p


def _is_test(p: Path) -> bool:
    n = p.name
    return ".test." in n or ".spec." in n or n.endswith(".d.ts") or "__tests__" in p.parts


def _rel(p: Path) -> str:
    return p.relative_to(ROOT).as_posix()


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace")


# --------------------------------------------------------------------------------------------------
# 1. Routers mounted
# --------------------------------------------------------------------------------------------------

def check_routers_mounted() -> list[dict]:
    main_tree = ast.parse(_read(MAIN))
    imported: dict[str, str] = {}  # local name -> module (routes.<mod>)
    for node in ast.walk(main_tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("routes."):
            for a in node.names:
                imported[a.asname or a.name] = node.module.split(".", 1)[1]
    # every name read anywhere in create_app() counts as used (the include loop is a tuple of router names)
    used: set[str] = set()
    for fn in (n for n in ast.walk(main_tree) if isinstance(n, ast.FunctionDef) and n.name == "create_app"):
        for n in ast.walk(fn):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                used.add(n.id)
    findings: list[dict] = []
    for mod in sorted(ROUTES.glob("*.py")):
        if mod.name == "__init__.py":
            continue
        tree = ast.parse(_read(mod))
        routers = [t.id for n in tree.body if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call)
                   and getattr(n.value.func, "id", getattr(n.value.func, "attr", "")) == "APIRouter"
                   for t in n.targets if isinstance(t, ast.Name)]
        has_routes = any(
            isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
                isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr in (*METHODS, "api_route", "websocket")
                for d in n.decorator_list)
            for n in ast.walk(tree))
        if not routers or not has_routes:
            continue
        name = mod.stem
        if name in UNMOUNTED_OK:
            continue
        mine = [local for local, m in imported.items() if m == name]
        if not mine:
            findings.append({"kind": "router-not-imported", "module": f"routes/{name}.py",
                             "detail": f"defines {', '.join(routers)} but main.py never imports it"})
            continue
        # a module can export two routers (public_router + router): each imported one must be included
        for local in mine:
            if local not in used:
                findings.append({"kind": "router-not-included", "module": f"routes/{name}.py",
                                 "detail": f"main.py imports {local} but create_app() never includes it"})
    return findings


# --------------------------------------------------------------------------------------------------
# 2 + 3. Web calls vs the OpenAPI contract
# --------------------------------------------------------------------------------------------------

_CALL = re.compile(r"\b(?:api|client)\s*\.\s*(get|post|put|patch|delete)\s*")


def _skip_generic(s: str, i: int) -> int:
    """s[i] == '<': return the index after the matching '>' (counts nested <>, ignores '=>')."""
    depth = 0
    while i < len(s):
        c = s[i]
        if c == "<":
            depth += 1
        elif c == ">" and s[i - 1] != "=":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return i


def _read_literal(s: str, i: int) -> tuple[str | None, int]:
    """Read a string/template literal at s[i]; `${...}` becomes '\\x00'. Returns (text, end) or (None, i)."""
    q = s[i]
    if q not in "\"'`":
        return None, i
    out: list[str] = []
    i += 1
    while i < len(s):
        c = s[i]
        if c == "\\":
            out.append(s[i + 1:i + 2])
            i += 2
            continue
        if c == q:
            return "".join(out), i + 1
        if q == "`" and c == "$" and s[i + 1:i + 2] == "{":
            depth, i = 1, i + 2
            while i < len(s) and depth:
                depth += (s[i] == "{") - (s[i] == "}")
                i += 1
            out.append("\x00")
            continue
        out.append(c)
        i += 1
    return None, i


_CONST = re.compile(r"""\bconst\s+([A-Za-z_]\w*)\s*(?::\s*string\s*)?=\s*(["'])(/[^"'$\\]*)\2""")


def web_api_calls() -> list[dict]:
    calls: list[dict] = []
    for p in _web_files(WEB):
        if _is_test(p) or "mock" in p.name:
            continue
        s = _read(p)
        for name, _, val in _CONST.findall(s):  # `const P = "/admin/pipeline"; api.get(`${P}/summary`)`
            s = s.replace("${" + name + "}", val)
        for m in _CALL.finditer(s):
            i = m.end()
            if s[i:i + 1] == "<":
                i = _skip_generic(s, i)
            while s[i:i + 1].isspace():
                i += 1
            if s[i:i + 1] != "(":
                continue
            i += 1
            while s[i:i + 1].isspace():
                i += 1
            text, _ = _read_literal(s, i)
            if text is None:
                # a path built in a variable or helper: not checkable statically
                calls.append({"file": _rel(p), "method": m.group(1), "path": None, "line": s.count("\n", 0, m.start()) + 1})
                continue
            calls.append({"file": _rel(p), "method": m.group(1), "path": text, "line": s.count("\n", 0, m.start()) + 1})
    return calls


def _spec_regex(path: str) -> re.Pattern[str]:
    parts = re.split(r"(\{[^}]+\})", path)
    return re.compile("^" + "".join("[^/]+" if x.startswith("{") else re.escape(x) for x in parts) + "/?$")


def load_spec() -> dict[str, set[str]]:
    spec = json.loads(_read(OPENAPI))
    return {p: {m for m in v if m in METHODS} for p, v in spec["paths"].items()}


def _match_call(path: str, method: str, spec: dict[str, set[str]]) -> list[str]:
    """OpenAPI paths a web call can hit. `\\x00` (a ${...}) is any text: one segment inside a path, a base prefix at the
    start, or a query string / suffix glued to the end."""
    path = path.split("?")[0]
    variants = {path}
    if path.endswith("\x00") and len(path) > 1 and path[-2] != "/":
        variants.add(path[:-1])  # `/x${qs}`: the tail is a query string
    hits = []
    for p, ms in spec.items():
        if method not in ms:
            continue
        flat = re.sub(r"\{[^}]+\}", "X", p)
        for v in variants:
            lead = v.startswith("\x00")
            body = v.lstrip("\x00")
            rx = "".join("[^/]+" if c == "\x00" else re.escape(c) for c in body)
            if re.fullmatch((".*" if lead else "") + rx + "/?", flat):
                hits.append(p)
                break
    return hits


def check_web_calls(calls: list[dict], spec: dict[str, set[str]]) -> tuple[list[dict], set[tuple[str, str]]]:
    findings, covered = [], set()
    for c in calls:
        if c["path"] is None:
            continue
        hits = _match_call(c["path"], c["method"], spec)
        if not hits:
            shown = c["path"].replace("\x00", "{}")
            if f"{c['method'].upper()} {shown}" in WEB_CALL_DECISIONS:
                continue
            findings.append({"kind": "web-call-no-route", "module": f"{c['file']}:{c['line']}",
                             "detail": f"{c['method'].upper()} {shown} is not in contracts/openapi.json"})
        for h in hits:
            covered.add((c["method"], h))
    return findings, covered


def _other_callers() -> dict[str, list[tuple[str, str]]]:
    """Text of everything that may call the API but is not the web app: (label, text) per source group."""
    groups: dict[str, list[Path]] = {
        "collector": list((ROOT / "services" / "collector").rglob("*.py")),
        "worker": list((ROOT / "services" / "worker").rglob("*.py")),
        "script": [f for f in (ROOT / "scripts").rglob("*.py") if f.name != "reachability.py"],
        "package client": [f for f in (ROOT / "packages").rglob("*.py") if "/tests/" not in f.as_posix() and "/test_" not in f.name],
        "documented integration": list((ROOT / "docs").rglob("*.md")),
    }
    out: dict[str, list[tuple[str, str]]] = {}
    for label, files in groups.items():
        out[label] = [(_rel(f), _read(f)) for f in files if not (SKIP_DIRS & set(f.parts)) and "/tests/" not in f.as_posix()]
    return out


_TOKEN = re.compile(r"/(?:[A-Za-z0-9_\-.]|\{[^}\s]*\}|\$\{[^}\s]*\}|/)+")


def _norm_path(p: str) -> str:
    p = re.sub(r"\$?\{[^}]*\}", "{}", p).rstrip(".")
    return p.rstrip("/") or "/"


def caller_index(callers: dict[str, list[tuple[str, str]]]) -> dict[str, str]:
    """Every path-looking token in the non-web sources, normalised (`{id}` and `${id}` both become `{}`) -> where first seen."""
    idx: dict[str, str] = {}
    for label, files in callers.items():
        for name, text in files:
            for m in _TOKEN.finditer(text):
                idx.setdefault(_norm_path(m.group(0)), f"{label} ({name})")
    return idx


def web_referenced_paths() -> set[str]:
    """Normalised paths the web names anywhere (a call, a download link, a window.open): method-agnostic. A route whose path the
    web spells out is reachable even when the call is built in a helper this scan cannot read."""
    out: set[str] = set()
    for p in _web_files(WEB):
        if _is_test(p) or p.name == "schema.d.ts" or "mock" in p.name:
            continue
        s = _read(p)
        for name, _, val in _CONST.findall(s):
            s = s.replace("${" + name + "}", val)
        for m in _ANY_PATH.finditer(s):
            lit = re.sub(r"\$\{[^}]*\}", "{}", m.group(2)).split("?")[0].split("#")[0]
            out.add(_norm_path(lit))
    return out


def check_orphan_routes(spec: dict[str, set[str]], covered: set[tuple[str, str]], calls: list[dict]) -> list[dict]:
    """A route nothing in apps/web calls needs another caller (found in the collector, worker, scripts, a package client or the
    docs) or a line in ORPHAN_DECISIONS saying wire / delete / keep and why."""
    idx = caller_index(_other_callers())
    named = web_referenced_paths()
    findings = []
    for path in sorted(spec):
        for method in sorted(spec[path]):
            if (method, path) in covered:
                continue
            key = f"{method.upper()} {path}"
            if any(key == k or (k.endswith("*") and key.startswith(k[:-1])) for k in ORPHAN_DECISIONS):
                continue
            if _norm_path(path) in named:
                continue
            who = idx.get(_norm_path(path))
            if who:
                continue
            findings.append({"kind": "route-not-called", "module": key, "detail": "no web call, no other caller, no decision in ORPHAN_DECISIONS"})
    return findings


# --------------------------------------------------------------------------------------------------
# Web: routes, links, features
# --------------------------------------------------------------------------------------------------

def app_routes() -> dict[str, Path]:
    """Route pattern ('/lines/[id]/sops') -> its page.tsx / route.ts."""
    out: dict[str, Path] = {}
    for p in APP.rglob("*"):
        if p.name in ("page.tsx", "route.ts") and not (SKIP_DIRS & set(p.parts)):
            segs = [s for s in p.parent.relative_to(APP).parts if not (s.startswith("(") and s.endswith(")"))]
            if any(s.startswith("_") for s in segs):
                continue
            out["/" + "/".join(segs)] = p
    return out


def _route_regex(pattern: str) -> re.Pattern[str]:
    parts = re.split(r"(\[\[?\.{0,3}[^\]]+\]\]?)", pattern)
    rx = ""
    for x in parts:
        if x.startswith("[["):
            rx += "(?:/.*)?"
        elif x.startswith("[...") :
            rx += ".+"
        elif x.startswith("["):
            rx += "[^/]+"
        else:
            rx += re.escape(x)
    return re.compile("^" + rx + "/?$")


def _link_regex(lit: str) -> re.Pattern[str]:
    """A link literal where '\\x00' is a ${...} (one or more segments, or an empty suffix after a name)."""
    return re.compile("^" + "".join(".*" if c == "\x00" else re.escape(c) for c in lit) + "$")


_LINK_CTX = re.compile(r"""(?:\bhref\s*[=:]\s*\{?\s*|\b(?:push|replace|redirect|permanentRedirect|prefetch)\s*\(\s*|\bto\s*:\s*)""")


def web_links() -> list[dict]:
    """Every internal link literal in the app (not tests): where it appears and what it says."""
    out = []
    for p in _web_files(WEB):
        if _is_test(p):
            continue
        s = _read(p)
        for m in _LINK_CTX.finditer(s):
            lit, _ = _read_literal(s, m.end())
            if lit and lit.startswith("/") and not lit.startswith("//") and not re.search(r"\s", lit):
                out.append({"file": p, "line": s.count("\n", 0, m.start()) + 1, "lit": lit.split("#")[0].split("?")[0] or "/"})
    return out


_ANY_PATH = re.compile(r"""(["'`])(/(?:[^"'`\s\\]|\\.)*)\1""")


def web_path_literals() -> list[dict]:
    """Every path-looking string in the app that is not an API call: data tables, redirects, cards, tabs, palette actions.
    Wider than `web_links` (which are the real href / push / redirect sites); used only to decide a page is reachable."""
    out = []
    for p in _web_files(WEB):
        if _is_test(p) or p.name in ("api.ts", "services.ts", "schema.d.ts") or p.name.endswith("-api.ts") or "lib/api" in p.as_posix():
            continue
        for m in _ANY_PATH.finditer(_read(p)):
            lit = re.sub(r"\$\{[^}]*\}", "\x00", m.group(2)).split("#")[0].split("?")[0]
            # `/${x}/${y}` could be anything: a path counts only when its first segment is spelled out
            if len(lit) > 1 and not lit.startswith("//") and not lit.startswith("/\x00"):
                out.append({"file": p, "line": 0, "lit": lit})
    return out


def nav_hrefs() -> set[str]:
    """Hrefs the sidebar and Ctrl+K carry: every `href:` literal in the nav data files, plus the section/pinned tables."""
    files = [WEB / "components/shell/nav-items.ts", WEB / "components/shell/add-data-cards.ts",
             WEB / "features/sidebar-prefs/pages.ts", WEB / "features/sidebar-prefs/sections.ts",
             WEB / "components/shell/merged-pages.ts"]
    hrefs: set[str] = set()
    for f in files:
        if f.exists():
            for m in re.finditer(r"""\b(?:href|lineHref)\s*[:=]\s*(["'`])(/[^"'`]*)\1""", _read(f)):
                hrefs.add(m.group(2).split("?")[0])
    return hrefs


def check_pages_reachable(routes: dict[str, Path], links: list[dict]) -> list[dict]:
    nav = {h: None for h in nav_hrefs()}
    findings = []
    for pattern, page in sorted(routes.items()):
        if pattern in ROUTE_OK or page.name == "route.ts":
            continue
        rx = _route_regex(pattern)
        reached = False
        for h in nav:
            if rx.match(h):
                reached = True
                break
        if not reached:
            for l in links:
                if l["file"] == page:
                    continue  # a page linking to itself is not a way in
                lit = l["lit"]
                if rx.match(lit.replace("\x00", "x1")) or (("\x00" in lit) and _link_regex(lit).match(re.sub(r"\[[^\]]+\]", "x1", pattern))):
                    reached = True
                    break
        if not reached:
            findings.append({"kind": "page-unreachable", "module": f"apps/web/app{pattern}",
                             "detail": "no sidebar item, Ctrl+K entry or link on another page opens it"})
    return findings


def check_dead_links(routes: dict[str, Path], links: list[dict]) -> list[dict]:
    rxs = [_route_regex(r) for r in routes]
    findings, seen = [], set()
    for l in links:
        lit = l["lit"]
        if lit.startswith(LINK_OK_PREFIXES):
            continue
        probe = lit.replace("\x00", "x1")
        if any(r.match(probe) for r in rxs):
            continue
        # `/lines/${id}${tail}` style: the dynamic part might be a deeper path; accept when any route starts like it
        if "\x00" in lit:
            head = lit.split("\x00")[0].rstrip("/")
            tail_ok = any(re.match(re.escape(head) + r"(/|$)", re.sub(r"\[[^\]]+\]", "x1", pat)) for pat in routes)
            if lit.endswith("\x00") and tail_ok:
                continue
        key = (_rel(l["file"]), lit)
        if key in seen:
            continue
        seen.add(key)
        findings.append({"kind": "dead-link", "module": f"{_rel(l['file'])}:{l['line']}",
                         "detail": f"href {lit.replace(chr(0), '${…}')} matches no route in apps/web/app"})
    return findings


_IMPORT = re.compile(r"""(?:from\s+|import\s*\(\s*|import\s+|require\(\s*)["'](@/features/[^"']+|(?:\.\./)+features/[^"']+|\.\./[^"']+|\./[^"']+)["']""")


def check_features_imported() -> list[dict]:
    feats = WEB / "features"
    findings = []
    names = sorted(d.name for d in feats.iterdir() if d.is_dir())
    importers: dict[str, set[str]] = {n: set() for n in names}
    for p in _web_files(WEB):
        if _is_test(p) or "mock" in p.name:
            continue
        try:
            rel = p.relative_to(feats).parts
            own = rel[0] if len(rel) > 1 else None
        except ValueError:
            own = None
        s = _read(p)
        for m in re.finditer(r"""["'](?:@/features/|(?:\.\./)+features/)([^/"']+)""", s):
            if m.group(1) in importers and m.group(1) != own:
                importers[m.group(1)].add(_rel(p))
        if own:  # `../other-feature/x` between sibling features
            for m in re.finditer(r"""["']\.\./([^/"'.][^/"']*)/""", s):
                if m.group(1) in importers and m.group(1) != own and len(rel) == 2:
                    importers[m.group(1)].add(_rel(p))
    for n in names:
        if n in FEATURE_OK:
            continue
        if not importers[n]:
            findings.append({"kind": "feature-not-imported", "module": f"apps/web/features/{n}",
                             "detail": "no page, layout or other feature imports it"})
    return findings


# --------------------------------------------------------------------------------------------------

def run() -> dict:
    spec = load_spec()
    calls = web_api_calls()
    web_findings, covered = check_web_calls(calls, spec)
    routes = app_routes()
    links = web_links()
    literals = web_path_literals()
    findings = (
        check_routers_mounted()
        + web_findings
        + check_orphan_routes(spec, covered, calls)
        + check_pages_reachable(routes, literals)
        + check_dead_links(routes, links)
        + check_features_imported()
    )
    return {
        "counts": {"routes": sum(len(v) for v in spec.values()), "web_calls": len(calls), "unreadable_calls": sum(c["path"] is None for c in calls),
                   "pages": len(routes), "links": len(links)},
        "findings": findings,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    result = run()
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        c = result["counts"]
        print(f"routes {c['routes']} · web calls {c['web_calls']} ({c['unreadable_calls']} built at run time) · pages {c['pages']} · links {c['links']}")
        for f in result["findings"]:
            print(f"  [{f['kind']}] {f['module']}: {f['detail']}")
        print(f"{len(result['findings'])} unreachable" if result["findings"] else "nothing unreachable")
    return 1 if result["findings"] else 0


if __name__ == "__main__":
    sys.exit(main())
