"""What search finds beyond the machine tree (brief 263): SOP titles, tickets, line book text, people, and the part answer card.

Everything runs through the caller's tenant session, so row-level security hides other companies, restricted tickets and
restricted line book pages. People are filtered here by ``access.facts(...).visible_people`` (the org chart's ``can_see``):
a name and a role only, never contact details. The part card reads stock, where the part is used, and the catalog's
successor links; each successor carries its source URL, and a link without one is never shown. No LLM, no scoring: ranking
is in the web's ``features/search/rank.ts``. Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

import json
from collections.abc import Collection
from typing import Any, Optional

from parser import normalize_catalog_number

from . import line_book_rules as R
from ._sql import rows
from .session import TenantSession

CAP_SOPS, CAP_TICKETS, CAP_BOOK, CAP_PEOPLE = 300, 300, 300, 500
SNIPPET = 160


def visible(visible_people: Optional[Collection[str]], user_id: Optional[str]) -> bool:
    """The org rule for one person: ``None`` means the caller sees everyone; a vacant seat (no user) is a role anyone may find."""
    if user_id is None or visible_people is None:
        return True
    return str(user_id) in {str(v) for v in visible_people}


def sops(s: TenantSession) -> list[dict[str, Any]]:
    return [{"id": r.id, "title": r.title, "status": r.status, "line_id": r.line_id, "line": r.line_name, "plant_id": r.plant_id}
            for r in rows(s, "select x.id, x.title, x.status, x.line_id, l.name as line_name, l.plant_id from sop x join line l on l.id = x.line_id "
                             "order by x.updated_at desc, x.id limit :n", n=CAP_SOPS)]


def tickets(s: TenantSession) -> list[dict[str, Any]]:
    return [{"id": r.id, "number": r.number, "title": r.title, "status": r.status, "fault_code": r.fault_code,
             "machine": r.machine_name, "plant_id": r.plant_id}
            for r in rows(s, "select t.id, t.number, t.title, t.status, t.fault_code, t.plant_id, m.name as machine_name from ticket t "
                             "left join machine m on m.id = t.machine_id order by t.updated_at desc, t.id limit :n", n=CAP_TICKETS)]


def book_text(s: TenantSession) -> list[dict[str, Any]]:
    """Approved section text of the plant's line book (never a draft), one row per section, as a short snippet."""
    out = []
    for r in rows(s, "select sec.id, sec.page_id, sec.title, sec.content_kind, sec.content, pg.title as page_title, pg.plant_id "
                     "from book_section sec join book_page pg on pg.id = sec.page_id where pg.archived_at is null "
                     "and sec.archived_at is null and sec.version > 0 order by sec.updated_at desc, sec.id limit :n", n=CAP_BOOK):
        content = json.loads(r.content) if isinstance(r.content, str) else r.content
        text = " ".join(R.content_text(r.content_kind, content or {}).split())[:SNIPPET]
        out.append({"page_id": r.page_id, "section_id": r.id, "page": r.page_title, "section": r.title, "plant_id": r.plant_id, "text": text})
    return out


def people(s: TenantSession, visible_people: Optional[Collection[str]]) -> list[dict[str, Any]]:
    """Name and role of the seats the caller may see. Nothing else about a person leaves this function."""
    out: list[dict[str, Any]] = []
    for r in rows(s, "select p.id, p.title, p.plant_id, p.person_id, coalesce(o.name, (select m.user_name from team_member m where "
                     "m.tenant_id = p.tenant_id and m.user_id = p.person_id limit 1)) as name from org_position p "
                     "left join org_person o on o.tenant_id = p.tenant_id and o.id = p.person_id "
                     "where p.tenant_id = :t order by p.created_at, p.id limit :n", t=s.tenant_id, n=CAP_PEOPLE * 4):
        if r.person_id is None or not r.name or not visible(visible_people, str(r.person_id)):
            continue
        out.append({"id": str(r.person_id), "name": r.name, "role": r.title, "plant_id": r.plant_id})
        if len(out) >= CAP_PEOPLE:
            break
    return out


def part_card(s: TenantSession, catalog_number: str) -> dict[str, Any]:
    """Stock, where used and cited alternates of one part number ("1756 enbt" and "1756-ENBT" are the same part)."""
    shown, series = normalize_catalog_number(catalog_number)
    base = "".join(c for c in shown.upper() if c.isalnum() and c.isascii())   # "1756 ENBT", "1756-enbt" and "1756ENBT" are one part
    stock = [{"plant_id": r.plant_id, "plant": r.plant_name, "on_hand": r.on_hand, "min_qty": r.min_qty, "bin": r.bin}
             for r in rows(s, "select st.plant_id, p.name as plant_name, st.on_hand, st.min_qty, st.bin from spare_stock st "
                              "join plant p on p.id = st.plant_id where upper(regexp_replace(st.catalog_number, '[^A-Za-z0-9]', '', 'g')) = :b and (cast(:se as text) is null "
                              "or coalesce(st.series, '') = :se) order by p.name, st.id limit 50", b=base, se=series)]
    used = [{"machine_id": r.machine_id, "machine": r.machine_name, "line": r.line_name, "plant_id": r.plant_id, "qty": r.qty_installed,
             "critical": r.critical}
            for r in rows(s, "select mp.machine_id, m.name as machine_name, l.name as line_name, l.plant_id, mp.qty_installed, mp.critical "
                             "from machine_part mp join machine m on m.id = mp.machine_id join line l on l.id = m.line_id "
                             "where upper(regexp_replace(mp.catalog_number, '[^A-Za-z0-9]', '', 'g')) = :b and (cast(:se as text) is null or coalesce(mp.series, '') = :se) "
                             "order by l.name, m.name limit 50", b=base, se=series)]
    alternates = [{"catalog_number": r.catalog_number, "series": r.series, "kind": r.kind, "source_url": r.source_url}
                  for r in rows(s, "select t.catalog_number, t.series, k.kind, k.source_url from successor_link k "
                                   "join catalog_part f on f.id = k.from_part_id join catalog_part t on t.id = k.to_part_id "
                                   "where upper(regexp_replace(f.catalog_number, '[^A-Za-z0-9]', '', 'g')) = :b and (cast(:se as text) is null or coalesce(f.series, '') = :se) "
                                   "and k.source_url is not null and k.source_url <> '' order by t.catalog_number, t.series limit 10",
                                b=base, se=series)]
    return {"catalog_number": shown, "series": series, "stock": stock, "used": used, "alternates": alternates}

