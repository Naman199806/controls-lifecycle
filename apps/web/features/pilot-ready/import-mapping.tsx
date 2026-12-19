"use client";
/** Map an import file (brief 254): pick the system and the exported file, check each column's field, see the first ten rows
 *  as they will import, then confirm. The draft mapping is kept in this browser (no file contents) and offered back with its time.
 *  Nothing is sent or imported until Confirm; and nothing here writes to a plant system. */
import Link from "next/link";
import { useMemo, useState } from "react";
import { useId } from "react";
import { DraftNotice, Form, FormField, SaveBar, UnsavedGuard, useDraft, useFieldErrors } from "@/components/form";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Input, Select } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { applyLines, applyPeople, applyReasons, listLineChoices, listTemplates, type ApplyResult } from "./api";
import { PLANT_SOURCES, checkRows, importCounts, isExcel, sourceMapping, unmatchedDepartments } from "./imports";
import { parseXlsx } from "./xlsx";
import {
  FIELDS, SKIP, applyDraft, errorOrder, importSummary, mappingErrors, parseCsv, parseDraft, previewColumns, previewImport,
  serializeDraft, type Mapping, type ParsedFile,
} from "./mapping";
import type { ImportSource, ImportTemplate } from "./types";
import { NamedTable } from "@/components/ui/named-table";

const colKey = (i: number) => `col-${i}`;

/** The last step for the plant lists (brief 277): counts, the rows set aside and why, then one button that does the import. */
function ApplyPanel({ template, file, mapping }: { template: ImportSource; file: ParsedFile; mapping: Mapping }) {
  const checked = useMemo(() => checkRows(template.target, file, mapping), [template.target, file, mapping]);
  const counts = importCounts(checked);
  const lines = useLoad(() => (template.target === "lines" ? listLineChoices() : Promise.resolve([])), [template.target]);
  const [lineId, setLineId] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ApplyResult | null>(null);
  const [error, setError] = useState<unknown>(null);
  const id = useId();
  const noun = template.target === "lines" ? "machines" : template.target === "people" ? "people" : "stop reasons";
  const needsLine = template.target === "lines" && !lineId;
  const unmatched = template.target === "people" ? unmatchedDepartments(checked.rows) : [];

  async function run() {
    setBusy(true); setError(null);
    try {
      setResult(template.target === "lines" ? await applyLines(lineId, checked.rows) : template.target === "people" ? await applyPeople(checked.rows) : await applyReasons(checked.rows));
    } catch (e) { setError(e); } finally { setBusy(false); }
  }
  if (result) return <p role="status" data-testid="import-result" className="rounded-md border border-success/30 bg-success-soft px-3 py-2 text-sm text-success">{result.message}</p>;
  return (
    <section aria-label="Import" data-testid="import-apply" className="space-y-3 rounded-md border border-line p-3">
      <p className="text-sm text-ink" data-testid="import-counts">{counts.ready} {noun} ready to import{counts.setAside ? `, ${counts.setAside} set aside` : ""}.</p>
      {counts.setAside > 0 && <ul className="space-y-0.5 text-xs text-danger" aria-label="Rows set aside">
        {counts.firstProblems.map((r) => <li key={r.n}>Row {r.n}: {r.problems.join("; ")}</li>)}
        {counts.setAside > counts.firstProblems.length && <li>and {counts.setAside - counts.firstProblems.length} more.</li>}</ul>}
      {unmatched.length > 0 && <p className="text-xs text-ink-muted">No department matched for: {unmatched.join(", ")}. Those people are added without one.</p>}
      {template.target === "lines" && (
        <FormField id={`${id}-line`} label="Add the machines to line" required hint="Stations that do not exist on the line are created.">
          <Select aria-label="Line to add machines to" value={lineId} onChange={(e) => setLineId(e.target.value)}>
            <option value="">Pick a line</option>
            {(lines.data ?? []).map((l) => <option key={l.id} value={l.id}>{l.plant}: {l.name}</option>)}
          </Select>
        </FormField>)}
      {error != null && <ErrorNotice error={error} />}
      <Button type="button" onClick={() => void run()} disabled={busy || counts.ready === 0 || needsLine}>{busy ? "Importing..." : `Import ${counts.ready} ${noun}`}</Button>
    </section>
  );
}

function MappingForm({ template, file, fileName }: { template: ImportSource; file: ParsedFile; fileName: string }) {
  const base = useMemo(() => sourceMapping(template, file.headers), [template, file.headers]);
  const [mapping, setMapping] = useState<Mapping>(base);
  const [confirmed, setConfirmed] = useState<number | null>(null);
  const raw = serializeDraft(template.key, mapping);
  const draft = useDraft(`pilot-mapping:${template.key}`, raw, (v) => { const d = parseDraft(v); if (d) setMapping(applyDraft(base, d)); });
  const dirty = serializeDraft(template.key, base) !== raw;
  // Errors are keyed by column position so ids stay valid HTML; the message names the column.
  const byHeader = mappingErrors(template.target, file.headers, mapping);
  const errors: Record<string, string> = {};
  file.headers.forEach((h, i) => { if (byHeader[h]) errors[colKey(i)] = byHeader[h]; });
  for (const [k, v] of Object.entries(byHeader)) if (k.startsWith("required:")) errors[`required-${k.slice(9)}`] = v;
  const order = errorOrder(template.target, file.headers).map((k) => (k.startsWith("required:") ? `required-${k.slice(9)}` : colKey(file.headers.indexOf(k))));
  const fe = useFieldErrors("import-mapping", errors, order);
  const preview = previewImport(template.target, file, mapping);
  const cols = previewColumns(template.target, mapping);
  const problems = preview.filter((r) => r.problems.length).length;

  function confirm() {
    // Confirming keeps the mapping for this source. The rows are not sent anywhere from this page.
    try { window.localStorage.setItem(`racklore:pilot-mapping-confirmed:${template.key}`, serializeDraft(template.key, mapping)); } catch { /* private mode */ }
    draft.clear();
    setConfirmed(file.rows.length);
  }
  return (
    <Form label="Column mapping" onSubmit={fe.handleSubmit(confirm)} summary={fe.summary} summaryRef={fe.summaryRef} className="space-y-4">
      <UnsavedGuard dirty={dirty && confirmed == null} />
      <DraftNotice text={draft.offerText} onRestore={draft.restore} onDiscard={draft.discard} />
      <p className="text-sm text-ink-muted">{fileName}: {importSummary(file.rows.length, file.truncated, problems)}</p>
      <div className="grid gap-3 sm:grid-cols-2" data-testid="mapping-columns">
        {file.headers.map((h, i) => (
          <FormField key={`${h}-${i}`} id={fe.id(colKey(i))} label={h || `Column ${i + 1}`} hint={`Example: ${file.rows[0]?.[i] || "(empty)"}`} error={fe.errorFor(colKey(i))}>
            <Select aria-label={`Field for column ${h || i + 1}`} value={mapping[h] ?? SKIP} onBlur={() => fe.touch(colKey(i))}
              onChange={(e) => { setMapping({ ...mapping, [h]: e.target.value }); setConfirmed(null); }}>
              <option value={SKIP}>Skip this column</option>
              {FIELDS[template.target].map((f) => <option key={f.key} value={f.key}>{f.label}</option>)}
            </Select>
          </FormField>
        ))}
      </div>
      {FIELDS[template.target].filter((f) => f.required).map((f) => fe.errorFor(`required-${f.key}`)
        ? <p key={f.key} id={fe.id(`required-${f.key}`)} tabIndex={-1} role="alert" className="text-sm font-medium text-danger">{fe.errorFor(`required-${f.key}`)}</p> : null)}

      <section aria-label="Preview of the first 10 rows" data-testid="mapping-preview" className="space-y-1">
        <h3 className="text-sm font-semibold text-ink">First {preview.length} row{preview.length === 1 ? "" : "s"}, as they will import</h3>
        {cols.length === 0 ? <p className="text-sm text-ink-muted">Pick a field for at least one column to see the rows.</p> : (
          <div className="overflow-x-auto rounded-md border border-line">
            <NamedTable className="w-full min-w-lg text-left text-xs">
              <thead><tr className="border-b border-line bg-surface-sunken text-ink-muted"><th className="px-2 py-1.5 font-medium">#</th>
                {cols.map((c) => <th key={c.key} className="px-2 py-1.5 font-medium">{c.label}</th>)}<th className="px-2 py-1.5 font-medium">Check</th></tr></thead>
              <tbody>{preview.map((r) => (
                <tr key={r.n} data-testid="preview-row" data-ok={r.problems.length === 0} className="border-b border-line last:border-0 align-top">
                  <td className="px-2 py-1.5 text-ink-faint">{r.n}</td>
                  {cols.map((c) => <td key={c.key} className="px-2 py-1.5 text-ink">{r.cells[c.key] ?? <span className="text-ink-faint">empty</span>}</td>)}
                  <td className="px-2 py-1.5">{r.problems.length ? <span className="text-danger">{r.problems.join("; ")}</span> : <Badge tone="success">OK</Badge>}</td>
                </tr>))}</tbody>
            </NamedTable>
          </div>)}
      </section>

      {confirmed != null && <p role="status" data-testid="mapping-confirmed" className="rounded-md border border-success/30 bg-success-soft px-3 py-2 text-sm text-success">
        Mapping confirmed. Nothing has been imported yet: {confirmed} row{confirmed === 1 ? "" : "s"} are ready.{" "}
        {template.group === "plant" ? "Check the counts below, then import." : <>Upload this file on the line&apos;s data page and this mapping will be used. <Link href="/lines" className="font-medium underline">Pick a line</Link>.</>}</p>}
      {confirmed != null && template.group === "plant" && <ApplyPanel template={template} file={file} mapping={mapping} />}
      <SaveBar dirty={dirty && confirmed == null} label="Confirm mapping" onCancel={dirty ? () => { setMapping(base); fe.reset(); } : undefined} />
    </Form>
  );
}

export function ImportMapping() {
  const templates = useLoad(listTemplates, []);
  const [key, setKey] = useState("");
  const [fileName, setFileName] = useState("");
  const [file, setFile] = useState<ParsedFile | null>(null);
  const [readError, setReadError] = useState("");
  const all = [...PLANT_SOURCES, ...(templates.data ?? []).filter((t) => t.file_type === "CSV")];
  const template = all.find((t) => t.key === key) ?? null;

  async function pick(f: File | undefined) {
    setReadError(""); setFile(null);
    if (!f) return;
    try {
      const parsed = isExcel(f.name) ? await parseXlsx(await f.arrayBuffer()) : parseCsv(await f.text());
      if (!parsed.headers.length) setReadError("This file has no header row. Export it again with the column names on the first line.");
      else { setFile(parsed); setFileName(f.name); }
    } catch (e) { setReadError(e instanceof Error && e.message ? e.message : "This file could not be read."); }
  }
  return (
    <Card id="import-mapping" aria-label="Map an import file" data-testid="import-mapping">
      <CardHeader title="Map an import file" subtitle="Pick the list or the system it came from. You see how each column will import before anything does." />
      <div className="space-y-4 p-4">
        {templates.error != null && <ErrorNotice error={templates.error} />}
        <div className="grid gap-3 sm:grid-cols-2">
          <FormField id="mapping-template" label="Exported from" required hint={template ? template.how_to_export : undefined}>
            <Select aria-label="Exported from" value={key} onChange={(e) => { setKey(e.target.value); setFile(null); }}>
              <option value="">Pick a system</option>
              {all.map((t) => <option key={t.key} value={t.key}>{t.name}</option>)}
            </Select>
          </FormField>
          <FormField id="mapping-file" label={template?.file_type === "CSV" ? "Exported CSV file" : "Exported file (CSV or Excel)"} required error={readError || null} hint="Read in your browser. Only the column mapping is kept as a draft.">
            <Input type="file" accept={template?.file_type === "CSV" ? ".csv,text/csv" : ".csv,text/csv,.xlsx"} disabled={!template} onChange={(e) => void pick(e.target.files?.[0])} />
          </FormField>
        </div>
        {template && file && <MappingForm key={`${template.key}:${fileName}`} template={template} file={file} fileName={fileName} />}
      </div>
    </Card>
  );
}
