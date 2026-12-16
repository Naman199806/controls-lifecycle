"""Brief 226's own minimal fake of the org (223), KPI (224) and goal (225) contract, plus projects and tickets.

Synthetic sample: one plant, a director over a maintenance manager and a quality manager.

    plant (plant_leadership)
    ├─ mia (maintenance manager)
    │   ├─ leo (maintenance lead) ── tom (tech, dotted into line L9 owned by pat)
    │   └─ ana (tech)
    └─ quinn (quality manager) ── quin2 (quality engineer)
    pat (production manager, a peer with their own line L9) - outside plant's subtree
    boss (above plant)
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as NS

TODAY = date(2026, 12, 15)

REPORTS = {"boss": ["plant", "pat"], "plant": ["mia", "quinn"], "mia": ["leo", "ana"], "leo": ["tom"],
           "quinn": ["quin2"], "pat": []}
DEPT = {"boss": "plant_leadership", "plant": "plant_leadership", "mia": "maintenance", "leo": "maintenance",
        "tom": "maintenance", "ana": "maintenance", "quinn": "quality", "quin2": "quality", "pat": "production"}
LEVEL = {"boss": "director", "plant": "director", "mia": "manager", "quinn": "manager", "pat": "manager", "leo": "lead",
         "tom": "individual", "ana": "individual", "quin2": "individual"}


def day(n: int) -> date:
    return TODAY - timedelta(days=n)


def at(n: int) -> datetime:
    return datetime.combine(day(n), datetime.min.time(), tzinfo=timezone.utc)


def goal(gid, owner, status="on_track", *, kpi="mttr", project=None, owner_kind="person", owner_id=None):
    return NS(id=gid, kpi_key=kpi, project_id=project, owner_kind=owner_kind, owner_id=owner_id or owner, target=1.0,
              baseline=2.0, due=date(2027, 3, 31), parent_goal_id=None, status=status)


def checkin(days_ago, status="on_track", note="ok"):
    return NS(created_at=at(days_ago), status=status, note=note)


def series(*values):
    """Oldest first, one value per week ending this week."""
    n = len(values)
    return [NS(period_start=day(7 * (n - 1 - i) + 1), value=v, status="live") for i, v in enumerate(values)]


def project(pid, owner, *, title=None, line="L1", health=None, due=None, status="in_progress", post_days=3, done=None,
            minutes=None, value=None, label=None):
    return NS(id=pid, title=title or pid, line_id=line, line_name=f"Line {line}", plant_id="P1", owner_id=owner,
              owner_name=owner.title(), status=status, start_date=day(30), due_date=due, completed_on=done,
              health=health, health_note="", health_at=at(post_days) if health else None, minutes_per_day=minutes,
              value_per_year=value, result_label=label)


def ticket(tid, owner, *, due=None, status="todo", line="L1", wait=None, updated=1, assignees=()):
    return NS(id=tid, number=1001, title=tid, owner_id=owner, assignee_ids=list(assignees), line_id=line, plant_id="P1",
              status=status, due_on=due, wait_reason=wait, updated_at=at(updated))


class FakeReader:
    def __init__(self, *, company_viewers=()):
        self.company_viewers = set(company_viewers)
        self.goals = {
            "mia": [goal("g-mia", "mia", "at_risk")],
            "leo": [goal("g-leo", "leo", "off_track"), goal("g-leo2", "leo", "proposed")],
            "tom": [goal("g-tom", "tom", "off_track", kpi="mtbf")],
            "ana": [goal("g-ana", "ana", "on_track", project="pr-ana")],
            "quin2": [goal("g-q", "quin2", "on_track", kpi="scrap_pct")],
        }
        self.dept_goals = [goal("g-dept", "x", kpi="mttr", owner_kind="department", owner_id="d-maintenance")]
        self.log = {
            "g-mia": [checkin(2, "at_risk")],
            "g-leo": [checkin(9, "off_track"), checkin(2, "off_track", "parts late")],
            "g-tom": [checkin(30, "off_track")],
            "g-ana": [checkin(3)],
            "g-q": [checkin(9, "off_track"), checkin(2, "on_track")],
        }
        self.kpi_values = {
            "leo": [NS(kpi_key="mttr", owner_kind="line", owner_id="L1", period_start=day(1), value=52.0, status="live",
                       coverage_pct=100, feed_hint="")],
            "tom": [NS(kpi_key="mtbf", owner_kind="machine", owner_id="M1", period_start=day(1), value=None,
                       status="no_data", coverage_pct=0, feed_hint="Connect the work order import")],
            "quin2": [NS(kpi_key="scrap_pct", owner_kind="line", owner_id="L1", period_start=day(1), value=2.0,
                         status="live", coverage_pct=100, feed_hint="")],
        }
        self.kpi_history = {
            ("mttr", "line", "L1"): series(40.0, 44.0, 48.0, 52.0),        # down is good: worse 3 weeks running
            ("scrap_pct", "line", "L1"): series(2.4, 2.5, 2.1, 2.0),
        }
        self.projects = [
            project("pr-leo", "leo", health="off_track"), project("pr-ana", "ana", health="on_track"),
            project("pr-tom-l9", "tom", line="L9", health="at_risk"), project("pr-tom-l1", "tom"),
            project("pr-pat", "pat", line="L9"), project("pr-q", "quin2", due=day(5)),
            project("pr-done", "leo", status="done", done=day(4), minutes=12.0, value=9000.0, label="improved"),
        ]
        self.tickets = [
            ticket("t-leo-late", "leo", due=day(2)), ticket("t-leo-wait", "leo", status="waiting", wait="parts"),
            ticket("t-leo-fixed", "leo", status="verified", updated=2),
            ticket("t-tom-l9", "tom", line="L9", due=day(1)), ticket("t-tom-l1", "tom", line="L1", due=day(1)),
        ]

    # ---- 223 ----
    def members(self):
        return list(DEPT)

    def subtree(self, user_id, direct_only=False):
        out = list(REPORTS.get(user_id, []))
        if not direct_only:
            for r in list(out):
                out += self.subtree(r)
        return out

    def manager_of(self, user_id):
        return next((m for m, rs in REPORTS.items() if user_id in rs), None)

    def department_of(self, user_id):
        key = DEPT.get(user_id)
        return key and NS(id=f"d-{key}", key=key, name=key.replace("_", " ").title(), scope="plant", plant_id="P1",
                          hidden=False)

    def departments(self):
        return [self.department_of(u) for u in ("plant", "mia", "quinn", "pat")]

    def position_of(self, user_id):
        return NS(title=LEVEL[user_id].title(), level=LEVEL[user_id], plant_id="P1")

    def dotted_into(self, user_id):
        return [("tom", NS(position_id="pos-tom", target_kind="line", target_id="L9"))] if user_id == "pat" else []

    # ---- names, access ----
    def name_of(self, user_id):
        return user_id.title()

    def is_company_viewer(self, user_id):
        return user_id in self.company_viewers

    # ---- 224 / 225 ----
    def goals_for(self, user_id):
        return list(self.goals.get(user_id, []))

    def department_goals(self, department_id, viewer):
        return [g for g in self.dept_goals if g.owner_id == department_id]

    def checkins(self, goal_id):
        return list(self.log.get(goal_id, []))

    def kpis_for(self, user_id):
        return list(self.kpi_values.get(user_id, []))

    def kpi_series(self, kpi_key, owner_kind, owner_id, weeks=4):
        return list(self.kpi_history.get((kpi_key, owner_kind, owner_id), []))

    def kpi_def(self, key):
        return NS(key=key, name=key.upper(), unit="", direction="up" if key == "mtbf" else "down")

    # ---- work ----
    def projects_of(self, user_ids):
        return [p for p in self.projects if p.owner_id in set(user_ids)]

    def tickets_of(self, user_ids):
        ids = set(user_ids)
        return [t for t in self.tickets if t.owner_id in ids or ids & set(t.assignee_ids)]
