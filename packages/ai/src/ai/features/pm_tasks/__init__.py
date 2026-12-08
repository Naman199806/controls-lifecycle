"""PM tasks from manuals (brief 94): suggested preventive maintenance tasks read from an OEM manual's
maintenance schedule, each citing its page, line and exact quote, for a person to accept or reject.

AI proposes and cites; fixed rules (rules.reliability) recommend intervals from failure data; a person decides.
Nothing here says a part is compatible or safe to install.
"""
from ai.features.pm_tasks.extract import (
    AI_CONFIDENCE_CAP, AI_LABEL, ASSUMPTIONS, FEATURE, SYSTEM_PROMPT, CandidateLine, DroppedSuggestion,
    PmTaskSuggestion, PmTaskSuggestions, candidate_lines, suggest_pm_tasks,
)

__all__ = ["AI_CONFIDENCE_CAP", "AI_LABEL", "ASSUMPTIONS", "FEATURE", "SYSTEM_PROMPT", "CandidateLine",
           "DroppedSuggestion", "PmTaskSuggestion", "PmTaskSuggestions", "candidate_lines", "suggest_pm_tasks"]
