"""Chat answers for Teams and Slack (brief 117): understand "F214 on robot 4", then a short cited reply built
from the troubleshoot answer. AI proposes and cites; it never says a part is compatible or safe to install."""
from ai.features.chat_answer.agent import (
    FEATURE, SYSTEM_PROMPT, Ask, ChatReply, Cite, Line, MachineOption, compose_reply, find_fault_code, pick_machine,
    reply_markdown, strip_mentions, understand, unsafe,
)

__all__ = ["Ask", "ChatReply", "Cite", "FEATURE", "Line", "MachineOption", "SYSTEM_PROMPT", "compose_reply",
           "find_fault_code", "pick_machine", "reply_markdown", "strip_mentions", "understand", "unsafe"]
