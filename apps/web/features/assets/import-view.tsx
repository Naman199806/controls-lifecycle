"use client";
import { useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { ErrorNotice } from "@/components/ui/error-notice";
import { JobProgress } from "@/components/ui/job-progress";
import {
  Badge, Button, ButtonLink, Card, CardHeader, CatalogNo, cx, Field, PageHeader, Select, Skeleton, Stat, Table, Td, Th,
} from "@/components/ui/primitives";
import { listPlants } from "@/features/plants/api";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import type { JobState } from "@/lib/types";
import { importAssets, previewAssets } from "./api";
import {
  aiStatusText, categoryLabel, defaultPlantId, categorySummary, FORMAT_LABELS, fileProblem, mappingProblems, PREVIEW_LIMIT, previewCells,
} from "./logic";
import { NameQuestions } from "@/features/add-files/name-questions";
import { MappingEditor } from "./mapping-editor";
import { ProposalList, UnmatchedAssets } from "./review-lists";
import { SAMPLE_CSV, SAMPLE_NAME } from "./sample";
import type { AssetFormat, AssetImport, AssetPreview, ImportOptions, PlannedRow, RejectedRow } from "./types";
import { useHandoff } from "@/features/add-files/use-handoff";

const SOURCES = [
  { label: "IBM Maximo", line: "ASSET list export (ASSETNUM, MANUFACTURER, LOCATION, PARENT…)" },
  { label: "SAP PM", line: "IE05 / IH08 equipment list, comma or semicolon separated" },
  { label: "Fiix", line: "Assets export (Code, Name, Make, Model…)" },
  { label: "Any other CSV or Excel", line: "Map the columns yourself" },
];

const KEEP = "keep";
type DeviceRow = NonNullable<AssetPreview["device_rows"]>[number];
const deviceMap = (rows: DeviceRow[], choiceOf: (d: DeviceRow) => string): Record<string, string> =>
  Object.fromEntries(rows.filter((d) => choiceOf(d) && choiceOf(d) !== KEEP).map((d) => [d.external_id, choiceOf(d)]));

const DEFAULT_OPTIONS: ImportOptions = { format: "auto", columnMap: {}, plantId: "", normalize: true };

export function AssetImportView() {
  const initialPlantId = useSearchParams()?.get("plant") ?? "";
  const input = useRef<HTMLInputElement>(null);
  const [opts, setOpts] = useState<ImportOptions>({ ...DEFAULT_OPTIONS, plantId: initialPlantId });
  const plants = useLoad(async () => {
    const list = await listPlants();
    setOpts((o) => ({ ...o, plantId: defaultPlantId(list, o.plantId) }));
    return list;
  }, []);
  const [over, setOver] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<AssetPreview | null>(null);
  const [loading, setLoading] = useState(false);
  const [importing, setImporting] = useState(false);
  const [job, setJob] = useState<JobState | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [result, setResult] = useState<AssetImport | null>(null);
  const [showMapping, setShowMapping] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  // PLC and drive rows: asset id -> what the person chose (undefined: the register's own suggestion).
  const [onMachine, setOnMachine] = useState<Record<string, string>>({});

  async function load(f: File, o: ImportOptions) {
    setLoading(true); setError(null);
    try {
      const p = await previewAssets(f, o);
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
    const next = { ...DEFAULT_OPTIONS, plantId: opts.plantId, normalize: opts.normalize };
    setFile(f); setResult(null); setPreview(null); setJob(null); setShowMapping(false); setOnMachine({});
    setOpts(next);
    load(f, next);
  }

  useHandoff("assets", choose, plants.data != null || plants.error != null);

  function change(next: ImportOptions) {
    setOpts(next);
    if (file) load(file, next);
  }

  async function runImport() {
    if (!file) return;
    setImporting(true); setError(null); setJob(null);
    try {
      setResult(await importAssets(file, opts, { onState: setJob }, deviceMap(devices, choiceOf)));
      setRefreshKey((k) => k + 1);
    } catch (e) {
      setJob((j) => (j ? "failed" : j));
      setError(e);
    } finally {
      setImporting(false);
    }
  }

  function reset() {
    setFile(null); setPreview(null); setResult(null); setJob(null); setError(null); setShowMapping(false);
    setOpts((o) => ({ ...DEFAULT_OPTIONS, plantId: o.plantId, normalize: o.normalize }));
    if (input.current) input.current.value = "";
  }

  const effectiveMap = preview ? { ...preview.column_map, ...opts.columnMap } : {};
  const problems = preview && (preview.needs_mapping || showMapping) ? mappingProblems(effectiveMap, preview.required_fields) : [];
  const canImport = !!preview && !preview.needs_mapping && preview.valid_rows > 0 && !loading && !importing && problems.length === 0;
  const busy = loading || importing;
  const devices = preview?.device_rows ?? [];
  const choiceOf = (d: DeviceRow) => onMachine[d.external_id] ?? d.suggested_parent ?? "";
  const unanswered = devices.filter((d) => !choiceOf(d)).length;
  const machineCount = preview ? preview.valid_rows - devices.filter((d) => choiceOf(d) && choiceOf(d) !== KEEP).length : 0;
  const partCount = preview ? preview.valid_rows - machineCount : 0;

  return (
    <div className="mx-auto max-w-[1400px] space-y-4">
      <PageHeader
        eyebrow="Installed base"
        title="Import an asset register"
        description="Bring in the equipment list from your maintenance system: compressors, robots, presses, gauges, every vendor. Clean rows become machines by fixed rules; messy rows get an AI suggestion that a person reviews. Racklore reads the export; it never writes to your CMMS."
      />

      {result ? (
        <ResultCard result={result} onAgain={reset} />
      ) : (
        <Card>
          <CardHeader title="1. Add an equipment export" subtitle="A CSV or Excel (.xlsx) file. The format is detected from its column headers." />
          <div className="space-y-3 px-4 py-3">
            <div
              role="button"
              tabIndex={0}
              aria-label={file ? `${file.name} Drop another file to replace it` : "Drop an asset register here or browse your computer"}
              aria-disabled={busy}
              onDragOver={(e) => { e.preventDefault(); setOver(true); }}
              onDragLeave={() => setOver(false)}
              onDrop={(e) => { e.preventDefault(); setOver(false); choose(e.dataTransfer.files[0]); }}
              onClick={() => input.current?.click()}
              onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.current?.click(); } }}
              className={cx(
                "flex min-h-40 flex-col items-center justify-center gap-1 rounded-lg border-2 border-dashed px-4 py-6 text-center transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent",
                over ? "border-accent bg-accent-soft" : "border-line-strong bg-surface-sunken",
                busy ? "cursor-progress opacity-70" : "cursor-pointer hover:border-accent",
              )}
            >
              <p className="text-base font-semibold text-ink">
                {file ? <span className="font-mono text-sm">{file.name}</span> : "Drop an asset register here"}
              </p>{" "}
              <p className="text-sm text-ink-muted">
                {file ? "Drop another file to replace it" : <>or <span className="font-medium text-accent-strong underline underline-offset-2">browse your computer</span></>}
              </p>
            </div>
            <input ref={input} type="file" accept=".csv,.txt,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                className="hidden" aria-label="Asset register file" onChange={(e) => choose(e.target.files?.[0])} />
            <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4" aria-label="Supported exports">
              {SOURCES.map((s) => (
                <li key={s.label} className="rounded-md border border-line px-3 py-2">
                  <p className="text-sm font-semibold text-ink">{s.label}</p>
                  <p className="mt-0.5 text-xs text-ink-muted">{s.line}</p>
                </li>
              ))}
            </ul>
            <div className="grid gap-3 border-t border-line pt-3 sm:grid-cols-2">
              <Field label="Import into plant" hint="Lines are created from the register's locations inside this plant.">
                <Select value={opts.plantId} disabled={busy} onChange={(e) => setOpts({ ...opts, plantId: e.target.value })}>
                  <option value="">New plant: Asset register</option>
                  {(plants.data ?? []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                </Select>
              </Field>
              <label className="flex min-h-10 items-center gap-2 self-end text-sm text-ink">
                <input type="checkbox" className="size-4 accent-[var(--color-accent)]" checked={opts.normalize} disabled={busy}
                  onChange={(e) => setOpts({ ...opts, normalize: e.target.checked })} />
                Suggest manufacturer, model and category for messy rows (AI, reviewed by a person)
              </label>
            </div>
            {!API_CONFIGURED && !file && (
              <div className="flex flex-wrap items-center gap-3 border-t border-line pt-3">
                <Button onClick={() => choose(new File([SAMPLE_CSV], SAMPLE_NAME, { type: "text/csv" }))}>Try sample register</Button>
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
                <Select value={opts.format} disabled={busy}
                  onChange={(e) => change({ ...opts, format: e.target.value as AssetFormat | "auto", columnMap: {} })}>
                  <option value="auto">Auto-detect</option>
                  {preview.formats.map((f) => <option key={f.name} value={f.name}>{FORMAT_LABELS[f.name]}</option>)}
                </Select>
              </Field>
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
                  value={effectiveMap} disabled={busy} onChange={(m) => setOpts((o) => ({ ...o, columnMap: m }))} />
                {problems.length > 0 ? (
                  <ul className="mt-3 list-disc space-y-0.5 pl-5 text-xs text-ink-muted">{problems.map((p) => <li key={p}>{p}</li>)}</ul>
                ) : (
                  <div className="mt-3">
                    <Button onClick={() => change({ ...opts, columnMap: effectiveMap, format: opts.format === "auto" && !preview.detected_format ? "generic" : opts.format })}
                      disabled={loading}>{loading ? "Checking…" : "Apply mapping"}</Button>
                  </div>
                )}
              </div>
            )}

            <PreviewRows preview={preview} />

            {!preview.needs_mapping && (
              <>
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 sm:gap-4">
                  <Stat label="Rows read" value={preview.total_rows} />
                  <Stat label="Mapped by fixed rules" value={preview.clean_rows} />
                  <Stat label="Need a suggestion" value={preview.needs_review_rows} tone={preview.needs_review_rows ? "accent" : undefined} />
                  <Stat label="Rejected" value={preview.rejected.length} tone={preview.rejected.length ? "danger" : undefined} />
                </div>
                <PlanSummary preview={preview} />
                {devices.length > 0 && (
                  <DeviceRows devices={devices} machines={preview.machine_rows ?? []} choiceOf={choiceOf} disabled={busy}
                    onChoose={(id, v) => setOnMachine((m) => ({ ...m, [id]: v }))} />
                )}
                <NameQuestions kind="line" names={preview.lines.filter((l) => l !== "Unassigned assets")} plantId={opts.plantId || undefined} />
                <NameQuestions kind="machine" names={(preview.machine_rows ?? []).map((r) => r[1])} plantId={opts.plantId || undefined} />
              </>
            )}
            {preview.rejected.length > 0 && <RejectedList rows={preview.rejected} title="Rows that will not be imported" />}

            <JobProgress state={job} />
            {error != null && <ErrorNotice error={error} />}
            <div className="flex flex-wrap items-center gap-2 border-t border-line pt-3">
              <Button variant="primary" onClick={runImport} disabled={!canImport || unanswered > 0}>
                {importing ? "Importing…" : preview.needs_mapping ? "Import machines" : `Import ${machineCount} machine${machineCount === 1 ? "" : "s"}${partCount ? ` and ${partCount} device${partCount === 1 ? "" : "s"}` : ""}`}
              </Button>
              <Button variant="ghost" onClick={reset} disabled={importing}>Choose another file</Button>
              {unanswered > 0 && <span className="text-xs text-ink-muted">Say which machine each PLC and drive is part of.</span>}
              {preview.needs_mapping && <span className="text-xs text-ink-muted">Map the columns and apply the mapping to continue.</span>}
            </div>
          </div>
        </Card>
      ))}

      <ProposalList refreshKey={refreshKey} onAccepted={() => setRefreshKey((k) => k + 1)} />
      <UnmatchedAssets refreshKey={refreshKey} />
    </div>
  );
}

function FormatBadge({ preview }: { preview: AssetPreview }) {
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

function PreviewRows({ preview }: { preview: AssetPreview }) {
  const { headers, rows } = preview;
  if (!rows.length) return <p className="text-sm text-ink-muted">The file has a header row but no data rows.</p>;
  return (
    <section aria-label="File preview">
      <h3 className="mb-2 text-sm font-semibold text-ink">Preview</h3>
      <div className="hidden max-h-[24rem] overflow-auto rounded-md border border-line md:block">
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
        {rows.slice(0, 3).map((r) => (
          <li key={String(r.row_number)} className="rounded-md border border-line px-3 py-2">
            <p className="text-xs font-medium text-ink-faint">Row {r.row_number}</p>
            <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-xs">
              {previewCells(r, headers).map((c, i) => c ? (
                <div key={i} className="contents"><dt className="text-ink-muted">{headers[i]}</dt><dd className="break-words text-ink">{c}</dd></div>
              ) : null)}
            </dl>
          </li>
        ))}
        {rows.length > 3 && <li className="text-xs text-ink-muted">Showing 3 of the first {rows.length} rows on a small screen.</li>}
      </ul>
    </section>
  );
}

/** What the import will create: lines, categories, and each row's machine (fixed rule or needs a suggestion). */
function PlanSummary({ preview }: { preview: AssetPreview }) {
  return (
    <section aria-label="What will be created" className="space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="font-semibold text-ink">Lines</span>
        {preview.lines.map((l) => <Badge key={l}>{l}</Badge>)}
      </div>
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="font-semibold text-ink">Categories</span>
        {categorySummary(preview.categories).map((c) => <Badge key={c.key} tone={c.key === "other" ? "accent" : "neutral"}>{c.label} · {c.count}</Badge>)}
      </div>
      <div className="hidden overflow-auto rounded-md border border-line md:block">
        <Table>
          <thead>
            <tr><Th className="text-right">Row</Th><Th>Asset</Th><Th>Machine</Th><Th>Line</Th><Th>Manufacturer</Th><Th>Model</Th><Th>Category</Th><Th>Mapping</Th></tr>
          </thead>
          <tbody>
            {preview.planned.map((p) => (
              <tr key={p.row}>
                <Td className="text-right tabular-nums text-ink-faint">{p.row}</Td>
                <Td className="whitespace-nowrap font-mono text-xs">{p.external_id}</Td>
                <Td className="max-w-56 truncate" title={p.name}>{p.name}</Td>
                <Td className="whitespace-nowrap">{p.line ?? <span className="text-ink-faint">Unassigned</span>}</Td>
                <Td className="whitespace-nowrap">{p.manufacturer ?? <span className="text-ink-faint">—</span>}</Td>
                <Td className="whitespace-nowrap">{p.model ? <CatalogNo>{p.model}</CatalogNo> : <span className="text-ink-faint">—</span>}</Td>
                <Td className="whitespace-nowrap" title={p.category_reason}>{categoryLabel(p.category)}</Td>
                <Td><PlanBadge p={p} /></Td>
              </tr>
            ))}
          </tbody>
        </Table>
      </div>
      <ul className="space-y-2 md:hidden">
        {preview.planned.slice(0, 6).map((p) => (
          <li key={p.row} className="rounded-md border border-line px-3 py-2">
            <div className="flex items-start justify-between gap-2">
              <p className="text-sm font-medium text-ink">{p.name}</p>
              <PlanBadge p={p} />
            </div>
            <p className="mt-0.5 text-xs text-ink-muted">
              <span className="font-mono">{p.external_id}</span> · {p.line ?? "Unassigned"} · {categoryLabel(p.category)}
            </p>
            {(p.manufacturer || p.model) && <p className="mt-0.5 text-xs text-ink">{p.manufacturer} {p.model && <CatalogNo>{p.model}</CatalogNo>}</p>}
          </li>
        ))}
      </ul>
    </section>
  );
}

/** PLC and drive rows are parts of a machine. The person says which, or keeps one as a machine. */
function DeviceRows({ devices, machines, choiceOf, onChoose, disabled }: {
  devices: DeviceRow[]; machines: string[][]; choiceOf: (d: DeviceRow) => string;
  onChoose: (externalId: string, value: string) => void; disabled: boolean;
}) {
  return (
    <section aria-label="PLC and drive rows" className="space-y-2">
      <h3 className="text-sm font-semibold text-ink">PLC and drive rows: which machine is each part of?</h3>
      <ul className="divide-y divide-line rounded-md border border-line">
        {devices.map((d) => (
          <li key={d.external_id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-sm">
            <span className="text-ink"><span className="font-mono text-xs">{d.external_id}</span> {d.name}</span>
            <Select aria-label={`Machine for ${d.external_id}`} className="h-10 w-full sm:w-72" value={choiceOf(d)} disabled={disabled}
              onChange={(e) => onChoose(d.external_id, e.target.value)}>
              <option value="">Choose a machine</option>
              {machines.map(([id, name]) => <option key={id} value={id}>Part of {name}</option>)}
              <option value={KEEP}>Keep as its own machine</option>
            </Select>
          </li>
        ))}
      </ul>
    </section>
  );
}

function PlanBadge({ p }: { p: PlannedRow }) {
  return p.clean
    ? <Badge tone="success">Fixed rule</Badge>
    : <span title={p.review_reasons.join("; ")}><Badge tone="accent">Needs suggestion</Badge></span>;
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

function ResultCard({ result, onAgain }: { result: AssetImport; onAgain: () => void }) {
  return (
    <Card>
      <CardHeader title="Import complete" subtitle={<><span className="font-mono">{result.filename}</span> · {FORMAT_LABELS[result.format]}</>} />
      <div className="space-y-3 px-4 py-3">
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-5 sm:gap-4">
          <Stat label="Machines created" value={result.machines_created} hint={`of ${result.total_rows} rows`} />
          <Stat label="Machines updated" value={result.machines_updated} hint="same asset ID as before" />
          <Stat label="Lines created" value={result.lines_created} />
          {!!result.devices_added && <Stat label="Devices added" value={result.devices_added} hint="PLC and drive rows" />}
          <Stat label="Waiting for review" value={result.proposals} tone={result.proposals ? "accent" : undefined} hint="AI suggestions" />
          <Stat label="Rejected" value={result.rejected_rows} tone={result.rejected_rows ? "danger" : undefined} />
        </div>
        <p className="text-sm text-ink">{aiStatusText(result.ai_status, result.proposals, result.needs_review_rows)}</p>
        {result.rejected.length > 0 && <RejectedList rows={result.rejected} title="Rejected rows (not imported)" />}
        <p className="text-xs text-ink-muted">Each machine keeps its asset ID, source file and row, so a later export updates it instead of adding a copy.</p>
        <div className="flex flex-wrap gap-2">
          {result.proposals > 0 && <ButtonLink variant="primary" href="/review">Open review queue</ButtonLink>}
          {result.plant_id && <ButtonLink href={`/plants/${result.plant_id}`}>View plant</ButtonLink>}
          <Button onClick={onAgain}>Import another file</Button>
        </div>
      </div>
    </Card>
  );
}
