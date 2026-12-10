"""Prove a CMMS connection without putting keys anywhere: read-only calls, counts and field NAMES only.

`run_check(client)` reads each resource the sync reads (GET / FindRequest only, through the same client
and the same read-only guard), counts the records, keeps the first record's field names (never values)
and says whether our mapping finds the fields it uses. `explain(exc)` turns a failure into one of a few
fixed reasons with a message a person can act on. Used by `scripts/cmms_check.py` and by
"Test connection" in Settings > Integrations.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal, Mapping, Optional

from .errors import (
    CmmsAuthError, CmmsError, CmmsInvalidResponse, CmmsLimitError, CmmsRateLimited, CmmsRequestError,
    CmmsUnavailable,
)
from .fiix import FiixClient, is_location, is_machine, is_part
from .maintainx import MaintainXClient

Reason = Literal["wrong_key", "no_permission", "rate_limited", "wrong_address", "needs_organization",
                 "unavailable", "unexpected_response", "refused", "too_large"]
CHECK_PAGES = 20            # per resource for the script; the API checks one page

# (what we read it as, the field names that can carry it, needed for a usable record)
Field_ = tuple[str, tuple[str, ...], bool]
MAPPED: dict[str, dict[str, list[Field_]]] = {
    "maintainx": {
        "locations": [("id", ("id",), True), ("line name", ("name",), True)],
        "assets": [("id", ("id",), True), ("name", ("name", "description"), True),
                   ("location", ("locationId",), False), ("parent", ("parentId",), False),
                   ("manufacturer", ("manufacturer", "extraFields"), False), ("model", ("model", "extraFields"), False),
                   ("serial", ("serialNumber", "extraFields"), False),
                   ("criticality", ("criticalityId", "criticality", "extraFields"), False),
                   ("category", ("assetTypes", "extraFields"), False), ("updated at", ("updatedAt",), True)],
        "parts": [("id", ("id",), True), ("part number", ("vendors", "partNumber", "extraFields", "name"), False)],
        "work_orders": [("id", ("id",), True), ("opened", ("createdAt",), True), ("closed", ("completedAt",), False),
                        ("asset", ("assetId", "asset"), False), ("parts", ("parts",), False),
                        ("type", ("categories", "type"), False), ("title", ("title", "description"), False),
                        ("updated at", ("updatedAt",), True)],
        "criticalities": [("id", ("id",), True), ("label", ("label",), True)],
    },
    "fiix": {
        "locations": [("id", ("id",), True), ("line name", ("strName",), True)],
        "assets": [("code", ("strCode",), True), ("name", ("strName",), True), ("make", ("strMake",), False),
                   ("model", ("strModel",), False), ("serial", ("strSerialNumber",), False),
                   ("location", ("intAssetLocationID", "intSiteID"), False), ("parent", ("intAssetParentID",), False),
                   ("category", ("intCategoryID",), False), ("criticality", ("strCriticality",), False),
                   ("kind", ("intKind",), False), ("updated at", ("intUpdated",), True)],
        "parts": [("id", ("id",), True), ("code", ("strCode",), False)],
        "asset_categories": [("id", ("id",), True), ("name", ("strName",), True)],
        "work_orders": [("code", ("strCode",), True), ("opened", ("dtmDateCreated",), True),
                        ("closed", ("dtmDateCompleted",), False), ("type", ("intMaintenanceTypeID",), False),
                        ("updated at", ("intUpdated",), True)],
        "work_order_assets": [("work order", ("intWorkOrderID",), True), ("asset", ("intAssetID",), True)],
        "maintenance_types": [("id", ("id",), True), ("name", ("strName", "intSysCode"), True)],
    },
}

MESSAGES: dict[str, dict[str, str]] = {
    "wrong_key": {
        "maintainx": "MaintainX did not accept the key. Copy it again from Settings > Integrations > API Keys "
                     "(it is shown once; if lost, generate a new one) and paste the whole value.",
        "fiix": "Fiix did not accept the keys. Paste all three values as appKey:accessKey:secretKey from "
                "Settings > Connect Management > MA Connect API Application Settings. A lost secret key "
                "cannot be shown again: register a new API application.",
    },
    "no_permission": {
        "maintainx": "The key works but its user may not read everything. Generate the key as a user who can "
                     "see assets, locations, parts and work orders (an Administrator, or a role with view access).",
        "fiix": "The keys work but their user may not read everything. Put the API application's user in a "
                "group that can view assets and work orders.",
    },
    "rate_limited": {
        "maintainx": "MaintainX is limiting requests right now (100 a minute per user). Wait a minute and test again.",
        "fiix": "Fiix is throttling requests right now. Wait a minute and test again.",
    },
    "wrong_address": {
        "maintainx": "MaintainX's API was not found at that address. Leave the address empty: we always use "
                     "https://api.getmaintainx.com/v1.",
        "fiix": "Nothing answered as Fiix at that address. Use the address you sign in at, for example "
                "https://acme.macmms.com (no path).",
    },
    "needs_organization": {
        "maintainx": "This key was made for several organizations. Enter the organization id (a number), or "
                     "generate a key without \"Allow this token to be used on all my organizations\".",
        "fiix": "Fiix refused the request.",
    },
    "unavailable": {
        "maintainx": "MaintainX did not answer. Check this server can reach api.getmaintainx.com over HTTPS, then test again.",
        "fiix": "Fiix did not answer. Check the address and that this server can reach it over HTTPS.",
    },
    "unexpected_response": {
        "maintainx": "MaintainX answered in a shape we do not read. Nothing was saved; send the request id to support.",
        "fiix": "That address answered, but not like Fiix's API. Check it is your Fiix address (https://<company>.macmms.com).",
    },
    "refused": {
        "maintainx": "MaintainX refused the request. Check the key is a REST API key and test again.",
        "fiix": "Fiix refused the request. Check the API application is enabled and test again.",
    },
    "too_large": {"maintainx": "More records than one check reads.", "fiix": "More records than one check reads."},
}


@dataclass
class ResourceCheck:
    resource: str
    count: int
    complete: bool                          # False: more pages exist than the check read
    fields: list[str] = field(default_factory=list)          # names in the first record, sorted
    found: list[str] = field(default_factory=list)           # what we map, present in the records
    missing: list[str] = field(default_factory=list)         # what we map, absent from every record read
    missing_required: list[str] = field(default_factory=list)


@dataclass
class CheckReport:
    kind: str
    ok: bool
    reason: Optional[str] = None
    message: Optional[str] = None
    status: Optional[int] = None
    resources: list[ResourceCheck] = field(default_factory=list)
    requests: int = 0
    checked_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    @property
    def mapping_ok(self) -> bool:
        return self.ok and not any(r.missing_required for r in self.resources if r.count)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["mapping_ok"] = self.mapping_ok
        return d


def explain(exc: BaseException, kind: str) -> tuple[str, str, Optional[int]]:
    """(reason, message, HTTP status) for a failed check. Messages are fixed text: no vendor text, no key."""
    details = getattr(exc, "details", None) or {}
    status = details.get("status") if isinstance(details.get("status"), int) else None
    if isinstance(exc, CmmsAuthError):
        reason = "no_permission" if status == 403 else "wrong_key"
    elif isinstance(exc, CmmsRateLimited):
        reason = "rate_limited"
    elif isinstance(exc, CmmsUnavailable):
        reason = "wrong_address" if details.get("reason") == "dns" else "unavailable"
    elif isinstance(exc, CmmsRequestError):
        r = details.get("reason")
        reason = ("needs_organization" if r == "needs_organization"
                  else "wrong_address" if r == "not_found" or details.get("field") == "base_url" else "refused")
    elif isinstance(exc, CmmsInvalidResponse):
        reason = "unexpected_response"
    elif isinstance(exc, CmmsLimitError):
        reason = "too_large"
    else:
        reason = "refused"
    if reason == "refused" and isinstance(exc, CmmsRequestError) and details.get("field") == "base_url":
        reason = "wrong_address"
    k = kind if kind in ("maintainx", "fiix") else "maintainx"
    return reason, MESSAGES[reason][k], status


def _coverage(kind: str, resource: str, items: list[dict], complete: bool) -> ResourceCheck:
    first = items[0] if items else {}
    seen: set[str] = set()
    for it in items:
        seen.update(k for k, v in it.items() if v not in (None, "", [], {}))
    rc = ResourceCheck(resource=resource, count=len(items), complete=complete, fields=sorted(map(str, first)))
    for label, names, required in MAPPED.get(kind, {}).get(resource, []):
        if not items:
            continue
        if any(n in seen for n in names):
            rc.found.append(label)
        else:
            rc.missing.append(label)
            if required:
                rc.missing_required.append(label)
    return rc


def _read_maintainx(c: MaintainXClient, pages: int) -> list[tuple[str, list[dict], bool]]:
    out = []
    for res in ("locations", "assets", "parts", "work_orders"):
        items, complete = c.read_pages(res, max_pages=pages)
        out.append((res, items, complete))
    try:
        items, complete = c.read_pages("criticalities", max_pages=pages)
        out.append(("criticalities", items, complete))
    except CmmsRequestError:
        pass                                              # optional: criticality then comes from custom fields
    return out


def _read_fiix(c: FiixClient, pages: int) -> list[tuple[str, list[dict], bool]]:
    everything, complete = c.read_pages("Asset", max_pages=pages)
    out = [("locations", [a for a in everything if is_location(a)], complete),
           ("assets", [a for a in everything if is_machine(a)], complete),
           ("parts", [a for a in everything if is_part(a)], complete)]
    for res, cls in (("asset_categories", "AssetCategory"), ("work_orders", "WorkOrder"),
                     ("work_order_assets", "WorkOrderAsset"), ("maintenance_types", "MaintenanceType")):
        items, done = c.read_pages(cls, max_pages=pages)
        out.append((res, items, done))
    return out


def run_check(client: MaintainXClient | FiixClient, *, pages: int = CHECK_PAGES) -> CheckReport:
    """Read-only check of a connection. Never raises for a CMMS failure: the report says what went wrong."""
    kind = client.kind
    try:
        read = _read_maintainx(client, pages) if isinstance(client, MaintainXClient) else _read_fiix(client, pages)
    except CmmsError as exc:
        reason, message, status = explain(exc, kind)
        return CheckReport(kind=kind, ok=False, reason=reason, message=message, status=status,
                           requests=client.requests)
    return CheckReport(kind=kind, ok=True, resources=[_coverage(kind, r, items, done) for r, items, done in read],
                       requests=client.requests)


def format_report(report: CheckReport) -> str:
    """Plain text for a terminal: counts and field names only, never a value or a key."""
    label = {"maintainx": "MaintainX", "fiix": "Fiix"}.get(report.kind, report.kind)
    lines = [f"{label} connection check ({report.checked_at[:19]}Z, read-only, {report.requests} requests)"]
    if not report.ok:
        lines.append(f"FAILED: {report.reason}" + (f" (HTTP {report.status})" if report.status else ""))
        lines.append(f"  {report.message}")
        return "\n".join(lines)
    for r in report.resources:
        more = "" if r.complete else "+ (more pages not read)"
        lines.append(f"\n{r.resource}: {r.count}{more}")
        if not r.count:
            lines.append("  no records: nothing to compare with our mapping")
            continue
        lines.append(f"  fields in the first record: {', '.join(r.fields) if r.fields else '(none)'}")
        lines.append(f"  mapped and present: {', '.join(r.found) if r.found else '(none)'}")
        if r.missing:
            req = set(r.missing_required)
            lines.append("  mapped but not seen: " + ", ".join(f"{m} (needed)" if m in req else m for m in r.missing))
    lines.append("")
    lines.append("RESULT: connection works; mapping covers every needed field" if report.mapping_ok else
                 "RESULT: connection works, but a needed field is missing: see 'mapped but not seen' above")
    return "\n".join(lines)


__all__ = ["CHECK_PAGES", "MAPPED", "MESSAGES", "CheckReport", "ResourceCheck", "explain", "format_report",
           "run_check"]
