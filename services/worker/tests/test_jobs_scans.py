"""read_manual_scans (brief 332): a long scan is read a few pages per run, each page counted once, with the line, the
picture of the place and the confidence kept, and nothing asked of an AI. OCR is a stand-in here; the real engine is
run by tests/e2e/test_scanned_manual.py and packages/parser/tests/documents/test_scan.py."""
from __future__ import annotations

import base64
import sys
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import store

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(ROOT / "packages" / "parser" / "tests" / "documents"))
from manual_pdfs import HEADER, build_pdf  # noqa: E402
from manuals_fake import install_fake_manuals  # noqa: E402
from scan_pdfs import scan  # noqa: E402

from conftest import TENANT  # noqa: E402
from jobqueue import set_dispatcher  # noqa: E402
from jobqueue.documents import LocalDocumentStore  # noqa: E402
from parser.documents.scan import OcrError, OcrUnavailable, ScanWord  # noqa: E402
from worker import deps, jobs_scans  # noqa: E402

USER = "00000000-0000-0000-0000-00000000aaaa"
MACHINE = "0190a0b0-0000-7000-8000-000000000001"
PAGES = 5


def words(*rows):
    """Words as an engine gives them: one tuple of (x, text, confidence) per row."""
    return [ScanWord(t, x, 200 + 100 * n, 20 * len(t), 30, c) for n, row in enumerate(rows) for x, t, c in row]


HEAD = [(100, "Item", .99), (300, "Part", .99), (400, "No.", .99), (900, "Description", .99), (1600, "Qty", .99)]


def part_row(n, pn, conf=.96):
    return [(100, str(n), .99), (300, pn, conf), (900, "Module", .97), (1600, "1", .99)]


class Engine:
    """Page k gives one part row; only the first page has the table header."""

    def __init__(self, fail=(), unavailable=False):
        self.calls, self.fail, self.unavailable = 0, fail, unavailable

    def __call__(self, image):
        self.calls += 1
        if self.unavailable:
            raise OcrUnavailable("no engine")
        if self.calls in self.fail:
            raise OcrError("unreadable")
        k = self.calls
        row = part_row(k, f"AB-10{k}", .41 if k == 2 else .96)
        return words(HEAD, row) if k == 1 else words(row)


@pytest.fixture
def env(monkeypatch, tmp_path):
    fake = install_fake_manuals(monkeypatch)
    from contextlib import contextmanager
    from types import SimpleNamespace

    @contextmanager
    def tenant_session(engine, tenant_id, user_id):
        yield SimpleNamespace(tenant_id=tenant_id, user_id=user_id)

    monkeypatch.setattr(store, "tenant_session", tenant_session)
    codes = SimpleNamespace(existing_keys=lambda s, m, d: set())
    monkeypatch.setattr(store, "fault_codes", codes, raising=False)
    monkeypatch.setitem(sys.modules, "store.fault_codes", codes)
    monkeypatch.setattr(jobs_scans, "_store_engine", lambda: object())
    documents = LocalDocumentStore(tmp_path)
    (tmp_path / TENANT).mkdir(exist_ok=True)
    data = scan(build_pdf([[HEADER]] * PAGES), dpi=40)
    documents.put("scan.pdf", TENANT, data)
    session = SimpleNamespace(tenant_id=TENANT, user_id=USER)
    doc = fake.doc_create(session, "manual", "scan.pdf", "a" * 64, len(data), "scan.pdf")
    fake.scan_register(session, UUID(MACHINE), doc.id, page_count=PAGES, pages_read=PAGES, text_pages=0,
                       scan_pages=list(range(1, PAGES + 1)))
    queued = []
    set_dispatcher(lambda kind, kw: queued.append((kind, kw)))

    def run(engine):
        deps.configure(documents=documents, ocr=engine)
        return jobs_scans.read_scans(MACHINE, str(doc.id), USER, TENANT, "req-1")

    yield fake, doc, session, queued, run
    set_dispatcher(None)
    deps.configure()


def row_of(fake, doc, session):
    return fake.scan_get(session, UUID(MACHINE), doc.id)


def proposals(fake):
    return sorted((x for _, x in fake.extractions.values()), key=lambda x: x.payload["page"])


def test_a_long_scan_is_read_a_few_pages_per_run_and_left_and_returned_to(env, monkeypatch):
    fake, doc, session, queued, run = env
    monkeypatch.setattr(jobs_scans, "BATCH_PAGES", 2)
    engine = Engine()
    assert run(engine)["pages_done"] == 2
    assert (row_of(fake, doc, session).scan_done, row_of(fake, doc, session).scan_state) == (2, "reading")
    assert [k for k, _ in queued] == ["read_manual_scans"]
    run(engine)
    assert run(engine) == {"document_id": str(doc.id), "pages_done": 1, "scan_state": "done"}
    assert len(queued) == 2 and engine.calls == PAGES
    got = proposals(fake)
    # the header on page 1 carries the table across pages and runs
    assert [(x.payload["part_number"], x.payload["page"]) for x in got] == [(f"AB-10{k}", k) for k in range(1, 6)]
    assert all(x.status == "proposed" and x.model is None and x.payload["from_scan"] for x in got)
    assert got[1].payload["ocr_confidence"] == 0.41 and float(got[1].confidence) == 0.41
    quote, picture = got[0].evidence
    assert quote.kind == "text_span" and "AB-101" in quote.excerpt
    assert picture.kind == "image_region" and base64.b64decode(picture.locator["png"]).startswith(b"\x89PNG")
    assert run(engine)["pages_done"] == 0 and len(proposals(fake)) == PAGES      # redelivered: nothing twice


def test_the_time_budget_ends_a_run(env, monkeypatch):
    fake, doc, session, queued, run = env
    monkeypatch.setattr(jobs_scans, "BATCH_SECONDS", 0)
    assert run(Engine())["pages_done"] == 0 and len(queued) == 1


def test_one_unreadable_page_is_counted_and_the_rest_are_read(env):
    fake, doc, session, queued, run = env
    run(Engine(fail=(3,)))
    got = row_of(fake, doc, session)
    assert (got.scan_done, got.scan_failed, got.scan_state) == (5, 1, "done")
    assert [x.payload["page"] for x in proposals(fake)] == [1, 2]     # the table is not carried over a page not read


def test_without_the_ocr_program_it_says_so(env):
    fake, doc, session, queued, run = env
    assert run(Engine(unavailable=True))["scan_state"] == "unavailable"
    assert row_of(fake, doc, session).scan_done == 0 and not queued and not proposals(fake)


def test_a_table_that_gives_no_rows_is_kept_with_its_page_and_reason(env):
    """Brief 348. Page 1 has a row, page 2 only a table header, pages 3 to 5 prose: one page is reported, once."""
    fake, doc, session, queued, run = env

    class HeaderOnly(Engine):
        def __call__(self, image):
            self.calls += 1
            if self.calls == 1:
                return words(HEAD, part_row(1, "AB-101"))
            return words(HEAD) if self.calls == 2 else words([(100, "Lubricate", .99), (320, "weekly", .99)])

    run(HeaderOnly())
    got = row_of(fake, doc, session)
    assert got.scan_state == "done"
    assert list(got.unread_tables) == [{"page": 2, "reason": "coarse"}]     # the sample is drawn at 40 dpi
