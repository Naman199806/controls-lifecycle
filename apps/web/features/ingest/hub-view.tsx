"use client";
/** The Data hub (brief 187): one row per source, how fresh it is, and one action. Sits above the "other ways in" cards. */
import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge, ButtonLink, Card, Table, Td, Th } from "@/components/ui/primitives";
import { usePersona } from "@/features/personas/persona-provider";
import { FRESH_TEXT, type Fresh, type HubRow } from "./hub-logic";
import { HISTORY_EVENT, loadHub } from "./hub-store";

const TONE: Record<Fresh, "success" | "accent" | "danger" | "neutral"> = { green: "success", amber: "accent", red: "danger", none: "neutral" };
const n = (v: number | null) => (v == null ? "n/a" : v.toLocaleString("en-US"));

export function FreshBadge({ fresh, label }: { fresh: Fresh; label: string }) {
  return (
    <span className="inline-flex items-center gap-2" data-fresh={fresh}>
      <Badge tone={TONE[fresh]}>{FRESH_TEXT[fresh]}</Badge>
      <span className="text-ink-muted">{label}</span>
    </span>
  );
}

export function DataHub() {
  const { homeLineId } = usePersona();
  const [rows, setRows] = useState<HubRow[] | null>(null);

  useEffect(() => {
    let live = true;
    const load = () => { loadHub(homeLineId).then((d) => { if (live) setRows(d.rows); }, () => { if (live) setRows([]); }); };
    load();
    window.addEventListener(HISTORY_EVENT, load);
    return () => { live = false; window.removeEventListener(HISTORY_EVENT, load); };
  }, [homeLineId]);

  return (
    <Card className="mb-6 overflow-x-auto" aria-labelledby="data-hub-title" data-testid="data-hub">
      <div className="px-4 pt-3">
        <h2 id="data-hub-title" className="text-sm font-semibold text-ink">Your data</h2>
        <p className="text-sm text-ink-muted">What is in, how fresh it is, and what to do next. Green is under 24 hours, amber under 7 days, red older.</p>
      </div>
      {rows == null ? <p className="px-4 py-6 text-sm text-ink-muted">Loading…</p> : (
        <Table>
          <thead>
            <tr><Th>Source</Th><Th>Last import</Th><Th className="text-right">Rows in</Th><Th className="text-right">Skipped</Th><Th>Action</Th></tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.key} data-testid="hub-row" data-source={r.key} data-fresh={r.fresh}>
                <Td>
                  <Link href={r.historyHref} className="font-medium text-ink hover:underline">{r.title}</Link>
                  {r.problem && <p className="mt-0.5 max-w-md text-xs text-danger" data-testid="hub-problem">{r.problem}</p>}
                </Td>
                <Td><FreshBadge fresh={r.fresh} label={r.freshLabel} /></Td>
                <Td className="text-right tabular-nums">{n(r.rowsIn)}</Td>
                <Td className="text-right tabular-nums">
                  {r.rowsSkipped ? <Link href={r.skippedHref} className="text-accent-strong underline" aria-label={`${r.rowsSkipped} skipped in ${r.title}: see why`}>{r.rowsSkipped}</Link> : n(r.rowsSkipped)}
                </Td>
                <Td>
                  <ButtonLink href={r.action.href} size="sm" variant={r.action.label === "Fix" ? "primary" : "secondary"}>{r.action.label}<span className="sr-only"> {r.title}</span></ButtonLink>
                </Td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
    </Card>
  );
}
