"""Export everything a company has stored (brief 303).

:func:`write_export` writes one zip: ``tables/<name>.csv`` for every tenant table (read from the schema, so a new table
is included without editing anything), ``readings/<name>.parquet`` for the reading tables, ``tables/<name>.json`` for
the rest, ``files/`` with every stored file and photo, and ``manifest.json`` with row counts and a SHA-256 per entry.
No row or size cap; rows and files are streamed, so memory does not grow with the company.

The document store is passed in (this package does not import ``jobqueue``). :func:`list_files`, :func:`read_file`,
:func:`put_path` and :func:`delete_file` work with its local folder and S3 forms and refuse anything else: a store that
cannot be listed would mean a silently incomplete export or delete.

Credential hashes and secret references are left out. Nothing here touches a plant system. No AI.
"""
from __future__ import annotations

import csv
import hashlib
import hmac
import json
import shutil
import tempfile
import zipfile
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

from sqlalchemy import text

from .errors import StoreError
from .session import ServiceSession

#: Job bookkeeping names its tenant column ``tenant``; every other tenant table uses ``tenant_id``.
JOB_TABLES: dict[str, str] = {"job_status": "tenant", "job_idempotency": "tenant"}
READING_TABLES = ("process_sample", "tag_reading", "ts_hour", "ts_minute")
SECRET_COLUMNS = frozenset({"hash", "token_hash", "code_hash", "secret_ref", "secret", "link_nonce", "p256dh", "auth",
                            "search_tsv", "embedding"})
CHUNK = 1024 * 1024
BATCH = 5000
DEV_LINK_SECRET = "dev-export-link-secret"          # APP_ENV dev/test only

_README = """Company export
==============
Organization: {tenant}
Exported: {at} (UTC)

tables/<name>.csv         every row your company owns, one file per table (cells that a spreadsheet would run as a
                          formula start with ')
tables/<name>.json        the same rows as JSON (not for the reading tables)
readings/<name>.parquet   tag readings and their per-minute and per-hour figures, as Parquet
files/                    every uploaded file and photo
manifest.json             row counts, and the size and SHA-256 of every file in this zip

Left out on purpose: credential hashes and secret references (manifest.json lists the columns).
This is a copy; the records stay in the system until the company is deleted.
"""


# ==== which tables are a company's =====================================================================

def tenant_tables(conn: Any) -> dict[str, str]:
    """{table: tenant column} for every table that holds company rows. Partitions are reached through their parent."""
    names = [r[0] for r in conn.execute(text("""
        select c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace
         where n.nspname = 'public' and c.relkind in ('r', 'p') and not c.relispartition
           and exists (select 1 from pg_attribute a where a.attrelid = c.oid and a.attname = 'tenant_id'
                         and not a.attisdropped)
         order by 1"""))]
    return {**{n: "tenant_id" for n in names}, **JOB_TABLES}


# ==== the document store ===============================================================================

def _local_root(docs: Any, tenant_id: str) -> Path | None:
    root = getattr(docs, "root", None)
    return (Path(root) / str(UUID(str(tenant_id)))) if root is not None else None


def _s3(docs: Any) -> tuple[Any, str]:
    bucket = getattr(getattr(docs, "config", None), "bucket", None)
    if not bucket:
        raise StoreError("this document store cannot be listed", details={"store": type(docs).__name__})
    return docs.client, bucket


def list_files(docs: Any, tenant_id: str) -> list[str]:
    """Every object under the company's prefix, as document refs."""
    tid = str(UUID(str(tenant_id)))
    root = _local_root(docs, tid)
    if root is not None:
        return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    client, bucket = _s3(docs)
    prefix, out, token = f"{tid}/", [], None
    while True:
        page = client.list_objects_v2(Bucket=bucket, Prefix=prefix, **({"ContinuationToken": token} if token else {}))
        out += [o["Key"][len(prefix):] for o in page.get("Contents", [])]
        token = page.get("NextContinuationToken")
        if not token:
            return sorted(out)


def read_file(docs: Any, tenant_id: str, ref: str) -> Iterator[bytes]:
    """The object in chunks (no size limit: an export zip is larger than an upload may be)."""
    tid = str(UUID(str(tenant_id)))
    root = _local_root(docs, tid)
    if root is not None:
        path = (root / ref).resolve()
        if root.resolve() not in path.parents:
            raise StoreError("file ref outside the company's storage")
        with open(path, "rb") as f:
            while chunk := f.read(CHUNK):
                yield chunk
        return
    client, bucket = _s3(docs)
    body = client.get_object(Bucket=bucket, Key=f"{tid}/{ref}")["Body"]
    while chunk := body.read(CHUNK):
        yield chunk


def put_path(docs: Any, tenant_id: str, ref: str, source: Path) -> None:
    """Store a file from disk without loading it into memory."""
    tid = str(UUID(str(tenant_id)))
    root = _local_root(docs, tid)
    if root is not None:
        dest = root / ref
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dest)
        return
    client, bucket = _s3(docs)
    sse = getattr(docs.config, "sse", None)
    client.upload_file(str(source), bucket, f"{tid}/{ref}",
                       ExtraArgs={"ContentType": "application/zip", **({"ServerSideEncryption": sse} if sse else {})})


def delete_file(docs: Any, tenant_id: str, ref: str) -> bool:
    """Remove one object. False when it was not there."""
    tid = str(UUID(str(tenant_id)))
    root = _local_root(docs, tid)
    if root is not None:
        path = (root / ref).resolve()
        if root.resolve() not in path.parents or not path.is_file():
            return False
        path.unlink()
        return True
    client, bucket = _s3(docs)
    key = f"{tid}/{ref}"
    found = client.list_objects_v2(Bucket=bucket, Prefix=key).get("Contents", [])
    if not any(o["Key"] == key for o in found):
        return False
    client.delete_object(Bucket=bucket, Key=key)
    return True


# ==== the signed download link =========================================================================

def link_secret(env: Mapping[str, str]) -> str | None:
    """HMAC key for export links: EXPORT_LINK_SECRET, else the Supabase JWT secret; a fixed key in dev/test."""
    s = (env.get("EXPORT_LINK_SECRET") or env.get("SUPABASE_JWT_SECRET") or "").strip()
    if s:
        return s
    return DEV_LINK_SECRET if env.get("APP_ENV", "prod") in ("dev", "test") else None


def signature(secret: str, tenant_id: str, export_id: str, expires: int) -> str:
    msg = f"export:{tenant_id}:{export_id}:{expires}".encode()
    return hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()


def sign_link(tenant_id: str, export_id: str, expires_at: datetime, secret: str) -> str:
    exp = int(expires_at.timestamp())
    q = urlencode({"t": tenant_id, "e": exp, "s": signature(secret, tenant_id, export_id, exp)})
    return f"/tenant/exports/{export_id}/download?{q}"


# ==== writing the zip ==================================================================================

def _plain(v: Any) -> Any:
    if v is None or isinstance(v, (str, bool, int, float)):
        return v
    if hasattr(v, "isoformat"):
        return v.isoformat()
    if isinstance(v, (bytes, memoryview)):
        return bytes(v).hex()
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    return str(v)


def _cell(v: Any) -> Any:
    """Formula-safe: only text a person could have typed gets the leading quote, so a reading of -5.0 stays a number."""
    if v is None:
        return ""
    if isinstance(v, str):
        return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v
    v = _plain(v)
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False, sort_keys=True)
    return v


def _columns(s: ServiceSession, table: str) -> list[tuple[str, str]]:
    return [(r[0], r[1]) for r in s.conn.execute(text("""
        select column_name, data_type from information_schema.columns
         where table_schema = 'public' and table_name = :t order by ordinal_position"""), {"t": table})]


def _batches(s: ServiceSession, table: str, column: str, tenant: str, names: list[str]) -> Iterator[list[Any]]:
    cols = ", ".join(f'"{n}"' for n in names)
    result = s.conn.execute(text(f'select {cols} from "{table}" where "{column}" = :t'), {"t": tenant},
                            execution_options={"stream_results": True, "max_row_buffer": BATCH})
    while rows := result.fetchmany(BATCH):
        yield rows


def _arrow_type(pa: Any, pg: str) -> Any:
    return {"timestamp with time zone": pa.timestamp("us", tz="UTC"), "double precision": pa.float64(),
            "bigint": pa.int64(), "integer": pa.int64(), "smallint": pa.int64(), "boolean": pa.bool_()}.get(
                pg, pa.string())


def _write_table(s: ServiceSession, table: str, column: str, tenant: str, names: list[tuple[str, str]],
                 work: Path) -> tuple[int, list[tuple[str, Path]]]:
    """One table to CSV plus JSON (or Parquet for readings). Returns (rows, [(path in zip, file)])."""
    cols = [n for n, _ in names]
    reading = table in READING_TABLES
    csv_path = work / f"{table}.csv"
    second = work / (f"{table}.parquet" if reading else f"{table}.json")
    count, writer, schema = 0, None, None
    if reading:
        import pyarrow as pa
        import pyarrow.parquet as pq

        schema = pa.schema([(n, _arrow_type(pa, t)) for n, t in names])
        writer = pq.ParquetWriter(str(second), schema)
    js = None if reading else open(second, "w", encoding="utf-8")
    try:
        with open(csv_path, "w", encoding="utf-8", newline="") as f:
            out = csv.writer(f, lineterminator="\n")
            out.writerow(cols)
            if js:
                js.write("[")
            for rows in _batches(s, table, column, tenant, cols):
                out.writerows([_cell(v) for v in r] for r in rows)
                if js:
                    for i, r in enumerate(rows):
                        js.write((",\n" if count + i else "\n")
                                 + json.dumps({n: _plain(v) for n, v in zip(cols, r)}, ensure_ascii=False))
                else:
                    data = {n: [r[i] if pa.types.is_timestamp(schema.field(n).type)
                                or not pa.types.is_string(schema.field(n).type) or r[i] is None
                                else str(r[i]) for r in rows] for i, n in enumerate(cols)}
                    writer.write_table(pa.Table.from_pydict(data, schema=schema))
                count += len(rows)
            if js:
                js.write("\n]" if count else "]")
    finally:
        if js:
            js.close()
        if writer:
            writer.close()
    zipped = f"readings/{table}.parquet" if reading else f"tables/{table}.json"
    return count, [(f"tables/{table}.csv", csv_path), (zipped, second)]


def _add(z: zipfile.ZipFile, name: str, chunks: Iterator[bytes]) -> dict[str, Any]:
    digest, size = hashlib.sha256(), 0
    with z.open(name, "w", force_zip64=True) as out:
        for c in chunks:
            digest.update(c)
            size += len(c)
            out.write(c)
    return {"sha256": digest.hexdigest(), "bytes": size}


def _from_disk(path: Path) -> Iterator[bytes]:
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            yield chunk


def _safe(name: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in name)[:120] or "file"


@dataclass(frozen=True)
class ExportResult:
    table_count: int
    file_count: int
    size_bytes: int
    manifest: dict[str, Any]


def write_export(s: ServiceSession, tenant_id: UUID | str, path: Path, docs: Any,
                 progress: Callable[[str], None] = lambda table: None) -> ExportResult:
    """Write the company's export zip to ``path``. ``s`` is a service session: every query names the tenant."""
    tenant = str(UUID(str(tenant_id)))
    now = datetime.now(timezone.utc)
    counts: dict[str, int] = {}
    checksums: dict[str, dict[str, Any]] = {}
    dropped: dict[str, list[str]] = {}
    files: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        work = Path(tmp)
        checksums["README.txt"] = _add(z, "README.txt", iter([_README.format(tenant=tenant, at=now.isoformat()).encode()]))
        for table, column in {"tenant": "id", **tenant_tables(s.conn)}.items():
            progress(table)
            every = _columns(s, table)
            keep = [(n, t) for n, t in every if n not in SECRET_COLUMNS]
            if len(keep) != len(every):
                dropped[table] = [n for n, _ in every if n in SECRET_COLUMNS]
            counts[table], parts = _write_table(s, table, column, tenant, keep, work)
            for name, source in parts:
                checksums[name] = _add(z, name, _from_disk(source))
                source.unlink()
        documents = {str(r.storage_path).removeprefix(f"{tenant}/"): (str(r.id), r.filename) for r in s.conn.execute(
            text("select id, storage_path, filename from document where tenant_id = :t"), {"t": tenant})}
        stored = [r for r in list_files(docs, tenant) if not r.startswith("exports/")]
        for ref in stored:
            doc = documents.get(ref)
            name = (f"files/{doc[0]}_{_safe(str(doc[1] or ref.rsplit('/', 1)[-1]))}" if doc
                    else "files/" + "/".join(_safe(p) for p in ref.split("/")))
            checksums[name] = _add(z, name, read_file(docs, tenant, ref))
            files.append({"path": name, "ref": ref, "included": True, **({"document_id": doc[0]} if doc else {})})
        held = set(stored)
        files += [{"ref": ref, "document_id": doc[0], "included": False} for ref, doc in sorted(documents.items())
                  if ref not in held]
        manifest = {"format": 2, "exported_at": now.isoformat(), "tenant_id": tenant, "tables": counts,
                    "dropped_columns": dropped, "files": files, "checksums": checksums}
        z.writestr("manifest.json", json.dumps(manifest, indent=1, ensure_ascii=False))
    return ExportResult(len(counts), len(stored), path.stat().st_size, manifest)


__all__ = ["DEV_LINK_SECRET", "JOB_TABLES", "READING_TABLES", "SECRET_COLUMNS", "ExportResult", "delete_file",
           "link_secret", "list_files", "put_path", "read_file", "sign_link", "signature", "tenant_tables",
           "write_export"]
