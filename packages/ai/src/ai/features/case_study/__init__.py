"""Reference story wording (brief 119): drafts a one-page story from confirmed pilot results only.
Fixed rules drop a draft with an uncited number, an invented quote, a name or a safety claim. It never decides."""
from ai.features.case_study.draft import (
    CONFIRMED_SOURCES, FEATURE, LABEL, MAX_FACTS, SYSTEM_PROMPT, AiStatus, Fact, StoryDraft, check, draft,
    facts_from_metrics, fallback,
)

__all__ = ["CONFIRMED_SOURCES", "FEATURE", "LABEL", "MAX_FACTS", "SYSTEM_PROMPT", "AiStatus", "Fact", "StoryDraft",
           "check", "draft", "facts_from_metrics", "fallback"]
