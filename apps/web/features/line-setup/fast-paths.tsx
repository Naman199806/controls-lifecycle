"use client";
/** Fast paths (brief 196): bring an asset list (CSV), copy another line as a template, or start from the sample
 *  packaging line (labelled sample). */
import { useRef, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, ButtonLink } from "@/components/ui/primitives";
import { importAssets } from "./api";
import { CSV_TEMPLATE, parseAssetCsv, type ParsedAssets } from "./logic";
import type { Setup } from "./types";

export function StartPaths({ line, onSaved }: { line: Setup; onSaved: (s: Setup) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  return (
    <Card>
      <CardHeader title="Faster ways to start" subtitle="Skip the typing when you can." />
      <div className="space-y-3 px-4 py-3">
        <div className="flex flex-wrap gap-2">
          <Button className="min-h-11 md:min-h-0" disabled={busy} onClick={async () => {
            setBusy(true); setError(null);
            try { onSaved((await importAssets(line.line_id, [], true)).setup); } catch (e) { setError(e); } finally { setBusy(false); }
          }}>Fill from the sample packaging line</Button>
          <ButtonLink href={`/lines/new?plant=${encodeURIComponent(line.plant_id)}`} className="min-h-11 md:min-h-0">Copy another line instead</ButtonLink>
        </div>
        <p className="text-xs text-ink-muted">The sample is labelled sample everywhere and is made up. Change it to match your line.</p>
        {error != null && <ErrorNotice error={error} />}
      </div>
    </Card>
  );
}

export function ImportPanel({ line, onSaved }: { line: Setup; onSaved: (s: Setup) => void }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [parsed, setParsed] = useState<ParsedAssets | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [done, setDone] = useState<string | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const read = (t: string) => { setText(t); setParsed(t.trim() ? parseAssetCsv(t) : null); setDone(null); };
  if (!open) return <div><Button className="min-h-11 md:min-h-0" onClick={() => setOpen(true)}>Import stations and machines from a list</Button></div>;
  return (
    <Card>
      <CardHeader title="Import an asset list" subtitle="CSV with a Station column and a Machine column. In Excel: File, Save As, CSV."
        actions={<Button size="sm" onClick={() => setOpen(false)}>Close</Button>} />
      <div className="space-y-3 px-4 py-3">
        <div className="flex flex-wrap gap-2">
          <input ref={file} type="file" accept=".csv,.tsv,.txt,text/csv" className="sr-only" aria-label="Choose an asset list file"
            onChange={async (e) => { const f = e.target.files?.[0]; if (f) read(await f.text()); e.target.value = ""; }} />
          <Button className="min-h-11 md:min-h-0" onClick={() => file.current?.click()}>Choose a file</Button>
          <a className="inline-flex min-h-11 items-center text-sm font-medium text-accent hover:underline md:min-h-0" download="asset-list-template.csv"
            href={`data:text/csv;charset=utf-8,${encodeURIComponent(CSV_TEMPLATE)}`}>Download a template</a>
          <a className="inline-flex min-h-11 items-center text-sm font-medium text-accent hover:underline md:min-h-0" href={`/add-data/table?line=${encodeURIComponent(line.line_id)}`}>Big Excel file? Use the import hub</a>
        </div>
        <label className="block text-sm font-medium text-ink" htmlFor="asset-paste">Or paste the list here</label>
        <textarea id="asset-paste" className="min-h-28 w-full rounded-md border border-line-strong bg-surface p-2 font-mono text-xs" value={text}
          onChange={(e) => read(e.target.value)} placeholder={CSV_TEMPLATE} />
        {parsed && (
          <div className="space-y-2 text-sm" aria-live="polite">
            {parsed.rows.length > 0 && <p className="text-ink"><strong>{parsed.rows.length}</strong> machines on <strong>{new Set(parsed.rows.map((r) => r.station.toLowerCase())).size}</strong> stations found. Columns used: {parsed.mapped.join(", ")}.</p>}
            {parsed.ignored.length > 0 && <p className="text-ink-muted">Left out (not recognised): {parsed.ignored.join(", ")}.</p>}
            {parsed.problems.length > 0 && <ul className="list-disc space-y-0.5 pl-5 text-danger">{parsed.problems.slice(0, 8).map((p) => <li key={p}>{p}</li>)}{parsed.problems.length > 8 && <li>and {parsed.problems.length - 8} more</li>}</ul>}
          </div>
        )}
        {done && <p role="status" className="text-sm text-success">{done}</p>}
        {error != null && <ErrorNotice error={error} />}
        <Button variant="primary" className="min-h-11 md:min-h-0" disabled={busy || !parsed?.rows.length} onClick={async () => {
          if (!parsed) return;
          setBusy(true); setError(null);
          try { const r = await importAssets(line.line_id, parsed.rows); onSaved(r.setup); setDone(`Added ${r.added} machines.`); setText(""); setParsed(null); } catch (e) { setError(e); } finally { setBusy(false); }
        }}>{busy ? "Importing…" : `Add ${parsed?.rows.length ?? ""} machines`.replace("Add  ", "Add ")}</Button>
      </div>
    </Card>
  );
}
