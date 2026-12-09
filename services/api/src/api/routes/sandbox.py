"""Try it in five minutes (brief 127): a private copy of a fictional messy plant, no login, nothing connected.

POST /public/sandbox                       create a sandbox (per-IP rate limited; returns the token once)
GET  /public/sandbox/session               expiry counter and which steps were visited   (X-Sandbox-Token)
GET  /public/sandbox/path                  the guided path: fault -> fix -> no-spare drive -> cockpit
GET  /public/sandbox/path/{step}           one step, every claim cited to a sandbox file and page or rung
GET  /public/sandbox/cockpit               what the messy import found
POST /public/sandbox/ask                   canned answers only; each session has a small budget
GET  /public/sandbox/files-only            the one paragraph IT can approve (also in the security pack)
POST /trial/files-only                     signed-in user: mark my workspace files-only (no collector, no network)
GET  /trial/files-only

Public on purpose: no auth dependency and no scope in ROUTE_SCOPES. All data is synthetic and written by us
(``data/sandbox``). There are no cookies: the visitor holds a random token in a header. No LLM is called; the ask
box returns canned answers chosen by keyword, so there is no AI bill to cap beyond the per-session count.
Whether a part is safe to install is never said here: the discontinued drive is "needs a person's review".
Read-only toward plant systems, always.
"""
from __future__ import annotations

import csv
import json
import logging
import math
import os
import re
import time
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from parser import normalize_catalog_number
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from ..core.rate_limit import InMemoryTokenBucket
from ..db import get_engine, tenant_db
from ..deps import require

log = logging.getLogger("api.sandbox")

STEPS = ("fault", "fix", "no-spare", "cockpit")
STEP_TITLES = {"fault": "A fault happens", "fix": "The fix, cited", "no-spare": "The drive with no spare",
               "cockpit": "The cockpit"}
FILES_ONLY_STATEMENT = (
    "The files-only trial reads only the exports your people upload (PLC project files, storeroom sheets, CMMS "
    "exports, manuals). It installs no collector, opens no connection to any PLC, MES or CMMS, and has no network "
    "path to the plant; the trial workspace cannot be switched to a live connection while it is a trial, and the "
    "product is read-only toward plant systems in every mode. Delete the workspace and the uploaded files go with it."
)
MAX_QUESTION = 300


class SandboxSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    SANDBOX_CREATE_PER_MIN: int = 5  # sandboxes per IP per minute (bucket size too); 0 disables
    SANDBOX_READ_PER_MIN: int = 120  # guided-path reads per IP per minute; 0 disables
    SANDBOX_DATA_DIR: str = ""  # defaults to <repo>/data/sandbox


class SandboxLimiter:
    """Per-IP token buckets, in memory (each instance limits on its own), bounded."""

    def __init__(self, create_per_min: int, read_per_min: int, clock: Callable[[], float] = time.monotonic):
        self.create_per_min, self.read_per_min = create_per_min, read_per_min
        self.bucket = InMemoryTokenBucket(clock=clock, max_keys=10_000)

    def take(self, kind: Literal["create", "read"], ip: str) -> tuple[bool, float]:
        per = self.create_per_min if kind == "create" else self.read_per_min
        if per <= 0:
            return True, 0.0
        return self.bucket.take(f"sandbox-{kind}:{ip}", per, per / 60.0)


@lru_cache(maxsize=1)
def get_limiter() -> SandboxLimiter:
    cfg = SandboxSettings()
    return SandboxLimiter(cfg.SANDBOX_CREATE_PER_MIN, cfg.SANDBOX_READ_PER_MIN)


# --------------------------------------------------------------------------- the template data

def data_dir() -> Path:
    cfg = SandboxSettings().SANDBOX_DATA_DIR
    return Path(cfg) if cfg else Path(__file__).resolve().parents[5] / "data" / "sandbox"


_QTY_WORDS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "ten": 10}


def parse_qty(raw: str) -> tuple[Optional[int], bool]:
    """(quantity, was_clean). '6 ' -> 6 (messy), 'two' -> 2 (messy), '~20' -> 20 (messy), '' -> None."""
    t = (raw or "").strip()
    if not t:
        return None, False
    if t.isdigit():
        return int(t), t == raw
    m = re.fullmatch(r"~?\s*(\d+)", t)
    if m:
        return int(m.group(1)), False
    return _QTY_WORDS.get(t.lower()), False


class Template:
    """Everything the sandbox shows, read from ``data/sandbox``. Deterministic, no network, no AI."""

    def __init__(self, root: Path):
        self.root = root
        self.scenario: dict[str, Any] = json.loads((root / "scenario.json").read_text(encoding="utf-8"))
        self.plc_lines = (root / "plc" / "FILLER2_MAIN_export.txt").read_text(encoding="utf-8").splitlines()
        self.spares = self._spares()
        self.work_orders = list(csv.DictReader((root / "cmms_work_orders.csv").open(encoding="utf-8")))

    def _spares(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        area = ""
        with (self.root / "spares.csv").open(encoding="utf-8", newline="") as f:
            for i, row in enumerate(csv.reader(f), start=1):
                if i <= 2 or not any(c.strip() for c in row):
                    continue  # title row and header row
                if row[0].strip() and not row[2].strip():
                    area = row[0].strip()  # a merged cell exported as one filled cell and blanks
                    continue
                qty, clean = parse_qty(row[3] if len(row) > 3 else "")
                raw_cat = row[2].strip()
                base, _series = normalize_catalog_number(raw_cat)
                out.append({"row": i, "area": area, "description": " ".join(row[1].split()), "raw_catalog": raw_cat,
                            "catalog": base, "qty": qty, "bin": row[4].strip() if len(row) > 4 else "",
                            "needs_cleanup": (not clean) or raw_cat != base})
        return out

    def plc_rung(self, n: int) -> tuple[list[str], int]:
        """The lines of rung n (its header plus body) and the 1-based file line the rung starts on."""
        start = next(i for i, ln in enumerate(self.plc_lines) if ln.startswith(f"RUNG {n} "))
        body = [self.plc_lines[start]]
        for ln in self.plc_lines[start + 1:]:
            if ln.startswith("RUNG"):
                break
            body.append(ln)
        return body, start + 1

    def on_hand(self, catalog: str) -> int:
        """Total on the shelf across every row whose catalog number matches after cleanup. None counts as 0."""
        want = normalize_catalog_number(catalog)[0]
        return sum(r["qty"] or 0 for r in self.spares if r["catalog"] == want)

    def spare_rows(self, catalog: str) -> list[dict[str, Any]]:
        want = normalize_catalog_number(catalog)[0]
        return [r for r in self.spares if r["catalog"] == want]


@lru_cache(maxsize=2)
def _template_for(root: str) -> Template:
    return Template(Path(root))


def get_template() -> Template:
    return _template_for(str(data_dir()))


# --------------------------------------------------------------------------- response models

class SandboxCitationOut(BaseModel):
    label: str
    file: str
    locator: str  # "rung 15", "page 112", "row 11", "WO-20931"
    quote: Optional[str] = None


class SandboxSessionOut(BaseModel):
    plant: str
    line: str
    synthetic: bool = True
    expires_at: str
    seconds_left: int
    steps: list[str]
    visited: list[str]
    asks_left: int
    token: Optional[str] = Field(None, description="Only on creation. Send it as X-Sandbox-Token.")


class SandboxStepOut(BaseModel):
    step: str
    title: str
    headline: str
    body: str
    citations: list[SandboxCitationOut]
    spare: Optional[dict[str, Any]] = None
    next: Optional[str] = None


class SandboxCockpitOut(BaseModel):
    plant: str
    line: str
    machines: list[dict[str, Any]]
    counts: dict[str, int]
    cleanup_notes: list[str]
    open_questions: list[str]


class SandboxAskIn(BaseModel):
    question: str = Field(..., min_length=1, max_length=MAX_QUESTION)


class SandboxAskOut(BaseModel):
    answer: str
    canned: bool = True
    asks_left: int
    note: str = "Sample answers only. A person decides what is safe to install."


class SandboxFilesOnlyOut(BaseModel):
    statement: str
    files_only: bool = True
    collector_enabled: bool = False
    network_access: bool = False
    started_at: Optional[str] = None


# --------------------------------------------------------------------------- guided path content

def _wo_cites(t: Template, ids: list[str]) -> list[SandboxCitationOut]:
    by_id = {w["wo_id"]: w for w in t.work_orders}
    return [SandboxCitationOut(label=f"Work order {i}", file="cmms_work_orders.csv", locator=i,
                               quote=by_id[i]["problem_description"]) for i in ids if i in by_id]


def build_step(t: Template, step: str) -> SandboxStepOut:
    sc = t.scenario
    fault, fix = sc["fault"], sc["fix"]
    nxt = STEPS[STEPS.index(step) + 1] if step != STEPS[-1] else None
    if step == "fault":
        wos = _wo_cites(t, fix["history"])
        return SandboxStepOut(
            step=step, title=STEP_TITLES[step], next=nxt,
            headline=f"{fault['machine']}: {fault['drive']} trips on {fault['code']} {fault['name']}",
            body="The line stops. Maintenance has seen this before, but every write-up spells it differently "
                 "(F4, F04, F004, 'undervoltage'). We matched them to one fault code.",
            citations=wos)
    if step == "fix":
        rung, line_no = t.plc_rung(fix["plc"]["rung"])
        page = fix["manual"]["page"]
        manual = (t.root / fix["manual"]["file"]).read_text(encoding="utf-8")
        section = manual.split(f"## Page {page}:")[1].split("\n## ")[0].strip()
        return SandboxStepOut(
            step=step, title=STEP_TITLES[step], next=nxt, headline=f"Fix for {fault['code']} on {fault['drive']}",
            body=fix["summary"],
            citations=[
                SandboxCitationOut(label="PLC rung", file=fix["plc"]["file"], locator=f"rung {fix['plc']['rung']}",
                                   quote=" ".join(x.strip() for x in rung)),
                SandboxCitationOut(label="Manual", file=fix["manual"]["file"], locator=f"page {page}",
                                   quote=section.split("\n", 1)[1].strip() if "\n" in section else section),
            ] + _wo_cites(t, fix["history"][:1]),
            spare=_spare_view(t, fix["spare_catalog"]))
    if step == "no-spare":
        cat = fix["spare_catalog"]
        life = sc["lifecycle"][cat]
        view = _spare_view(t, cat)
        return SandboxStepOut(
            step=step, title=STEP_TITLES[step], next=nxt,
            headline=f"{cat} is discontinued and there is no spare on the shelf",
            body=f"{view['summary']} {life['note']} This is not a compatibility verdict: a person reviews it.",
            citations=[SandboxCitationOut(label="Lifecycle", file=life["source"], locator=f"page {life['page']}",
                                          quote=life["note"])]
            + [SandboxCitationOut(label="Storeroom sheet", file="spares.csv", locator=f"row {r['row']}",
                                  quote=f"{r['raw_catalog']}: qty {r['qty']}, {r['bin']}") for r in view["rows"]],
            spare=view)
    return SandboxStepOut(step="cockpit", title=STEP_TITLES["cockpit"], next=None,
                          headline="Your line at a glance",
                          body="Open the cockpit to see what the import found, what it cleaned up and what still "
                               "needs a person.", citations=[])


def _spare_view(t: Template, catalog: str) -> dict[str, Any]:
    rows = t.spare_rows(catalog)
    n = t.on_hand(catalog)
    status = t.scenario["lifecycle"].get(catalog, {}).get("status", "unknown")
    summary = (f"The storeroom sheet lists {len(rows)} rows for it (one with a typo in the catalog number) and "
               f"{n} on hand." if len(rows) > 1 else f"The storeroom sheet shows {n} on hand.")
    return {"catalog": catalog, "on_hand": n, "lifecycle": status, "summary": summary, "rows": rows}


def build_cockpit(t: Template) -> SandboxCockpitOut:
    sc = t.scenario
    cat = sc["fix"]["spare_catalog"]
    fixed = [r for r in t.spares if r["needs_cleanup"]]
    drive_wos = [w for w in t.work_orders if re.search(r"drv\s*3|drive\s*3", w["asset"] + " " + w["problem_description"], re.I)]
    zero = sorted({r["catalog"] for r in t.spares if r["qty"] == 0 and t.on_hand(r["catalog"]) == 0})
    return SandboxCockpitOut(
        plant=sc["plant"], line=sc["line"],
        machines=[{"name": sc["machine"], "status": "fault history", "open_issue": f"{sc['fault']['code']} on {sc['fault']['drive']}"},
                  {"name": "Capper", "status": "ok", "open_issue": None},
                  {"name": "Labeler", "status": "ok", "open_issue": None}],
        counts={"spare_rows": len(t.spares), "work_orders": len(t.work_orders),
                "work_orders_for_drive_3": len(drive_wos), "rows_cleaned_up": len(fixed),
                "parts_with_no_spare": len(zero), "discontinued_parts": len(sc["lifecycle"])},
        cleanup_notes=[f"Row {r['row']}: '{r['raw_catalog']}' read as {r['catalog']}"
                       + ("" if r["qty"] is not None else ", quantity missing") for r in fixed],
        open_questions=[f"{cat} is discontinued with {t.on_hand(cat)} on hand: a person decides the plan.",
                        "Tag Conv_in_OK looks unused (rung 16): confirm before deleting."])


def answer_for(t: Template, question: str) -> str:
    q = question.lower()
    for item in t.scenario["ask"]:
        if any(k in q for k in item["keywords"]):
            return item["answer"]
    return ("This sample only knows about Filler 2, Drive 3 and its spare. Try asking about the F004 fault, the "
            "spare, or the PLC rung.")


# --------------------------------------------------------------------------- routes

router = APIRouter(tags=["public"])
PATH = "/public/sandbox"


def _ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _limit(kind: Literal["create", "read"], request: Request, limiter: SandboxLimiter) -> None:
    ok, retry = limiter.take(kind, _ip(request))
    if not ok:
        raise HTTPException(429, "Too many requests; try again shortly",
                            headers={"Retry-After": str(max(1, math.ceil(retry))), "Cache-Control": "no-store"})


def _session_out(sess, t: Template, token: Optional[str] = None) -> SandboxSessionOut:
    from store.sandbox import MAX_ASKS
    return SandboxSessionOut(
        plant=t.scenario["plant"], line=t.scenario["line"], expires_at=sess.expires_at.isoformat(),
        seconds_left=sess.seconds_left(), steps=list(STEPS), visited=list(sess.state.get("visited", [])),
        asks_left=MAX_ASKS - int(sess.state.get("asks", 0)), token=token)


def _live(token: Optional[str]):
    """The live session for the header token, or 410 SANDBOX_EXPIRED / 401 when none was sent."""
    from store import service_session
    from store.errors import StoreNotFound
    from store.sandbox import get
    if not token:
        raise HTTPException(401, "Send the sandbox token in X-Sandbox-Token")
    with service_session(get_engine()) as s:
        try:
            return get(s, token)
        except StoreNotFound:
            raise HTTPException(410, "This sandbox has expired or never existed. Start a new one at /try.",
                                headers={"Cache-Control": "no-store"}) from None


@router.post(PATH, response_model=SandboxSessionOut, status_code=201)
def create_sandbox(request: Request, limiter: SandboxLimiter = Depends(get_limiter),
                   t: Template = Depends(get_template)) -> SandboxSessionOut:
    """Open a private copy of Riverside Packaging, Line 2. Expired sandboxes are purged on the way in."""
    from store import service_session
    from store.sandbox import SandboxFull, create, purge_expired
    _limit("create", request, limiter)
    with service_session(get_engine()) as s:
        purged = purge_expired(s)
        try:
            sess = create(s, t.scenario["template"])
        except SandboxFull:
            raise HTTPException(503, "The demo is busy right now; try again in a few minutes.",
                                headers={"Retry-After": "300"}) from None
    log.info("sandbox created", extra={"purged": purged})  # no IP, no token in logs
    return _session_out(sess, t, sess.token)


@router.get(PATH + "/session", response_model=SandboxSessionOut)
def sandbox_session(request: Request, x_sandbox_token: Optional[str] = Header(None),
                    limiter: SandboxLimiter = Depends(get_limiter),
                    t: Template = Depends(get_template)) -> SandboxSessionOut:
    _limit("read", request, limiter)
    return _session_out(_live(x_sandbox_token), t)


@router.get(PATH + "/path", response_model=list[SandboxStepOut])
def sandbox_path(request: Request, x_sandbox_token: Optional[str] = Header(None),
                 limiter: SandboxLimiter = Depends(get_limiter),
                 t: Template = Depends(get_template)) -> list[SandboxStepOut]:
    _limit("read", request, limiter)
    _live(x_sandbox_token)
    return [build_step(t, s) for s in STEPS]


@router.get(PATH + "/path/{step}", response_model=SandboxStepOut)
def sandbox_step(step: str, request: Request, x_sandbox_token: Optional[str] = Header(None),
                 limiter: SandboxLimiter = Depends(get_limiter),
                 t: Template = Depends(get_template)) -> SandboxStepOut:
    from store import service_session
    from store.sandbox import mark_visited
    _limit("read", request, limiter)
    if step not in STEPS:
        raise HTTPException(404, "No such step")
    sess = _live(x_sandbox_token)
    with service_session(get_engine()) as s:
        mark_visited(s, sess.id, step)
    return build_step(t, step)


@router.get(PATH + "/cockpit", response_model=SandboxCockpitOut)
def sandbox_cockpit(request: Request, x_sandbox_token: Optional[str] = Header(None),
                    limiter: SandboxLimiter = Depends(get_limiter),
                    t: Template = Depends(get_template)) -> SandboxCockpitOut:
    from store import service_session
    from store.sandbox import mark_visited
    _limit("read", request, limiter)
    sess = _live(x_sandbox_token)
    with service_session(get_engine()) as s:
        mark_visited(s, sess.id, "cockpit")
    return build_cockpit(t)


@router.post(PATH + "/ask", response_model=SandboxAskOut)
def sandbox_ask(body: SandboxAskIn, request: Request, x_sandbox_token: Optional[str] = Header(None),
                limiter: SandboxLimiter = Depends(get_limiter), t: Template = Depends(get_template)) -> SandboxAskOut:
    """Canned answers by keyword. Each session may ask a few times; no model is called."""
    from store import service_session
    from store.sandbox import spend_ask
    _limit("read", request, limiter)
    sess = _live(x_sandbox_token)
    with service_session(get_engine()) as s:
        left = spend_ask(s, sess.id)
    if left is None:
        raise HTTPException(429, "This sandbox has used its questions. Start a new one, or try your own files.")
    return SandboxAskOut(answer=answer_for(t, body.question), asks_left=left)


@router.get(PATH + "/files-only", response_model=SandboxFilesOnlyOut)
def files_only_statement() -> SandboxFilesOnlyOut:
    return SandboxFilesOnlyOut(statement=FILES_ONLY_STATEMENT)


@router.post("/trial/files-only", response_model=SandboxFilesOnlyOut, status_code=201)
def start_files_only_trial(principal=Depends(require("plant:write"))) -> SandboxFilesOnlyOut:
    """Mark the caller's workspace as a files-only trial (idempotent). Upload with the normal import."""
    from store.sandbox import start_trial
    with tenant_db(principal) as s:
        tw = start_trial(s)
    return SandboxFilesOnlyOut(statement=FILES_ONLY_STATEMENT, started_at=tw.created_at.isoformat())


@router.get("/trial/files-only", response_model=SandboxFilesOnlyOut)
def get_files_only_trial(principal=Depends(require("plant:read"))) -> SandboxFilesOnlyOut:
    from store.sandbox import get_trial
    with tenant_db(principal) as s:
        tw = get_trial(s)
    if tw is None:
        raise HTTPException(404, "This workspace is not a files-only trial")
    return SandboxFilesOnlyOut(statement=FILES_ONLY_STATEMENT, collector_enabled=tw.collector_enabled,
                               network_access=tw.network_access, started_at=tw.created_at.isoformat())
