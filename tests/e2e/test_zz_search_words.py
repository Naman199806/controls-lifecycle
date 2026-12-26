"""E2E (brief 355): find it in the manual in my own words. A SAMPLE manual with no tables is uploaded and read; a
question in Spanish finds its English page with AI off; with AI on the passages are embedded (FakeEmbedder, no
network) and a question that shares no word finds the page by meaning; AI off or a spent budget sends nothing.

Run: STORE_TEST_DATABASE_URL=... pytest <this file>. Synthetic data only.
"""
from __future__ import annotations

import io
import os

import pytest
from sqlalchemy import text

from test_zz_draft_layout import client, engine, make_line  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(not os.environ.get("STORE_TEST_DATABASE_URL"), reason="needs STORE_TEST_DATABASE_URL")

PAGES = (("SAMPLE CP-40 capper manual", "Clamp does not close",
          "Check that supply air is at least 5.5 bar at the clamp regulator."),
         ("SAMPLE CP-40 capper manual", "Product sags between the rollers", "Raise roller three."))


def sample_pdf() -> bytes:
    from reportlab.pdfgen.canvas import Canvas

    out = io.BytesIO()
    pdf = Canvas(out)
    for lines in PAGES:
        for n, line in enumerate(lines):
            pdf.drawString(72, 760 - 20 * n, line)
        pdf.showPage()
    pdf.save()
    return out.getvalue()


@pytest.fixture
def flow(client, engine, monkeypatch, tmp_path):  # noqa: F811
    import jobqueue.client
    from ai.core.config import ProviderConfigError
    from ai.core.embed import FakeEmbedder, set_embedder_factory
    from jobqueue import set_dispatcher
    from jobqueue.documents import LocalDocumentStore, configure_documents
    from jobqueue.status import MemoryJobStore, set_store
    from worker import deps, jobs_scans, jobs_troubleshoot, local
    from worker.app import app as celery_app

    from api.routes import troubleshoot

    def no_model():
        raise ProviderConfigError("no model in this test")

    docs = LocalDocumentStore(tmp_path)
    configure_documents(docs)
    deps.configure(documents=docs, llm_factory=no_model)
    monkeypatch.setattr(jobqueue.client, "KINDS", (*jobqueue.client.KINDS, troubleshoot.JOB_KIND))
    monkeypatch.setattr(jobs_troubleshoot, "_store_engine", lambda: engine)
    monkeypatch.setattr(jobs_scans, "_store_engine", lambda: engine)
    old_eager = celery_app.conf.task_always_eager
    celery_app.conf.task_always_eager = True
    set_store(MemoryJobStore())
    set_dispatcher(local.dispatch)
    fake = FakeEmbedder(meanings={"droops": "sags"}, min_similarity=0.25)
    set_embedder_factory(lambda: fake)
    client.app.dependency_overrides[troubleshoot.get_troubleshoot_llm] = lambda: None
    yield client, fake
    set_embedder_factory(None)
    deps.configure()
    configure_documents(None)
    set_store(None)
    set_dispatcher(None)
    celery_app.conf.task_always_eager = old_eager


def sql(engine, statement, **params):
    with engine.begin() as conn:
        return conn.execute(text(statement), params)


def ai_off(engine, mid, off):
    sql(engine, "update tenant_ai_setting set ai_off = :o where tenant_id = (select tenant_id from machine "
                "where id = :m)", o=off, m=mid)


def read(c, mid):
    r = c.post(f"/machines/{mid}/fault-codes/manuals",
               files={"file": ("SAMPLE manual.pdf", sample_pdf(), "application/pdf")})
    assert r.status_code == 202, r.text
    status = c.get(f"/jobs/{r.json()['job_id']}").json()
    assert status["state"] == "succeeded", status
    return status["result"]


def ask(c, mid, question):
    r = c.post(f"/machines/{mid}/troubleshoot", json={"question": question})
    assert r.status_code == 200, r.text
    return r.json()


def test_a_persons_own_words_find_the_page(flow, engine):  # noqa: F811
    c, fake = flow
    _, line = make_line(c, ["CP-40 capper"])
    mid = c.get(f"/lines/{line}/machines").json()["items"][0]["id"]

    # a new company starts with AI off: the manual is read, nothing is embedded, words still find the page
    assert read(c, mid)["passage_status"] == "ai_off"
    got = ask(c, mid, "la mordaza no cierra")
    assert [(f["page"], f["kind"]) for f in got["found"]] == [(1, "manual")]
    assert "Clamp does not close" in got["found"][0]["quote"] and got["not_covered"] is None
    assert "stored_energy" in [s["key"] for s in got["safety"]]
    nothing = ask(c, mid, "what is the warranty period")
    assert nothing["found"] == [] and nothing["not_covered"]
    assert ask(c, mid, "it droops")["found"] == [] and fake.texts == []

    ai_off(engine, mid, False)
    result = read(c, mid)
    assert result["passage_status"] == "indexed" and result["passages"] == 2
    got = ask(c, mid, "it droops")
    assert [f["page"] for f in got["found"]] == [2] and "sags" in got["found"][0]["quote"]
    assert fake.texts[-1] == "it droops"
    assert sql(engine, "select count(*) from llm_call_log where feature = 'manual_search'").scalar_one() == 1

    sent = len(fake.texts)
    ai_off(engine, mid, True)
    assert ask(c, mid, "it droops")["found"] == [] and len(fake.texts) == sent

    # the company's monthly AI budget is spent: no passage and no question leaves
    ai_off(engine, mid, False)
    sql(engine, "insert into ai_budget (tenant_id, monthly_cap_usd) select tenant_id, 0 from machine where id = :m",
        m=mid)
    assert read(c, mid)["passage_status"] == "budget_exhausted"
    assert ask(c, mid, "it droops")["found"] == [] and len(fake.texts) == sent


def test_words_are_stored_once_and_old_manuals_are_done_in_the_background(flow, engine, monkeypatch):  # noqa: F811
    """Brief 356: the file is not opened for a question once its words are stored; a manual read before is searched
    the old way until the worker's job has done it. A weak match is offered apart, never as the answer."""
    import parser.documents
    from jobqueue import get_documents
    from worker import jobs_passages

    c, _ = flow
    _, line = make_line(c, ["CP-40 capper"])
    mid = c.get(f"/lines/{line}/machines").json()["items"][0]["id"]
    doc = read(c, mid)["document_id"]

    def rows():
        return sql(engine, "select count(*) from manual_words where document_id = :d and pages is not null",
                   d=doc).scalar_one()

    opened: list[int] = []
    real = parser.documents.read_pdf
    monkeypatch.setattr(parser.documents, "read_pdf", lambda data, **kw: opened.append(1) or real(data, **kw))
    assert rows() == 1
    assert [f["page"] for f in ask(c, mid, "la mordaza no cierra")["found"]] == [1] and not opened

    sql(engine, "delete from manual_words where document_id = :d", d=doc)        # read before this brief
    assert [f["page"] for f in ask(c, mid, "la mordaza no cierra")["found"]] == [1] and opened

    jobs_passages.backfill(engine, get_documents(), limit=500)
    opened.clear()
    assert rows() == 1
    got = ask(c, mid, "regulator hums oddly")
    assert got["found"] == [] and got["not_covered"] and not opened
    assert [(f["page"], f["kind"]) for f in got["might_be"]] == [(1, "manual")]
    assert "regulator" in got["might_be"][0]["quote"]
    assert ask(c, mid, "E-199 regulator hums oddly")["might_be"] == []
