"""POST /copilot/ask (AI explains; never decides compatibility)."""
from __future__ import annotations

from ai.core.llm import LLMClient, Message
from ai.features.copilot import PlantContext
from ai.features.copilot import answer as copilot_answer
from fastapi import APIRouter, Depends
from parser import match_installed_base

from ..deps import require, get_llm_dep
from ..schemas import CopilotRequest, CopilotResponse

router = APIRouter(dependencies=[Depends(require("ai:use"))])


@router.post("/copilot/ask", response_model=CopilotResponse)
def copilot_ask(body: CopilotRequest, llm: LLMClient = Depends(get_llm_dep)) -> CopilotResponse:
    devices = [d.to_device() for d in body.devices]
    items = [i.to_item() for i in body.items]
    ctx = PlantContext(devices=devices, items=items, matches=match_installed_base(devices, items))
    history = [Message(role=h.role, text=h.text) for h in body.history]
    ans = copilot_answer(llm, body.question, ctx, history=history)
    return CopilotResponse(
        text=ans.text,
        citations=[str(c) for c in ans.citations],
        tool_calls_made=[t.name for t in ans.tool_calls_made],
    )
