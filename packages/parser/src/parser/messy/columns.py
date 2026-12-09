"""Which column is which, from the headers people actually use (brief 118).

Headers are compared as ``header_key`` (letters and digits only, lower case). A field takes the first
header that equals one of its keys; failing that, the first header that starts with one of its longer
keys (5+ characters, so "Downtime (hrs)" is downtime and "Description of problem" is description).
Each header serves one field. Fixed lists; no guessing from cell contents.
"""
from __future__ import annotations

from typing import Mapping, Sequence

from .normalise import header_key

WORK_ORDER_FIELDS: dict[str, tuple[str, ...]] = {
    "external_id": ("wonum", "wo", "wono", "wonumber", "workorder", "workorderno", "workordernumber",
                    "workorderid", "workordercode", "order", "orderno", "ticket", "ticketno", "jobno", "job", "id"),
    "asset": ("assetnum", "asset", "assetname", "assetid", "machine", "machinename", "equipment", "equip",
              "equipmentname", "equipmentno", "assets", "functionalloc", "functionallocation", "unit"),
    "opened_at": ("reportdate", "datereported", "reported", "reportedon", "opened", "openedon", "dateopened",
                  "created", "createdon", "datecreated", "date", "startdate", "start", "actstart",
                  "malfunctionstart", "breakdownstart", "requestdate"),
    "closed_at": ("actfinish", "closed", "closedon", "dateclosed", "completed", "completedon", "datecompleted",
                  "finished", "finish", "enddate", "end", "malfunctionend", "actualfinish"),
    "description": ("description", "desc", "problem", "problemdescription", "issue", "summary", "summaryofissue",
                    "workrequested", "complaint", "symptom", "comments", "notes", "longdescription", "remarks"),
    "failure_code": ("failurecode", "problemcode", "causecode", "damagecode", "faultcode", "failure", "cause"),
    "downtime": ("downtime", "dt", "downtimehours", "downtimehrs", "downtimemin", "downtimemins",
                 "downtimeminutes", "breakdowndur", "breakdownduration", "duration", "minutesdown", "hoursdown",
                 "linedown", "stoptime", "totaldowntimehours"),
    "type": ("worktype", "type", "wotype", "ordertype", "maintenancetype", "jobtype", "category", "class"),
    "part": ("itemnum", "item", "part", "parts", "partno", "partnumber", "partused", "partsused", "material",
             "sparepart", "catalognumber", "catno"),
}

SPARES_FIELDS: dict[str, tuple[str, ...]] = {
    "catalog_number": ("partnumber", "partno", "part", "pn", "catalognumber", "catalogno", "catno", "catalog",
                       "mfrpart", "mfrpartno", "mfrpartnumber", "manufacturerpartnumber", "itemnumber", "itemnum",
                       "item", "material", "materialno", "sku"),
    "qty": ("onhand", "qtyonhand", "qoh", "soh", "stockonhand", "qty", "quantity", "stock", "instock", "balance",
            "count", "available", "qtyavailable", "currentbalance"),
    "description": ("description", "desc", "itemdescription", "partdescription", "name", "materialdescription"),
    "manufacturer": ("manufacturer", "mfr", "mfg", "vendor", "make", "brand"),
    "bin": ("bin", "binlocation", "location", "loc", "shelf", "storagebin", "storeroom"),
}


def map_columns(headers: Sequence[str], fields: Mapping[str, tuple[str, ...]]) -> dict[str, str]:
    """field -> header. Fields with no header are left out."""
    keys = [(h, header_key(h)) for h in headers]
    chosen: dict[str, str] = {}
    used: set[str] = set()
    for fld, wanted in fields.items():
        for w in wanted:
            hit = next((h for h, k in keys if k == w and h not in used), None)
            if hit:
                chosen[fld], _ = hit, used.add(hit)
                break
    for fld, wanted in fields.items():
        if fld in chosen:
            continue
        for w in (w for w in wanted if len(w) >= 5):
            hit = next((h for h, k in keys if k.startswith(w) and h not in used), None)
            if hit:
                chosen[fld], _ = hit, used.add(hit)
                break
    return chosen


def header_hits(fields: Mapping[str, tuple[str, ...]]):
    """A ``hits`` counter for ``read_table``: how many fields a candidate header row names."""
    def hits(cells: Sequence[str]) -> int:
        return len(map_columns([c for c in cells if c], fields))
    return hits


__all__ = ["SPARES_FIELDS", "WORK_ORDER_FIELDS", "header_hits", "map_columns"]
