"use client";
/**
 * Bring any table (brief 145): a stop log in Excel, a SQL Server query result, an MES report. Upload it as it is or
 * paste the rows; fixed rules place the columns, the AI proposes only for what is left (labelled, needs review),
 * a person confirms every column against the first 20 rows as they will be stored, and every skipped row is listed
 * with its reason. Next week's export of the same shape imports with no questions. We never connect to the plant's
 * database and nothing is written back to any plant system.
 */
import { useMemo, useState } from "react";
import { UnsavedGuard } from "@/components/form";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, ButtonLink, Card, Field, Input, Select, Skeleton, Stat, Table, Td, Th, cx } from "@/components/ui/primitives";
import { importTable, previewTable } from "./api";
import { ReadingNotes, type Switched } from "@/features/reading/notes";
import { TemplatePicker } from "./template-picker";
import { NameQuestions } from "@/features/add-files/name-questions";
import type { ImportTemplate } from "@/features/pilot-ready/types";
import { explainMissing, plainImportError } from "../ingest/hub-logic";
import { recordImport } from "../ingest/hub-store";
import {
  LOCALES, allRowsLabel, applyEdits, blockers, cell, fieldOptions, mappingOf, originLabel, personalDataColumns, plural, previewColumns, rowsLabel, savedNote,
  summaryLine,
} from "./logic";
import type { TableImportColumn, TableImportPreview, TableImportResult, TableTarget } from "./types";

type Mode = "file" | "paste";

export function TableImportView({ lineId, lineName }: { lineId: string; lineName?: string | null }) {
  const [mode, setMode] = useState<Mode>("file");
  const [file, setFile] = useState<File | null>(null);
  const [text, setText] = useState("");
  const [sourceName, setSourceName] = useState("");
  const [locale, setLocale] = useState("en-US");
  const [target, setTarget] = useState<TableTarget | null>(null);
  const [sheet, setSheet] = useState<string | null>(null);
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [ideal, setIdeal] = useState<number | null>(null);
  const [checked, setChecked] = useState(false);
  const [template, setTemplate] = useState<ImportTemplate | null>(null);
  const [preview, setPreview] = useState<TableImportPreview | null>(null);
  const [result, setResult] = useState<TableImportResult | null>(null);
  const [busy, setBusy] = useState<"read" | "import" | null>(null);
  const [picked, setPicked] = useState<Switched>({});
  const [error, setError] = useState<unknown>(null);

  const name = sourceName.trim() || file?.name || "Pasted query result";
  const input = (extra: { target?: TableTarget | null; sheet?: string | null; mapping?: Record<string, string> | null } & Switched = {}) => ({
    file: mode === "file" ? file : null, text: mode === "paste" ? text : undefined, sourceName: name, locale,
    target: extra.target !== undefined ? extra.target : target, sheet: extra.sheet !== undefined ? extra.sheet : sheet,
    mapping: extra.mapping !== undefined ? extra.mapping : (Object.keys(edits).length ? edits : null),
    idealCycleSeconds: ideal, ...picked, ...extra,
  });

  async function read(extra: Parameters<typeof input>[0] = {}) {
    setBusy("read"); setError(null); setResult(null); setChecked(false);
    try { setPreview(await previewTable(lineId, input(extra))); } catch (e) {
      const message = plainImportError(e);
      setError(message);
      recordImport({ source: "stops", file: name, result: "failed", rowsIn: 0, rowsSkipped: 0, message });
    } finally { setBusy(null); }
  }

  const columns: TableImportColumn[] = useMemo(() => (preview ? applyEdits(preview.columns, edits) : []), [preview, edits]);
  const open = preview ? blockers(preview, columns, { checked, idealCycle: ideal }) : [];
  const canImport = preview != null && open.length === 0 && busy == null;

  async function doImport() {
    if (!preview) return;
    setBusy("import"); setError(null);
    try {
      const r = await importTable(lineId, input({ target: preview.target, sheet: preview.file.sheet,
        mapping: preview.no_questions && !Object.keys(edits).length ? null : mappingOf(columns) }));
      setResult(r);
      recordImport({ source: r.target === "work_orders" ? "work_orders" : "stops", file: name, result: "ok", rowsIn: r.imported,
        rowsSkipped: r.summary.skipped, message: r.summary.skipped ? summaryLine(r.summary, true) : undefined,
        preview: { summary: summaryLine(r.summary, true), columns: columns.map((c) => ({ header: c.header, field: c.field ?? "notes" })),
          rows: preview.preview_rows.slice(0, 5) } });
    } catch (e) {
      const message = plainImportError(e);
      setError(message);
      recordImport({ source: "stops", file: name, result: "failed", rowsIn: 0, rowsSkipped: 0, message });
    } finally { setBusy(null); }
  }

  function choose(header: string, field: string) {
    setEdits((e) => ({ ...e, [header]: field }));
    setChecked(false);
  }

  const hasInput = mode === "file" ? file != null : text.trim().length > 0;

  return (
    <div className="space-y-4">
      {/* Column choices the person made are lost on leaving until the import runs (brief 252). */}
      <UnsavedGuard dirty={Object.keys(edits).length > 0 && !result} />
      <Card className="px-4 py-4 sm:px-6">
        <h2 className="text-sm font-semibold text-ink">1. The table, as you have it</h2>
        <p className="mt-1 text-sm text-ink-muted">
          An Excel stop log, a CSV saved from a SQL query, an MES report. Title rows, merged headers, totals and blank lines are fine.
          We read the file and keep nothing else; we never connect to your database.
        </p>
        <div role="tablist" aria-label="How to bring the table" className="mt-3 inline-flex rounded-md border border-line bg-surface-sunken p-0.5">
          {(["file", "paste"] as Mode[]).map((m) => (
            <button key={m} role="tab" type="button" aria-selected={mode === m} onClick={() => setMode(m)}
              className={cx("h-10 rounded px-3 text-sm font-medium md:h-8 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
                mode === m ? "bg-surface text-ink shadow-card" : "text-ink-muted hover:text-ink")}>
              {m === "file" ? "Upload a file" : "Paste a query result"}
            </button>
          ))}
        </div>
        <div className="mt-3 grid gap-3 md:grid-cols-3">
          <div className="md:col-span-2">
            {mode === "file" ? (
              <Field label="File (CSV, TSV or Excel .xlsx, up to 20 MB)" hint="Every sheet of a workbook is read; you pick the one with the stops.">
                <Input type="file" accept=".csv,.tsv,.txt,.xlsx,.xlsm" className="py-1.5"
                  onChange={(e) => { setFile(e.target.files?.[0] ?? null); setPreview(null); setEdits({}); }} />
              </Field>
            ) : (
              <Field label="Rows copied from SQL Server Management Studio, a dashboard or a sheet" hint="Copy with headers. Grid copies are tab separated; results to text work too.">
                <textarea value={text} onChange={(e) => { setText(e.target.value); setPreview(null); setEdits({}); }} rows={6}
                  className="w-full rounded-md border border-line-strong bg-surface px-3 py-2 font-mono text-sm text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none"
                  placeholder={"EquipmentName\tStartTime\tEndTime\tStopReason\nFILLER_01\t2026-11-02 06:10\t2026-11-02 06:40\tBowl low level"} />
              </Field>
            )}
          </div>
          <div className="space-y-3">
            <TemplatePicker value={template?.key ?? ""} onPick={(t) => { setTemplate(t); if (t) { setSourceName(t.source_name); setTarget(t.target); } setPreview(null); setEdits({}); }} />
            <Field label="Source name" hint="The same name next week reuses your confirmed columns.">
              <Input value={sourceName} onChange={(e) => setSourceName(e.target.value)} placeholder={file?.name ?? "Line 3 stop log"} />
            </Field>
            <Field label="How the plant writes dates">
              <Select value={locale} onChange={(e) => setLocale(e.target.value)}>
                {LOCALES.map((l) => <option key={l.value} value={l.value}>{l.label}</option>)}
              </Select>
            </Field>
          </div>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button variant="primary" className="h-10" disabled={!hasInput || busy != null}
            onClick={() => { setEdits({}); read(template ? { mapping: template.mapping, target: template.target } : { mapping: null }); }}>
            {busy === "read" ? "Reading…" : "Read table"}
          </Button>
          <span className="text-xs text-ink-faint">Read only. Nothing is imported until you confirm.</span>
        </div>
      </Card>

      {error != null && <ErrorNotice error={error} />}
      {busy === "read" && !preview && <Card className="space-y-2 px-4 py-4"><Skeleton className="h-5 w-1/3" /><Skeleton className="h-24 w-full" /></Card>}

      {preview && !result && (
        <PreviewPanel lineId={lineId} p={preview} columns={columns} lineName={lineName} busy={busy} ideal={ideal} setIdeal={setIdeal}
          checked={checked} setChecked={setChecked} open={open} canImport={canImport} onImport={doImport} onChoose={choose}
          onTarget={(t) => { setTarget(t); setEdits({}); read({ target: t, mapping: null }); }}
          onSheet={(s) => { setSheet(s); setEdits({}); read({ sheet: s, mapping: null }); }}
          onRefresh={() => read()} onReading={(s) => { setPicked((p) => ({ ...p, ...s })); void read(s); }} />
      )}

      {result && <ResultPanel r={result} lineId={lineId} onAnother={() => { setResult(null); setPreview(null); setFile(null); setText(""); setEdits({}); }} />}
    </div>
  );
}

function PreviewPanel({ lineId, p, columns, lineName, busy, ideal, setIdeal, checked, setChecked, open, canImport, onImport, onChoose,
  onTarget, onSheet, onRefresh, onReading }: { lineId: string;
  onReading: (s: Switched) => void;
  p: TableImportPreview; columns: TableImportColumn[]; lineName?: string | null; busy: "read" | "import" | null;
  ideal: number | null; setIdeal: (n: number | null) => void; checked: boolean; setChecked: (b: boolean) => void;
  open: string[]; canImport: boolean; onImport: () => void; onChoose: (h: string, f: string) => void;
  onTarget: (t: TableTarget) => void; onSheet: (s: string) => void; onRefresh: () => void;
}) {
  const options = fieldOptions(p.fields);
  const note = savedNote(p);
  const review = p.machines.filter((m) => m.status === "review" || m.status === "none");
  const edited = columns.some((c) => c.origin === "person");
  return (
    <>
      <Card className="px-4 py-4 sm:px-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-ink">2. Check each column</h2>
            <p className="mt-1 text-sm text-ink-muted">
              {p.file.filename}{p.file.sheet ? `, sheet "${p.file.sheet}"` : ""} · header on {p.file.sheets.find((s) => s.name === p.file.sheet)?.header_rows.length === 2 ? "two merged rows" : "one row"} · for {lineName ?? p.line}
            </p>
          </div>
          <div className="flex flex-wrap gap-3">
            {p.file.sheets.length > 1 && (
              <Field label="Sheet">
                <Select value={p.file.sheet ?? ""} onChange={(e) => onSheet(e.target.value)} disabled={busy != null}>
                  {p.file.sheets.map((s) => <option key={s.name ?? ""} value={s.name ?? ""}>{s.name} ({plural(s.data_rows, "row")})</option>)}
                </Select>
              </Field>
            )}
            <Field label="These rows are">
              <Select value={p.target} onChange={(e) => onTarget(e.target.value as TableTarget)} disabled={busy != null}>
                {p.targets.map((t) => <option key={t.name} value={t.name}>{t.label}</option>)}
              </Select>
            </Field>
          </div>
        </div>
        <p className="mt-2 text-xs text-ink-faint">Why: {p.target_reason}. Dates: {p.date_order === "day_first" ? "day first" : "month first"} ({p.date_order_reason}).</p>
        <div className="mt-2 empty:hidden"><ReadingNotes readings={p.readings} disabled={busy != null} onSwitch={onReading} /></div>
        {personalDataColumns(p.columns).length > 0 && (
          <p role="alert" data-testid="personal-data-warning" className="mt-2 rounded-lg border border-danger/40 bg-danger/5 px-3 py-2 text-sm text-danger">
            Remove personal data before importing: {personalDataColumns(p.columns).join(", ")} looks like people&apos;s names.
            {" "}Those columns are not imported unless you choose a field for them. Shift and crew stay as context.
          </p>
        )}
        {p.file.unreadable_sheets.length > 0 && (
          <p className="mt-1 text-xs text-ink-faint">Not read: {p.file.unreadable_sheets.map((s) => `"${s.name}" (${s.why})`).join(", ")}.</p>
        )}
        {note && (
          <p role="status" className={cx("mt-3 rounded-md px-3 py-2 text-sm", p.saved.status === "reused" ? "bg-info-soft text-info" : "bg-accent-soft text-accent-strong")}>{note}</p>
        )}
        {p.ai.status === "ok" && columns.some((c) => c.origin === "ai") && (
          <p className="mt-3 text-xs text-ink-muted"><Badge tone="accent">AI suggestion · needs review</Badge> The AI only proposed fields for the columns no rule could place. Check them like any other column.</p>
        )}
        {p.ai.status === "not_configured" && p.columns.some((c) => c.field == null) && (
          <p className="mt-3 text-xs text-ink-muted">AI is off or not set up: choose a field for the columns marked &quot;Not placed&quot;, or keep them as notes.</p>
        )}

        <ul className="mt-4 space-y-2 md:hidden" aria-label="Columns">
          {columns.map((c) => <ColumnCard key={c.index} c={c} options={options} onChoose={onChoose} />)}
        </ul>
        <div className="mt-4 hidden md:block">
          <Table>
            <thead><tr><Th>Column in the file</Th><Th>Sample values</Th><Th className="w-56">Becomes</Th><Th>Why</Th></tr></thead>
            <tbody>
              {columns.map((c) => {
                const o = originLabel(c.origin);
                return (
                  <tr key={c.index}>
                    <Td className="font-medium">{c.header}</Td>
                    <Td className="max-w-[18rem] truncate font-mono text-sm text-ink-muted" title={c.samples.join(" · ")}>{c.samples.slice(0, 3).join(" · ") || "-"}</Td>
                    <Td>
                      <Select aria-label={`Field for ${c.header}`} value={c.field ?? "notes"} onChange={(e) => onChoose(c.header, e.target.value)}>
                        {options.map((x) => <option key={x.value} value={x.value}>{x.label}</option>)}
                      </Select>
                    </Td>
                    <Td className="text-xs text-ink-muted">
                      <Badge tone={o.tone}>{o.text}</Badge> <span className="ml-1">{c.reason}</span>
                      {c.warnings.map((w) => <span key={w} className="mt-1 block text-danger">{w}</span>)}
                    </Td>
                  </tr>
                );
              })}
            </tbody>
          </Table>
        </div>
        {edited && (
          <div className="mt-3"><Button className="h-10" onClick={onRefresh} disabled={busy != null}>{busy === "read" ? "Updating…" : "Update the preview"}</Button></div>
        )}
        {p.needs.includes("ideal_cycle_seconds") && (
          <div className="mt-3 max-w-xs">
            <Field label="Ideal cycle time (seconds per part at rated speed)" hint="Used for performance; the counts are stored as they are.">
              <Input type="number" min={0.01} step="0.01" value={ideal ?? ""} onChange={(e) => setIdeal(e.target.value ? Number(e.target.value) : null)} />
            </Field>
          </div>
        )}
      </Card>

      <Card className="px-4 py-4 sm:px-6">
        <h2 className="text-sm font-semibold text-ink">3. The first 20 rows, as they will be stored</h2>
        <p className="mt-1 text-sm text-ink-muted">{summaryLine(p.summary)}</p>
        <div className="mt-3 grid gap-3 sm:grid-cols-3">
          <Stat label="Will be imported" value={p.summary.imported} tone="accent" />
          <Stat label="Skipped, with the reason" value={p.summary.skipped} />
          <Stat label="Machines to settle" value={review.length} hint={review.length ? "kept on the line as written" : "all matched"} />
        </div>
        {p.preview_rows.length === 0 ? (
          <p className="mt-3 text-sm text-ink-muted">Nothing to show yet: {p.missing.length ? `map a column to ${p.missing.join("; ")}.` : "no row could be read."}</p>
        ) : (
          <PreviewRows p={p} />
        )}
        {p.summary.reasons.length > 0 && (
          <div className="mt-4">
            <h3 className="text-sm font-semibold text-ink">Skipped, and why</h3>
            <ul className="mt-2 divide-y divide-line rounded-lg border border-line">
              {p.summary.reasons.map((r) => (
                <li key={r.code} className="px-3 py-2 text-sm">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <span className="text-ink"><span className="font-semibold tabular-nums">{r.count}</span> {r.reason}</span>
                    <span className="text-xs text-ink-faint">{rowsLabel(r)}{r.stage === "file" ? " · in the file" : ""}</span>
                  </div>
                  {r.rows.length > 8 && (
                    <details className="mt-1 text-xs text-ink-muted">
                      <summary className="cursor-pointer">Show every row</summary>
                      <p className="mt-1" data-testid={`skipped-rows-${r.code}`}>{allRowsLabel(r)}</p>
                    </details>
                  )}
                </li>
              ))}
            </ul>
          </div>
        )}
        {(p.summary.notes_columns.length > 0 || p.summary.skipped_columns.length > 0) && (
          <p className="mt-3 text-xs text-ink-muted">
            {p.summary.notes_columns.length > 0 && <>Kept as notes on each record: {p.summary.notes_columns.join(", ")}. </>}
            {p.summary.skipped_columns.length > 0 && <>Not imported, as you chose: {p.summary.skipped_columns.join(", ")}.</>}
          </p>
        )}
        {review.length > 0 && (
          <div className="mt-2 space-y-2">
            <p className="text-xs text-ink-muted">
              Not matched to a machine of this line yet: {review.map((m) => m.raw).join(", ")}. Answer below and every later import reuses it; unanswered names are kept as written.
            </p>
            <NameQuestions kind="machine" names={review.map((m) => m.raw)} lineId={lineId} onAnswered={onRefresh} />
          </div>
        )}
      </Card>

      <Card className="px-4 py-4 sm:px-6">
        {!p.no_questions && (
          <label className="flex min-h-10 items-start gap-2 text-sm text-ink">
            <input type="checkbox" className="mt-1 size-4 accent-[var(--color-accent)]" checked={checked} onChange={(e) => setChecked(e.target.checked)} />
            I checked each column and the preview. Import these rows into {lineName ?? p.line}.
          </label>
        )}
        {open.length > 0 && <ul className="mt-2 list-disc pl-5 text-xs text-ink-muted">{open.map((b) => <li key={b}>{b}</li>)}</ul>}
        {p.missing.length > 0 && <ul className="mt-1 list-disc pl-5 text-xs text-ink" data-testid="missing-help">{p.missing.map((m) => <li key={m}>{explainMissing(m, columns.map((c) => c.header))}</li>)}</ul>}
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button variant="primary" className="h-10" disabled={!canImport} onClick={onImport}>
            {busy === "import" ? "Importing…" : `Import ${plural(p.summary.imported, "row")}`}
          </Button>
          <span className="text-xs text-ink-faint">Your column choices are saved for &quot;{p.source_name}&quot;. Read only toward your plant systems.</span>
        </div>
      </Card>
    </>
  );
}

function ColumnCard({ c, options, onChoose }: { c: TableImportColumn; options: { value: string; label: string }[]; onChoose: (h: string, f: string) => void }) {
  const o = originLabel(c.origin);
  return (
    <li className="rounded-lg border border-line px-3 py-2">
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-sm font-medium text-ink">{c.header}</span>
        <Badge tone={o.tone}>{o.text}</Badge>
      </div>
      <p className="mt-0.5 truncate font-mono text-sm text-ink-muted">{c.samples.slice(0, 3).join(" · ") || "-"}</p>
      <div className="mt-2">
        <Select aria-label={`Field for ${c.header}`} value={c.field ?? "notes"} onChange={(e) => onChoose(c.header, e.target.value)}>
          {options.map((x) => <option key={x.value} value={x.value}>{x.label}</option>)}
        </Select>
      </div>
      <p className="mt-1 text-xs text-ink-muted">{c.reason}</p>
      {c.warnings.map((w) => <p key={w} className="text-xs text-danger">{w}</p>)}
    </li>
  );
}

function PreviewRows({ p }: { p: TableImportPreview }) {
  const cols = previewColumns(p.target);
  return (
    <>
      <ul className="mt-3 space-y-2 md:hidden" aria-label="Rows as stored">
        {p.preview_rows.map((r) => (
          <li key={String(r.source_row)} className="rounded-lg border border-line px-3 py-2 text-sm">
            {cols.map((c) => (
              <div key={c.key} className="flex justify-between gap-3 py-0.5">
                <span className="text-xs text-ink-muted">{c.label}</span>
                <span className={cx("text-right text-ink", c.mono && "font-mono text-sm")}>{cell(r, c.key)}</span>
              </div>
            ))}
          </li>
        ))}
      </ul>
      <div className="mt-3 hidden md:block">
        <Table>
          <thead><tr>{cols.map((c) => <Th key={c.key}>{c.label}</Th>)}</tr></thead>
          <tbody>
            {p.preview_rows.map((r) => (
              <tr key={String(r.source_row)}>
                {cols.map((c) => (
                  <Td key={c.key} className={cx("tabular-nums", c.mono && "font-mono text-sm", c.key === "reason_text" || c.key === "description" ? "max-w-[22rem] text-xs text-ink-muted" : "whitespace-nowrap")}>
                    {cell(r, c.key)}
                  </Td>
                ))}
              </tr>
            ))}
          </tbody>
        </Table>
      </div>
    </>
  );
}

function ResultPanel({ r, lineId, onAnother }: { r: TableImportResult; lineId: string; onAnother: () => void }) {
  const what = r.target === "stops" ? "stops" : r.target === "production" ? "production counts" : "work orders";
  return (
    <Card className="px-4 py-4 sm:px-6">
      <h2 className="text-sm font-semibold text-ink">Imported</h2>
      <p role="status" className="mt-1 text-sm text-ink-muted">{summaryLine(r.summary, true)}</p>
      <div className="mt-3 grid gap-3 sm:grid-cols-3">
        <Stat label={`${what[0].toUpperCase()}${what.slice(1)} imported`} value={r.imported} tone="accent" />
        <Stat label="Matched to a machine" value={r.matched_machines} hint={r.machines_to_review.length ? `${plural(r.machines_to_review.length, "name")} to settle` : undefined} />
        {r.target === "stops" && <Stat label="Fixes added to seen before" value={r.incidents_created} hint="stops whose log says what fixed them" />}
      </div>
      <p className="mt-3 text-sm text-ink-muted">
        {r.target === "stops" ? "The stops are now in the line's stop history: the pilot report and the line's KPIs read them like any other stop. " : ""}
        {r.used_saved_mapping ? "Imported with the saved columns; nothing to confirm." : `Your columns are saved for "${r.source_name}": next week's export of the same shape imports with no questions.`}
      </p>
      <div className="mt-3 flex flex-wrap gap-2">
        <ButtonLink variant="primary" className="h-10" href={`/lines/${encodeURIComponent(lineId)}`}>Open the line</ButtonLink>
        <Button className="h-10" onClick={onAnother}>Bring another table</Button>
      </div>
    </Card>
  );
}
