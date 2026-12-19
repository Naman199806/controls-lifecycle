"""Brief 276: the facts behind the IT self-check page, against real Postgres."""
from sqlalchemy import text
from store import it_status, service_session


def test_rls_coverage_sees_every_tenant_table_and_flags_one_without_rls(engine):
    with service_session(engine) as s:
        base = it_status.rls_coverage(s)
        assert base.tenant_tables > 50 and base.missing == ()
    with engine.begin() as c:
        c.execute(text("create table zz_no_rls (id int, tenant_id uuid)"))
    try:
        with service_session(engine) as s:
            assert it_status.rls_coverage(s).missing == ("zz_no_rls",)
    finally:
        with engine.begin() as c:
            c.execute(text("drop table zz_no_rls"))


def test_audit_and_collector_facts_are_scoped_to_the_company(engine, a, b):
    with b() as s:
        before_b = it_status.audit_facts(s).entries_30d      # the database itself logs membership changes
    with a() as s:
        before_a = it_status.audit_facts(s).entries_30d
        s.conn.execute(text("insert into audit_log (tenant_id, action) select :t, 'x'"), {"t": s.tenant_id})
        f = it_status.audit_facts(s)
        assert f.append_only and f.entries_30d == before_a + 1 and f.newest is not None
        # other tests in this module share the company, so count what RLS lets A see rather than assume none
        mine = s.conn.execute(text("select count(*) from connection")).scalar()
        assert it_status.collector_facts(s).connections == mine
    with b() as s:
        assert it_status.audit_facts(s).entries_30d == before_b       # A's entry is invisible to B
