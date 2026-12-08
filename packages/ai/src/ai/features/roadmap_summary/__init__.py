"""Roadmap executive summary (brief 99): one paragraph, every number cited from rules.roadmap's facts.
Fixed rules drop a paragraph with an uncited number or a compatibility/safety claim. It never decides anything.
"""
from ai.features.roadmap_summary.summarize import (
    FEATURE, LABEL, MAX_FACTS, SYSTEM_PROMPT, AiStatus, Fact, SummaryResult, check, summarize,
)

__all__ = ["FEATURE", "LABEL", "MAX_FACTS", "SYSTEM_PROMPT", "AiStatus", "Fact", "SummaryResult", "check", "summarize"]
