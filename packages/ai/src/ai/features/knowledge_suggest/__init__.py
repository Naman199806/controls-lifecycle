"""Knowledge suggestions (brief 106): cited proposals to improve a machine's knowledge page from resolved incidents,
approved 8D root causes and work orders. A person accepts, edits or rejects each; nothing is written by the AI.
"""
from ai.features.knowledge_suggest.suggest import (
    FEATURE, LABEL, SECTIONS, SYSTEM_PROMPT, AiStatus, KnowledgeContext, Source, SuggestResult, Suggestion,
    suggest_updates,
)

__all__ = ["FEATURE", "LABEL", "SECTIONS", "SYSTEM_PROMPT", "AiStatus", "KnowledgeContext", "Source", "SuggestResult",
           "Suggestion", "suggest_updates"]
