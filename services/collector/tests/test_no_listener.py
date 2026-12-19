"""Brief 276: the collector never listens on a port (the claim in docs/security/data-flow.md and the IT self-check).

A static scan of the collector source: nothing may bind, listen, accept or start a server. It reads files; it
does not rely on the collector running."""
import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "collector"
BANNED_CALLS = {"listen", "bind", "accept", "serve_forever", "start_server", "create_server", "HTTPServer",
                "ThreadingHTTPServer", "TCPServer", "ThreadingTCPServer", "UDPServer", "run_app", "uvicorn"}
BANNED_IMPORTS = {"http.server", "socketserver", "uvicorn", "fastapi", "flask", "aiohttp.web", "xmlrpc.server"}


def test_collector_source_has_no_listening_socket():
    found = []
    files = list(SRC.rglob("*.py"))
    assert len(files) > 10
    for f in files:
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for n in ast.walk(tree):
            if isinstance(n, ast.Call):
                fn = n.func
                name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
                if name in BANNED_CALLS:
                    found.append(f"{f.name}:{n.lineno} calls {name}")
            mods = [a.name for a in n.names] if isinstance(n, ast.Import) else \
                [n.module or ""] if isinstance(n, ast.ImportFrom) else []
            found += [f"{f.name}:{n.lineno} imports {m}" for m in mods if m in BANNED_IMPORTS]
    assert not found, found
