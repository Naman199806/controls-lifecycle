"use client";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, ButtonLink, Card, CardHeader, CatalogNo, EmptyState, Field, Input, Select, Skeleton } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { acceptAssetProposal, listAssetProposals, listUnmatchedAssets } from "./api";
import { CATEGORY_LABELS, categoryLabel, confidenceLabel, evidenceSource } from "./logic";
import type { AssetMachine, AssetProposal } from "./types";

/** AI suggestions for messy rows. A person accepts (optionally correcting) or rejects in the review queue. */
export function ProposalList({ refreshKey = 0, onAccepted }: { refreshKey?: number; onAccepted?: () => void }) {
  const page = useLoad(() => listAssetProposals(), [refreshKey]);
  const [done, setDone] = useState<Record<string, string>>({});
  const items = page.data?.items.filter((p) => !done[p.id]) ?? null;

  return (
    <Card id="suggestions">
      <CardHeader
        title="AI suggestions waiting for review"
        subtitle="For rows the fixed rules could not resolve. A suggestion changes nothing until a person accepts it."
        actions={<ButtonLink href="/review" variant="ghost">Open review queue</ButtonLink>}
      />
      <div className="space-y-3 px-4 py-3">
        {Object.keys(done).length > 0 && (
          <p role="status" className="text-sm text-success">Accepted {Object.keys(done).length} suggestion{Object.keys(done).length === 1 ? "" : "s"}.</p>
        )}
        {page.error != null ? (
          <ErrorNotice error={page.error} />
        ) : items === null ? (
          <div className="space-y-2" aria-busy="true" aria-label="Loading AI suggestions">
            {[0, 1].map((i) => <Skeleton key={i} className="h-28" />)}
          </div>
        ) : items.length === 0 ? (
          <EmptyState title="No suggestions waiting" body="After an import, rows with messy text such as “ATLAS GA37 COMP #2” get an AI suggestion here for a person to check." />
        ) : (
          <ul className="space-y-2">
            {items.map((p) => (
              <ProposalRow key={p.id} p={p} onAccepted={(label) => { setDone((d) => ({ ...d, [p.id]: label })); onAccepted?.(); }} />
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}

function ProposalRow({ p, onAccepted }: { p: AssetProposal; onAccepted: (label: string) => void }) {
  const [editing, setEditing] = useState(false);
  const [fix, setFix] = useState({ manufacturer: p.payload.manufacturer ?? "", model: p.payload.model ?? "", category: p.payload.category ?? "other" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function accept() {
    setBusy(true); setError(null);
    try {
      const body = editing ? { manufacturer: fix.manufacturer || undefined, model: fix.model || undefined, category: fix.category } : {};
      const r = await acceptAssetProposal(p.id, body);
      onAccepted(r.machine.name);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  const excerpt = p.evidence[0]?.excerpt ?? "";
  return (
    <li className="rounded-md border border-line px-3 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone="accent">AI suggestion · needs review</Badge>
        <span className="text-xs tabular-nums text-ink-muted">{confidenceLabel(p.confidence)}</span>
        <span className="text-xs text-ink-faint">Asset <span className="font-mono">{p.payload.external_id}</span></span>
      </div>
      <dl className="mt-2 grid gap-x-6 gap-y-1 text-sm sm:grid-cols-3">
        <div><dt className="text-xs text-ink-muted">Manufacturer</dt><dd className="text-ink">{p.payload.manufacturer ?? <span className="text-ink-faint">Not suggested</span>}</dd></div>
        <div><dt className="text-xs text-ink-muted">Model</dt><dd>{p.payload.model ? <CatalogNo>{p.payload.model}</CatalogNo> : <span className="text-ink-faint">Not suggested</span>}</dd></div>
        <div><dt className="text-xs text-ink-muted">Category</dt><dd className="text-ink">{categoryLabel(p.payload.category)}</dd></div>
      </dl>
      <p className="mt-2 rounded bg-surface-sunken px-2 py-1 text-xs text-ink-muted">
        Source: {evidenceSource(p)} · <span className="font-mono text-ink">{excerpt}</span>
      </p>
      {(p.payload.warnings ?? []).length > 0 && (
        <ul className="mt-1 list-disc pl-5 text-xs text-danger">{p.payload.warnings!.map((w) => <li key={w}>{w}</li>)}</ul>
      )}
      {editing && (
        <div className="mt-3 grid gap-3 sm:grid-cols-3">
          <Field label="Manufacturer"><Input value={fix.manufacturer} onChange={(e) => setFix({ ...fix, manufacturer: e.target.value })} /></Field>
          <Field label="Model"><Input className="font-mono" value={fix.model} onChange={(e) => setFix({ ...fix, model: e.target.value })} /></Field>
          <Field label="Category">
            <Select value={fix.category} onChange={(e) => setFix({ ...fix, category: e.target.value })}>
              {Object.entries(CATEGORY_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </Select>
          </Field>
        </div>
      )}
      {error != null && <div className="mt-2"><ErrorNotice error={error} /></div>}
      <div className="mt-3 flex flex-wrap gap-2">
        <Button variant="primary" onClick={accept} disabled={busy}>{busy ? "Saving…" : editing ? "Accept with changes" : "Accept"}</Button>
        <Button variant="ghost" onClick={() => setEditing((v) => !v)} disabled={busy}>{editing ? "Cancel changes" : "Correct first"}</Button>
        <ButtonLink variant="ghost" href="/review">Reject in review queue</ButtonLink>
      </div>
    </li>
  );
}

/** Imported machines whose manufacturer, model or category is still unresolved. */
export function UnmatchedAssets({ refreshKey = 0 }: { refreshKey?: number }) {
  const page = useLoad(() => listUnmatchedAssets(), [refreshKey]);
  const items = page.data?.items ?? null;
  return (
    <Card id="unmatched">
      <CardHeader title="Unmatched machines"
        subtitle="Imported as machines, but the manufacturer, model or category is not known yet. They keep their source row." />
      <div className="px-4 py-3">
        {page.error != null ? (
          <ErrorNotice error={page.error} />
        ) : items === null ? (
          <div className="space-y-2" aria-busy="true" aria-label="Loading unmatched machines">
            {[0, 1, 2].map((i) => <Skeleton key={i} className="h-10" />)}
          </div>
        ) : items.length === 0 ? (
          <EmptyState title="Every imported machine is matched" body="Machines whose manufacturer, model or category could not be resolved show up here after an import." />
        ) : (
          <ul className="divide-y divide-line">
            {items.map((m) => <UnmatchedRow key={m.id} m={m} />)}
          </ul>
        )}
      </div>
    </Card>
  );
}

function UnmatchedRow({ m }: { m: AssetMachine }) {
  const missing = [!m.manufacturer && "manufacturer", !m.model && "model", m.category === "other" && "category"].filter(Boolean);
  return (
    <li className="flex flex-wrap items-center justify-between gap-2 py-2">
      <div className="min-w-0">
        <p className="truncate text-sm font-medium text-ink">{m.name}</p>
        <p className="text-xs text-ink-muted">
          <span className="font-mono">{m.external_id}</span> · {m.line_name ?? "Unassigned assets"}
          {m.source_row ? ` · row ${m.source_row}` : ""}
        </p>
      </div>
      <Badge>Missing {missing.join(", ")}</Badge>
    </li>
  );
}
