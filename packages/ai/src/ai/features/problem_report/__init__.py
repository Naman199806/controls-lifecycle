"""Problem-solving reports (brief 89): draft 3D / 8D disciplines from an incident's log, every field citing
the events, actions, parts and downtime it rests on (empty where the log has no evidence), and suggest
candidate root causes (6M) from similar past incidents, confirmed reports and manual pages.

AI proposes and cites; a person edits, accepts or rejects. Fixed rules (rules.problem_solving) decide
whether a report may go to review. Nothing here says a part is compatible or safe to install.
"""
from ai.features.problem_report.draft import (
    AI_LABEL, DRAFT_FEATURE, DRAFT_SYSTEM_PROMPT, AiStatus, CitedText, DroppedField, Fact, IncidentFacts,
    ReportDraft, draft_report, fields_for,
)
from ai.features.problem_report.causes import (
    CAUSES_FEATURE, CAUSES_SYSTEM_PROMPT, MAX_CAUSES, CauseSuggestions, DroppedCause, SuggestedCause, suggest_causes,
)

__all__ = ["AI_LABEL", "CAUSES_FEATURE", "CAUSES_SYSTEM_PROMPT", "DRAFT_FEATURE", "DRAFT_SYSTEM_PROMPT", "MAX_CAUSES",
           "AiStatus", "CauseSuggestions", "CitedText", "DroppedCause", "DroppedField", "Fact", "IncidentFacts",
           "ReportDraft", "SuggestedCause", "draft_report", "fields_for", "suggest_causes"]
