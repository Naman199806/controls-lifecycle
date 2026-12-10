"""Table mapping (brief 145): propose a field, with its reason, for the columns of a plant table that no fixed
rule could place. A person confirms every column; rules.table_mapping decides how rows are read.

AI proposes and explains; it never decides what is imported and never says a part is compatible or safe.
"""
from ai.features.table_mapping.propose import (
    AI_LABEL, FEATURE, MAX_COLUMNS, SYSTEM_PROMPT, AiColumn, AiStatus, ColumnIn, DroppedProposal, FieldChoice,
    TableMappingProposal, propose_columns,
)

__all__ = ["AI_LABEL", "FEATURE", "MAX_COLUMNS", "SYSTEM_PROMPT", "AiColumn", "AiStatus", "ColumnIn", "DroppedProposal",
           "FieldChoice", "TableMappingProposal", "propose_columns"]
