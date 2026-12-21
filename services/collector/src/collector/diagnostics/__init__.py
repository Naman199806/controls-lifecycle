"""The diagnostics bundle (brief 302): what someone would look at on the plant PC, with secrets and IPs removed."""
from collector.diagnostics.bundle import LogTail, collect
from collector.diagnostics.redact import redact, redact_text

__all__ = ["LogTail", "collect", "redact", "redact_text"]
