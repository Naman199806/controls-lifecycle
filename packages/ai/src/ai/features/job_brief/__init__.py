"""Job brief before, job summary after (brief 155): every stop, solved once.

* :func:`select_records` (fixed rule) picks the records a brief may use: what this fault meant last time, the
  fixes that worked, the part and its bin, the expected back-up time (brief 152) and the LOTO procedure.
* :func:`write_brief` writes at most five lines from those records, each citing them; the safety line is fixed text.
* :func:`draft_summary` drafts 2 to 4 cited sentences from a closed stop's fix log for a person to confirm.

AI writes sentences only. Selection, checks and filing are fixed rules; a person confirms before anything is filed.
"""
from ai.features.job_brief.brief import (
    AI_SLOTS, FEATURE, LABEL, MAX_LINES, SLOT_LABELS, SYSTEM_PROMPT, BriefLine, BriefResult, write_brief,
)
from ai.features.job_brief.checks import normalize_language
from ai.features.job_brief.select import (
    RULE, SLOTS, WINDOW_DAYS, BackUpTime, Bin, BriefRecord, FaultMeaning, LotoProcedure, PartUse, PastStop, StopFacts,
    fault_key, past_stops, select_records,
)
from ai.features.job_brief.summary import FEATURE as SUMMARY_FEATURE
from ai.features.job_brief.summary import LABEL as SUMMARY_LABEL
from ai.features.job_brief.summary import RULES_LABEL as SUMMARY_RULES_LABEL
from ai.features.job_brief.summary import (
    MAX_SENTENCES, MIN_SENTENCES, JobContext, LogEvent, Sentence, SummaryDraft, draft_summary, template_draft,
)

__all__ = [
    "AI_SLOTS", "FEATURE", "LABEL", "MAX_LINES", "MAX_SENTENCES", "MIN_SENTENCES", "RULE", "SLOTS", "SLOT_LABELS",
    "SUMMARY_FEATURE", "SUMMARY_LABEL", "SUMMARY_RULES_LABEL", "SYSTEM_PROMPT", "WINDOW_DAYS", "BackUpTime", "Bin",
    "BriefLine", "BriefRecord", "BriefResult", "FaultMeaning", "JobContext", "LogEvent", "LotoProcedure", "PartUse",
    "PastStop", "Sentence", "StopFacts", "SummaryDraft", "draft_summary", "fault_key", "normalize_language",
    "past_stops", "select_records", "template_draft", "write_brief",
]
