"""Answer accuracy (brief 120): check every citation before an answer is shown, tech verdicts, accuracy per line.

POST /answers/check                 an answer about to be shown (troubleshoot, fault trace, voice, chat ...) with its
                                    citations -> each citation checked against the machine's files, the answer
                                    recorded; "could not verify" in plain words for any that fail
GET  /answers                       answers shown (filter by machine, line, verdict), newest checks first
GET  /answers/{id}                  one answer with its checks and verdicts
POST /answers/{id}/feedback         right | wrong | partly, with an optional "what was wrong"
GET  /lines/{id}/accuracy?weeks=    share marked right, share with every citation verified, weekly trend, and the
                                    pilot evidence value for "cited answers verified"

The checks are fixed rules (``rules.answer_checks``): the rung is in the parsed PLC program, the manual page exists
and contains the quoted text, the part is in the storeroom list with its quantity. AI proposes and cites; these
rules decide whether a citation checks out; a person says whether the answer was right. An answer marked wrong is
not offered again unchanged: the same answer to the same question comes back with ``offered = false`` and the
earlier reason. A "wrong" with a reason is filed as a correction for review on the machine's knowledge page.
Read-only toward the plant: nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from rules import answer_checks as ac

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["answers"])
log = logging.getLogger("api.answer_feedback")

MAX_DEVICES = 200
MAX_DOCUMENTS = 10
MAX_PROGRAM_BYTES = 30 * 1024 * 1024
MAX_MANUALS = 5
MAX_STOCK_ROWS = 5000
DEFAULT_WEEKS = 12
MAX_WEEKS = 52
PILOT_CRITERION = "cited_answers_verified"
PILOT_CRITERION_LABEL = "Cited answers verified: share of answers with every citation checked against the plant's files"
WRONG_BEFORE = "An earlier copy of this answer was marked wrong"

Feature = Literal["troubleshoot", "fault_trace", "voice", "chat", "line_assistant", "copilot"]
Verdict = Literal["right", "wrong", "partly"]


# ---- schemas ---------------------------------------------------------------------------------------

class CitationRaw(BaseModel):
    """A citation as the feature returned it. Troubleshoot: id/kind/label/document_id/page/quote. Fault trace:
    ``citation`` like "MainProgram/Faults rung 12". Explicit program/routine/number/catalog_number win."""
    id: Optional[str] = Field(default=None, max_length=300)
    kind: Optional[str] = Field(default=None, max_length=40)
    label: Optional[str] = Field(default=None, max_length=300)
    citation: Optional[str] = Field(default=None, max_length=300)
    document_id: Optional[str] = Field(default=None, max_length=100)
    page: Optional[int] = Field(default=None, ge=0, le=100_000)
    quote: Optional[str] = Field(default=None, max_length=ac.MAX_QUOTE)
    program: Optional[str] = Field(default=None, max_length=200)
    routine: Optional[str] = Field(default=None, max_length=200)
    number: Optional[int] = Field(default=None, ge=0, le=1_000_000)
    catalog_number: Optional[str] = Field(default=None, max_length=100)
    qty: Optional[int] = Field(default=None, ge=0, le=10_000_000)


class AnswerCheckIn(BaseModel):
    feature: Feature
    machine_id: Optional[UUID] = None
    question: str = Field(min_length=1, max_length=2000)
    answer_text: str = Field(min_length=1, max_length=20000)
    citations: list[CitationRaw] = Field(default_factory=list, max_length=200)


class OpenOut(BaseModel):
    kind: str
    program: Optional[str] = None
    routine: Optional[str] = None
    number: Optional[int] = None
    document_id: Optional[str] = None
    page: Optional[int] = None
    catalog_number: Optional[str] = None
    bins: list[str] = Field(default_factory=list)
    work_order: Optional[str] = None


class CheckResultOut(BaseModel):
    citation_id: str
    kind: Literal["rung", "manual", "part", "work_order", "other"]
    label: str
    status: Literal["verified", "not_verified", "not_checked"]
    message: str = Field(description="Plain words; starts with 'Could not verify' when the check failed")
    rule: str
    source: str
    open: OpenOut
    qty_on_hand: Optional[int] = None


class WrongBeforeOut(BaseModel):
    answer_id: UUID
    what_wrong: Optional[str]
    at: datetime


class AnswerOut(BaseModel):
    id: UUID
    feature: str
    machine_id: Optional[UUID]
    line_id: Optional[UUID]
    question: str
    answer_text: str
    results: list[CheckResultOut]
    citation_count: int
    verified_count: int
    all_verified: bool
    summary: str
    checks_version: str
    changes_machine: bool
    verify_before_acting: Optional[str] = Field(description="Shown on anything that changes the machine")
    verdict: Optional[Verdict] = Field(default=None, description="Latest verdict from anyone")
    my_verdict: Optional[Verdict] = None
    created_at: datetime


class AnswerCheckOut(AnswerOut):
    offered: bool = Field(description="False when this same answer was marked wrong before: show the reason, "
                                      "not the answer as advice")
    wrong_before: Optional[WrongBeforeOut] = None
    label: str = "Citations checked by fixed rules · a person decides"


class AnswerPage(BaseModel):
    items: list[AnswerOut]
    next_cursor: Optional[str] = None


class FeedbackIn(BaseModel):
    verdict: Verdict
    what_wrong: Optional[str] = Field(default=None, max_length=2000)


class FeedbackOut(BaseModel):
    answer: AnswerOut
    verdict: Verdict
    what_wrong: Optional[str]
    correction_id: Optional[UUID] = Field(description="The correction waiting for review on the machine's knowledge page")
    correction_note: Optional[str]


class WeekOut(BaseModel):
    period: date
    answers: int
    rated: int
    share_right: Optional[float]
    share_verified: Optional[float]


class PilotEvidenceOut(BaseModel):
    criterion: str = PILOT_CRITERION
    label: str = PILOT_CRITERION_LABEL
    value: Optional[float] = Field(description="Percent; null with no answers yet")
    text: str


class AccuracyOut(BaseModel):
    line_id: UUID
    weeks: int
    answers: int
    rated: int
    right: int
    wrong: int
    partly: int
    all_verified: int
    share_right: Optional[float]
    share_verified: Optional[float]
    direction: Literal["up", "down", "flat", "not_enough_data"]
    headline: str
    trend: list[WeekOut]
    pilot_evidence: PilotEvidenceOut
    source: str


# ---- sources on file (bounded; a missing kind means "not on file", never a failed request) --------

SourceLoader = Callable[[Any, Optional[UUID], str, set], ac.Sources]


def _safe(fn: Callable[[], Any], default: Any, what: str) -> Any:
    import store
    try:
        return fn()
    except store.StoreNotFound:
        raise
    except Exception as exc:  # noqa: BLE001 - one unreadable source is "not on file", not a failed answer
        log.warning("answer_sources_section_failed", extra={"section": what, "error_class": type(exc).__name__})
        return default


def _program_rungs(s: Any, machine_id: UUID, tenant_id: str) -> Optional[list[Any]]:
    import store
    from jobqueue import get_documents
    from parser import build_logic_index

    stored = list(store.devices.list_by_machine(s, machine_id, limit=MAX_DEVICES).items)
    doc_ids = list(dict.fromkeys(d.source_document_id for d in stored if getattr(d, "source_document_id", None)))
    for doc_id in doc_ids[:MAX_DOCUMENTS]:
        try:
            doc = store.documents.get(s, doc_id)
            if getattr(doc, "kind", None) not in ("l5x", None):
                continue
            ref = doc.storage_ref
            if ref.startswith(f"{tenant_id}/"):
                ref = ref[len(tenant_id) + 1:]
            raw = get_documents().get(ref, tenant_id)
            if len(raw) > MAX_PROGRAM_BYTES:
                continue
            ix = build_logic_index(raw)
            if ix.has_logic:
                return list(ix.rungs)
        except store.StoreNotFound:
            continue
        except Exception as exc:  # noqa: BLE001 - not an L5X or unreadable: try the next document
            log.warning("answer_sources_program_unreadable", extra={"error_class": type(exc).__name__})
    return None


def _manuals(s: Any, machine_id: UUID, tenant_id: str) -> tuple[Optional[list], dict, dict]:
    import store.fault_codes as fault_codes
    from jobqueue import get_documents
    from parser.documents import read_pdf

    pages: list[ac.ManualPageText] = []
    counts: dict[str, int] = {}
    titles: dict[str, str] = {}
    for m in fault_codes.machine_manuals(s, machine_id, limit=MAX_MANUALS):
        try:
            pdf = read_pdf(get_documents().get(m.storage_ref, tenant_id))
        except Exception as exc:  # noqa: BLE001 - missing or unreadable file: the other manuals still count
            log.warning("answer_sources_manual_unreadable", extra={"error_class": type(exc).__name__})
            continue
        doc = str(m.document_id)
        counts[doc] = pdf.page_count
        titles[doc] = m.filename or "the manual"
        pages += [ac.ManualPageText(document_id=doc, page=p.number, text=p.text, title=titles[doc]) for p in pdf.pages]
    return (pages if counts else None), counts, titles


def _stock(s: Any, machine_id: UUID) -> Optional[list[ac.StockLine]]:
    import store
    ids = store.risk_scores.plant_storeroom_ids(s, machine_id)
    if not ids:
        return None
    out: list[ac.StockLine] = []
    for sid in ids:
        for r in store.storeroom.list(s, sid, limit=500).items:
            it = r.item
            out.append(ac.StockLine(catalog_number=it.raw_catalog_number or it.catalog_number,
                                    qty_on_hand=int(it.qty_on_hand or 0), bin_location=it.bin_location))
        if len(out) >= MAX_STOCK_ROWS:
            break
    return out


def _orders(s: Any, machine_id: UUID) -> Optional[list[str]]:
    import store
    got = store.risk_scores.machine_history(s, machine_id)
    return [str(w.external_id) for w in got if getattr(w, "external_id", None)] or None


def load_sources(s: Any, machine_id: Optional[UUID], tenant_id: str, kinds: set) -> ac.Sources:
    """Only what the citations need. With no machine nothing is on file and every citation 'could not verify'."""
    import store
    if machine_id is None:
        return ac.Sources()
    store.machines.get(s, machine_id)                      # 404 for a missing or other-tenant machine
    src = ac.Sources()
    if "rung" in kinds:
        src.rungs = _safe(lambda: _program_rungs(s, machine_id, tenant_id), None, "program")
    if "manual" in kinds:
        src.manual_pages, src.manual_page_counts, src.manual_titles = _safe(
            lambda: _manuals(s, machine_id, tenant_id), (None, {}, {}), "manuals")
    if "part" in kinds:
        src.stock = _safe(lambda: _stock(s, machine_id), None, "storeroom")
    if "work_order" in kinds:
        src.work_orders = _safe(lambda: _orders(s, machine_id), None, "work_orders")
    return src


def get_source_loader() -> SourceLoader:
    return load_sources


def get_answers_today() -> date:
    return datetime.now(timezone.utc).date()


# ---- mapping -----------------------------------------------------------------------------------------

def answer_out(a: Any) -> AnswerOut:
    checks = a.checks or {}
    return AnswerOut(
        id=a.id, feature=a.feature, machine_id=a.machine_id, line_id=a.line_id, question=a.question,
        answer_text=a.answer_text, results=[CheckResultOut(**r) for r in checks.get("results", [])],
        citation_count=a.citation_count, verified_count=a.verified_count, all_verified=a.all_verified,
        summary=checks.get("summary", ""), checks_version=a.checks_version, changes_machine=a.changes_machine,
        verify_before_acting=ac.VERIFY_BEFORE_ACTING if a.changes_machine else None, verdict=a.verdict,
        my_verdict=a.my_verdict, created_at=a.created_at)


def _request_id(request: Request) -> Optional[str]:
    rid = getattr(request.state, "request_id", None) or request.headers.get("x-request-id")
    return str(rid)[:64] if rid else None


# ---- routes ----------------------------------------------------------------------------------------

@router.post("/answers/check", response_model=AnswerCheckOut)
def check_answer(body: AnswerCheckIn, request: Request, principal=Depends(require("plant:read")),
                 loader: SourceLoader = Depends(get_source_loader),
                 today: date = Depends(get_answers_today)) -> AnswerCheckOut:
    import store.answer_feedback as af

    cites = [ac.from_answer_citation(c.model_dump(exclude_none=True)) for c in body.citations]
    kinds = {c.kind for c in cites}
    qk = ac.question_key(body.feature, str(body.machine_id) if body.machine_id else None, body.question)
    ah = ac.answer_hash(body.answer_text, [c.id for c in cites])
    with tenant_db(principal) as s:
        src = loader(s, body.machine_id, principal.tenant_id, kinds)
        res = ac.check_answer(cites, src)
        before = af.marked_wrong(s, qk, ah)
        rec = af.record_answer(s, af.AnswerIn(
            feature=body.feature, machine_id=body.machine_id, question=body.question, answer_text=body.answer_text,
            citations=[c.model_dump(exclude_none=True) for c in body.citations], checks=res.model_dump(mode="json"),
            checks_version=res.version, citation_count=res.citation_count, verified_count=res.verified_count,
            all_verified=res.all_verified, changes_machine=ac.changes_machine(body.answer_text), question_key=qk,
            answer_hash=ah, period=ac.week_start(today), request_id=_request_id(request)))
    log.info("answer_checked", extra={"feature": body.feature, "citations": res.citation_count,
                                      "verified": res.verified_count, "repeat_of_wrong": before is not None})
    out = answer_out(rec).model_dump()
    return AnswerCheckOut(**out, offered=before is None,
                    wrong_before=WrongBeforeOut(answer_id=before.answer_id, what_wrong=before.what_wrong, at=before.at)
                    if before else None)


@router.get("/answers", response_model=AnswerPage)
def list_answers(machine_id: Optional[UUID] = None, line_id: Optional[UUID] = None, verdict: Optional[Verdict] = None,
                 cursor: Optional[str] = None, limit: int = Query(50, ge=1, le=200),
                 principal=Depends(require("plant:read"))) -> AnswerPage:
    import store.answer_feedback as af
    with tenant_db(principal) as s:
        page = af.list_answers(s, machine_id=machine_id, line_id=line_id, verdict=verdict, cursor=cursor, limit=limit)
    return AnswerPage(items=[answer_out(a) for a in page.items], next_cursor=page.next_cursor)


@router.get("/answers/{answer_id}", response_model=AnswerOut)
def get_answer(answer_id: UUID, principal=Depends(require("plant:read"))) -> AnswerOut:
    import store.answer_feedback as af
    with tenant_db(principal) as s:
        return answer_out(af.get_answer(s, answer_id))


@router.post("/answers/{answer_id}/feedback", response_model=FeedbackOut)
def give_feedback(answer_id: UUID, body: FeedbackIn, principal=Depends(require("plant:read"))) -> FeedbackOut:
    import store.answer_feedback as af
    with tenant_db(principal) as s:
        r = af.give_feedback(s, answer_id, body.verdict, body.what_wrong)
    note = None
    if r.correction is not None:
        note = "Filed as a correction for review on the machine's knowledge page."
    elif body.verdict == "wrong" and not (body.what_wrong or "").strip():
        note = "Add what was wrong to file a correction for review."
    return FeedbackOut(answer=answer_out(r.answer), verdict=r.feedback.verdict, what_wrong=r.feedback.what_wrong,
                       correction_id=r.feedback.suggestion_id, correction_note=note)


@router.get("/lines/{line_id}/accuracy", response_model=AccuracyOut)
def line_accuracy(line_id: UUID, weeks: int = Query(DEFAULT_WEEKS, ge=1, le=MAX_WEEKS),
                  principal=Depends(require("plant:read")), today: date = Depends(get_answers_today)) -> AccuracyOut:
    import store.answer_feedback as af
    since = ac.week_start(today) - timedelta(weeks=weeks - 1)
    with tenant_db(principal) as s:
        got = af.accuracy_rollup(s, line_id, since=since)
    summ = ac.accuracy_summary([ac.WeekCounts(period=w.period, answers=w.answers, all_verified=w.all_verified,
                                              rated=w.rated, right=w.right, wrong=w.wrong, partly=w.partly)
                                for w in got])
    ev = summ.pilot_evidence_value
    text = ("No cited answers yet." if ev is None else
            f"{ev:g}% of answers had every citation verified ({summ.all_verified} of {summ.answers}).")
    return AccuracyOut(line_id=line_id, weeks=weeks, answers=summ.answers, rated=summ.rated, right=summ.right,
                       wrong=summ.wrong, partly=summ.partly, all_verified=summ.all_verified,
                       share_right=summ.share_right, share_verified=summ.share_verified, direction=summ.direction,
                       headline=summ.headline, trend=[WeekOut(**t.model_dump()) for t in summ.trend],
                       pilot_evidence=PilotEvidenceOut(value=ev, text=text), source=summ.source)

# Old names, kept for imports (OpenAPI uses the prefixed names).
CheckIn = AnswerCheckIn
CheckOut = AnswerCheckOut
