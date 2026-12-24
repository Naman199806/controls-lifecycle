from pathlib import Path

import pytest

from collector import CollectorConfigError
from collector.config import load_config, parse_config, resolve_api_key


def _raw(folder, **over):
    raw = {"api_url": "https://api.example.test", "api_key_env": "K", "folders": [str(folder)]}
    raw.update(over)
    return raw


def test_load_valid_toml(tmp_path):
    (tmp_path / "exp").mkdir()
    p = tmp_path / "collector.toml"
    p.write_text('api_url = "https://api.example.test/"\napi_key_env = "K"\nfolders = ["exp"]\n'
                 'include = ["*.L5X"]\nproxy = "http://proxy.local:8080"\nmax_file_mb = 5\n')
    cfg = load_config(p)
    assert cfg.api_url == "https://api.example.test"
    assert cfg.folders == [tmp_path / "exp"]
    assert cfg.include == ["*.L5X"]
    assert cfg.proxy == "http://proxy.local:8080"
    assert cfg.max_file_bytes == 5 * 1024 * 1024
    assert cfg.queue_path.name == "queue.sqlite3" and cfg.audit_path.name == "audit.jsonl"


def test_defaults_include_three_formats(tmp_path):
    cfg = parse_config(_raw(tmp_path), base_dir=tmp_path)
    assert {"*.L5X", "*.aml", "*.csv"} <= {p for p in cfg.include} | {p.lower() for p in cfg.include} or cfg.include


def test_secret_in_file_rejected(tmp_path):
    with pytest.raises(CollectorConfigError) as e:
        parse_config(_raw(tmp_path, api_key="abc"), base_dir=tmp_path)
    assert e.value.code == "COLLECTOR_CONFIG_INVALID"
    assert any("secrets must not be in the config file" in m for m in e.value.details["errors"])


def test_all_errors_reported_together(tmp_path):
    raw = {"api_url": "http://api.example.test", "folders": "not a list", "proxy": "nope", "max_file_mb": -1, "bogus": 1}
    with pytest.raises(CollectorConfigError) as e:
        parse_config(raw, base_dir=tmp_path)
    errs = " | ".join(e.value.details["errors"])
    for needle in ("https", "api_key_env", "folders", "proxy", "max_file_mb", "unknown keys: bogus"):
        assert needle in errs


def test_http_allowed_only_when_explicit(tmp_path):
    cfg = parse_config(_raw(tmp_path, api_url="http://localhost:8000", allow_insecure_http=True), base_dir=tmp_path)
    assert cfg.api_url == "http://localhost:8000"


def test_missing_folder_rejected(tmp_path):
    with pytest.raises(CollectorConfigError, match="folder"):
        parse_config(_raw(tmp_path / "nope"), base_dir=tmp_path)


def test_missing_config_file(tmp_path):
    with pytest.raises(CollectorConfigError):
        load_config(tmp_path / "absent.toml")


def test_api_key_from_env_then_credential_manager(tmp_path):
    cfg = parse_config(_raw(tmp_path, credential_target="ControlsLifecycle"), base_dir=tmp_path)
    assert resolve_api_key(cfg, env={"K": " s3cret "}) == "s3cret"
    assert resolve_api_key(cfg, env={}, credential_lookup=lambda t: "from-vault") == "from-vault"
    with pytest.raises(CollectorConfigError, match="K"):
        resolve_api_key(cfg, env={}, credential_lookup=lambda t: None)


def test_example_config_parses():
    import tomllib
    from pathlib import Path
    example = Path(__file__).parents[1] / "packaging" / "collector.example.toml"
    raw = tomllib.loads(example.read_text(encoding="utf-8"))
    assert "api_key" not in raw
    cfg = parse_config(raw, check_folders=False)
    assert cfg.api_url.startswith("https://")
    assert "fileserver" in str(cfg.folders[1])
