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


def test_fake_provider_for_load_tests(monkeypatch, tmp_path):
    """AI_PROVIDER=fake: a stateless canned client so load tests never touch the network."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".git").mkdir()
    monkeypatch.setenv("APP_ENV", "test")
    from ai.core.llm import Message, ToolResult

    llm = get_llm("fake")
    first = llm.complete([Message("user", "which devices lack spares?")])
    assert [c.name for c in first.tool_calls] == ["devices_without_spares"]
    done = llm.complete([Message("user", "q"), Message("assistant", ""),
                         Message("user", tool_results=[ToolResult(first.tool_calls[0].id, "{}")])])
    assert done.tool_calls == [] and done.text
    # stateless: it never runs out, unlike the scripted FakeLLM
    assert llm.complete([Message("user", "again")]).tool_calls


@pytest.mark.parametrize("env", ["prod", "staging", None])
def test_fake_provider_refused_outside_dev_and_test(monkeypatch, tmp_path, env):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".git").mkdir()
    if env is None:
        monkeypatch.delenv("APP_ENV", raising=False)
    else:
        monkeypatch.setenv("APP_ENV", env)
    with pytest.raises(ProviderConfigError):
        get_llm("fake")
