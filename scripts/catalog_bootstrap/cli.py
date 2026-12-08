"""Command line for the catalog bootstrap. Dry run unless --yes-spend; see docs/runbooks/catalog-bootstrap.md.

Each part runs the worker's ``refresh_lifecycle_into_review`` job in this process (same code as a
queued job), so every result lands in the review queue as an extraction proposal with its quote
and source URL, and every model call is logged to ``llm_call_log``. Nothing is confirmed here.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, TextIO

from ai.evals.cost import Price, load_prices

from scripts.catalog_bootstrap import runner
from scripts.catalog_bootstrap.budget import Budget, BudgetedLLM, BudgetExceeded
from scripts.catalog_bootstrap.checkpoint import Checkpoint
from scripts.catalog_bootstrap.fetching import PoliteFetcher
from scripts.catalog_bootstrap.seeds import SEED_DIR, VENDORS, SeedError, SeedPart, load_seeds, resolve_vendors
from scripts.catalog_bootstrap.sources import SOURCES_FILE, load_sources, unverified_vendors

DEFAULT_CHECKPOINT = Path(".data") / "catalog_bootstrap" / "checkpoint.jsonl"
EXIT_USAGE = 2


@dataclass
class Wiring:
    """Collaborators. Defaults are the real ones; tests pass fakes (no network, no real LLM)."""
    llm_factory: Optional[Callable[[], object]] = None  # default: ai.core.config.get_llm
    web: Optional[object] = None  # raw Fetcher; default: worker UrllibFetcher (https, public IPs)
    documents: Optional[object] = None  # page cache; default: the worker's document store
    confirmed: Optional[Callable[[str], set[str]]] = None  # vendor -> confirmed base numbers
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m scripts.catalog_bootstrap", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vendor", action="append",
                    help=f"full vendor name ({', '.join(VENDORS)}) or a short name such as rockwell, "
                         "fanuc, atlas-copco, sew; repeat for several; default all")
    ap.add_argument("--limit", type=int, default=25, help="max parts this run (default 25; 0 = no limit)")
    ap.add_argument("--max-spend-usd", type=float,
                    help="hard cap on model spend for the whole checkpointed batch, earlier runs included")
    ap.add_argument("--yes-spend", action="store_true", help="actually fetch pages and call the model")
    ap.add_argument("--resume", action="store_true", help="continue the batch in --checkpoint")
    ap.add_argument("--checkpoint", type=Path, default=DEFAULT_CHECKPOINT)
    ap.add_argument("--model", help="model to price the estimate with (default $OPENAI_MODEL or "
                                    "$ANTHROPIC_MODEL, by $AI_PROVIDER)")
    ap.add_argument("--tenant-id", default=os.environ.get("CATALOG_BOOTSTRAP_TENANT_ID"),
                    help="tenant whose review queue receives the proposals ($CATALOG_BOOTSTRAP_TENANT_ID)")
    ap.add_argument("--user-id", default=os.environ.get("CATALOG_BOOTSTRAP_USER_ID"),
                    help="member of that tenant the proposals are made as ($CATALOG_BOOTSTRAP_USER_ID)")
    ap.add_argument("--database-url", default=None, help="default $DATABASE_URL")
    ap.add_argument("--min-interval-s", type=float, default=5.0, help="seconds between requests to one host")
    ap.add_argument("--seed-dir", type=Path, default=SEED_DIR)
    ap.add_argument("--sources", type=Path, default=SOURCES_FILE)
    return ap


def _default_model() -> Optional[str]:
    provider = (os.environ.get("AI_PROVIDER") or "openai").strip().lower()
    key = "ANTHROPIC_MODEL" if provider == "anthropic" else "OPENAI_MODEL"
    return (os.environ.get(key) or "").strip() or None


def _confirmed_from_db(database_url: str) -> Callable[[str], set[str]]:
    import store

    engine = store.make_engine(database_url)

    def lookup(vendor: str) -> set[str]:
        with store.service_session(engine) as s:
            return store.catalog.catalog_numbers_with_lifecycle(s, vendor)
    return lookup


def _uuid_or_none(value: Optional[str]) -> Optional[str]:
    try:
        return str(uuid.UUID(str(value))) if value else None
    except ValueError:
        return None


def worker_research(*, tenant_id: str, user_id: str, budget: Budget, price: Price, prices: dict,
                    llm_factory: Callable[[], object], fetcher, request_id: str
                    ) -> Callable[[SeedPart, list[str]], dict]:
    """research(part, urls) running refresh_lifecycle_into_review in-process under the budget."""
    from jobqueue.status import JobStatus, MemoryJobStore, _now, get_store, set_store, uuid7
    from worker import deps, jobs_lifecycle

    set_store(MemoryJobStore())
    inner = llm_factory()

    def research(part: SeedPart, urls: list[str]) -> dict:
        llm = BudgetedLLM(inner, budget, price, prices)
        deps.configure(documents=deps.documents(), llm_factory=lambda: llm, fetcher=fetcher)
        jid = uuid7()
        get_store().put(JobStatus(job_id=jid, state="queued", request_id=request_id, created_at=_now(),
                                  updated_at=_now(), kind="refresh_lifecycle_into_review", tenant_id=tenant_id))
        jobs_lifecycle.refresh_lifecycle_into_review.apply(kwargs=dict(
            catalog_number=part.catalog_number, manufacturer=part.vendor, candidate_urls=urls,
            user_id=user_id, request_id=request_id, tenant_id=tenant_id, job_id=jid))
        status = get_store().get(jid)
        if llm.tripped:
            raise BudgetExceeded("model call refused by the spend cap")
        if status is None or status.state != "succeeded":
            code = getattr(getattr(status, "error", None), "code", None) or "unknown"
            raise RuntimeError(f"research job {getattr(status, 'state', 'missing')}: {code}")
        return dict(status.result or {})
    return research


def main(argv: Optional[list[str]] = None, wiring: Optional[Wiring] = None, out: TextIO = sys.stdout) -> int:
    w = wiring or Wiring()
    args = _parser().parse_args(argv)
    err = sys.stderr if out is sys.stdout else out

    def fail(msg: str) -> int:
        print(f"error: {msg}", file=err)
        return EXIT_USAGE

    if w.llm_factory is None:  # real run: read the project's .env like the rest of the AI layer
        from ai.core.config import load_env
        load_env()
    try:
        vendors = resolve_vendors(args.vendor)
        parts = load_seeds(args.seed_dir, vendors)
        sources = load_sources(args.sources)
    except (SeedError, OSError, ValueError) as exc:
        return fail(str(exc))
    if args.limit < 0:
        return fail("--limit must be >= 0")
    limit = args.limit or None

    model = args.model or _default_model()
    prices = load_prices()
    price = prices.get(model) if model else None
    if price is None and model:
        price = next((p for k, p in prices.items() if model.startswith(k + "-")), None)

    checkpoint = Checkpoint(args.checkpoint)
    if args.yes_spend and checkpoint.exists() and not args.resume:
        return fail(f"checkpoint {args.checkpoint} already has progress; pass --resume to continue it "
                    "or choose another --checkpoint")
    done = checkpoint.done_keys() if args.resume else set()
    spent_before = checkpoint.total_spent_usd() if args.resume else 0.0

    database_url = args.database_url or os.environ.get("DATABASE_URL")
    confirmed_lookup = w.confirmed or (_confirmed_from_db(database_url) if database_url else None)
    confirmed: set[tuple[str, str]] = set()
    if confirmed_lookup is not None:
        for v in vendors:
            confirmed |= {(v, c) for c in confirmed_lookup(v)}

    plan = runner.build_plan(parts, sources=sources, price=price or Price(0.0, 0.0), confirmed=confirmed,
                             done=done, limit=limit)
    print(runner.format_plan(plan, max_spend_usd=args.max_spend_usd, dry_run=not args.yes_spend,
                             already_spent_usd=spent_before), file=out)
    if price is None:
        print(f"Model {model or '(none set)'} has no price in the table: set --model or AI_PRICE_TABLE.",
              file=out)
    unchecked = unverified_vendors(sources, sorted({i.part.vendor for i in plan.items}))
    if unchecked:
        print(f"URL templates not yet checked by hand: {', '.join(unchecked)} "
              "(see docs/runbooks/catalog-bootstrap.md before spending)", file=out)
    if confirmed_lookup is None:
        print("No database: parts already confirmed in the catalog were not checked.", file=out)
    if not args.yes_spend:
        return 0

    # ---------------------------------------------------------------- live run guards
    if args.max_spend_usd is None or args.max_spend_usd <= 0:
        return fail("--yes-spend needs a positive --max-spend-usd")
    if price is None:
        return fail("cannot enforce the spend cap without a price for the model "
                    "(set --model, OPENAI_MODEL, or AI_PRICE_TABLE)")
    tenant_id, user_id = _uuid_or_none(args.tenant_id), _uuid_or_none(args.user_id)
    if not tenant_id or not user_id:
        return fail("--tenant-id and --user-id (UUIDs) are required to file proposals for review")
    if database_url:
        os.environ["DATABASE_URL"] = database_url
    elif w.confirmed is None:
        return fail("DATABASE_URL (or --database-url) is required: proposals go to the review queue")

    from worker import deps

    web = w.web
    if web is None:
        from worker.deps import UrllibFetcher
        web = UrllibFetcher()
    domains = sorted({d for v in vendors if v in sources for d in sources[v].allowed_domains})
    fetcher = PoliteFetcher(web, domains, documents=w.documents or deps.documents(), cache_tenant=tenant_id,
                            min_interval_s=args.min_interval_s, clock=w.clock, sleep=w.sleep)
    llm_factory = w.llm_factory
    if llm_factory is None:
        from ai.core.config import get_llm
        llm_factory = get_llm

    budget = Budget(cap_usd=args.max_spend_usd, spent_usd=spent_before)
    research = worker_research(tenant_id=tenant_id, user_id=user_id, budget=budget, price=price,
                               prices=prices, llm_factory=llm_factory, fetcher=fetcher,
                               request_id=f"catalog-bootstrap-{uuid.uuid4()}")
    try:
        summary = runner.run_plan(plan, research=research, budget=budget, checkpoint=checkpoint, out=out)
    finally:
        deps.configure(documents=deps.documents())
    counts = ", ".join(f"{k} {v}" for k, v in sorted(summary.counts.items())) or "nothing run"
    print(f"Done: {counts}. {summary.queued_for_review} proposals waiting in the review queue.", file=out)
    print(f"Spent ${summary.spent_usd:.4f} this run, ${budget.spent_usd:.4f} of ${budget.cap_usd:.2f} "
          f"in this checkpoint. Fetches: {fetcher.stats}.", file=out)
    if summary.stopped_reason == "budget":
        print("Stopped: the spend cap would be exceeded. Raise --max-spend-usd and --resume to go on.",
              file=out)
    return 0
