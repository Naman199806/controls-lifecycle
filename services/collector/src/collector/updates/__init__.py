"""A collector nobody has to visit (brief 302): signed updates with rollback, and config pulled from Racklore.

Two processes, both outbound-only:
  * ``RemoteAgent`` (agent.py) runs with the collector service (least-privilege account): it checks in, applies the
    cloud config, uploads diagnostics, writes the health marker and leaves a signed release offer on disk.
  * ``run_apply`` (installer.py) runs from a scheduled task as an administrator: it verifies the offer's signature and
    hash, installs to a side folder, re-points the Windows service and rolls back if the new version is not healthy
    within 5 minutes. It never runs inside one of the site's blocked windows.

Nothing here connects to a PLC or listens on a port, and no cloud setting can enable a write.
"""
from importlib import import_module
from typing import TYPE_CHECKING, Any

# Loaded on first use (brief 331): collector-updater.exe needs ``windows`` but must not pull in the live-source stack
# that ``remote_config`` reaches through ``collector.mapping``.
_PUBLIC = {"RemoteAgent": "agent", "HEALTH_TIMEOUT_S": "installer", "ApplyResult": "installer",
           "run_apply": "installer", "Release": "manifest", "ReleaseError": "manifest", "verify_release": "manifest",
           "apply_config": "remote_config", "apply_settings": "remote_config", "load_settings": "remote_config",
           "validate_document": "remote_config", "blocked_now": "windows"}

if TYPE_CHECKING:  # pragma: no cover - also how PyInstaller's analysis sees them
    from collector.updates.agent import RemoteAgent
    from collector.updates.installer import HEALTH_TIMEOUT_S, ApplyResult, run_apply
    from collector.updates.manifest import Release, ReleaseError, verify_release
    from collector.updates.remote_config import apply_config, apply_settings, load_settings, validate_document
    from collector.updates.windows import blocked_now


def __getattr__(name: str) -> Any:
    if name not in _PUBLIC:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getattr(import_module(f"{__name__}.{_PUBLIC[name]}"), name)


__all__ = list(_PUBLIC)
