"""Load the collector's own test fixtures (broker, Sparkplug payload builders) from the repository checkout.

The in-process amqtt broker and the Sparkplug B builders live in services/collector/tests/mqtt/mqtt_fixtures.py and are
reused as they are. This needs the repository (an editable install), which is also what the e2e suite needs.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


def repo_root() -> Path:
    for p in Path(__file__).resolve().parents:
        if (p / "services" / "collector" / "tests").is_dir():
            return p
    raise RuntimeError("plantsim needs the repository checkout (services/collector/tests/mqtt/mqtt_fixtures.py)")


def mqtt_fixtures():
    name = "plantsim_mqtt_fixtures"
    if name in sys.modules:
        return sys.modules[name]
    path = repo_root() / "services" / "collector" / "tests" / "mqtt" / "mqtt_fixtures.py"
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def api_test_dir() -> Path:
    return repo_root() / "services" / "api" / "tests"
