"""Provider selection and .env loading. Lead-owned.

`.env` values OVERRIDE existing environment variables on purpose: a machine may already have a
global OPENAI_API_KEY used by other tools, and this project must use its own key from `.env`.
Only this process is affected; nothing is written to the system environment.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from ai.core.llm import LLMClient
from ai.core.switch import ensure_on, guard
from parser import AppError


class ProviderConfigError(AppError, RuntimeError):
    code = "AI_PROVIDER_NOT_CONFIGURED"


def _find_env_file(start: Optional[Path] = None) -> Optional[Path]:
    here = (start or Path.cwd()).resolve()
    for folder in [here, *here.parents]:
        candidate = folder / ".env"
        if candidate.is_file():
            return candidate
        if (folder / ".git").exists():
            break
    return None


def load_env(path: Optional[Path] = None) -> list[str]:
    """Load KEY=VALUE lines from .env into os.environ (overriding). Returns the keys set, never values."""
    env_file = path or _find_env_file()
    if env_file is None:
        return []
    loaded: list[str] = []
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().removeprefix("export ").strip()
        value = value.strip().strip('"').strip("'")
        if key and value:
            os.environ[key] = value
            loaded.append(key)
    return loaded


def get_llm(provider: Optional[str] = None) -> LLMClient:
    """Return the configured LLM client. Provider from argument or AI_PROVIDER (default openai).

    Raises ``AiOffError`` for a company that switched AI off (``ai.core.switch``), before a client is built."""
    ensure_on()
    return guard(_build(provider))


def _build(provider: Optional[str]) -> LLMClient:
    load_env()
    name = (provider or os.environ.get("AI_PROVIDER") or "openai").strip().lower()
    if name == "openai":
        from ai.providers.openai_client import OpenAIClient

        return OpenAIClient()
    if name == "anthropic":
        try:
            from ai.providers.anthropic_client import AnthropicClient  # type: ignore[import-not-found]
        except ImportError as exc:
            raise ProviderConfigError("Anthropic client is not built yet (brief 07).") from exc
        return AnthropicClient()
    if name == "fake":
        return _load_test_llm()
    raise ProviderConfigError(f"Unknown AI_PROVIDER {name!r}; use 'openai' or 'anthropic'.")


_FAKE_ENVS = ("dev", "test")


def _load_test_llm() -> LLMClient:
    """AI_PROVIDER=fake: canned, network-free client for load tests (brief 45). Never in prod/staging."""
    env = (os.environ.get("APP_ENV") or "prod").strip().lower()
    if env not in _FAKE_ENVS:
        raise ProviderConfigError(f"AI_PROVIDER=fake is for load tests only (APP_ENV={env!r}).")
    return _CannedLLM()


class _CannedLLM:
    """Stateless: one tool round-trip, then a fixed answer. Exercises the copilot loop, costs nothing."""

    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        from ai.core.llm import LLMResponse, ToolCall, Usage

        usage = Usage(input_tokens=200, output_tokens=40)
        if messages and messages[-1].tool_results:
            return LLMResponse(text="Load-test answer: see the devices listed by the tool.",
                               usage=usage, model="fake")
        call = ToolCall(id="fake-1", name="devices_without_spares", input={})
        return LLMResponse(tool_calls=[call], stop_reason="tool_use", usage=usage, model="fake")
