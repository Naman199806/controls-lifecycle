"""One seeded person per department for the real-stack journeys (brief 271). Synthetic only: made-up names and
``.example`` addresses, no real mailbox.

Each person is a plain member of the demo tenant (not an admin), so every refusal in the journeys comes from the real
rules and not from an owner's pass. What the seed gives them, through the same store functions the app uses:

  * a tenant member row (``member``), a persona (what they see) and the job an admin gave (it decides the permission-matrix role: ``role_for_job``),
  * a seat in the org chart in their department, so the access rules see their department and level,
  * membership of their team (routing teams decide who may answer an approval for a team),
  * the line they own, for the people who work on a line.

``seed_people(engine)`` is idempotent: running it again changes nothing. It runs after ``seed_demo.seed`` (it needs the
demo plant) and it is the only place that knows the roster; ``stack.py`` reads ``roster()`` to register the same
people with the sign-in stand-in.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Optional

from sqlalchemy import text

DOMAIN = "lakeside-bottling.example"
_NS = uuid.UUID("5a1d0c1e-2710-4c4e-9a52-0d7c0de27100")   # fixed: the same ids on every run


#: The job an admin gave each of them; the persona is only what they see.
JOB_OF = {"engineer": "engineer", "manager": "manager", "maintenance": "technician", "quality": "quality",
          "controls": "controls"}


@dataclass(frozen=True)
class Person:
    department: str          # org.DEPARTMENT_KEYS
    name: str
    persona: str             # personas.PERSONAS; decides the permission-matrix role
    team: str                # the routing team they belong to
    title: str
    level: str = "lead"
    line: Optional[str] = None   # name of the line they own

    @property
    def email(self) -> str:
        return f"{self.department.replace('_', '.')}@{DOMAIN}"

    @property
    def user_id(self) -> uuid.UUID:
        return uuid.uuid5(_NS, self.department)


ROSTER: tuple[Person, ...] = (
    Person("plant_leadership", "Priya Raman", "manager", "Plant leadership", "Plant manager", level="director"),
    Person("production", "Marta Kowal", "engineer", "Production", "Production supervisor", line="Line 2"),
    Person("maintenance", "Dev Okafor", "maintenance", "Maintenance", "Maintenance lead"),
    Person("quality", "Lena Brandt", "quality", "Quality", "Quality lead"),
    Person("controls", "Ravi Menon", "controls", "Controls", "Controls engineer"),
    Person("process_engineering", "Ines Duarte", "engineer", "Engineering", "Process engineer"),
    Person("continuous_improvement", "Sam Whitaker", "engineer", "Continuous improvement", "Improvement lead"),
    Person("npi", "Nora Lindqvist", "engineer", "NPI", "Launch engineer"),
)
BY_DEPARTMENT = {p.department: p for p in ROSTER}


@dataclass(frozen=True)
class Newcomer:
    """Brief 325: a sample person with a sign-in and nothing else. No company, no role, no token claims."""
    key: str
    name: str

    @property
    def email(self) -> str:
        return f"sample.{self.key}@sample-juice.example"

    @property
    def user_id(self) -> uuid.UUID:
        return uuid.uuid5(_NS, f"newcomer-{self.key}")


NEWCOMERS: tuple[Newcomer, ...] = (Newcomer("admin", "Sample Admin"), Newcomer("operator", "Sample Operator"),
                                  Newcomer("invitee", "Sample Invitee"))   # brief 385: invited by the demo owner


@dataclass(frozen=True)
class Walker:
    """Brief 386: a sample person the role walk needs and the roster has none of. ``job`` None: not of the plant at all
    (an equipment builder's person, signed in with the OEM portal's scopes)."""
    key: str
    name: str
    job: Optional[str]

    @property
    def email(self) -> str:
        return f"walk.{self.key}@{DOMAIN}"

    @property
    def user_id(self) -> uuid.UUID:
        return uuid.uuid5(_NS, f"walker-{self.key}")


WALKERS: tuple[Walker, ...] = (Walker("operator", "Sample Walk Operator", "operator"), Walker("partner", "Sample Walk Partner", None))


def roster() -> tuple[Person, ...]:
    return ROSTER


def seed_people(engine) -> dict:
    """Add the roster to the demo tenant. Returns ``{department: user_id}``."""
    import seed_demo
    from store import lines, org, personas, plants, routing, service_session, tenant_session

    with engine.begin() as conn:   # as the connecting role: service_role has no grant on auth.users
        for p in (*ROSTER, *NEWCOMERS, *WALKERS):
            conn.execute(text("insert into auth.users (id) values (:u) on conflict do nothing"), {"u": p.user_id})
    with service_session(engine) as s:
        for p in ROSTER:
            s.conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member') "
                                "on conflict (tenant_id, user_id) do nothing"),
                           {"t": seed_demo.DEMO_TENANT_ID, "u": p.user_id})

    with tenant_session(engine, seed_demo.DEMO_TENANT_ID, seed_demo.DEMO_USER_ID) as s:   # as the plant's owner
        plant = next(pl for pl in plants.list(s).items if pl.name == seed_demo.PLANT_NAME)
        line_ids = {ln.name: ln.id for ln in lines.list(s, plant.id).items}

        seated = {pos.person_id for pos in org.load(s).positions if pos.person_id}
        for p in ROSTER:
            personas.set_profile(s, p.user_id, persona=p.persona)
            s.conn.execute(text("update member_profile set job = :j where tenant_id = :t and user_id = :u"),
                           {"j": JOB_OF[p.persona], "t": s.tenant_id, "u": p.user_id})     # brief 335: the job is the role
            if str(p.user_id) not in seated:
                org.create_position(s, title=p.title, level=p.level, department=p.department,
                                    plant_id=str(plant.id), user_id=str(p.user_id), name=p.name)
            if p.line:
                personas.assign_line(s, line_ids[p.line], p.user_id, "owner")

        teams = {t["name"]: t for t in routing.config(s, plant.id)["teams"]}
        for name in dict.fromkeys(p.team for p in ROSTER):
            members = [(p.user_id, p.name) for p in ROSTER if p.team == name]
            existing = teams.get(name)
            routing.save_team(s, plant.id, name=name, team_id=existing["id"] if existing else None, members=members)
        _recent_stops(s, line_ids)
    _seed_walkers(engine)
    return {p.department: str(p.user_id) for p in ROSTER}


def _seed_walkers(engine) -> None:
    """The operator: a plain member with the operator's job and a seat in Production, in no routing team. The partner:
    the owner of a sample equipment builder's portal account, and no plant member."""
    import seed_demo
    from store import oem, org, personas, plants, service_session, tenant_session

    operator, partner = WALKERS
    with service_session(engine) as s:
        s.conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member') "
                            "on conflict (tenant_id, user_id) do nothing"),
                       {"t": seed_demo.DEMO_TENANT_ID, "u": operator.user_id})
        if not oem.is_oem_member(s, partner.user_id):
            _, code = oem.create_org(s, "Sample Filler Works")
            oem.redeem_invite(s, code, partner.user_id)
    with tenant_session(engine, seed_demo.DEMO_TENANT_ID, seed_demo.DEMO_USER_ID) as s:
        personas.set_profile(s, operator.user_id, persona="maintenance")
        s.conn.execute(text("update member_profile set job = :j where tenant_id = :t and user_id = :u"),
                       {"j": operator.job, "t": s.tenant_id, "u": operator.user_id})
        if str(operator.user_id) not in {pos.person_id for pos in org.load(s).positions}:
            plant = next(pl for pl in plants.list(s).items if pl.name == seed_demo.PLANT_NAME)
            org.create_position(s, title="Operator", level="individual", department="production",
                                plant_id=str(plant.id), user_id=str(operator.user_id), name=operator.name)


#: Stops from the last days, so the stop-cause lists of the Controls, Quality and Process engineering queues (which look
#: back 28 days) have something to tag. The demo story's own stops are older than that.
RECENT_STOPS = (("Filler", "E-117 encoder timeout", 2, 18), ("Capper", "E-415 torque fault", 3, 12), ("Labeler", "Label sensor dirty", 4, 9))


def _recent_stops(s, line_ids: dict) -> None:
    from sqlalchemy import text

    line_id = next(iter(line_ids.values()))
    machines = {r.name: r.id for r in s.conn.execute(text("select id, name from machine where line_id = :l"), {"l": line_id})}
    for i, (machine, reason, days_ago, minutes) in enumerate(RECENT_STOPS):
        if machine not in machines:
            continue
        s.conn.execute(text(
            "insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, reason_text, planned) "
            "values (:t, :l, :m, :k, now() - make_interval(days => :d), now() - make_interval(days => :d) + make_interval(mins => :n), :r, false) "
            "on conflict (tenant_id, natural_key) do nothing"),
            {"t": s.tenant_id, "l": line_id, "m": machines[machine], "k": f"journey-271-{i}", "d": days_ago, "n": minutes, "r": reason})
