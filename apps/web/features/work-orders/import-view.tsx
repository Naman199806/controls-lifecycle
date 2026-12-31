"use client";
import { useRef, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { JobProgress } from "@/components/ui/job-progress";
import {
  Badge, Button, Card, CardHeader, cx, Field, PageHeader, Select, Skeleton, Stat, Table, Td, Th,
} from "@/components/ui/primitives";
import { API_CONFIGURED } from "@/lib/api";
import type { JobState } from "@/lib/types";
import { importWorkOrders, previewWorkOrders } from "./api";
import { FORMAT_LABELS, fileProblem, mappingProblems, PREVIEW_LIMIT, previewCells } from "./logic";
import { MappingEditor } from "./mapping-editor";
import { ReadingNotes } from "@/features/reading/notes";
import { SAMPLE_NAME, SAMPLE_CSV } from "./sample";
import type { ImportOptions, RejectedRow, WorkOrderFormat, WorkOrderImport, WorkOrderPreview } from "./types";
import { UnmatchedList } from "./unmatched-list";
import { useHandoff } from "@/features/add-files/use-handoff";

const SOURCES = [
  { label: "IBM Maximo", line: "Work order list export (WONUM, ASSETNUM, WORKTYPE…)" },
  { label: "SAP PM", line: "IW39 / IW49 order list, comma or semicolon separated" },
  { label: "Fiix", line: "Work orders export (Work Order Code, Asset, Maintenance Type…)" },
  { label: "Any other CSV", line: "Map the columns yourself" },
];

const DEFAULT_OPTIONS: ImportOptions = { format: "auto", columnMap: {} };

export function ImportView() {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [opts, setOpts] = useState<ImportOptions>(DEFAULT_OPTIONS);
  const [preview, setPreview] = useState<WorkOrderPreview | null>(null);
  const [loading, setLoading] = useState(false);
  const [importing, setImporting] = useState(false);
  const [job, setJob] = useState<JobState | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [result, setResult] = useState<WorkOrderImport | null>(null);
  const [showMapping, setShowMapping] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);

  async function load(f: File, o: ImportOptions) {
    setLoading(true); setError(null);
    try {
      const p = await previewWorkOrders(f, o);
      setPreview(p);
      if (p.needs_mapping) {
        setShowMapping(true);
        setOpts((cur) => ({ ...cur, columnMap: { ...p.column_map, ...cur.columnMap } }));
      }
    } catch (e) {
      setError(e);
    } finally {
      setLoading(false);
    }
  }

  function choose(f: File | undefined) {
    if (!f || loading || importing) return;
    const problem = fileProblem(f);
    if (problem) { setError(new Error(problem)); return; }
    setFile(f); setResult(null); setPreview(null); setJob(null); setShowMapping(false);
    setOpts(DEFAULT_OPTIONS);
    load(f, DEFAULT_OPTIONS);
  }

  useHandoff("work_orders", choose);

  function change(next: ImportOptions) {
    setOpts(next);
    if (file) load(file, next);
  }

  async function runImport() {
    if (!file) return;
    setImporting(true); setError(null); setJob(null);
    try {
      setResult(await importWorkOrders(file, opts, { onState: setJob }));
      setRefreshKey((k) => k + 1);
    } catch (e) {
      setJob((j) => (j ? "failed" : j));
      setError(e);
    } finally {
      setImporting(false);
    }
  }

  function reset() {
    setFile(null); setPreview(null); setResult(null); setJob(null); setError(null); setOpts(DEFAULT_OPTIONS); setShowMapping(false);
    if (input.current) input.current.value = "";
  }

  const effectiveMap = preview ? { ...preview.column_map, ...opts.columnMap } : {};
  const problems = preview && (preview.needs_mapping || showMapping) ? mappingProblems(effectiveMap, preview.required_fields) : [];
  const canImport = !!preview && !preview.needs_mapping && preview.valid_rows > 0 && !loading && !importing && problems.length === 0;

  return (
    <div className="mx-auto max-w-[1400px] space-y-4">
      <PageHeader
        eyebrow="Maintenance history"
        title="Import work orders"
        description="Bring in work orders exported from your CMMS so failure history and downtime count toward each device's risk. Racklore reads the export; it never writes to your CMMS."
      />

      {result ? (
        <ResultCard result={result} onAgain={reset} />
      ) : (
        <Card>
          <CardHeader title="1. Add a CMMS export" subtitle="A CSV file of work orders. The format is detected from its column headers." />
          <div className="space-y-3 px-4 py-3">
            <div
              role="button"
              tabIndex={0}
              aria-label={file ? `${file.name} Drop another file to replace it` : "Drop a work-order CSV here or browse your computer"}
              aria-disabled={loading || importing}
              onDragOver={(e) => { e.preventDefault(); setOver(true); }}
              onDragLeave={() => setOver(false)}
              onDrop={(e) => { e.preventDefault(); setOver(false); choose(e.dataTransfer.files[0]); }}
              onClick={() => input.current?.click()}
              onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.current?.click(); } }}
              className={cx(
                "flex min-h-40 flex-col items-center justify-center gap-1 rounded-lg border-2 border-dashed px-4 py-6 text-center transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent",
                over ? "border-accent bg-accent-soft" : "border-line-strong bg-surface-sunken",
                loading || importing ? "cursor-progress opacity-70" : "cursor-pointer hover:border-accent",
              )}
            >
              <p className="text-base font-semibold text-ink">
                {file ? <span className="font-mono text-sm">{file.name}</span> : "Drop a work-order CSV here"}
              </p>{" "}
              <p className="text-sm text-ink-muted">
                {file ? "Drop another file to replace it" : <>or <span className="font-medium text-accent-strong underline underline-offset-2">browse your computer</span></>}
              </p>
            </div>
            <input ref={input} type="file" accept=".csv,.txt,text/csv" className="hidden" aria-label="Work-order CSV file"
                onChange={(e) => choose(e.target.files?.[0])} />
            <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4" aria-label="Supported exports">
              {SOURCES.map((s) => (
                <li key={s.label} className="rounded-md border border-line px-3 py-2">
                  <p className="text-sm font-semibold text-ink">{s.label}</p>
                  <p className="mt-0.5 text-xs text-ink-muted">{s.line}</p>
                </li>
              ))}
            </ul>
            {!API_CONFIGURED && !file && (
              <div className="flex flex-wrap items-center gap-3 border-t border-line pt-3">
                <Button onClick={() => choose(new File([SAMPLE_CSV], SAMPLE_NAME, { type: "text/csv" }))}>Try sample export</Button>
                <span className="text-xs text-ink-muted">A synthetic Maximo export. Mock mode: nothing leaves your browser.</span>
              </div>
            )}
            {error != null && !preview && <ErrorNotice error={error} />}
          </div>
        </Card>
      )}

      {!result && file && (loading && !preview ? <PreviewSkeleton /> : preview && (
        <Card>
          <CardHeader
            title="2. Check the file"
            subtitle={`The first ${Math.min(PREVIEW_LIMIT, preview.rows.length)} rows as read. Nothing is saved until you import.`}
            actions={<FormatBadge preview={preview} />}
          />
          <div className="space-y-4 px-4 py-3">
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              <Field label="Format" hint={preview.detected_format ? `Detected from headers: ${FORMAT_LABELS[preview.detected_format]}` : "Not detected: map the columns below"}>
                <Select value={opts.format} disabled={loading || importing}
                  onChange={(e) => change({ ...opts, format: e.target.value as WorkOrderFormat | "auto", columnMap: {} })}>
                  <option value="auto">Auto-detect</option>
                  {preview.formats.map((f) => <option key={f.name} value={f.name}>{f.label}</option>)}
                </Select>
              </Field>
              <label className="flex min-h-10 items-center gap-2 self-end text-sm text-ink">
                <input type="checkbox" className="size-4 accent-[var(--color-accent)]" checked={opts.dayFirst ?? preview.readings?.some((r) => r.chosen === "day_first") ?? false} disabled={loading || importing}
                  onChange={(e) => change({ ...opts, dayFirst: e.target.checked })} />
                Dates are written day/month/year
              </label>
              {!preview.needs_mapping && !showMapping && (
                <div className="self-end">
                  <Button variant="ghost" onClick={() => { setShowMapping(true); setOpts((o) => ({ ...o, columnMap: { ...preview.column_map } })); }}>
                    Edit column mapping
                  </Button>
                </div>
              )}
            </div>

            {(preview.needs_mapping || showMapping) && (
              <div className="rounded-md border border-line bg-surface-sunken px-3 py-3">
                <MappingEditor fields={preview.fields} required={preview.required_fields} headers={preview.headers}
                  value={effectiveMap} disabled={loading || importing}
                  onChange={(m) => setOpts((o) => ({ ...o, columnMap: m }))} />
                {problems.length > 0 ? (
                  <ul className="mt-3 list-disc space-y-0.5 pl-5 text-xs text-ink-muted">{problems.map((p) => <li key={p}>{p}</li>)}</ul>
                ) : (
                  <div className="mt-3">
                    <Button onClick={() => change({ ...opts, format: opts.format === "auto" && !preview.detected_format ? "generic" : opts.format })}
                      disabled={loading}>{loading ? "Checking…" : "Apply mapping"}</Button>
                  </div>
                )}
              </div>
            )}

            <ReadingNotes readings={preview.readings} disabled={loading || importing}
              onSwitch={(s) => change({ ...opts, ...(s.decimal ? { decimal: s.decimal } : { dayFirst: s.dateOrder === "day_first" }) })} />

            <PreviewRows preview={preview} />

            {!preview.needs_mapping && (
              <div className="grid grid-cols-3 gap-2 sm:gap-4">
                <Stat label="Rows read" value={preview.total_rows} />
                <Stat label="Ready to import" value={preview.valid_rows} />
                <Stat label="Rejected" value={preview.rejected.length} tone={preview.rejected.length ? "danger" : undefined} />
              </div>
            )}
            {preview.rejected.length > 0 && <RejectedList rows={preview.rejected} title="Rows that will not be imported" />}

            <JobProgress state={job} />
            {error != null && <ErrorNotice error={error} />}
            <div className="flex flex-wrap items-center gap-2 border-t border-line pt-3">
              <Button variant="primary" onClick={runImport} disabled={!canImport}>
                {importing ? "Importing…" : preview.needs_mapping ? "Import work orders" : `Import ${preview.valid_rows} work order${preview.valid_rows === 1 ? "" : "s"}`}
              </Button>
              <Button variant="ghost" onClick={reset} disabled={importing}>Choose another file</Button>
              {preview.needs_mapping && <span className="text-xs text-ink-muted">Map the columns and apply the mapping to continue.</span>}
            </div>
          </div>
        </Card>
      ))}

      <UnmatchedList refreshKey={refreshKey} />
    </div>
  );
}

function FormatBadge({ preview }: { preview: WorkOrderPreview }) {
  if (preview.detected_format) return <Badge tone="success">{FORMAT_LABELS[preview.detected_format]}</Badge>;
  return <Badge tone="accent">Format not detected</Badge>;
}

function PreviewSkeleton() {
  return (
    <Card aria-busy="true" aria-label="Reading the file">
      <CardHeader title="2. Check the file" subtitle="Reading the headers and the first rows…" />
      <div className="space-y-2 px-4 py-3">{[0, 1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-8" />)}</div>
    </Card>
  );
}

function PreviewRows({ preview }: { preview: WorkOrderPreview }) {
  const { headers, rows } = preview;
  if (!rows.length) return <p className="text-sm text-ink-muted">The file has a header row but no data rows.</p>;
  return (
    <section aria-label="File preview">
      <h3 className="mb-2 text-sm font-semibold text-ink">Preview</h3>
      <div className="hidden max-h-[28rem] overflow-auto rounded-md border border-line md:block">
        <Table>
          <thead className="sticky top-0 bg-surface">
            <tr><Th className="text-right">Row</Th>{headers.map((h) => <Th key={h} className="whitespace-nowrap">{h}</Th>)}</tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={String(r.row_number)}>
                <Td className="text-right tabular-nums text-ink-faint">{r.row_number}</Td>
                {previewCells(r, headers).map((c, i) => <Td key={i} className="max-w-64 truncate whitespace-nowrap" title={c}>{c}</Td>)}
              </tr>
            ))}
          </tbody>
        </Table>
      </div>
      <ul className="space-y-2 md:hidden">
        {rows.slice(0, 5).map((r) => (
          <li key={String(r.row_number)} className="rounded-md border border-line px-3 py-2">
            <p className="text-xs font-medium text-ink-faint">Row {r.row_number}</p>
            <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-xs">
              {previewCells(r, headers).map((c, i) => c ? (
                <div key={i} className="contents"><dt className="text-ink-muted">{headers[i]}</dt><dd className="break-words text-ink">{c}</dd></div>
              ) : null)}
            </dl>
          </li>
        ))}
        {rows.length > 5 && <li className="text-xs text-ink-muted">Showing 5 of the first {rows.length} rows on a small screen.</li>}
      </ul>
    </section>
  );
}

function RejectedList({ rows, title }: { rows: RejectedRow[]; title: string }) {
  return (
    <div className="rounded-md border border-danger/30 bg-danger-soft px-3 py-2">
      <p className="text-sm font-medium text-danger">{title}</p>
      <ul className="mt-1 max-h-48 space-y-0.5 overflow-auto text-xs text-ink">
        {rows.map((r) => <li key={r.row}><span className="tabular-nums font-medium">Row {r.row}:</span> {r.reason}</li>)}
      </ul>
    </div>
  );
}

function ResultCard({ result, onAgain }: { result: WorkOrderImport; onAgain: () => void }) {
  return (
    <Card>
      <CardHeader title="Import complete"
        subtitle={<><span className="font-mono">{result.filename}</span> · {FORMAT_LABELS[result.format]}</>} />
      <div className="space-y-3 px-4 py-3">
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 sm:gap-4">
          <Stat label="Imported" value={result.imported_rows} hint={`of ${result.total_rows} rows`} />
          <Stat label="Matched" value={result.matched_rows} hint="to a machine or device" />
          <Stat label="Needs review" value={result.unmatched_rows} tone={result.unmatched_rows ? "accent" : undefined} />
          <Stat label="Rejected" value={result.rejected_rows} tone={result.rejected_rows ? "danger" : undefined} />
        </div>
        {result.rejected.length > 0 && <RejectedList rows={result.rejected} title="Rejected rows (not imported)" />}
        <p className="text-xs text-ink-muted">
          Each work order keeps its source file and row. Failures from the last 24 months now count toward the risk score of the matched devices.
        </p>
        <div className="flex flex-wrap gap-2">
          {result.unmatched_rows > 0 && <Button variant="primary" onClick={() => document.getElementById("unmatched")?.scrollIntoView({ behavior: "smooth" })}>Review unmatched</Button>}
          <Button onClick={onAgain}>Import another file</Button>
        </div>
      </div>
    </Card>
  );
}
