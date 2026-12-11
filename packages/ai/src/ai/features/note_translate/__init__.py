"""Operator notes in plain English (brief 165), for display only.

The AI translates notes (Greek in the brick-plant data) and may name a group of notes in plain words. It never
groups, ranks, counts or sets minutes: those come from rules.improvement_plan. Fixed post-checks drop a reply that
adds a number the note does not have, or talks about ranking, minutes or whether a part is safe.
"""
from ai.features.note_translate.translate import (
    FEATURE, LABEL, MAX_NOTES, SYSTEM_PROMPT_LABEL, SYSTEM_PROMPT_TRANSLATE, AiStatus, LabelResult, Translation,
    TranslateResult, check, label_group, translate,
)

__all__ = ["FEATURE", "LABEL", "MAX_NOTES", "SYSTEM_PROMPT_LABEL", "SYSTEM_PROMPT_TRANSLATE", "AiStatus",
           "LabelResult", "Translation", "TranslateResult", "check", "label_group", "translate"]
