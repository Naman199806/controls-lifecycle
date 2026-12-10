"""Outreach draft (brief 142): only what is in the record; never sent; checked before it is shown. FakeLLM only."""
from __future__ import annotations

import json

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse
from ai.features.outreach_draft import ProspectFacts, check, draft_first_message

FACTS = ProspectFacts(organisation="Synthetic Bottling Co", kind="Plant", person_name="Sam Ortiz",
                      person_role="Maintenance lead", city="Akron", state="OH", source="Ohio MEP intro",
                      notes="Two filler lines, stops on line 3 at night", stage="Contacted")


def reply(subject: str, body: str) -> LLMResponse:
    return LLMResponse(text=json.dumps({"subject": subject, "body": body}), model="fake")


def test_draft_uses_only_the_record_and_is_never_sent():
    llm = FakeLLM([reply("Night stops on line 3", "Hi Sam, the Ohio MEP team suggested I write. You mentioned night "
                                                  "stops on line 3. Could we have a short call?")])
    got = draft_first_message(llm, FACTS)
    assert got.status == "ok" and got.subject == "Night stops on line 3" and "Sam" in got.body
    assert "never sends" in got.label
    prompt = llm.calls[0]["messages"][0].text
    assert "Synthetic Bottling Co" in prompt and "Two filler lines" in prompt and "Akron" in prompt
    assert "never send" in llm.calls[0]["system"]


def test_invented_numbers_links_and_compatibility_claims_are_not_shown():
    for body, why in (("We cut downtime 40% at a plant like yours.", "numbers"),
                      ("See racklore.example/pilot or write to me@example.test.", "link"),
                      ("Our tool finds compatible parts.", "compatible")):
        got = draft_first_message(FakeLLM([reply("Hello", body)]), FACTS)
        assert got.status == "rejected" and why in got.message and got.body == ""
    assert check("Hi", "Line 3 stops at night; a free 30-day pilot?", FACTS) is None    # numbers from the record


def test_no_provider_bad_reply_and_outage():
    assert draft_first_message(None, FACTS).status == "not_configured"
    assert draft_first_message(FakeLLM([LLMResponse(text="not json")]), FACTS).status == "failed"

    class Down:
        def complete(self, *a, **k):
            raise TimeoutError("provider down")

    assert draft_first_message(Down(), FACTS).status == "failed"
