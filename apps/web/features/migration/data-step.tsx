"use client";
/** Bring data in: upload an export -> detected mapping (fix and save it) -> dry run -> import -> re-sync. */
import { useState, type ChangeEvent } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Field, Select, Table, Td, Th, cx } from "@/components/ui/primitives";
import { detectMapping, dryRun, resync, runImport, saveTemplate } from "./center-api";
import {
  dryRunHeadline, dryRunTone, duplicateText, entityLabel, mappingRows, MATCHED_BY_LABEL, problemCounts,
  reconciliationText, setMapping, stillMissing,
} from "./center-logic";
import type { DryRunReport, MappingResult, MigrationProject, Reconciliation, ResyncResult } from "./center-types";

type Result =
  | { kind: "dry_run"; report: DryRunReport }
  | { kind: "import"; report: DryRunReport; hint: string }
  | { kind: "resync"; out: ResyncResult };

export function DataStep({ project, onChanged }: { project: MigrationProject; onChanged: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [entity, setEntity] = useState<string | null>(null);
  const [mapping, setMappingResult] = useState<MappingResult | null>(null);
  const [edited, setEdited] = useState<Record<string, string>>({});
  const [result, setResult] = useState<Result | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [saved, setSaved] = useState<number | null>(null);
  const [error, setError] = useState<unknown>(null);
  const parallel = project.phase === "parallel_run" || project.phase === "expand" || project.phase === "cutover";

  async function run<T>(label: string, fn: () => Promise<T>): Promise<T | null> {
    setBusy(label);
    setError(null);
    try {
      return await fn();
    } catch (e) {
      setError(e);
      return null;
    } finally {
      setBusy(null);
    }
  }

  async function detect(f: File, ent: string | null) {
    const m = await run("Detecting columns", () => detectMapping(project.id, f, ent));
    if (m) { setMappingResult(m); setEntity(m.entity); setEdited(m.column_map); setResult(null); setSaved(m.template_version ?? null); }
  }

  function onFile(e: ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0] ?? null;
    setFile(f);
    setMappingResult(null);
    setResult(null);
    if (f) void detect(f, null);
  }

  const missing = mapping ? stillMissing(mapping, edited) : [];
  const ready = !!file && !!mapping && missing.length === 0 && !busy;
  const cmap = mapping ? edited : null;

  return (
    <Card>
      <CardHeader title="Bring data in"
        subtitle="Upload an export (.csv or .xlsx). We detect the columns, you check them, then dry run before anything is written." />
      <div className="space-y-4 px-4 py-4">
        <div className="grid grid-cols-1 gap-3 md:grid-cols-[minmax(0,1fr)_auto]">
          <Field label="Export file" hint="Read only: this is a copy. Your system is not touched.">
            <input type="file" accept=".csv,.txt,.xlsx" onChange={onFile} aria-label="Export file"
              className="block w-full text-sm text-ink file:mr-3 file:h-10 file:rounded-md file:border file:border-line-strong file:bg-surface file:px-3 file:text-sm file:font-medium md:file:h-9" />
          </Field>
          {mapping && mapping.entities.length > 1 && (
            <Field label="This file holds">
              <Select value={entity ?? ""} onChange={(e) => { setEntity(e.target.value); if (file) void detect(file, e.target.value); }}>
                {mapping.entities.map((e) => <option key={e} value={e}>{entityLabel(e)}</option>)}
              </Select>
            </Field>
          )}
        </div>

        {busy && <p role="status" className="text-sm text-ink-muted">{busy}…</p>}
        {error != null && <ErrorNotice error={error} />}

        {mapping && (
          <section aria-labelledby="map-title" className="space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 id="map-title" className="text-sm font-semibold text-ink">
                Column mapping · {entityLabel(mapping.entity)}
                <span className="ml-2 font-normal text-ink-muted">({mapping.importer_format === "generic" ? "generic layout" : `${mapping.importer_format} export`})</span>
              </h3>
              <div className="flex items-center gap-2">
                {saved != null && <Badge tone="success">Template v{saved} saved for this company</Badge>}
                <Button size="sm" disabled={!mapping || missing.length > 0 || !!busy}
                  onClick={async () => {
                    const t = await run("Saving the mapping", () => saveTemplate(project.source, mapping.entity, edited, project.id));
                    if (t) { setSaved(t.version); onChanged(); }
                  }}>Save as template</Button>
              </div>
            </div>
            <Table>
              <thead><tr><Th>Field</Th><Th>Column in your file</Th><Th className="hidden md:table-cell">Found by</Th></tr></thead>
              <tbody>
                {mappingRows(mapping, edited).map((r) => (
                  <tr key={r.field} className={cx(r.missing && "bg-danger-soft/40")}>
                    <Td>
                      <span className="text-sm">{r.label}</span>
                      {r.missing && <span className="ml-2"><Badge tone="danger">Required</Badge></span>}
                    </Td>
                    <Td>
                      <Select aria-label={`Column for ${r.label}`} value={r.header}
                        onChange={(e) => setEdited((m) => setMapping(m, r.field, e.target.value))}>
                        <option value="">Not in this file</option>
                        {mapping.headers.map((h) => <option key={h} value={h}>{h}</option>)}
                      </Select>
                    </Td>
                    <Td className="hidden text-xs text-ink-muted md:table-cell">{r.how ? MATCHED_BY_LABEL[r.how] : ""}</Td>
                  </tr>
                ))}
              </tbody>
            </Table>
            {missing.length > 0 && (
              <p className="text-sm text-danger">Map one of: {missing.map((g) => g.join(" or ")).join("; ")}. Nothing is guessed.</p>
            )}
          </section>
        )}

        {mapping && (
          <div className="flex flex-wrap gap-2">
            <Button variant="primary" disabled={!ready}
              onClick={async () => {
                const r = await run("Dry run", () => dryRun(project.id, file!, entity, cmap));
                if (r) { setResult({ kind: "dry_run", report: r.report }); onChanged(); }
              }}>Dry run (writes nothing)</Button>
            <Button disabled={!ready || !mapping.importable || project.phase === "discover"}
              title={project.phase === "discover" ? "Move to the line pilot first" : undefined}
              onClick={async () => {
                const r = await run("Importing", () => runImport(project.id, file!, entity, cmap));
                if (r) { setResult({ kind: "import", report: r.report, hint: r.review_hint }); onChanged(); }
              }}>Import into Racklore</Button>
            {parallel && (
              <Button disabled={!ready || !mapping.importable}
                onClick={async () => {
                  const r = await run("Re-syncing", () => resync(project.id, file!, entity, cmap));
                  if (r) { setResult({ kind: "resync", out: r }); onChanged(); }
                }}>Re-sync and reconcile</Button>
            )}
          </div>
        )}

        {result?.kind === "dry_run" && <ReportView report={result.report} title="Dry run" />}
        {result?.kind === "import" && <ReportView report={result.report} title="Imported" hint={result.hint} />}
        {result?.kind === "resync" && <ResyncView out={result.out} />}
      </div>
    </Card>
  );
}

export function ReportView({ report, title, hint }: { report: DryRunReport; title: string; hint?: string }) {
  const tone = dryRunTone(report);
  return (
    <section aria-label={`${title} report`} className="space-y-3 rounded-lg border border-line bg-surface-sunken px-4 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={report.written ? "info" : "neutral"}>{report.written ? "Written" : "Nothing written"}</Badge>
        <Badge tone={tone === "success" ? "success" : "accent"}>{tone === "success" ? "Clean" : "Check below"}</Badge>
        <span className="text-sm font-medium text-ink">{title}: {dryRunHeadline(report)}</span>
      </div>
      {hint && <p className="text-xs text-ink-muted">{hint}</p>}
      <dl className="grid grid-cols-3 gap-2 text-center">
        {problemCounts(report).map((p) => (
          <div key={p.label} className="rounded-md bg-surface px-2 py-2">
            <dt className="text-xs text-ink-muted">{p.label}</dt>
            <dd className={cx("text-lg font-semibold tabular-nums", p.count ? "text-danger" : "text-ink")}>{p.count}</dd>
          </div>
        ))}
      </dl>
      <ProblemList title="Rejected rows" items={report.rejected.map((r) => [`Row ${r.row}`, String(r.reason)])} />
      <ProblemList title="Possible duplicates" items={report.duplicates.map((d) => [`Row ${d.row}`, duplicateText(d)])} />
      <ProblemList title="Unmatched machines" items={report.unmatched.map((u) => [`Row ${u.row}`, `${String(u.ref)}: ${String(u.reason)}`])} />
      {report.warnings.map((w) => <p key={w} className="text-xs text-ink-muted">{w}</p>)}
    </section>
  );
}

function ProblemList({ title, items }: { title: string; items: [string, string][] }) {
  if (!items.length) return null;
  return (
    <details className="rounded-md bg-surface px-3 py-2" open={items.length <= 5}>
      <summary className="cursor-pointer text-sm font-medium text-ink">{title} ({items.length})</summary>
      <ul className="mt-2 space-y-1 text-sm">
        {items.slice(0, 50).map(([k, v], i) => (
          <li key={`${k}-${i}`} className="flex gap-3"><span className="w-16 shrink-0 font-mono text-xs text-ink-muted">{k}</span><span className="text-ink">{v}</span></li>
        ))}
      </ul>
    </details>
  );
}

export function ReconciliationView({ label, rec }: { label: string; rec: Reconciliation }) {
  return (
    <div className="rounded-md bg-surface px-3 py-2">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-semibold uppercase tracking-wide text-ink-muted">{label}</span>
        <Badge tone={rec.in_sync ? "success" : "accent"}>{rec.in_sync ? "In sync" : "Differences"}</Badge>
      </div>
      <p className="mt-1 text-sm text-ink">{reconciliationText(rec)}</p>
      <p className="text-xs text-ink-muted">
        Source {rec.source_count} · matched {rec.matched}
        {rec.ours_count != null && <> · in Racklore {rec.ours_count}</>}
        {rec.only_in_ours != null && <> · only in Racklore {rec.only_in_ours}</>}
      </p>
      {rec.recent_missing.length > 0 && (
        <ul className="mt-1 text-xs text-ink">
          {rec.recent_missing.slice(0, 10).map((m) => <li key={String(m.key)} className="font-mono">{String(m.key)}</li>)}
        </ul>
      )}
    </div>
  );
}

function ResyncView({ out }: { out: ResyncResult }) {
  return (
    <section aria-label="Re-sync report" className="space-y-2 rounded-lg border border-line bg-surface-sunken px-4 py-3">
      <p className="text-sm font-medium text-ink">Re-synced: new records added, changed ones updated, nothing deleted.</p>
      <div className="grid gap-2 md:grid-cols-2">
        <ReconciliationView label="Before" rec={out.before} />
        <ReconciliationView label="After" rec={out.after} />
      </div>
    </section>
  );
}
