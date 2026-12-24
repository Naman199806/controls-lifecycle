"use client";
/** Line › Engineering › Library (brief 106): every controlled document of the line with revisions. Upload any file,
 *  revise it with a change note, release with a named approver (the old revision is superseded), compare two
 *  revisions side by side, download any revision, export the whole library as a zip with an index. */
import { useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, cx, EmptyState, Field, Input, Select, Table, Td, Th } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import {
  compareRevisions, download, exportLibraryZip, fetchBlob, getItem, listLibrary, releaseRevision, uploadItem, uploadRevision,
} from "./api";
import type { LineCtx } from "./engineering-shell";
import { ACCEPT, canRelease, fmtDate, formatBytes, KINDS, parseTags, revTone, splitHistory, statusLabel } from "./logic";
import type { CompareOut, LibraryItem, LibraryKind, Revision } from "./types";
import { Needs } from "@/features/write-access/needs";

export function LibraryView({ ctx, kinds, title = "Documents" }: { ctx: LineCtx; kinds?: LibraryKind[]; title?: string }) {
  const params = useSearchParams();
  const [kind, setKind] = useState<LibraryKind | "">("");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<string | null>(params?.get("item") ?? null);
  const [adding, setAdding] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const filter = kinds ?? (kind ? [kind] : undefined);
  const list = useLoad(() => listLibrary(ctx.line.id, { kind: filter, q: q.trim() || undefined }), [ctx.line.id, filter?.join(","), q]);

  async function zip() {
    setErr(null);
    try { setMsg(`Downloaded ${await exportLibraryZip(ctx.line.id)}`); } catch (e) { setErr(e); }
  }

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-4">
      <Card>
        <CardHeader title={title} subtitle="Released revisions are the ones to work from. Every older revision stays downloadable."
          actions={<>
            {!kinds && <Button size="sm" onClick={zip}>Export zip</Button>}
            <Button size="sm" variant="primary" onClick={() => setAdding((v) => !v)}>{adding ? "Close" : "Upload file"}</Button>
          </>} />
        {adding && <UploadForm ctx={ctx} kinds={kinds} onDone={(it) => { setAdding(false); list.reload(); setOpen(it.id); }} />}
        <div className="flex flex-wrap items-end gap-3 px-4 py-3">
          {!kinds && (
            <Field label="Kind">
              <Select value={kind} onChange={(e) => setKind(e.target.value as LibraryKind | "")} className="w-44">
                <option value="">All kinds</option>
                {KINDS.map((k) => <option key={k.key} value={k.key}>{k.label}</option>)}
              </Select>
            </Field>
          )}
          <Field label="Search title or tag">
            <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="manual, chuck, pm…" className="w-64" />
          </Field>
        </div>
        {msg && <p className="px-4 pb-3 text-sm text-success" role="status">{msg}</p>}
        {err != null && <div className="px-4 pb-3"><ErrorNotice error={err} /></div>}
      </Card>
      {list.error != null ? <ErrorNotice error={list.error} />
        : !list.data ? <SkeletonRows rows={6} label="Loading library" />
        : list.data.length === 0 ? (
          <EmptyState title="Nothing in the library yet"
            body="Upload maintenance documents, drawings, designs, fixtures, FMEAs and DOE reports for this line. Each upload starts at revision A."
            action={<Button variant="primary" onClick={() => setAdding(true)}>Upload file</Button>} />
        ) : (
          <div className={cx("grid grid-cols-1 gap-4", open && "xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]")}>
            <ItemTable items={list.data} open={open} onOpen={setOpen} />
            {open && <ItemPanel key={open} id={open} onClose={() => setOpen(null)} onChanged={list.reload} />}
          </div>
        )}
    </div>
  );
}

function ItemTable({ items, open, onOpen }: { items: LibraryItem[]; open: string | null; onOpen: (id: string) => void }) {
  return (
    <>
      <div className="hidden md:block">
        <Table>
          <thead><tr><Th>Title</Th><Th>Kind</Th><Th>Machine</Th><Th>Released</Th><Th>Latest</Th>{!open && <Th>Updated</Th>}</tr></thead>
          <tbody>
            {items.map((i) => (
              <tr key={i.id} className={cx("cursor-pointer hover:bg-surface-sunken", open === i.id && "bg-accent-soft/40")} onClick={() => onOpen(i.id)}>
                <Td>
                  <button type="button" className="text-left font-medium text-ink hover:underline" onClick={() => onOpen(i.id)}>{i.title}</button>
                  {i.tags.length > 0 && <div className="mt-0.5 flex flex-wrap gap-1">{i.tags.map((t) => <Badge key={t}>{t}</Badge>)}</div>}
                </Td>
                <Td>{i.kind_label}</Td>
                <Td className="text-ink-muted">{i.machine_name ?? "Whole line"}</Td>
                <Td>{i.current_label ? <Badge tone="success">Rev {i.current_label}</Badge> : <span className="text-ink-faint">None yet</span>}</Td>
                <Td>{i.latest_label && i.latest_label !== i.current_label ? <Badge tone={revTone(i.latest_status)}>Rev {i.latest_label} · {statusLabel(i.latest_status)}</Badge> : <span className="text-ink-faint">—</span>}</Td>
                {!open && <Td className="tabular-nums text-ink-muted">{fmtDate(i.updated_at)}</Td>}
              </tr>
            ))}
          </tbody>
        </Table>
      </div>
      <ul className="grid gap-2 md:hidden">
        {items.map((i) => (
          <li key={i.id}>
            <button type="button" onClick={() => onOpen(i.id)} className="w-full rounded-lg border border-line bg-surface px-4 py-3 text-left">
              <div className="font-medium text-ink">{i.title}</div>
              <div className="mt-1 flex flex-wrap gap-1.5 text-xs text-ink-muted">
                <span>{i.kind_label}</span><span>·</span><span>{i.machine_name ?? "Whole line"}</span>
                {i.current_label && <Badge tone="success">Rev {i.current_label}</Badge>}
                {i.latest_label && i.latest_label !== i.current_label && <Badge tone={revTone(i.latest_status)}>Rev {i.latest_label} {statusLabel(i.latest_status).toLowerCase()}</Badge>}
              </div>
            </button>
          </li>
        ))}
      </ul>
    </>
  );
}

function UploadForm({ ctx, kinds, onDone }: { ctx: LineCtx; kinds?: LibraryKind[]; onDone: (it: LibraryItem) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [kind, setKind] = useState<LibraryKind>(kinds?.[0] ?? "maintenance");
  const [tags, setTags] = useState("");
  const [machineId, setMachineId] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!file) return;
    setBusy(true); setErr(null);
    try {
      onDone(await uploadItem(ctx.line.id, file, { title: title.trim() || file.name.replace(/\.[^.]+$/, ""), kind, tags: parseTags(tags), machineId: machineId || null }));
    } catch (x) { setErr(x); } finally { setBusy(false); }
  }
  const options = kinds ? KINDS.filter((k) => kinds.includes(k.key)) : KINDS;
  return (
    <form onSubmit={submit} className="grid gap-3 border-b border-line bg-surface-sunken/50 px-4 py-3 md:grid-cols-3">
      <Field label="File" hint="PDF, DWG/DXF, STEP, XLSX, DOCX or an image, up to 50 MB">
        <Input type="file" accept={ACCEPT} required onChange={(e) => setFile(e.target.files?.[0] ?? null)} className="pt-1.5" />
      </Field>
      <Field label="Title"><Input value={title} onChange={(e) => setTitle(e.target.value)} placeholder={file?.name ?? "Name of the document"} maxLength={300} /></Field>
      <Field label="Kind">
        <Select value={kind} onChange={(e) => setKind(e.target.value as LibraryKind)}>
          {options.map((k) => <option key={k.key} value={k.key}>{k.label}</option>)}
        </Select>
      </Field>
      <Field label="Machine">
        <Select value={machineId} onChange={(e) => setMachineId(e.target.value)}>
          <option value="">Whole line</option>
          {ctx.machines.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
        </Select>
      </Field>
      <Field label="Tags" hint="Comma separated"><Input value={tags} onChange={(e) => setTags(e.target.value)} placeholder="pm, hydraulics" /></Field>
      <div className="flex items-end gap-2">
        <Button type="submit" variant="primary" disabled={!file || busy}>{busy ? "Uploading…" : "Upload as revision A"}</Button>
      </div>
      {err != null && <div className="md:col-span-3"><ErrorNotice error={err} /></div>}
    </form>
  );
}

function ItemPanel({ id, onClose, onChanged }: { id: string; onClose: () => void; onChanged: () => void }) {
  const item = useLoad(() => getItem(id), [id]);
  const [approver, setApprover] = useState("");
  const [note, setNote] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const [pick, setPick] = useState<string[]>([]);
  if (item.error != null) return <ErrorNotice error={item.error} />;
  if (!item.data) return <SkeletonRows rows={5} label="Loading item" />;
  const it = item.data;
  const revs = it.revisions ?? [];
  const h = splitHistory(revs);
  async function run(fn: () => Promise<unknown>) {
    setBusy(true); setErr(null);
    try { await fn(); item.reload(); onChanged(); } catch (x) { setErr(x); } finally { setBusy(false); }
  }
  const togglePick = (rid: string) => setPick((p) => p.includes(rid) ? p.filter((x) => x !== rid) : [...p.slice(-1), rid]);
  return (
    <Card aria-label={`Revisions of ${it.title}`}>
      <CardHeader title={it.title} subtitle={`${it.kind_label} · ${it.machine_name ?? "Whole line"} · ${it.revision_count} revision${it.revision_count === 1 ? "" : "s"}`}
        actions={<Button size="sm" variant="ghost" onClick={onClose} aria-label="Close">Close</Button>} />
      <div className="grid gap-4 px-4 py-3">
        {h.draft && (
          <div className="rounded-md border border-info/30 bg-info-soft/40 px-3 py-2">
            <div className="text-sm font-medium text-ink">Rev {h.draft.label} is a draft{h.draft.change_note ? `: ${h.draft.change_note}` : ""}</div>
            <p className="mt-0.5 text-xs text-ink-muted">Releasing it supersedes {h.released ? `rev ${h.released.label}` : "nothing (first release)"}. A named approver is required.</p>
            <div className="mt-2 flex flex-wrap items-end gap-2">
              <Field label="Approver"><Input value={approver} onChange={(e) => setApprover(e.target.value)} placeholder="Name of the approver" className="w-56" maxLength={120} /></Field>
              <Needs action="plant_settings.maintenance"><Button variant="primary" disabled={busy || !canRelease(h.draft, approver)} onClick={() => run(() => releaseRevision(h.draft!.id, approver.trim()))}>
                Release rev {h.draft.label}
              </Button></Needs>
            </div>
          </div>
        )}
        <div>
          <div className="mb-2 flex items-center justify-between">
            <h3 className="text-sm font-semibold text-ink">History</h3>
            <span className="text-xs text-ink-muted">Tick two to compare</span>
          </div>
          <ol className="grid gap-2">
            {[...revs].reverse().map((r) => (
              <li key={r.id} className="flex flex-wrap items-start gap-3 rounded-md border border-line px-3 py-2">
                <input type="checkbox" aria-label={`Compare rev ${r.label}`} checked={pick.includes(r.id)} onChange={() => togglePick(r.id)} className="mt-1 size-4 accent-[var(--color-accent)]" />
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-sm font-semibold">Rev {r.label}</span>
                    <Badge tone={revTone(r.status)}>{statusLabel(r.status)}</Badge>
                    <span className="truncate text-xs text-ink-muted">{r.filename} · {formatBytes(r.size_bytes)}</span>
                  </div>
                  {r.change_note && <p className="mt-0.5 text-sm text-ink">{r.change_note}</p>}
                  <p className="mt-0.5 text-xs text-ink-muted">
                    Uploaded {fmtDate(r.created_at)}{r.approver_name ? ` · released by ${r.approver_name} on ${fmtDate(r.released_at)}` : ""}
                    {r.superseded_at ? ` · superseded ${fmtDate(r.superseded_at)}` : ""}
                  </p>
                </div>
                {r.file_path && <Button size="sm" onClick={() => run(() => download(r.file_path!))}>Download</Button>}
              </li>
            ))}
          </ol>
        </div>
        {pick.length === 2 && <Compare itemId={it.id} a={revs.find((r) => r.id === pick[0])!} b={revs.find((r) => r.id === pick[1])!} />}
        <form className="grid gap-2 border-t border-line pt-3" onSubmit={(e) => { e.preventDefault(); if (file) run(() => uploadRevision(it.id, file, note.trim()).then(() => { setFile(null); setNote(""); })); }}>
          <h3 className="text-sm font-semibold text-ink">Upload a new revision</h3>
          <div className="grid gap-2 md:grid-cols-2">
            <Field label="File"><Input type="file" accept={ACCEPT} onChange={(e) => setFile(e.target.files?.[0] ?? null)} className="pt-1.5" /></Field>
            <Field label="Change note" hint="What changed and why"><Input value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} placeholder="New seal kit part number" /></Field>
          </div>
          <div><Button type="submit" disabled={busy || !file || !note.trim()}>Upload rev {it.latest_label ? "next" : "A"}</Button></div>
        </form>
        {err != null && <ErrorNotice error={err} />}
      </div>
    </Card>
  );
}

function Compare({ itemId, a, b }: { itemId: string; a: Revision; b: Revision }) {
  const [older, newer] = a.created_at <= b.created_at ? [a, b] : [b, a];
  const cmp = useLoad(() => compareRevisions(itemId, older.id, newer.id), [itemId, older.id, newer.id]);
  if (cmp.error != null) return <ErrorNotice error={cmp.error} />;
  if (!cmp.data) return <SkeletonRows rows={3} label="Comparing" />;
  return <CompareView cmp={cmp.data} />;
}

function CompareView({ cmp }: { cmp: CompareOut }) {
  return (
    <div className="rounded-md border border-line">
      <div className="border-b border-line px-3 py-2 text-sm font-semibold">Rev {cmp.a.label} → rev {cmp.b.label}{cmp.same_file && <span className="ml-2 font-normal text-ink-muted">(same file content)</span>}</div>
      <Table className="text-xs">
        <thead><tr><Th>Field</Th><Th>Rev {cmp.a.label}</Th><Th>Rev {cmp.b.label}</Th></tr></thead>
        <tbody>
          {cmp.changes.map((c) => (
            <tr key={c.field}><Td className="font-medium">{c.field.replace(/_/g, " ")}</Td>
              <Td className="break-all text-ink-muted">{c.field === "size_bytes" ? formatBytes(Number(c.a)) : c.a ?? "—"}</Td>
              <Td className="break-all">{c.field === "size_bytes" ? formatBytes(Number(c.b)) : c.b ?? "—"}</Td></tr>
          ))}
        </tbody>
      </Table>
      {cmp.side_by_side && (
        <div className="grid gap-2 p-2 md:grid-cols-2">
          <Preview rev={cmp.a} />
          <Preview rev={cmp.b} />
        </div>
      )}
    </div>
  );
}

function Preview({ rev }: { rev: Revision }) {
  const [url, setUrl] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  useEffect(() => {
    let live = true;
    let made: string | null = null;
    if (rev.file_path) {
      fetchBlob(rev.file_path, { inline: true }).then(({ blob }) => {
        if (!live) return;
        made = URL.createObjectURL(blob);
        setUrl(made);
      }, (e) => live && setErr(e));
    }
    return () => { live = false; if (made) URL.revokeObjectURL(made); };
  }, [rev.file_path]);
  const isImage = useMemo(() => (rev.media_type ?? "").startsWith("image/"), [rev.media_type]);
  if (err != null) return <p className="rounded bg-surface-sunken p-3 text-xs text-ink-muted">Preview of rev {rev.label} is not available here: {err instanceof Error ? err.message : "error"}</p>;
  if (!url) return <SkeletonRows rows={2} label={`Loading rev ${rev.label}`} />;
  return (
    <figure className="grid gap-1">
      <figcaption className="text-xs font-medium text-ink-muted">Rev {rev.label}</figcaption>
      {isImage
        // eslint-disable-next-line @next/next/no-img-element
        ? <img src={url} alt={`Rev ${rev.label}`} className="max-h-[480px] w-full rounded border border-line object-contain" />
        : <iframe src={url} title={`Rev ${rev.label}`} className="h-[480px] w-full rounded border border-line" />}
    </figure>
  );
}
