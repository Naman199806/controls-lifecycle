"""SOP draft from a proven fix (brief 158).

A fixed rule (``rule``) finds the fixes that worked the same way at least 3 times in 6 months on one machine and
fault with no SOP yet. The draft (``draft``) builds numbered steps only from those fixes, every step citing at least
one of them, with the machine's LOTO procedure linked first and the manual pages the fixes cited. The model only
writes the step wording; an engineer edits and approves before it is a live SOP. Nothing here publishes, decides
that a part is compatible or safe to install, or talks to a plant system.
"""
from ai.features.sop_from_fix.draft import (
    AI_LABEL, FEATURE, SYSTEM_PROMPT, Dropped, FixSopDraft, LotoProcedure, draft_from_fixes,
)
from ai.features.sop_from_fix.rule import (
    MIN_FIXES, RULE_ID, RULE_SOURCE, WINDOW_DAYS, Candidate, Fix, ManualPage, candidate_for, fault_key, part_label,
    find_candidates, part_key,
)

__all__ = ["AI_LABEL", "FEATURE", "MIN_FIXES", "RULE_ID", "RULE_SOURCE", "SYSTEM_PROMPT", "WINDOW_DAYS", "Candidate",
           "Dropped", "Fix", "FixSopDraft", "LotoProcedure", "ManualPage", "candidate_for", "draft_from_fixes",
           "fault_key", "find_candidates", "part_key", "part_label"]
