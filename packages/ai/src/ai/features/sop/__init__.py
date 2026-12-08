"""SOPs and one-point lessons (brief 95): draft a short procedure or a one-point lesson from what a resolved
incident and its approved problem report recorded, every item citing the events, photos and report it rests on.

AI proposes and cites; a person edits and approves. Fixed rules (rules.sop) decide whether it may be approved
(hazards, PPE, tools, LOTO before hands-on work, a verification step, nothing that bypasses a guard). Nothing
here says a part is compatible or safe to install.
"""
from ai.features.sop._common import AiStatus, Fact
from ai.features.sop.draft import (
    AI_LABEL, DRAFT_FEATURE, DRAFT_SYSTEM_PROMPT, Dropped, SopDraft, SopFacts, draft_sop,
)

__all__ = ["AI_LABEL", "DRAFT_FEATURE", "DRAFT_SYSTEM_PROMPT", "AiStatus", "Dropped", "Fact", "SopDraft", "SopFacts",
           "draft_sop"]
