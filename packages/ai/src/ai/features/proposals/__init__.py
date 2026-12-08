"""Improvement and automation proposals (brief 78): for each top loss the model proposes short-term and
long-term options with cited evidence; fixed rules drop uncited, money-stating or unsafe options.
The money (cost, payback, 3-year net) is computed by ``rules.payback``, never by the model.
"""
from ai.features.proposals.propose import (
    FEATURE, MAX_LOSSES, MAX_OPTIONS, SYSTEM_PROMPT, AiStatus, DroppedOption, LossContext, LossFacts, LossProposals,
    MachineFacts, OptionDraft, Source, SourceKind, propose, propose_for_loss,
)

__all__ = ["FEATURE", "MAX_LOSSES", "MAX_OPTIONS", "SYSTEM_PROMPT", "AiStatus", "DroppedOption", "LossContext",
           "LossFacts", "LossProposals", "MachineFacts", "OptionDraft", "Source", "SourceKind", "propose",
           "propose_for_loss"]
