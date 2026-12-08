"""Ask the line (brief 87): one assistant across a line's KPIs, stops, process flags, faults, work orders,
spares, improvement proposals and robot alarms.

Tools, not free chat: the model calls read-only tools over a snapshot of the line (``LineContext``) and
answers with a short summary and evidence lines that cite tool results. Fixed rules screen the question,
drop uncited, unsafe or made-up-number lines, report which import would answer a question with no data, and
derive the "turn into a proposal" / "open troubleshoot" actions. AI never says a part is compatible.
"""
from ai.features.line_assistant.agent import (
    FEATURE, LABEL, SYSTEM_PROMPT, Action, Evidence, LineAnswer, Missing, NumberRef, answer_dict, ask,
)
from ai.features.line_assistant.context import (
    Citation, DowntimeEvent, LineContext, MachineRef, MachineTools, ProcessFlag, ProcessParam, ProductionRun,
    Proposal, RobotAlarm, SparePart, WorkOrder,
)
from ai.features.line_assistant.guard import REFUSALS, Screen, screen_question
from ai.features.line_assistant.suggest import Suggestion, suggestions
from ai.features.line_assistant.tools import MISSING, TOOL_SPECS, ToolInputError, execute_tool

__all__ = [
    "FEATURE", "LABEL", "MISSING", "REFUSALS", "SYSTEM_PROMPT", "TOOL_SPECS", "Action", "Citation", "DowntimeEvent",
    "Evidence", "LineAnswer", "LineContext", "MachineRef", "MachineTools", "Missing", "NumberRef", "ProcessFlag",
    "ProcessParam", "ProductionRun", "Proposal", "RobotAlarm", "Screen", "SparePart", "Suggestion", "ToolInputError", "WorkOrder",
    "answer_dict", "ask", "execute_tool", "screen_question", "suggestions",
]
