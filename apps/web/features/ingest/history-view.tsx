"use client";
/** Import history for one source (brief 187): who, when, file, result, and the past preview to re-open. */
import Link from "next/link";
import { Fragment, useEffect, useState } from "react";
import { Badge, Card, EmptyState, PageHeader, Table, Td, Th } from "@/components/ui/primitives";
import { ButtonLink } from "@/components/ui/primitives";
import { usePersona } from "@/features/personas/persona-provider";
import { freshness, SOURCE_TITLES, type ImportRecord, type SourceKey } from "./hub-logic";
import { HISTORY_EVENT, historyFor, loadHub } from "./hub-store";
import type { HubRow } from "./hub-logic";
import { FreshBadge } from "./hub-view";
import { FilesReadBefore } from "@/features/reading/before-card";

const when = (iso: string) => new Date(iso).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

function Preview({ rec }: { rec: ImportRecord }) {
  const p = rec.preview;
  if (!p) return <p className="text-sm text-ink-muted">No preview was kept for this import.</p>;
  return (
    <div data-testid="past-preview" className="space-y-2">
      <p className="text-sm text-ink">{p.summary}</p>
      <p className="text-xs font-medium text-ink-muted">How the columns were placed</p>
      <ul className="flex flex-wrap gap-2 text-xs">
        {p.columns.map((c) => <li key={c.header} className="rounded border border-line px-2 py-1">{c.header} → {c.field}</li>)}
      </ul>
      {p.rows.length > 0 && (
        <Table>
          <thead><tr>{Object.keys(p.rows[0]).map((k) => <Th key={k}>{k}</Th>)}</tr></thead>
          <tbody>{p.rows.map((r, i) => <tr key={i}>{Object.values(r).map((v, j) => <Td key={j}>{String(v ?? "")}</Td>)}</tr>)}</tbody>
        </Table>
      )}
    </div>
  );
}

export function HistoryView({ source }: { source: SourceKey }) {
  const { homeLineId } = usePersona();
  const [recs, setRecs] = useState<ImportRecord[] | null>(null);
  const [row, setRow] = useState<HubRow | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const title = SOURCE_TITLES[source];

  useEffect(() => {
    let live = true;
    const load = () => loadHub(homeLineId).then((d) => {
      if (!live) return;
      setRecs(historyFor(d.history, source));
      setRow(d.rows.find((r) => r.key === source) ?? null);
    }, () => { if (live) setRecs([]); });
    load();
    window.addEventListener(HISTORY_EVENT, load);
    return () => { live = false; window.removeEventListener(HISTORY_EVENT, load); };
  }, [homeLineId, source]);

  return (
    <div className="mx-auto max-w-[1400px]">
      <PageHeader title={`${title}: import history`}
        description="Who brought data in, when, from which file, and what happened. Open a past preview to see how its columns were placed."
        actions={row && <ButtonLink href={row.action.href} variant={row.action.label === "Fix" ? "primary" : "secondary"}>{row.action.label}</ButtonLink>} />
      <p className="mb-3 text-sm"><Link href="/add-data" className="text-accent-strong underline">All data sources</Link></p>
      {row && <p className="mb-3 text-sm text-ink-muted">Freshness: <FreshBadge fresh={row.fresh} label={row.freshLabel} /></p>}
      <Card className="overflow-x-auto" data-testid="import-history">
        {recs == null ? <p className="px-4 py-6 text-sm text-ink-muted">Loading…</p>
          : recs.length === 0 ? <EmptyState title="Nothing imported yet" body={`Import ${title.toLowerCase()} and each import will be listed here.`} />
          : (
            <Table>
              <thead><tr><Th>When</Th><Th>Who</Th><Th>File</Th><Th>Result</Th><Th className="text-right">Rows in</Th><Th className="text-right">Skipped</Th><Th>Preview</Th></tr></thead>
              <tbody>
                {recs.map((r) => (
                  <Fragment key={r.id}>
                    <tr data-testid="history-row" data-result={r.result}>
                      <Td>{when(r.at)}<span className="block text-xs text-ink-muted">{freshness(r.at, new Date()).label}</span></Td>
                      <Td>{r.by}</Td>
                      <Td>{r.file}</Td>
                      <Td>
                        <Badge tone={r.result === "ok" ? "success" : "danger"}>{r.result === "ok" ? "Imported" : "Failed"}</Badge>
                        {r.message && <p className="mt-1 max-w-md text-xs text-ink-muted" data-testid="history-message">{r.message}</p>}
                      </Td>
                      <Td className="text-right tabular-nums">{r.rowsIn.toLocaleString("en-US")}</Td>
                      <Td className="text-right tabular-nums">{r.rowsSkipped}</Td>
                      <Td>
                        <button type="button" aria-expanded={open === r.id} onClick={() => setOpen(open === r.id ? null : r.id)}
                          className="text-sm text-accent-strong underline">{open === r.id ? "Close preview" : "Open preview"}</button>
                      </Td>
                    </tr>
                    {open === r.id && <tr key={`${r.id}-p`}><Td colSpan={7}><Preview rec={r} /></Td></tr>}
                  </Fragment>
                ))}
              </tbody>
            </Table>
          )}
      </Card>
      {(source === "work_orders" || source === "stops") && <FilesReadBefore />}
    </div>
  );
}
