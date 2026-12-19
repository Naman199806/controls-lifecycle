"use client";
/** Line › Engineering › FMEAs (brief 106): PFMEA, DFMEA and equipment FMEA documents. The editor is a table with
 *  inline edit; AP, RPN and completeness checks come from rules.fmea on the API (Rule verdict, AIAG-VDA 2019).
 *  Import from XLSX, export to XLSX, revisions like documents (named approver), brief 94 data-driven PFMEA rows
 *  appear as suggestions to accept. */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Fragment, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, cx, EmptyState, Field, Input, Select, Stat, Table, Td, Th } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import {
  acceptPfmeaSuggestion, createFmea, download, getFmea, importFmea, listFmeas, newFmeaRevision, OFFLINE_SCORES,
  pfmeaSuggestions, releaseFmea, saveFmea,
} from "./api";
import type { LineCtx } from "./engineering-shell";
import { apTone, blankRow, fmtDate, revTone, statusLabel } from "./logic";
import type { Fmea, FmeaRow, FmeaRowOut, FmeaType } from "./types";
import { openCreated } from "@/lib/open-created";
import { NamedTable } from "@/components/ui/named-table";

const TYPES: { key: FmeaType; label: string }[] = [
  { key: "pfmea", label: "Process FMEA (PFMEA)" }, { key: "dfmea", label: "Design FMEA (DFMEA)" }, { key: "efmea", label: "Equipment FMEA" },
];

export function FmeaListView({ ctx }: { ctx: LineCtx }) {
  const router = useRouter();
  const list = useLoad(() => listFmeas(ctx.line.id), [ctx.line.id]);
  const [type, setType] = useState<FmeaType>("pfmea");
  const [title, setTitle] = useState("");
  const [machineId, setMachineId] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const [report, setReport] = useState<string | null>(null);
  const go = (f: Fmea) => openCreated(`/lines/${encodeURIComponent(ctx.line.id)}/engineering/fmea/${encodeURIComponent(f.id)}`);
  async function create() {
    setBusy(true); setErr(null);
    try { go(await createFmea(ctx.line.id, type, title.trim() || TYPES.find((t) => t.key === type)!.label, machineId || null)); }
    catch (x) { setErr(x); } finally { setBusy(false); }
  }
  async function imp() {
    if (!file) return;
    setBusy(true); setErr(null);
    try {
      const r = await importFmea(ctx.line.id, file, type, title.trim());
      setReport(`Imported ${r.imported} rows from sheet row ${r.header_row} on (${r.skipped} blank skipped).${r.warnings.length ? ` ${r.warnings.length} warnings: ${r.warnings.slice(0, 3).join("; ")}` : ""}`);
      list.reload();
    } catch (x) { setErr(x); } finally { setBusy(false); }
  }
  return (
    <div className="grid gap-4">
      <Card>
        <CardHeader title="New FMEA" subtitle="Start empty or import an XLSX in the AIAG-VDA or AIAG 4th-edition layout. Action priority is computed by fixed rules, never by AI." />
        <div className="grid gap-3 px-4 py-3 md:grid-cols-4">
          <Field label="Type"><Select value={type} onChange={(e) => setType(e.target.value as FmeaType)}>{TYPES.map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}</Select></Field>
          <Field label="Title"><Input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Capping PFMEA" maxLength={300} /></Field>
          <Field label="Machine"><Select value={machineId} onChange={(e) => setMachineId(e.target.value)}><option value="">Whole line</option>{ctx.machines.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</Select></Field>
          <div className="flex items-end"><Button variant="primary" onClick={create} disabled={busy}>Create FMEA</Button></div>
          <Field label="Or import XLSX"><Input type="file" accept=".xlsx" onChange={(e) => setFile(e.target.files?.[0] ?? null)} className="pt-1.5" /></Field>
          <div className="flex items-end"><Button onClick={imp} disabled={busy || !file}>Import</Button></div>
        </div>
        {report && <p className="px-4 pb-3 text-sm text-success" role="status">{report}</p>}
        {err != null && <div className="px-4 pb-3"><ErrorNotice error={err} /></div>}
      </Card>
      {list.error != null ? <ErrorNotice error={list.error} />
        : !list.data ? <SkeletonRows rows={4} label="Loading FMEAs" />
        : list.data.length === 0 ? <EmptyState title="No FMEAs yet" body="Create a PFMEA, DFMEA or equipment FMEA, or import the one you keep in Excel." />
        : (
          <Table>
            <thead><tr><Th>Title</Th><Th>Type</Th><Th>Revision</Th><Th>Rows</Th><Th>Machine</Th><Th>Released</Th></tr></thead>
            <tbody>
              {list.data.map((f) => (
                <tr key={f.id} className="hover:bg-surface-sunken">
                  <Td><Link className="font-medium text-ink hover:underline" href={`/lines/${encodeURIComponent(ctx.line.id)}/engineering/fmea/${encodeURIComponent(f.id)}`}>{f.title}</Link></Td>
                  <Td>{f.type_label}</Td>
                  <Td><span className="font-mono">{f.revision}</span> <Badge tone={revTone(f.status)}>{statusLabel(f.status)}</Badge></Td>
                  <Td className="tabular-nums">{f.row_count}</Td>
                  <Td className="text-ink-muted">{f.machine_name ?? "Whole line"}</Td>
                  <Td className="text-ink-muted">{f.approver_name ? `${f.approver_name}, ${fmtDate(f.released_at)}` : "—"}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
    </div>
  );
}

type Editable = { row: FmeaRow; source_pfmea_item_id: string | null };
const TEXT_COLS: { key: keyof FmeaRow; label: string; wide?: boolean }[] = [
  { key: "function", label: "Function", wide: true }, { key: "failure_mode", label: "Failure mode", wide: true },
  { key: "effect", label: "Effect", wide: true },
];

export function FmeaEditor({ id }: { id: string }) {
  const f = useLoad(() => getFmea(id), [id]);
  const [rows, setRows] = useState<Editable[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const [approver, setApprover] = useState("");
  const [note, setNote] = useState("");
  if (f.error != null) return <ErrorNotice error={f.error} />;
  if (!f.data) return <SkeletonRows rows={6} label="Loading FMEA" />;
  const doc = f.data;
  const draft = doc.status === "draft";
  const cur: Editable[] = rows ?? (doc.rows ?? []).map((r) => ({ row: r.row, source_pfmea_item_id: r.source_pfmea_item_id }));
  const dirty = rows !== null;
  const set = (i: number, k: keyof FmeaRow, v: string) => {
    const next = cur.map((r) => ({ ...r, row: { ...r.row } }));
    const num = k === "severity" || k === "occurrence" || k === "detection";
    (next[i].row as unknown as Record<string, unknown>)[k] = num ? (v === "" ? null : Number(v)) : v;
    setRows(next);
  };
  async function run(fn: () => Promise<Fmea | unknown>, keep = false) {
    setBusy(true); setErr(null);
    try { await fn(); if (!keep) setRows(null); f.reload(); } catch (x) { setErr(x); } finally { setBusy(false); }
  }
  const counts = doc.check?.counts ?? {};
  const scored: (FmeaRowOut | undefined)[] = cur.map((_, i) => doc.rows?.[i]);
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <Stat label="Rows" value={counts.rows ?? cur.length} />
        <Stat label="Action priority High" value={counts.H ?? 0} tone={(counts.H ?? 0) > 0 ? "danger" : undefined} />
        <Stat label="Medium" value={counts.M ?? 0} tone="accent" />
        <Stat label="Low" value={counts.L ?? 0} />
        <Stat label="Incomplete" value={counts.incomplete ?? 0} hint="Missing a field or rating" />
      </div>
      <Card>
        <CardHeader title={`${doc.type_label} · rev ${doc.revision}`}
          subtitle={<>Rule verdict: AP and RPN from rules.fmea ({doc.check?.policy_version ?? "fmea-1.0"}). Source: AIAG &amp; VDA FMEA Handbook (2019).{!API_CONFIGURED && ` ${OFFLINE_SCORES}`}</>}
          />
        <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2">
          <Badge tone={revTone(doc.status)}>{statusLabel(doc.status)}</Badge>
          <Button size="sm" onClick={() => run(() => download(doc.xlsx_path), true)}>Export XLSX</Button>
        </div>
        <div className="overflow-x-auto">
          <NamedTable className="w-full min-w-[2100px] border-collapse text-sm">
            <thead>
              <tr>
                <Th className="w-8">#</Th><Th>{doc.item_label}</Th>{TEXT_COLS.map((c) => <Th key={c.key}>{c.label}</Th>)}
                <Th className="w-16">S</Th><Th>Cause</Th><Th>Prevention</Th><Th className="w-16">O</Th><Th>Detection control</Th>
                <Th className="w-16">D</Th><Th className="w-16">RPN</Th><Th className="w-24">AP</Th><Th>Actions</Th><Th>Owner</Th><Th className="w-32">Due</Th>
                {draft && <Th className="w-10"><span className="sr-only">Remove</span></Th>}
              </tr>
            </thead>
            <tbody>
              {cur.map((r, i) => {
                const sc = scored[i];
                const ap = apTone(sc?.score.action_priority ?? null);
                const issues = sc?.issues ?? [];
                const cell = (k: keyof FmeaRow, cls = "min-w-40") => (
                  <Td className={cx("p-1", cls)}>
                    <input aria-label={`${String(k).replace("_", " ")} row ${i + 1}`} disabled={!draft} value={(r.row[k] ?? "") as string | number}
                      onChange={(e) => set(i, k, e.target.value)}
                      className={cx("h-9 w-full rounded border border-transparent bg-transparent px-1.5 hover:border-line focus:border-accent focus:outline-none disabled:text-ink",
                        issues.some((x) => x.field === k && x.blocking) && "border-danger/50")} />
                  </Td>
                );
                const rating = (k: "severity" | "occurrence" | "detection") => (
                  <Td className="p-1">
                    <select aria-label={`${k} row ${i + 1}`} disabled={!draft} value={r.row[k] ?? ""} onChange={(e) => set(i, k, e.target.value)}
                      className={cx("h-9 w-14 rounded border border-line bg-surface px-1 tabular-nums disabled:border-transparent", r.row[k] == null && "border-danger/50")}>
                      <option value="">–</option>
                      {Array.from({ length: 10 }, (_, n) => <option key={n + 1} value={n + 1}>{n + 1}</option>)}
                    </select>
                  </Td>
                );
                return (
                  <tr key={i} className="align-top">
                    <Td className="p-1 text-xs text-ink-faint">{i + 1}{r.source_pfmea_item_id && <span title="Accepted from a data-driven proposal" className="ml-1">●</span>}</Td>
                    {cell("item")}{TEXT_COLS.map((c) => <Fragment key={c.key}>{cell(c.key)}</Fragment>)}
                    {rating("severity")}{cell("cause")}{cell("prevention_control")}{rating("occurrence")}{cell("detection_control")}{rating("detection")}
                    <Td className="tabular-nums">{dirty ? "…" : sc?.score.rpn ?? "—"}</Td>
                    <Td>{dirty ? <span className="text-xs text-ink-faint">Save to score</span> : <Badge tone={ap.tone}>{sc?.score.action_priority ? `${sc.score.action_priority} · ${ap.label}` : ap.label}</Badge>}</Td>
                    {cell("actions")}{cell("owner", "min-w-28")}{cell("due", "min-w-28")}
                    {draft && <Td className="p-1"><Button size="sm" variant="ghost" aria-label={`Remove row ${i + 1}`} onClick={() => setRows(cur.filter((_, j) => j !== i))}>✕</Button></Td>}
                  </tr>
                );
              })}
            </tbody>
          </NamedTable>
        </div>
        {cur.length === 0 && <p className="px-4 py-6 text-sm text-ink-muted">No rows yet. Add one, import a sheet, or accept a data-driven proposal below.</p>}
        <div className="flex flex-wrap items-center gap-2 border-t border-line px-4 py-3">
          {draft && <>
            <Button onClick={() => setRows([...cur, { row: blankRow(), source_pfmea_item_id: null }])}>Add row</Button>
            <Button variant="primary" disabled={!dirty || busy} onClick={() => run(() => saveFmea(doc, cur))}>Save and score</Button>
            {dirty && <Button variant="ghost" onClick={() => setRows(null)}>Discard changes</Button>}
          </>}
        </div>
        {err != null && <div className="px-4 pb-3"><ErrorNotice error={err} /></div>}
      </Card>
      {doc.check && doc.check.issues.length > 0 && (
        <Card>
          <CardHeader title="Completeness checks" subtitle={doc.check.ok ? "Ready to release; notes below need a person's eye." : "Fix the blocking items before this revision can be released."} />
          <ul className="grid gap-1 px-4 py-3 text-sm">
            {doc.check.issues.slice(0, 30).map((x, i) => (
              <li key={i} className="flex gap-2">
                <Badge tone={x.blocking ? "danger" : "info"}>{x.blocking ? "Blocking" : "Note"}</Badge>
                <span>{x.row != null && <span className="text-ink-muted">Row {x.row + 1}: </span>}{x.message}</span>
              </li>
            ))}
          </ul>
        </Card>
      )}
      {draft && doc.type === "pfmea" && <PfmeaProposals fmea={doc} onAccepted={() => run(async () => undefined)} />}
      <div className="grid gap-4 md:grid-cols-2">
        <Card>
          <CardHeader title={draft ? `Release rev ${doc.revision}` : "Start a new revision"}
            subtitle={draft ? "A named approver releases it; the previously released revision is superseded." : "Copies the rows into a draft you can edit."} />
          <div className="flex flex-wrap items-end gap-2 px-4 py-3">
            {draft ? <>
              <Field label="Approver"><Input value={approver} onChange={(e) => setApprover(e.target.value)} placeholder="Name" className="w-56" maxLength={120} /></Field>
              <Button variant="primary" disabled={busy || dirty || !approver.trim() || !doc.check?.ok} onClick={() => run(() => releaseFmea(doc.id, approver.trim()))}>Release</Button>
            </> : <>
              <Field label="Change note"><Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="What will change" className="w-72" maxLength={2000} /></Field>
              <Button variant="primary" disabled={busy || !note.trim()} onClick={() => run(async () => {
                const n = await newFmeaRevision(doc.id, note.trim());
                window.location.assign(n.href);
              })}>New revision</Button>
            </>}
          </div>
        </Card>
        <Card>
          <CardHeader title="Revision history" />
          <ol className="grid gap-1 px-4 py-3 text-sm">
            {(doc.history ?? []).map((h) => (
              <li key={h.id} className="flex flex-wrap items-center gap-2">
                <span className="font-mono">Rev {h.revision}</span><Badge tone={revTone(h.status)}>{statusLabel(h.status)}</Badge>
                <span className="text-ink-muted">{h.change_note ?? "First revision"}{h.approver_name ? ` · ${h.approver_name}, ${fmtDate(h.released_at)}` : ""}</span>
              </li>
            ))}
          </ol>
        </Card>
      </div>
    </div>
  );
}

function PfmeaProposals({ fmea, onAccepted }: { fmea: Fmea; onAccepted: () => void }) {
  const s = useLoad(() => pfmeaSuggestions(fmea.id), [fmea.id, fmea.row_count]);
  const [err, setErr] = useState<unknown>(null);
  if (s.error != null) return <ErrorNotice error={s.error} />;
  if (!s.data || s.data.items.length === 0) return null;
  return (
    <Card>
      <CardHeader title="Data-driven proposals" subtitle={s.data.note} />
      <ul className="grid gap-2 px-4 py-3">
        {s.data.items.map((x) => {
          const ap = apTone(x.score.action_priority);
          return (
            <li key={x.pfmea_item_id} className="flex flex-wrap items-center gap-3 rounded-md border border-line px-3 py-2 text-sm">
              <div className="min-w-0 flex-1">
                <div className="font-medium">{x.row.failure_mode}</div>
                <div className="text-xs text-ink-muted">{x.machine_name} · cause: {x.row.cause || "—"} · S{x.row.severity ?? "?"} O{x.row.occurrence ?? "?"} D{x.row.detection ?? "?"} · {x.status}</div>
              </div>
              <Badge tone={ap.tone}>{ap.label}</Badge>
              {x.already_added ? <Badge tone="success">Added</Badge>
                : <Button size="sm" onClick={async () => { setErr(null); try { await acceptPfmeaSuggestion(fmea.id, x.pfmea_item_id); onAccepted(); s.reload(); } catch (e) { setErr(e); } }}>Accept row</Button>}
            </li>
          );
        })}
      </ul>
      {err != null && <div className="px-4 pb-3"><ErrorNotice error={err} /></div>}
    </Card>
  );
}
