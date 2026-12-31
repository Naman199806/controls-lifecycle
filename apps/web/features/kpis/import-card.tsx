"use client";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Field, Select } from "@/components/ui/primitives";
import { NameQuestions } from "@/features/add-files/name-questions";
import { useHandoff } from "@/features/add-files/use-handoff";
import { importMesExport } from "./api";
import { ReadingNotes, type Switched } from "@/features/reading/notes";
import { fileProblem } from "./logic";
import type { KpiImport, MesKind } from "./types";
import { Needs } from "@/features/write-access/needs";

/** Upload a downtime log or production counts export (CSV/XLSX). Read-only: nothing goes back to the MES. */
export function MesImportCard({ onImported }: { onImported: () => void }) {
    const [file, setFile] = useState<File | null>(null);
  const [kind, setKind] = useState<MesKind | "auto">("auto");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [result, setResult] = useState<KpiImport | null>(null);
  const problem = file ? fileProblem(file) : null;
  useHandoff("mes", (f) => { setFile(f); setResult(null); setError(null); });

  async function upload(pick?: Switched) {
    if (!file || problem) return;
    setBusy(true); setError(null); setResult(null);
    try {
      setResult(await importMesExport(file, kind, pick));
      onImported();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader title="Import MES exports"
        subtitle="Downtime log (start, end, machine, reason, planned) or production counts per shift (good, scrap, ideal cycle time). CSV or XLSX; nothing is written back to the MES." />
      <Needs action="plant_settings.import" block>
      <div className="flex flex-wrap items-end gap-3 px-4 py-3">
        <Field label="Export file">
          <input type="file" accept=".csv,.txt,.xlsx"
            className="block h-10 w-72 max-w-full text-sm text-ink-muted file:mr-3 file:h-10 file:rounded-md file:border file:border-line file:bg-surface file:px-3 file:text-sm file:text-ink"
            onChange={(e) => { setFile(e.target.files?.[0] ?? null); setResult(null); setError(null); }} />
        </Field>
        <div className="w-56">
          <Field label="Kind">
            <Select className="h-10" value={kind} onChange={(e) => setKind(e.target.value as MesKind | "auto")}>
              <option value="auto">Detect from headers</option>
              <option value="downtime">Downtime log</option>
              <option value="production">Production counts</option>
            </Select>
          </Field>
        </div>
        {file && <p className="w-full text-xs text-ink-muted">Chosen: {file.name}</p>}
        <Button variant="primary" disabled={!file || !!problem || busy} onClick={() => void upload()}>{busy ? "Importing…" : "Import file"}</Button>
      </div>
      </Needs>
      {problem && <p className="px-4 pb-3 text-sm text-danger">{problem}</p>}
      {error != null && <div className="px-4 pb-3"><ErrorNotice error={error} /></div>}
      {result && <ImportResult r={result} />}
      {!!result?.readings?.length && <div className="px-4 pb-3"><ReadingNotes readings={result.readings} disabled={busy} onSwitch={(s) => void upload(s)} /></div>}
      {result && result.unmatched.length > 0 && <Unmatched r={result} onAgain={() => void upload()} />}
    </Card>
  );
}

/** Rows that matched nothing: what was expected, and the choice, here (brief 329). Answering imports the file again. */
function Unmatched({ r, onAgain }: { r: KpiImport; onAgain: () => void }) {
  const names = (pick: "line_ref" | "machine_ref", rows = r.unmatched) => [...new Set(rows.map((x) => x[pick]).filter((v): v is string => !!v))];
  return (
    <div className="space-y-2 px-4 pb-3">
      <NameQuestions kind="line" names={names("line_ref")} onAnswered={onAgain} />
      <NameQuestions kind="machine" names={names("machine_ref", r.unmatched.filter((x) => x.waiting))} onAnswered={onAgain} allowNone />
    </div>
  );
}

function ImportResult({ r }: { r: KpiImport }) {
  return (
    <div className="space-y-2 border-t border-line px-4 py-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone="success">Imported</Badge>
        <span className="text-ink">{r.filename}</span>
        <span className="text-ink-muted tabular-nums">
          {r.kind === "downtime" ? "downtime log" : "production counts"} · {r.imported_rows} of {r.total_rows} rows · {r.matched_rows} matched
          {r.waiting_rows ? ` · ${r.waiting_rows} waiting for a machine name` : ""}
        </span>
      </div>
      {r.rejected.length > 0 && (
        <details>
          <summary className="cursor-pointer text-ink-muted">{r.rejected_rows} row{r.rejected_rows === 1 ? "" : "s"} not imported</summary>
          <ul className="mt-1 space-y-0.5 text-xs text-ink-muted">
            {r.rejected.map((x) => <li key={x.row}><span className="tabular-nums">Row {x.row}</span>: {x.reason}</li>)}
          </ul>
        </details>
      )}
      {(r.warnings?.length ?? 0) > 0 && (
        <details>
          <summary className="cursor-pointer text-ink-muted">{r.warnings!.length} row{r.warnings!.length === 1 ? "" : "s"} imported with a warning</summary>
          <ul className="mt-1 space-y-0.5 text-xs text-ink-muted">
            {r.warnings!.map((w, i) => <li key={`${w.row}-${i}`}><span className="tabular-nums">Row {w.row}</span>: {w.message}</li>)}
          </ul>
        </details>
      )}
      {r.unmatched.length > 0 && (
        <details>
          <summary className="cursor-pointer text-ink-muted">{r.unmatched_rows} row{r.unmatched_rows === 1 ? "" : "s"} matched no machine</summary>
          <ul className="mt-1 space-y-0.5 text-xs text-ink-muted">
            {r.unmatched.map((x) => <li key={x.row}><span className="tabular-nums">Row {x.row}</span>: {x.reason}</li>)}
          </ul>
        </details>
      )}
    </div>
  );
}
