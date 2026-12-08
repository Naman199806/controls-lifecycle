"""AI fills CAD template parameters only (brief 83). Geometry is code (cad package); DFM rules decide."""
from ai.features.cad_params.suggest import (
    FEATURE, SYSTEM_PROMPT, AiStatus, DroppedValue, ParamBrief, ParamSuggestion, ProposedValue, TemplateBrief,
    suggest_parameters,
)

__all__ = ["FEATURE", "SYSTEM_PROMPT", "AiStatus", "DroppedValue", "ParamBrief", "ParamSuggestion", "ProposedValue",
           "TemplateBrief", "suggest_parameters"]
