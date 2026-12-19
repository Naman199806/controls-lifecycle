"use client";
/** Map an import file (brief 254): pick the system and the exported file, check each column's field, see the first ten rows
 *  as they will import, then confirm. The draft mapping is kept in this browser (no file contents) and offered back with its time.
 *  Nothing is sent or imported until Confirm; and nothing here writes to a plant system. */
import Link from "next/link";
import { useMemo, useState } from "react";
import { DraftNotice, Form, FormField, SaveBar, UnsavedGuard, useDraft, useFieldErrors } from "@/components/form";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Card, CardHeader, Input, Select } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { listTemplates } from "./api";
import {
  FIELDS, SKIP, applyDraft, errorOrder, importSummary, initialMapping, mappingErrors, parseCsv, parseDraft, previewColumns, previewImport,
  serializeDraft, type Mapping, type ParsedFile,
} from "./mapping";
import type { ImportTemplate } from "./types";
import { NamedTable } from "@/components/ui/named-table";

const colKey = (i: number) => `col-${i}`;

function MappingForm({ template, file, fileName }: { template: ImportTemplate; file: ParsedFile; fileName: string }) {
  const base = useMemo(() => initialMapping(template, file.headers), [template, file.headers]);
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
        Mapping confirmed. Nothing has been imported yet: {confirmed} row{confirmed === 1 ? "" : "s"} are ready. Upload this file on the line&apos;s data page and this mapping will be used.{" "}
        <Link href="/lines" className="font-medium underline">Pick a line</Link>.</p>}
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
  const template = templates.data?.find((t) => t.key === key) ?? null;

  async function pick(f: File | undefined) {
    setReadError(""); setFile(null);
    if (!f) return;
    try {
      const parsed = parseCsv(await f.text());
      if (!parsed.headers.length) setReadError("This file has no header row. Export it again with the column names on the first line.");
      else { setFile(parsed); setFileName(f.name); }
    } catch { setReadError("This file could not be read."); }
  }
  return (
    <Card aria-label="Map an import file" data-testid="import-mapping">
      <CardHeader title="Map an import file" subtitle="Pick the system and its exported CSV. You see how each column will import before anything does." />
      <div className="space-y-4 p-4">
        {templates.error != null && <ErrorNotice error={templates.error} />}
        <div className="grid gap-3 sm:grid-cols-2">
          <FormField id="mapping-template" label="Exported from" required hint={template ? template.how_to_export : undefined}>
            <Select aria-label="Exported from" value={key} onChange={(e) => { setKey(e.target.value); setFile(null); }}>
              <option value="">Pick a system</option>
              {(templates.data ?? []).filter((t) => t.file_type === "CSV").map((t) => <option key={t.key} value={t.key}>{t.name}</option>)}
            </Select>
          </FormField>
          <FormField id="mapping-file" label="Exported CSV file" required error={readError || null} hint="Read in your browser. Only the column mapping is kept as a draft.">
            <Input type="file" accept=".csv,text/csv" disabled={!template} onChange={(e) => void pick(e.target.files?.[0])} />
          </FormField>
        </div>
        {template && file && <MappingForm key={`${template.key}:${fileName}`} template={template} file={file} fileName={fileName} />}
      </div>
    </Card>
  );
}
