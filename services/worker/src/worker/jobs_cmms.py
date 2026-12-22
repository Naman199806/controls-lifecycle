"""CMMS sync jobs (MaintainX, Fiix). Read-only toward the CMMS: GET requests (Fiix: read RPCs) only.

sync_cmms         One integration: read assets, locations, parts and work orders changed since the
                  cursor; store them through the file-import paths (same dedupe, same review queue);
                  advance the cursor in the same transaction as the records.
daily_cmms_sync   Beat entry point: every connected integration of every tenant, one failing never
                  blocks the others.

The key is read from where the integration's reference says (host secret or Supabase Vault) right
before the requests and is never logged, stored in a job result or put in an error message. New or
changed machines that fixed rules could not resolve get AI proposals in the review queue when an
LLM is configured (as a file import does); a person accepts them. AI never decides anything here.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Mapping, Optional
from uuid import UUID

from ai.core import switch as ai_switch

from worker import logs
from worker.app import app
from worker.jobs import PermanentJobError, _store_engine, run_job

from jobqueue.errors import RetryableJobError

JOB_KIND = "sync_cmms"


def _filename(kind: str, at: datetime) -> str:
    from parser.cmms import LABELS

    return f"{LABELS.get(kind, kind)} sync {at.strftime('%Y-%m-%d %H:%M')} UTC"


def sync_integration(engine, tenant_id: str | UUID, user_id: str | UUID, integration_id: str | UUID, *,
                     transport=None, environ: Optional[Mapping[str, str]] = None,
                     llm_factory: Optional[Callable[[], Any]] = None, sleep: Optional[Callable[[float], None]] = None,
                     now: Optional[datetime] = None, use_ai: bool = True) -> dict:
    """Run one sync. Returns counts (no secrets). Raises PermanentJobError / RetryableJobError with
    the error code, after recording it on the integration so Settings shows what went wrong."""
    import store
    from parser.cmms import CmmsError, make_client, to_asset_result, to_work_order_result
    from store import assets, integrations, work_orders
    from store.errors import StoreInvalidInput, StoreInvalidTransition

    iid = UUID(str(integration_id))
    environ = os.environ if environ is None else environ
    at = now or datetime.now(timezone.utc)

    try:
        with store.tenant_session(engine, tenant_id, user_id) as s:
            integ = integrations.begin_sync(s, iid)
    except StoreInvalidTransition as exc:
        raise PermanentJobError(str(exc), exc.code) from None

    def fail(code: str, message: str) -> None:
        with store.tenant_session(engine, tenant_id, user_id) as s:
            integrations.fail_sync(s, iid, code, message)
        logs.log_event("cmms_sync_failed", logging.WARNING, code=code, integration_kind=integ.kind)

    try:
        with store.service_session(engine) as svc:
            secret = integrations.resolve_secret(svc, integ.secret_ref, environ)
        kw: dict[str, Any] = {"sleep": sleep} if sleep is not None else {}
        client = make_client(integ.kind, secret, integ.config, transport=transport, **kw)
        del secret
        snap = client.snapshot(since=integ.cursor)                      # network: no DB transaction open
        asset_res, wo_res = to_asset_result(snap), to_work_order_result(snap)
    except StoreInvalidInput as exc:
        fail(exc.code, str(exc))
        raise PermanentJobError(str(exc), exc.code) from None
    except CmmsError as exc:
        fail(exc.code, str(exc))
        if exc.retryable:
            raise RetryableJobError(str(exc), exc.code) from None
        raise PermanentJobError(str(exc), exc.code) from None
    except Exception as exc:  # noqa: BLE001 - recorded, then re-raised for the job runner
        fail("JOB_INTERNAL_ERROR", f"sync failed: {type(exc).__name__}")
        raise

    name = _filename(integ.kind, at)
    plant_id = UUID(integ.config["plant_id"]) if integ.config.get("plant_id") else None
    try:
        with store.tenant_session(engine, tenant_id, user_id) as s:
            saved = assets.save_import(s, name, asset_res, plant_id=plant_id) if asset_res.total_rows else None
            wo = work_orders.save_import(s, name, wo_res) if wo_res.total_rows else None
            imp = saved.import_ if saved else None
            counts = integrations.SyncCounts(
                assets_read=len(snap.assets), assets_imported=len(asset_res.assets),
                assets_rejected=len(asset_res.rejected),
                machines_created=imp.machines_created if imp else 0,
                machines_updated=imp.machines_updated if imp else 0,
                needs_review=imp.needs_review_rows if imp else 0,
                work_orders_read=len(snap.work_orders), work_orders_imported=len(wo_res.orders),
                work_orders_rejected=len(wo_res.rejected), work_orders_matched=wo.matched_rows if wo else 0,
                parts_read=len(snap.parts), locations_read=len(snap.locations), requests=snap.requests)
            integrations.finish_sync(s, iid, cursor=snap.cursor, counts=counts,
                                     asset_import_id=imp.id if imp else None,
                                     work_order_import_id=wo.id if wo else None)
    except Exception as exc:  # noqa: BLE001 - nothing was stored (one transaction); record why
        code = getattr(exc, "code", None) or "JOB_INTERNAL_ERROR"
        fail(code, f"storing the sync failed: {type(exc).__name__}")
        raise

    proposals = 0
    if saved and saved.needs_ai and use_ai:
        with ai_switch.company(str(tenant_id)):  # the daily run has no job context
            proposals = _propose(engine, tenant_id, user_id, saved.import_.id, llm_factory)
    out = {"integration_id": str(iid), "kind": integ.kind, **counts.to_dict(), "proposals": proposals,
           "asset_import_id": str(imp.id) if imp else None, "work_order_import_id": str(wo.id) if wo else None}
    logs.log_event("cmms_sync_done", integration_kind=integ.kind, assets=counts.assets_imported,
                   work_orders=counts.work_orders_imported, requests=snap.requests)
    return out


def _propose(engine, tenant_id, user_id, import_id: UUID, llm_factory) -> int:
    """AI proposals for unresolved synced machines (the same feature a file import uses). Provider
    trouble or no provider leaves the rows unmatched for a person; the sync itself stands."""
    import store
    from ai.features.asset_normalize import MAX_ITEMS, AssetText, normalize_assets
    from store import assets

    with store.tenant_session(engine, tenant_id, user_id) as s:
        todo = assets.needs_review(s, import_id, limit=MAX_ITEMS + 1)
    if not todo:
        return 0
    try:
        ai_switch.ensure_on()
        llm = (llm_factory or _default_llm)()
    except Exception:  # noqa: BLE001 - AI off or not configured
        llm = None
    if llm is None:
        with store.tenant_session(engine, tenant_id, user_id) as s:
            assets.set_ai_status(s, import_id, "not_configured")
        return 0
    by_key = {t.external_id: t for t in todo}
    try:
        res = normalize_assets(llm, [AssetText(t.external_id, t.text) for t in todo], max_items=MAX_ITEMS)
    except Exception as exc:  # noqa: BLE001 - provider outage: never break the sync
        logs.log_event("asset_normalize_failed", logging.WARNING, code=getattr(exc, "code", type(exc).__name__))
        with store.tenant_session(engine, tenant_id, user_id) as s:
            assets.set_ai_status(s, import_id, "failed")
        return 0
    status = "done"
    if res.skipped or res.failed or res.unanswered or len(todo) > MAX_ITEMS:
        status = "partial" if res.proposals else "failed"
    with store.tenant_session(engine, tenant_id, user_id) as s:
        n = assets.record_proposals(s, import_id, [
            assets.ProposalIn(machine_id=by_key[p.key].machine_id, external_id=p.key,
                              source_row=by_key[p.key].source_row, payload=p.payload(), confidence=p.confidence,
                              evidence=p.evidence)
            for p in res.proposals if p.key in by_key], model=res.calls[-1].model if res.calls else None,
            ai_status=status)
    _log_calls(engine, tenant_id, res.calls)
    return n


def _default_llm():
    from worker import deps

    return deps.llm()


def _log_calls(engine, tenant_id, calls) -> None:
    """One llm_call_log row per model call (usage only, never prompt or reply text)."""
    if not calls:
        return
    import store

    try:
        with store.service_session(engine) as svc:
            for c in calls:
                store.llm_call_log.record(svc, tenant_id=UUID(str(tenant_id)), feature=c.feature, model=c.model,
                                          input_tokens=c.input_tokens, output_tokens=c.output_tokens,
                                          latency_ms=c.latency_ms, cost_usd=_cost(c))
    except Exception as exc:  # noqa: BLE001 - usage logging must not fail the sync
        logs.log_event("llm_call_log_failed", logging.WARNING, code=getattr(exc, "code", type(exc).__name__))


def _cost(c) -> float:
    try:
        from ai.core.llm import Usage
        from ai.evals import estimate_cost

        return float(estimate_cost(Usage(c.input_tokens, c.output_tokens), c.model) or 0.0)
    except Exception:  # noqa: BLE001 - pricing is best effort
        return 0.0


def daily_run(engine, *, targets: Optional[Iterable] = None, **kw: Any) -> dict:
    """Every connected integration, each as a member of its tenant. Failures are recorded on the
    integration and counted; the rest still sync."""
    import store
    from store import integrations

    if targets is None:
        with store.service_session(engine) as svc:
            targets = integrations.due(svc)
    done = failed = 0
    for t in targets:
        token = logs.bind(tenant_id=str(t.tenant_id))
        try:
            sync_integration(engine, t.tenant_id, t.user_id, t.integration_id, **kw)
            done += 1
        except Exception as exc:  # noqa: BLE001 - one integration never blocks the rest
            failed += 1
            logs.log_event("cmms_daily_failed", logging.ERROR, code=getattr(exc, "code", type(exc).__name__),
                           integration_kind=t.kind)
        finally:
            logs.unbind(token)
    return {"synced": done, "failed": failed}


@app.task(bind=True, name="worker.sync_cmms", acks_late=True)
def sync_cmms(self, integration_id: str, user_id: str, request_id: str, tenant_id: str,
              job_id: Optional[str] = None, use_ai: bool = True) -> dict:
    def work() -> dict:
        return sync_integration(_store_engine(), tenant_id, user_id, integration_id, use_ai=use_ai)
    return run_job(self, JOB_KIND, job_id, request_id, tenant_id, work)


@app.task(name="worker.daily_cmms_sync", acks_late=True)
def daily_cmms_sync() -> dict:
    """Beat entry point (see the PR's integration notes for the schedule entry)."""
    return daily_run(_store_engine())


__all__ = ["JOB_KIND", "daily_cmms_sync", "daily_run", "sync_cmms", "sync_integration"]
