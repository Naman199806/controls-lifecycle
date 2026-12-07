import json
from datetime import datetime, timezone
from pathlib import Path

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse
from ai.features.lifecycle_research import FetchedPage, research_lifecycle, trim_window

FIX = Path(__file__).parent / "fixtures"
URL = "https://example.test/notice"
QUOTE = "The 1756-IB16 digital input module has been discontinued as of 2024-03-31."


class FakeFetcher:
    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    def fetch(self, url):
        self.calls.append(url)
        status, text = self.pages.get(url, (404, ""))
        return FetchedPage(url, status, text, datetime.now(timezone.utc))


def llm_for(**over):
    data = {"status": "discontinued", "status_date": "2024-03-31",
            "successor_catalog_numbers": ["1756-ib16k", "1756-IB16D/B"],
            "source_url": URL, "supporting_quote": QUOTE, "confidence": 0.9}
    data.update(over)
    return FakeLLM([LLMResponse(text=json.dumps(data))])


def page():
    return FakeFetcher({URL: (200, (FIX / "lifecycle_discontinued.txt").read_text())})


def run(llm, fetcher, urls=(URL,)):
    return research_lifecycle(llm, fetcher, "1756-ib16", "Rockwell Automation", list(urls))


def test_verified_discontinued_with_successors():
    p = run(llm_for(), page())
    assert p.status == "proposed" and p.verified
    assert p.lifecycle_status == "discontinued"
    assert p.catalog_number == "1756-IB16"
    assert p.successor_catalog_numbers == ["1756-IB16K", "1756-IB16D"]
    assert p.confidence == 0.9 and p.source_url == URL


def test_hallucinated_quote_rejected():
    p = run(llm_for(supporting_quote="1756-IB16 was retired in 2020."), page())
    assert p.status == "rejected" and not p.verified
    assert p.confidence <= 0.3
    assert any("verbatim" in r for r in p.reasons)


def test_catalog_number_far_from_quote_rejected():
    text = "Item 1756-IB16 is listed. " + "x " * 600 + "Some other part has been discontinued."
    f = FakeFetcher({URL: (200, text)})
    p = run(llm_for(supporting_quote="Some other part has been discontinued."), f)
    assert p.status == "rejected"
    assert any("500" in r for r in p.reasons)
    assert p.confidence <= 0.3


def test_status_inconsistent_with_quote_rejected():
    p = run(llm_for(status="active"), page())
    assert p.status == "rejected"
    assert any("does not support" in r for r in p.reasons)


def test_active_not_satisfied_by_active_mature_quote():
    text = "The 1756-IB16 module is Active Mature."
    f = FakeFetcher({URL: (200, text)})
    p = run(llm_for(status="active", supporting_quote=text), f)
    assert p.status == "rejected"
    p2 = run(llm_for(status="active_mature", supporting_quote=text),
             FakeFetcher({URL: (200, text)}))
    assert p2.status == "proposed"


def test_fetch_404_handled():
    llm = FakeLLM([])
    p = run(llm, FakeFetcher({}))
    assert p.status == "insufficient_sources"
    assert llm.calls == []


def test_fetch_exception_handled():
    class Boom:
        def fetch(self, url):
            raise TimeoutError

    p = run(FakeLLM([]), Boom())
    assert p.status == "insufficient_sources"


def test_no_candidate_urls():
    p = run(FakeLLM([]), FakeFetcher({}), urls=())
    assert p.status == "insufficient_sources"


def test_source_url_must_be_fetched_page():
    p = run(llm_for(source_url="https://elsewhere.test/x"), page())
    assert p.status == "rejected"


def test_invalid_json_rejected():
    p = run(FakeLLM([LLMResponse(text="not json")]), page())
    assert p.status == "rejected"


def test_trim_window_deterministic_and_bounded():
    text = "a " * 10000 + "1756-IB16 here " + "b " * 10000
    w = trim_window(text, "1756-ib16")
    assert len(w) <= 6000 and "1756-IB16" in w
    assert w == trim_window(text, "1756-ib16")


def test_successor_not_on_source_page_is_dropped():
    # The model adds a successor the page never mentions: keep the status, drop the successor.
    p = run(llm_for(successor_catalog_numbers=["1756-IB16K", "1756-IB32"]), page())
    assert p.status == "proposed" and p.verified
    assert p.successor_catalog_numbers == ["1756-IB16K"]
    assert any("1756-IB32" in r and "not found" in r for r in p.reasons)


def test_successors_dropped_when_source_unverifiable():
    p = run(llm_for(source_url="https://example.test/other"), page())
    assert p.status == "rejected" and p.successor_catalog_numbers == []


def test_max_prompt_chars_bounds_the_real_prompt():
    from ai.features.lifecycle_research import max_prompt_chars

    long_text = "1756-IB16 is discontinued. " + "filler words " * 2000
    urls = [URL, "https://example.test/two"]
    f = FakeFetcher({u: (200, long_text) for u in urls})
    llm = llm_for()
    run(llm, f, urls)
    call = llm.calls[0]
    used = len(call["system"]) + sum(len(m.text) for m in call["messages"])
    assert used <= max_prompt_chars(urls, "1756-IB16", "Rockwell Automation")
    assert max_prompt_chars([], "x", "y") == 0
