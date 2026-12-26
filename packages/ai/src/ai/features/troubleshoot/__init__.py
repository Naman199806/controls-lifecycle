"""Troubleshooting v1 (brief 73): fault-code library extraction and the "ask about this machine" assistant.

AI proposes and cites; fixed rules screen questions, drop uncited or unsafe items, build the parts panel
and the safety block. Nothing here says a part is compatible or writes to a plant system.
"""
from ai.features.troubleshoot.agent import (
    FEATURE, NOT_COVERED, SYSTEM_PROMPT, Item, LastTime, PartLine, TroubleshootAnswer, answer_dict, troubleshoot,
)
from ai.features.troubleshoot.extract import (
    FEATURE as EXTRACT_FEATURE, DroppedFault, FaultCodeProposal, FaultCodesResult, propose_fault_codes,
)
from ai.features.troubleshoot.safety import SafetyLine, screen_question
from ai.features.troubleshoot.search import (
    WORDS_VERSION, Found, attach as attach_found, attach_might_be, decode_pages, encode_pages,
)
from ai.features.troubleshoot.tools import (
    TOOL_SPECS, Citation, FaultCodeEntry, LineSource, MachineContext, ManualPage, PartInfo, RoutineInfo, WorkOrderInfo,
    execute_tool,
)

__all__ = [
    "EXTRACT_FEATURE", "FEATURE", "NOT_COVERED", "SYSTEM_PROMPT", "TOOL_SPECS", "Citation", "DroppedFault",
    "FaultCodeEntry", "FaultCodeProposal", "LineSource", "FaultCodesResult", "Item", "LastTime", "MachineContext", "ManualPage",
    "PartInfo", "PartLine", "RoutineInfo", "SafetyLine", "TroubleshootAnswer", "WorkOrderInfo", "answer_dict",
    "Found", "attach_found", "WORDS_VERSION", "attach_might_be", "decode_pages", "encode_pages", "execute_tool", "propose_fault_codes", "screen_question", "troubleshoot",
]
