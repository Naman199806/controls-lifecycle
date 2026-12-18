"""Fault history summary (brief 242): the matched past fixes in plain words, every line citing a fix.

The fixes are found by a fixed rule (``rules.fault_match``), never by a model. The model only explains what the plant's
own people wrote. A line is kept only when it cites a fix it was given; lines that rank causes ("most likely", "best",
"start with"), call a part compatible or safe, advise bypassing a safety device or write to a controller are dropped.
"""
from ai.features.fault_history_summary.summarize import (
    AI_LABEL, FEATURE, SYSTEM_PROMPT, AiStatus, PastFix, Summary, SummaryLine, summarize,
)

__all__ = ["AI_LABEL", "FEATURE", "SYSTEM_PROMPT", "AiStatus", "PastFix", "Summary", "SummaryLine", "summarize"]
