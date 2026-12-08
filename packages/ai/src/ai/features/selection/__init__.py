"""Part and sensor selection (brief 79): free text -> a proposed, quoted requirement.

AI proposes the fields; a person confirms them; ``rules.selection`` decides spec fit. Nothing here says
a part is compatible or safe to install.
"""
from ai.features.selection.parse import (
    FEATURE, FIELD_HELP, LABEL, MAX_TEXT, SYSTEM_PROMPT, DroppedField, FieldProposal, RequirementProposal,
    SelectionTextError, propose_requirement, read_requirement_rules,
)

__all__ = [
    "FEATURE", "FIELD_HELP", "LABEL", "MAX_TEXT", "SYSTEM_PROMPT", "DroppedField", "FieldProposal",
    "RequirementProposal", "SelectionTextError", "propose_requirement", "read_requirement_rules",
]
