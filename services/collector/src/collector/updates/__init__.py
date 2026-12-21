"""A collector nobody has to visit (brief 302): signed updates with rollback, and config pulled from Racklore.

Two processes, both outbound-only:
  * ``RemoteAgent`` (agent.py) runs with the collector service (least-privilege account): it checks in, applies the
    cloud config, uploads diagnostics, writes the health marker and leaves a signed release offer on disk.
  * ``run_apply`` (installer.py) runs from a scheduled task as an administrator: it verifies the offer's signature and
    hash, installs to a side folder, re-points the Windows service and rolls back if the new version is not healthy
    within 5 minutes. It never runs inside one of the site's blocked windows.

Nothing here connects to a PLC or listens on a port, and no cloud setting can enable a write.
"""
from collector.updates.agent import RemoteAgent
from collector.updates.installer import HEALTH_TIMEOUT_S, ApplyResult, run_apply
from collector.updates.manifest import Release, ReleaseError, verify_release
from collector.updates.remote_config import apply_config, apply_settings, load_settings, validate_document
from collector.updates.windows import blocked_now

__all__ = ["HEALTH_TIMEOUT_S", "ApplyResult", "Release", "ReleaseError", "RemoteAgent", "apply_config",
           "apply_settings", "blocked_now", "load_settings", "run_apply", "validate_document", "verify_release"]
