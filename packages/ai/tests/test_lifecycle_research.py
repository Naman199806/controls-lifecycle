import pytest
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


# --------------------------------------------------------------------------- equipment-wide (brief 67)

EQ_URL = "https://example.test/compressor"


def eq_llm(**over):
    data = {"status": "discontinued", "status_date": None, "end_of_sale_date": None,
            "end_of_service_date": None, "last_time_buy_date": None, "successor_catalog_numbers": [],
            "source_url": EQ_URL, "supporting_quote": "", "confidence": 0.8}
    data.update(over)
    return FakeLLM([LLMResponse(text=json.dumps(data))])


def eq_run(llm, text, catalog="GA37VSD+", vendor="Atlas Copco"):
    return research_lifecycle(llm, FakeFetcher({EQ_URL: (200, text)}), catalog, vendor, [EQ_URL])


def test_prompt_covers_equipment_and_all_lifecycle_events():
    from ai.features.lifecycle_research import SYSTEM_PROMPT

    p = SYSTEM_PROMPT.lower()
    for word in ("equipment", "robot", "compressor", "end_of_sale_date", "end_of_service_date",
                 "last_time_buy_date", "successor", "untrusted", "never judge compatibility"):
        assert word in p, word


def test_model_name_with_spaces_matches_normalized_seed():
    text = "Product news. The GA 37 VSD+ compressor is discontinued. Successor: GA 37 VSDs."
    p = eq_run(eq_llm(supporting_quote="The GA 37 VSD+ compressor is discontinued.",
                      successor_catalog_numbers=["GA 37 VSDs"]), text)
    assert p.status == "proposed" and p.verified, p.reasons
    assert p.catalog_number == "GA37VSD+"
    assert p.successor_catalog_numbers == ["GA37VSDS"]


def test_spaced_match_does_not_cross_into_other_characters():
    text = "The GA 370 VSD+ compressor is discontinued."  # GA37 is a prefix of GA370, not a match
    p = eq_run(eq_llm(supporting_quote=text), text)
    assert p.status == "rejected"


def test_trim_window_finds_spaced_model():
    text = "x " * 5000 + "The KR 210 R2700-2 robot is listed. " + "y " * 5000
    w = trim_window(text, "KR210R2700-2")
    assert "KR 210 R2700-2" in w


@pytest.mark.parametrize("status,quote", [
    ("end_of_life", "End of service for the GA 37 VSD+ is 2027-12-31."),
    ("end_of_life", "End of support for GA 37 VSD+: 2027-12-31."),
    ("end_of_life", "Last time buy for GA 37 VSD+ closes on 2027-12-31."),
    ("end_of_life", "End-of-sale notice: GA 37 VSD+, 2027-12-31."),
    ("discontinued", "Product discontinuation: GA 37 VSD+."),
    ("discontinued", "The GA 37 VSD+ is no longer available."),
])
def test_equipment_lifecycle_wording_supports_status(status, quote):
    p = eq_run(eq_llm(status=status, supporting_quote=quote), f"Notice. {quote} Contact sales.")
    assert p.status == "proposed", p.reasons
    assert p.lifecycle_status == status


def test_last_time_buy_does_not_support_active():
    quote = "Last time buy for GA 37 VSD+ closes on 2027-12-31."
    p = eq_run(eq_llm(status="active", supporting_quote=quote), quote)
    assert p.status == "rejected"


def test_event_dates_kept_only_when_on_the_page():
    text = ("The GA 37 VSD+ compressor end of sale was 30.06.2025. End of service: December 31, 2027. "
            "Last time buy for spare parts closes on 2027-06-30.")
    p = eq_run(eq_llm(status="end_of_life", supporting_quote="The GA 37 VSD+ compressor end of sale was 30.06.2025.",
                      end_of_sale_date="2025-06-30", end_of_service_date="2027-12-31",
                      last_time_buy_date="2027-06-30", status_date="2025-06-30"), text)
    assert p.status == "proposed", p.reasons
    assert (p.end_of_sale_date, p.end_of_service_date, p.last_time_buy_date) == (
        "2025-06-30", "2027-12-31", "2027-06-30")
    assert p.status_date == "2025-06-30"


def test_invented_or_malformed_dates_are_dropped_not_fatal():
    quote = "The GA 37 VSD+ compressor is discontinued."
    p = eq_run(eq_llm(supporting_quote=quote, end_of_service_date="2031-01-01", last_time_buy_date="soon",
                      status_date="2030-02-02"), quote)
    assert p.status == "proposed" and p.verified
    assert p.end_of_service_date is None and p.last_time_buy_date is None and p.status_date is None
    assert any("end_of_service_date" in r and "not found" in r for r in p.reasons)
    assert any("last_time_buy_date" in r and "not a date" in r for r in p.reasons)


def test_dates_dropped_when_source_unverified():
    p = eq_run(eq_llm(source_url="https://elsewhere.test/x", supporting_quote="x",
                      end_of_service_date="2027-12-31"), "End of service: 2027-12-31.")
    assert p.status == "rejected" and p.end_of_service_date is None


def test_existing_fields_still_present_for_review_payload():
    import dataclasses

    p = run(llm_for(), page())
    payload = dataclasses.asdict(p)
    for key in ("manufacturer", "catalog_number", "lifecycle_status", "source_url", "supporting_quote",
                "successor_catalog_numbers", "end_of_sale_date", "end_of_service_date", "last_time_buy_date"):
        assert key in payload
