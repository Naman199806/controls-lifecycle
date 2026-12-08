"""Partner sync jobs (brief 114): Copia and SPARETECH. Read-only toward both partners.

sync_partner         One connection.
                     Copia: list repositories and DeviceLink devices; propose machine matches by name (fixed
                     rule, a person confirms); for each confirmed object read new revisions; a backup's L5X is
                     parsed by our existing parser and becomes a PLC version of the machine (source 'sync', note
                     = Copia's commit message and author), diffed against the previous version (brief 97).
                     SPARETECH: read creation / change / extension intents since the cursor, fold them to
                     records, match them to our storeroom parts by normalised catalog number (rule
                     SPARETECH-MATCH-1); conflicts go to review. Our rows are never overwritten.
daily_partner_sync   Beat entry point: every connected partner of every tenant; one failing never blocks others.

The token is read from where the connection's reference says right before the requests, and never logged,
stored in a job result or put in an error message. Network calls run with no database transaction open.
No AI here: matching and verdicts are fixed rules.
"""
from __future__ import annotations

import hashlib
import logging
import os
import uuid
from datetime import datetime, timezone
from pathlib import PurePath
from typing import Any, Callable, Iterable, Mapping, Optional
from uuid import UUID

from worker import logs
from worker.app import app
from worker.jobs import PermanentJobError, _store_engine, run_job

from jobqueue.errors import RetryableJobError

JOB_KIND = "sync_partner"
NOTE_MAX = 1000


def _documents():
    from worker import deps

    return deps.documents()


def _counts(ix: Any) -> dict[str, int]:
    return {"programs": len(ix.programs), "routines": len(ix.logic_map.routines),
            "rungs": sum(r.kind == "rung" for r in ix.rungs), "st_lines": sum(r.kind == "line" for r in ix.rungs),
            "tags": len(ix.all_tags()), "modules": sum(not d.is_controller for d in ix.devices)}


def revision_note(rev: Any) -> str:
    """'Copia 3f2a9c1e5b7d · Dana Ortiz: Raise jam timer ...' (the version's note on the changes page)."""
    who = f" · {rev.author}" if rev.author else ""
    msg = f": {rev.message}" if rev.message else ""
    return f"Copia {rev.short}{who}{msg}"[:NOTE_MAX]


def sync_partner(engine, tenant_id: str | UUID, user_id: str | UUID, connection_id: str | UUID, *,
                 copia_transport=None, sparetech_transport=None, documents=None,
                 environ: Optional[Mapping[str, str]] = None, sleep: Optional[Callable[[float], None]] = None) -> dict:
    """Run one sync. Returns counts (no secrets). Errors are recorded on the connection first, then raised as
    PermanentJobError / RetryableJobError with the error code."""
    import store
    from parser.core.errors import AppError
    from store import partner_links as pl
    from store.errors import StoreInvalidInput, StoreInvalidTransition

    cid = UUID(str(connection_id))
    environ = os.environ if environ is None else environ
    try:
        with store.tenant_session(engine, tenant_id, user_id) as s:
            conn = pl.begin_sync(s, cid)
    except StoreInvalidTransition as exc:
        raise PermanentJobError(str(exc), exc.code) from None

    def fail(code: str, message: str) -> None:
        with store.tenant_session(engine, tenant_id, user_id) as s:
            pl.fail_sync(s, cid, code, message)
        logs.log_event("partner_sync_failed", logging.WARNING, code=code, partner=conn.partner)

    try:
        with store.service_session(engine) as svc:
            secret = pl.resolve_secret(svc, conn.secret_ref, environ)
        kw: dict[str, Any] = {"sleep": sleep} if sleep is not None else {}
        if conn.partner == "copia":
            out = _sync_copia(engine, tenant_id, user_id, conn, secret, copia_transport,
                              documents if documents is not None else _documents(), kw)
        else:
            out = _sync_sparetech(engine, tenant_id, user_id, conn, secret, sparetech_transport, kw)
        del secret
    except StoreInvalidInput as exc:
        fail(exc.code, str(exc))
        raise PermanentJobError(str(exc), exc.code) from None
    except AppError as exc:
        fail(exc.code, str(exc))
        if exc.retryable:
            raise RetryableJobError(str(exc), exc.code) from None
        raise PermanentJobError(str(exc), exc.code) from None
    except Exception as exc:  # noqa: BLE001 - recorded, then re-raised for the job runner
        fail("JOB_INTERNAL_ERROR", f"sync failed: {type(exc).__name__}")
        raise
    with store.tenant_session(engine, tenant_id, user_id) as s:
        pl.finish_sync(s, cid, cursor=out.pop("_cursor", {}), counts=out)
    logs.log_event("partner_sync_done", partner=conn.partner, **{k: v for k, v in out.items() if isinstance(v, int)})
    return {"connection_id": str(cid), "partner": conn.partner, **out}


# ---- Copia ---------------------------------------------------------------------------------------

def _sync_copia(engine, tenant_id, user_id, conn, token: str, transport, docs, kw: dict) -> dict:
    import store
    from integrations.copia import CopiaClient, MachineName, propose
    from store import partner_links as pl

    client = CopiaClient(token, org=conn.scope.get("org") or "", base_url=conn.scope.get("base_url"),
                         transport=transport, **kw)
    objects = client.list_objects()                                     # network: no transaction open
    by_ref = {o.ref: o for o in objects}
    with store.tenant_session(engine, tenant_id, user_id) as s:
        machines = [MachineName(i, n) for i, n in pl.machine_names(s)]
        proposals = {p.object_ref: p for p in propose(objects, machines)}
        seen = pl.upsert_objects(s, conn.id, [
            pl.ObjectIn(kind=o.kind, ref=o.ref, name=o.name,
                        attributes={**o.detail, **{k: v for k, v in {"site": o.site, "repo": o.repo_name,
                                                                      "project_id": o.project_id}.items() if v is not None}},
                        machine_id=proposals[o.ref].machine_id if o.ref in proposals else None,
                        score=proposals[o.ref].score if o.ref in proposals else None,
                        reason=proposals[o.ref].reason if o.ref in proposals else None)
            for o in objects])
        links = pl.confirmed_links(s, conn.id)
    counts = {"objects": seen["objects"], "proposed": seen["proposed"], "linked_objects": len(links), "revisions": 0,
              "versions": 0, "changes": 0, "no_program": 0, "parse_failed": 0, "missing_objects": 0}
    for link in links:
        obj = by_ref.get(link.partner_ref)
        if obj is None:
            counts["missing_objects"] += 1
            continue
        for rev in client.new_revisions(obj, link.last_revision, link.last_revision_at):   # network
            status = _import_revision(engine, tenant_id, user_id, link, rev, docs)
            counts["revisions"] += 1
            counts["versions"] += int(status[0] == "imported" and status[1])
            counts["changes"] += int(status[2])
            if status[0] in ("no_program", "parse_failed"):
                counts[status[0]] += 1
    counts["requests"] = client.requests
    return counts


def _import_revision(engine, tenant_id, user_id, link, rev, docs) -> tuple[str, bool, bool]:
    """One revision in one transaction: (status, new version, change saved)."""
    import store
    from parser import L5XParseError, build_logic_index, diff_logic
    from store import documents as store_docs
    from store import partner_links as pl
    from store import plc_versions as pv

    version_id = change_id = None
    status, detail, created, changed = "no_program", rev.skipped, False, False
    ix = None
    if rev.program is not None:
        try:
            ix = build_logic_index(rev.program.data)
        except L5XParseError as exc:
            status, detail = "parse_failed", f"{exc.code}: the backup's program is not an L5X we can read"
    with store.tenant_session(engine, tenant_id, user_id) as s:
        if ix is not None:
            data = rev.program.data
            sha = hashlib.sha256(data).hexdigest()
            doc = store_docs.get_by_sha256(s, sha)
            if doc is None:
                ext = PurePath(rev.program.filename).suffix.lower() or ".l5x"
                ref = f"{uuid.uuid4().hex}{ext}"
                docs.put(ref, str(tenant_id), data)
                doc = store_docs.create(s, "l5x", rev.program.filename, sha, len(data), ref)
            res = pv.record_version(s, link.machine_id, sha256=sha, document_id=doc.id, filename=rev.program.filename,
                                    controller_name=ix.controller_name, source="sync", note=revision_note(rev),
                                    counts=_counts(ix), imported_at=rev.committed_at)
            version_id, created, status, detail = res.version.id, res.created, "imported", None
            if res.created and res.previous is not None and res.previous.document_id is not None:
                try:
                    before = _read(s, docs, tenant_id, res.previous.document_id)
                    change = pv.save_change(s, res.previous.id, res.version.id,
                                            diff_logic(before, data).to_dict(include_noise=True))
                    change_id, changed = change.id, True
                except Exception as exc:  # noqa: BLE001 - the version stands; the diff is made when first opened
                    logs.log_event("partner_diff_failed", logging.WARNING, code=getattr(exc, "code", type(exc).__name__))
        pl.record_revision(s, link.id, revision=rev.revision, status=status, message=rev.message, author=rev.author,
                           committed_at=rev.committed_at, url=rev.url, job_run_id=rev.job_run_id, detail=detail,
                           plc_version_id=version_id, plc_change_id=change_id)
        pl.set_last_revision(s, link.id, rev.revision, rev.committed_at or datetime.now(timezone.utc))
    return status, created, changed


def _read(s, docs, tenant_id, document_id) -> bytes:
    from store import documents as store_docs

    doc = store_docs.get(s, document_id)
    ref = doc.storage_ref
    if ref.startswith(f"{tenant_id}/"):
        ref = ref[len(str(tenant_id)) + 1:]
    return docs.get(ref, str(tenant_id))


# ---- SPARETECH -----------------------------------------------------------------------------------

def _sync_sparetech(engine, tenant_id, user_id, conn, secret: str, transport, kw: dict) -> dict:
    import store
    from integrations.sparetech import SparetechClient, StoreItem, match, split_credentials
    from store import partner_links as pl

    cid_, csecret = split_credentials(secret)
    client = SparetechClient(cid_, csecret, environment=conn.scope.get("environment"),
                             field_map=conn.scope.get("field_map"), plants=conn.scope.get("plants"),
                             transport=transport, **kw)
    snap = client.snapshot(since=(conn.cursor or {}).get("created_since"))     # network: no transaction open
    plant = UUID(conn.scope["plant_id"]) if conn.scope.get("plant_id") else None
    with store.tenant_session(engine, tenant_id, user_id) as s:
        items = [StoreItem(i.id, i.part_number, i.manufacturer) for i in pl.storeroom_items(s, plant_id=plant)]
        matches, unmatched = match(snap.records, items)
        applied = pl.apply_matches(s, conn.id, [
            pl.PartMatchIn(ref=m.record.ref, name=m.record.description or m.record.part_number,
                           storeroom_item_id=m.item_id, status=m.status, reasons=m.reasons,
                           attributes=m.record.attributes())
            for m in matches])
    return {"records": len(snap.records), **{f"{k}_intents": v for k, v in snap.intents_read.items()},
            "skipped": snap.skipped, "unmatched_records": unmatched, "linked": applied["linked"],
            "needs_review": applied["needs_review"], "back_to_review": applied["back_to_review"],
            "unchanged": applied["unchanged"], "requests": snap.requests,
            "_cursor": {"created_since": snap.cursor} if snap.cursor else {}}


# ---- schedule ------------------------------------------------------------------------------------

def daily_run(engine, *, targets: Optional[Iterable] = None, **kw: Any) -> dict:
    import store
    from store import partner_links as pl

    if targets is None:
        with store.service_session(engine) as svc:
            targets = pl.due(svc)
    done = failed = 0
    for t in targets:
        token = logs.bind(tenant_id=str(t.tenant_id))
        try:
            sync_partner(engine, t.tenant_id, t.user_id, t.connection_id, **kw)
            done += 1
        except Exception as exc:  # noqa: BLE001 - one connection never blocks the rest
            failed += 1
            logs.log_event("partner_daily_failed", logging.ERROR, code=getattr(exc, "code", type(exc).__name__),
                           partner=t.partner)
        finally:
            logs.unbind(token)
    return {"synced": done, "failed": failed}


@app.task(bind=True, name="worker.sync_partner", acks_late=True)
def sync_partner_task(self, connection_id: str, user_id: str, request_id: str, tenant_id: str,
                      job_id: Optional[str] = None) -> dict:
    def work() -> dict:
        return sync_partner(_store_engine(), tenant_id, user_id, connection_id)
    return run_job(self, JOB_KIND, job_id, request_id, tenant_id, work)


@app.task(name="worker.daily_partner_sync", acks_late=True)
def daily_partner_sync() -> dict:
    """Beat entry point (see the PR's integration notes for the schedule entry)."""
    return daily_run(_store_engine())


__all__ = ["JOB_KIND", "daily_partner_sync", "daily_run", "revision_note", "sync_partner", "sync_partner_task"]
