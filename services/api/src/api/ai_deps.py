"""FastAPI dependency that supplies the LLM client (overridable in tests)."""

from __future__ import annotations

from ai.core.config import get_llm
from ai.core.llm import LLMClient
from fastapi import HTTPException


def get_llm_dep() -> LLMClient:
    try:
        return get_llm()
    except Exception:
        raise HTTPException(503, "AI provider not configured")
