import os

import pytest

from ai.core.config import ProviderConfigError, get_llm, load_env


def test_env_file_overrides_global(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "global-key")
    env = tmp_path / ".env"
    env.write_text("# comment\nOPENAI_API_KEY=project-key\nOPENAI_MODEL='m-1'\nEMPTY=\n")
    keys = load_env(env)
    assert keys == ["OPENAI_API_KEY", "OPENAI_MODEL"]
    assert os.environ["OPENAI_API_KEY"] == "project-key"
    assert os.environ["OPENAI_MODEL"] == "m-1"


def test_unknown_provider(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".git").mkdir()
    with pytest.raises(ProviderConfigError):
        get_llm("nope")


def test_anthropic_provider_resolves(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".git").mkdir()
    from ai.providers.anthropic_client import AnthropicClient

    assert isinstance(get_llm("anthropic"), AnthropicClient)
