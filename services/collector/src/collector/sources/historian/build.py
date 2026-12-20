"""Build a history reader from a connection's `[source]` table. Secrets are read from this host's environment by NAME only
(`password_env`, `token_env`); a literal secret in the file is refused, and unknown keys are refused, so a typo cannot
silently turn something on. There is no key that writes.

    [source]
    kind = "pi"            # pi | canary | influx | ignition | ignition_sql
    base_url = "https://pi.plant.local/piwebapi"
    username = "racklore-readonly"
    password_env = "PI_PASSWORD"
"""
from __future__ import annotations

import os
from typing import Any, Mapping, Optional

from collector.errors import CollectorConfigError
from collector.sources.historian.canary import CanaryHistory
from collector.sources.historian.ignition import IgnitionGatewayHistory
from collector.sources.historian.influx import InfluxHistory, InfluxReadOnlyHttp
from collector.sources.historian.pi import PiHistory
from collector.sources.historian.reader import HistoryReader
from collector.sources.http import ReadOnlyHttp

KINDS = ("pi", "canary", "influx", "ignition")
KEYS: dict[str, set[str]] = {
    "pi": {"kind", "base_url", "username", "password_env", "data_server", "name_filter", "verify"},
    "canary": {"kind", "base_url", "token_env", "path", "verify"},
    "influx": {"kind", "base_url", "org", "bucket", "token_env", "verify", "discover_days"},
    "ignition": {"kind", "base_url", "project", "path", "username", "password_env", "token_env", "verify"},
}
SECRET_KEYS = {"password", "token", "api_key", "apikey", "secret"}


def _secret(env: Mapping[str, str], name: Optional[str]) -> Optional[str]:
    if not name:
        return None
    if name not in env:
        raise CollectorConfigError(f"environment variable {name} is not set on this host")
    return env[name]


def build_history(source: Mapping[str, Any], env: Optional[Mapping[str, str]] = None) -> HistoryReader:
    env = os.environ if env is None else env
    kind = str(source.get("kind", ""))
    if kind not in KEYS:
        raise CollectorConfigError(f"historian kind must be one of {', '.join(KINDS)}")
    inline = sorted(k for k in source if k.lower() in SECRET_KEYS)
    if inline:
        raise CollectorConfigError(f"secrets never go in the file: use password_env / token_env instead of {', '.join(inline)}")
    unknown = sorted(set(source) - KEYS[kind])
    if unknown:
        raise CollectorConfigError(f"unknown keys in [source]: {', '.join(unknown)}")
    if not source.get("base_url"):
        raise CollectorConfigError("[source] needs base_url")
    base, verify = str(source["base_url"]), source.get("verify", True)
    pw, token = _secret(env, source.get("password_env")), _secret(env, source.get("token_env"))
    auth = (str(source["username"]), pw or "") if source.get("username") else None
    if kind == "pi":
        return PiHistory(ReadOnlyHttp(base, auth=auth, verify=verify), data_server=source.get("data_server"),
                         name_filter=str(source.get("name_filter", "*")))
    if kind == "canary":
        return CanaryHistory(ReadOnlyHttp(base, verify=verify), api_token=token, path=str(source.get("path", "")))
    if kind == "influx":
        if not source.get("org") or not source.get("bucket"):
            raise CollectorConfigError("an influx [source] needs org and bucket")
        return InfluxHistory(InfluxReadOnlyHttp(base, org=str(source["org"]), token=token, verify=verify),
                             bucket=str(source["bucket"]), discover_days=int(source.get("discover_days", 30)))
    if not source.get("project"):
        raise CollectorConfigError("an ignition [source] needs project (the WebDev project name)")
    headers = {"Authorization": f"Bearer {token}"} if token else None
    return IgnitionGatewayHistory(ReadOnlyHttp(base, headers=headers, auth=auth, verify=verify),
                                  project=str(source["project"]), path=str(source.get("path", "")))


__all__ = ["KEYS", "KINDS", "build_history"]
