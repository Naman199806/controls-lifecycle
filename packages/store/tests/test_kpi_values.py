"""Brief 224, store side without a database: the contract fake, and how other briefs' stores are used (or left out)."""
from types import SimpleNamespace as NS

from store import kpi_values
from store.kpi_values_fake import SAMPLE_LINE, SAMPLE_USER, FakeKpiValues


def test_fake_answers_for_what_a_person_owns():
    fake = FakeKpiValues()
    got = {v.kpi_key: v for v in fake.kpis_for(SAMPLE_USER)}
    assert got["oee"].value == 66.1 and got["schedule_attainment"].status == "no_data"
    assert fake.kpis_for("someone-else") == []
    assert [v.value for v in fake.kpi_series("oee", "line", SAMPLE_LINE, weeks=2)] == [62.4, 66.1]


def test_kpis_for_uses_owned_by_and_the_own_department(monkeypatch):
    asked = []
    monkeypatch.setattr(kpi_values, "latest", lambda s, **kw: asked.append(kw) or [])

    class Org:                                   # the contract's shape (brief 223), no session argument
        def owned_by(self, user_id):
            return [NS(kind="line", target_id="L1"), NS(kind="launch", target_id="X"),
                    NS(kind="department", target_id="D1")]

        def department_of(self, user_id):
            return NS(id="D1", key="quality", plant_id="P1")

    kpi_values.kpis_for(object(), "u", Org())
    assert asked == [{"owners": [("line", "L1")]}, {"department": ("quality", "P1")}]


def test_without_the_org_goals_or_department_work_stores_there_is_nothing(monkeypatch):
    monkeypatch.setattr(kpi_values, "_module", lambda name: None)
    assert kpi_values.kpis_for(object(), "u") == []
    assert kpi_values.goal_statuses(object()) is None
    assert kpi_values.work_counts(object()) is None


def test_goal_statuses_are_the_goals_of_the_departments_people(monkeypatch):
    class Org:
        def department_of(self, user_id):
            return NS(key="quality", plant_id="P1") if user_id == "a" else NS(key="production", plant_id="P1")

    class Goals:
        def goals_for(self, user_id):
            return [NS(id="g1", status="on_track"), NS(id="g2", status="off_track")]

    monkeypatch.setattr(kpi_values, "_module", {"org": Org(), "goals": Goals()}.get)
    monkeypatch.setattr(kpi_values, "rows", lambda s, sql, **kw: [NS(user_id="a"), NS(user_id="b")])
    statuses = kpi_values.goal_statuses(NS(tenant_id="t"))
    assert statuses("quality", "P1") == ["on_track", "off_track"]
    assert statuses("quality", "P2") == [] and statuses("maintenance", None) == []
