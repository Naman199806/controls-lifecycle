"""``collector connection list | set | password | remove``: the plant PC's side of a live connection (brief 334).

The web creates the connection (kind and name). Its address is typed here, and its password goes into this PC's key
store. Neither is ever sent to the cloud. The running service picks changes up by itself within a minute.
"""
from __future__ import annotations

import argparse
import json
from collections.abc import Callable
from typing import Any, Optional

import httpx

from collector.errors import CollectorConfigError
from collector.live.cloud import list_connections
from collector.live.settings import OPTIONS, ConnectionStore, connection_id, secret_needed

PROMPTS = {
    "opcua": ("endpoint", "username", "security", "certificate", "private_key"),
    "mqtt": ("host", "port", "username", "ca_file", "topics"),
    "sql": ("dialect", "allow_list", "query", "sqlite_path"),
    "mes_sql": ("dialect", "allow_list", "query", "sqlite_path"),
    "pi": ("base_url", "username", "data_server"),
    "canary": ("base_url",),
    "mes_rest": ("base_url", "path", "profile", "username"),
    "plc": ("protocol", "host", "tags"),
}
HINTS = {"endpoint": "for example opc.tcp://10.0.0.5:4840", "username": "read-only user; Enter for none",
         "protocol": "rockwell, siemens, modbus or mitsubishi", "tags": "addresses to read, comma separated",
         "dialect": "mssql, postgres, mysql or sqlite", "query": "the query's name in the allow-list"}
NUMBERS = {"port", "listen_seconds", "poll_seconds", "browse_depth", "slot", "rack", "unit_id", "network", "station",
           "tls", "verify", "max_requests_per_s", "max_tags_per_packet", "max_connections", "timeout_s", *OPTIONS}
LISTS = {"topics", "tags"}
SECRET_WORDS = {"password", "token", "secret", "dsn", "api_key"}
SECRET_LABEL = {"password": "Password", "token": "Access token", "dsn": "Database connection string"}


def add_parser(sub: Any) -> None:
    p = sub.add_parser("connection", help="set up live connections made in the web app (address and password)")
    actions = p.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help="the connections made on the web, and what each waits for").add_argument(
        "--config", "-c")
    for name, help_ in (("set", "type a connection's address and password"), ("password", "replace its password"),
                        ("remove", "forget it on this PC")):
        a = actions.add_parser(name, help=help_)
        a.add_argument("id", help="the connection id shown in the web wizard")
        a.add_argument("--config", "-c")
        if name != "remove":
            a.add_argument("--secret-stdin", action="store_true", help="read the password from stdin")
        if name == "set":
            a.add_argument("--kind", choices=sorted(PROMPTS), help="only needed with no internet")
            a.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", dest="values")


def _value(key: str, text: str) -> Any:
    if key in LISTS:
        return json.loads(text) if text.startswith("[") else [t.strip() for t in text.split(",") if t.strip()]
    if key in NUMBERS:
        try:
            return json.loads(text)
        except ValueError as e:
            raise CollectorConfigError(f"{key} must be a number, true or false") from e
    return text


def _pairs(values: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for item in values:
        key, eq, text = item.partition("=")
        if key.lower() in SECRET_WORDS:
            raise CollectorConfigError("never put a password on the command line: you are asked for it "
                                       "(or use --secret-stdin)")
        if not eq or not key:
            raise CollectorConfigError(f"--set takes KEY=VALUE, got {item!r}")
        out[key] = _value(key, text)
    return out


def connection_command(args: argparse.Namespace, store: ConnectionStore, *, http: Callable[[], httpx.Client],
                       ask: Callable[[str], str] = input, ask_secret: Callable[[str], str],
                       emit: Callable[[str], None] = print) -> int:
    def cloud() -> Optional[dict[str, dict[str, Any]]]:
        client = http()
        try:
            return {str(i["id"]): i for i in list_connections(client)}
        except (httpx.HTTPError, ValueError):
            return None
        finally:
            client.close()

    try:
        if args.action == "list":
            known = cloud()
            if known is None:
                emit("Cannot reach the API: showing what is set up on this PC only. `collector doctor` says what to fix.")
            for cid in sorted(set(known or {}) | set(store.ids())):
                item = (known or {}).get(cid)
                local = store.load(cid)
                if local is None:
                    state = "not set up on this PC"
                elif local.missing_secret(store):
                    state = f"waiting for its {local.missing_secret(store)}"
                else:
                    state = "set up" if known is None or item else "set up here, no longer on the web"
                name = f"{item.get('line_name')} / {item.get('endpoint_label')} ({item.get('kind')})" if item else ""
                emit(f"{cid}  {state:32}  {name}")
            if not (known or store.ids()):
                emit("No connections. Make one on the web: Settings > Integrations > Live connections.")
            return 0

        cid = connection_id(args.id)
        if args.action == "remove":
            store.remove(cid)
            emit(f"Removed {cid} from this PC. Values already read stay queued until it is set up again.")
            return 0

        def read_secret(name: str) -> str:
            return ask_secret(f"{SECRET_LABEL[name]} (input hidden): ").rstrip("\r\n")

        if args.action == "password":
            local = store.load(cid)
            if local is None:
                raise CollectorConfigError("set the connection up first: collector connection set <id>")
            name = local.secret_name
            if name == "none":
                raise CollectorConfigError("this connection takes no password as set up (run `connection set` again "
                                           "with its user name)")
            value = read_secret(name)
            store.set_secret(cid, value)
            emit("Saved, encrypted, on this PC only.")
            return 0

        known = cloud()
        if known is not None and cid not in known:
            raise CollectorConfigError("the web has no connection with this id (see `collector connection list`)")
        kind = args.kind or (known or {}).get(cid, {}).get("kind")
        if not kind:
            raise CollectorConfigError("cannot reach the API: name the source with --kind")
        given = _pairs(args.values)
        if not args.values:
            for key in PROMPTS[kind]:
                if key == "sqlite_path" and given.get("dialect") != "sqlite":
                    continue
                hint = f" ({HINTS[key]})" if key in HINTS else ""
                text = ask(f"{key}{hint}: ").strip().strip('"')
                if text:
                    given[key] = _value(key, text)
        options = {k: given.pop(k) for k in list(given) if k in OPTIONS}
        secret_name = secret_needed(kind, given)
        value = ""
        if secret_name != "none" or args.secret_stdin:
            value = read_secret(secret_name if secret_name != "none" else "token")
        elif kind == "mes_rest" and not args.values:
            value = read_secret("token")                       # optional: Enter when the source is open
        if value and secret_name == "none" and kind != "mes_rest":
            raise CollectorConfigError(f"this {kind} source takes no password as set up (is the username missing?)")
        declared = "token" if value and secret_name == "none" else None
        store.save(cid, kind, given, secret_name=declared, options=options)
        if value:
            store.set_secret(cid, value)
        emit(f"Saved {cid} on this PC. The service picks it up within a minute.")
        if store.load(cid).missing_secret(store):
            emit(f"It is still waiting for its password: collector connection password {cid}")
        return 0
    except CollectorConfigError as e:
        emit(f"{e.code}: {e.message}")
        return 2
    except PermissionError:
        emit("Access denied: run this in PowerShell as administrator.")
        return 2
