"use client";
/** Audit trail (brief 101): search by person, line, date and text; CSV export. Used company-wide in Settings and
 *  per line (`lineId` fixed). The trail is append-only: this screen only reads it. */
import { useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, EmptyState, Field, Input, Select, Td, Th, cx } from "@/components/ui/primitives";
import { listLines, listPlants } from "@/features/plants/api";
import { useLoad } from "@/features/plants/use-load";
import { ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import { listMembers } from "@/features/tenants/api";
import { API_CONFIGURED, getActiveTenantId } from "@/lib/api";
import { exportAuditCsv, searchAudit } from "./api";
import { SOURCE_LABEL, actionLabel, auditQuery, fmtTime, personLabel } from "./logic";
import { MOCK_PEOPLE } from "./mock";
import { AREAS, areaSearch, detailParts } from "@/features/audit/logic";
import type { AuditEntry, AuditFilters } from "./types";

function usePeople(): Record<string, string> {
  const [names, setNames] = useState<Record<string, string>>(API_CONFIGURED ? {} : MOCK_PEOPLE);
  useEffect(() => {
    const tid = getActiveTenantId();
    if (!API_CONFIGURED || !tid) return;
    listMembers(tid).then((ms) => setNames(Object.fromEntries(ms.map((m) => [m.user_id, `${m.role[0].toUpperCase()}${m.role.slice(1)} ${m.user_id.slice(0, 8)}…`])))).catch(() => {});
  }, []);
  return names;
}

function useLineNames(): Record<string, string> {
  const { data } = useLoad(async () => {
    const out: Record<string, string> = {};
    for (const p of await listPlants()) for (const l of await listLines(p.id)) out[l.id] = l.name;
    return out;
  }, []);
  return data ?? {};
}

function SourceBadge({ e }: { e: AuditEntry }) {
  return <Badge tone={e.source === "api" ? "info" : "neutral"}>{SOURCE_LABEL[e.source]}</Badge>;
}

function StatusCode({ code }: { code: number | null }) {
  if (code == null) return null;
  return <span className={cx("font-mono text-xs tabular-nums", code >= 400 ? "text-danger" : "text-ink-muted")}>{code}</span>;
}

function Detail({ e }: { e: AuditEntry }) {
  const d = e.detail as Record<string, unknown>;
  const parts = ["from_status", "status", "kind", "version", "role", "audit_retention_days"]
    .filter((k) => d[k] != null).map((k) => `${k.replace(/_/g, " ")}: ${String(d[k])}`);
  const more = detailParts(d);   // brief 206: device and IP, before/after, a refused permission
  if (!parts.length && !more.length) return null;
  return (
    <span className="block text-xs text-ink-muted">
      {parts.join(" \u00b7 ")}
      {more.map((m) => <span key={m} className="block">{m}</span>)}
    </span>
  );
}

export function AuditTrail({ lineId, title = "Audit trail" }: { lineId?: string; title?: string }) {
  const people = usePeople();
  const lineNames = useLineNames();
  const [draft, setDraft] = useState<AuditFilters>({});
  const [filters, setFilters] = useState<AuditFilters>({});
  const [extra, setExtra] = useState<{ key: string; items: AuditEntry[]; cursor: string | null } | null>(null);
  const [moreError, setMoreError] = useState<unknown>(null);
  const [busy, setBusy] = useState<"more" | "csv" | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const effective: AuditFilters = lineId ? { ...filters, line_id: lineId } : filters;
  const key = JSON.stringify(effective);
  const first = useLoad(() => searchAudit(JSON.parse(key) as AuditFilters), [key]);
  const mine = extra?.key === key ? extra : null;
  const items = first.data ? [...first.data.items, ...(mine?.items ?? [])] : null;
  const cursor = mine ? mine.cursor : first.data?.next_cursor ?? null;
  const error = first.error ?? moreError;

  const invalid = auditQuery(draft).error;
  const set = (k: keyof AuditFilters) => (v: string) => setDraft((d) => ({ ...d, [k]: v || undefined }));

  async function more() {
    if (!cursor) return;
    setBusy("more");
    try { const p = await searchAudit(effective, cursor); setExtra({ key, items: [...(mine?.items ?? []), ...p.items], cursor: p.next_cursor ?? null }); }
    catch (e) { setMoreError(e); } finally { setBusy(null); }
  }

  async function csv() {
    setBusy("csv"); setNote(null); setMoreError(null);
    try { setNote(`Downloaded ${await exportAuditCsv(effective)}.`); } catch (e) { setMoreError(e); } finally { setBusy(null); }
  }

  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-4 py-3">
        <div className="min-w-0 flex-1 basis-64">
          <h2 className="text-sm font-semibold text-ink">{title}</h2>
          <p className="mt-0.5 text-xs text-ink-muted">
            Who did what and when: confirmations, approvals, incident events, lockouts, keys and settings. Append-only:
            nobody can edit or delete an entry. Request bodies and secrets are never recorded.
          </p>
        </div>
        <Button onClick={csv} disabled={busy === "csv"}>{busy === "csv" ? "Preparing…" : "Export CSV"}</Button>
      </div>

      <form className="grid grid-cols-1 gap-3 border-b border-line px-4 py-3 sm:grid-cols-2 lg:grid-cols-4"
        onSubmit={(e) => { e.preventDefault(); if (!invalid) setFilters(auditQuery(draft).query as AuditFilters); }}>
        <Field label="Person">
          <Select value={draft.user_id ?? ""} onChange={(e) => set("user_id")(e.target.value)}>
            <option value="">Everyone</option>
            {Object.entries(people).map(([id, n]) => <option key={id} value={id}>{n}</option>)}
          </Select>
        </Field>
        {!lineId && (
          <Field label="Line">
            <Select value={draft.line_id ?? ""} onChange={(e) => set("line_id")(e.target.value)}>
              <option value="">All lines</option>
              {Object.entries(lineNames).map(([id, n]) => <option key={id} value={id}>{n}</option>)}
            </Select>
          </Field>
        )}
        <Field label="From"><Input type="date" value={draft.since ?? ""} onChange={(e) => set("since")(e.target.value)} aria-invalid={!!invalid} /></Field>
        <Field label="To"><Input type="date" value={draft.until ?? ""} onChange={(e) => set("until")(e.target.value)} aria-invalid={!!invalid} /></Field>
        <Field label="Kind">
          <Select value={draft.source ?? ""} onChange={(e) => set("source")(e.target.value)}>
            <option value="">All</option>
            <option value="api">Requests only</option>
            <option value="db">Data changes only</option>
          </Select>
        </Field>
        <Field label="Area">
          <Select value={AREAS.find((a) => a.q === draft.q)?.id ?? ""} onChange={(e) => set("q")(areaSearch(e.target.value) ?? "")}>
            <option value="">Everything</option>
            {AREAS.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
          </Select>
        </Field>
        <Field label="Search" hint="Action, route, record id or request id">
          <Input value={draft.q ?? ""} maxLength={200} onChange={(e) => set("q")(e.target.value)} placeholder="approved, loto, 0190f3c2…" />
        </Field>
        <div className="flex items-end gap-2 sm:col-span-2 lg:col-span-4">
          <Button type="submit" variant="primary" disabled={!!invalid}>Search</Button>
          <Button onClick={() => { setDraft({}); setFilters({}); }}>Clear</Button>
          {invalid && <span role="alert" className="text-xs text-danger">{invalid}</span>}
        </div>
      </form>

      <div className="px-4 py-3">
        {note && <div className="mb-3"><Notice tone="success">{note}</Notice></div>}
        {error != null && <div className="mb-3"><ErrorNotice error={error} /></div>}
        {error == null && !items ? <ListSkeleton rows={6} label="Loading audit trail" /> : items && items.length === 0 ? (
          <EmptyState title="Nothing matches these filters"
            body="The trail starts recording as soon as people confirm, approve, lock out or change settings. Try a wider date range." />
        ) : items && (
          <>
            <ul className="space-y-2 md:hidden">
              {items.map((e) => (
                <li key={e.id} className="rounded-lg border border-line bg-surface px-4 py-3">
                  <div className="flex items-start justify-between gap-2">
                    <p className="min-w-0 break-words font-medium text-ink">{actionLabel(e)}</p>
                    <SourceBadge e={e} />
                  </div>
                  <p className="mt-1 text-xs text-ink-muted">{personLabel(e.user_id, people)} · {fmtTime(e.at)}</p>
                  {e.line_id && !lineId && <p className="text-xs text-ink-muted">{lineNames[e.line_id] ?? "Line"}</p>}
                  <div className="mt-1"><Detail e={e} /></div>
                  {e.request_id && <p className="mt-1 truncate font-mono text-[11px] text-ink-faint">req {e.request_id} <StatusCode code={e.status_code} /></p>}
                </li>
              ))}
            </ul>
            <div className="hidden overflow-hidden rounded-lg border border-line md:block">
              <table className="w-full border-collapse text-sm">
                <thead><tr><Th>When</Th><Th>Who</Th><Th>What</Th>{!lineId && <Th>Line</Th>}<Th>Request</Th></tr></thead>
                <tbody>
                  {items.map((e) => (
                    <tr key={e.id} className="align-top last:[&>td]:border-b-0">
                      <Td className="whitespace-nowrap tabular-nums text-ink-muted">{fmtTime(e.at)}</Td>
                      <Td className="whitespace-nowrap">{personLabel(e.user_id, people)}</Td>
                      <Td>
                        <div className="flex flex-wrap items-center gap-2"><span className="font-medium">{actionLabel(e)}</span><SourceBadge e={e} /></div>
                        <Detail e={e} />
                        {e.target_id && <p className="max-w-[28rem] truncate font-mono text-[11px] text-ink-faint" title={e.target_id}>
                          {e.target_table ? `${e.target_table.replace(/_/g, " ")} ` : ""}{e.target_id}</p>}
                      </Td>
                      {!lineId && <Td className="whitespace-nowrap text-ink-muted">{e.line_id ? lineNames[e.line_id] ?? "Line" : "–"}</Td>}
                      <Td className="whitespace-nowrap">
                        {e.request_id ? <span className="font-mono text-[11px] text-ink-faint" title={e.request_id}>{e.request_id.slice(0, 13)}…</span> : "–"}
                        {" "}<StatusCode code={e.status_code} />
                      </Td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {cursor && <div className="mt-3 flex justify-center"><Button onClick={more} disabled={busy === "more"}>{busy === "more" ? "Loading…" : "Load more"}</Button></div>}
          </>
        )}
      </div>
    </Card>
  );
}
