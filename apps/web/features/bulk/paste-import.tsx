"use client";
/**
 * Import from paste (brief 261): rows copied from Excel into PM tasks, spares or machines. The same mapping step as the pilot
 * import (254): each column gets a field, with an error per column, the first rows are shown as they will be stored, and nothing
 * is stored until you confirm. The server checks every row with the rules the other imports use; a bad row is listed, not guessed.
 */
import { useId, useMemo, useState } from "react";
import { Dialog } from "@/components/ui/dialog";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Select } from "@/components/ui/primitives";
import { useUndo } from "@/features/undo";
import { pasteRows, type PasteResult } from "./api";
import {
  mappingProblems, PASTE_FIELDS, pasteColumns, pasteText, previewPaste, readPaste, SKIP, TARGET_LABEL, guessMapping,
  type Mapping, type PasteTarget,
} from "./logic";

export function PasteImportDialog({ open, onOpenChange, target, scopeId, machines = [], onDone }: {
  open: boolean; onOpenChange: (open: boolean) => void; target: PasteTarget;
  /** The line (PM tasks, machines) or the plant (spares). */
  scopeId: string;
  /** Machine names on the line, for the row check before the server answers. */
  machines?: string[];
  onDone?: () => void;
}) {
  const id = useId();
  const undoable = useUndo();
  const label = TARGET_LABEL[target];
  const [text, setText] = useState("");
  const [mapping, setMapping] = useState<Mapping | null>(null);
  const [result, setResult] = useState<PasteResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const read = useMemo(() => (text.trim() ? readPaste(text) : null), [text]);
  const pasted = read && !("error" in read) ? read : null;
  const map = useMemo(() => (pasted ? mapping ?? guessMapping(target, pasted.headers) : {}), [pasted, mapping, target]);
  const errors = pasted ? mappingProblems(target, pasted.headers, map) : {};
  const local = pasted && !Object.keys(errors).length ? previewPaste(target, pasted, map, machines) : [];
  const bad = local.filter((r) => r.problems.length).length;

  const check = async () => {
    setBusy(true); setError(null);
    try { setResult(await pasteRows(target, scopeId, text, map, true)); } catch (e) { setError(e); } finally { setBusy(false); }
  };
  const store = async () => {
    setBusy(true); setError(null);
    try {
      const r = await pasteRows(target, scopeId, text, map, false);
      undoable(`Imported ${r.written} ${r.written === 1 ? label.noun.one : label.noun.many}.${r.rejected.length ? ` ${r.rejected.length} rows were set aside.` : ""}`, async () => { /* an import is taken back from the list it landed in */ });
      setText(""); setMapping(null); setResult(null);
      onOpenChange(false); onDone?.();
    } catch (e) { setError(e); } finally { setBusy(false); }
  };
  const close = (next: boolean) => { if (!next) { setResult(null); setError(null); } onOpenChange(next); };
  const cols = pasteColumns(target, map);

  return (
    <Dialog open={open} onOpenChange={close} className="max-w-4xl" dirty={!!text.trim() && !result} title={`Paste ${label.noun.many} from Excel`}
      description={result ? "Check how the rows will be stored. Nothing is stored until you import." : "Copy the rows in Excel, with the column headings on top, and paste them here."}>
      {!result ? (
        <div className="space-y-3">
          <label className="block text-sm font-medium text-ink" htmlFor={`${id}-text`}>Rows from Excel
            <textarea id={`${id}-text`} className="mt-1 block h-40 w-full rounded-md border border-line bg-surface p-2 font-mono text-xs" value={text} spellCheck={false}
              placeholder={PASTE_FIELDS[target].slice(0, 3).map((f) => f.label).join("\t")} onChange={(e) => { setText(e.target.value); setMapping(null); }} />
          </label>
          {read && "error" in read && <p role="alert" className="text-sm text-danger">{read.error}</p>}
          {pasted && (
            <>
              <fieldset className="space-y-2">
                <legend className="text-sm font-semibold text-ink">Which column is which</legend>
                {pasted.headers.map((h) => (
                  <div key={h} className="flex flex-wrap items-center gap-2 text-sm">
                    <label className="w-48 truncate font-medium text-ink" htmlFor={`${id}-m-${h}`} title={h}>{h}</label>
                    <Select id={`${id}-m-${h}`} aria-invalid={!!errors[h]} value={map[h] ?? SKIP} onChange={(e) => setMapping({ ...map, [h]: e.target.value })}>
                      <option value={SKIP}>Skip this column</option>
                      {PASTE_FIELDS[target].map((f) => <option key={f.key} value={f.key}>{f.label}{f.required ? " (required)" : ""}</option>)}
                    </Select>
                    {errors[h] && <span role="alert" className="text-danger">{errors[h]}</span>}
                  </div>
                ))}
                {Object.entries(errors).filter(([k]) => k.startsWith("required:")).map(([k, m]) => <p key={k} role="alert" className="text-sm text-danger">{m}</p>)}
              </fieldset>
              {!Object.keys(errors).length && (
                <div>
                  <p className="text-sm text-ink-muted" data-testid="paste-count">{pasteText(pasted.rows.length, bad, label.noun)}</p>
                  <div className="mt-1 max-h-56 overflow-auto rounded-md border border-line">
                    <table className="w-full text-left text-xs" data-testid="paste-preview">
                      <thead className="bg-surface-sunken"><tr><th className="px-2 py-1">Row</th>{cols.map((c) => <th key={c.key} className="px-2 py-1">{c.label}</th>)}<th className="px-2 py-1">Check</th></tr></thead>
                      <tbody>{local.map((r) => (
                        <tr key={r.n} className="border-t border-line" data-problem={r.problems.length ? "true" : "false"}>
                          <td className="px-2 py-1 tabular-nums">{r.n}</td>
                          {cols.map((c) => <td key={c.key} className="px-2 py-1">{r.cells[c.key] ?? ""}</td>)}
                          <td className={r.problems.length ? "px-2 py-1 text-danger" : "px-2 py-1 text-ink-muted"}>{r.problems.length ? r.problems.join("; ") : "Looks right"}</td>
                        </tr>))}</tbody>
                    </table>
                  </div>
                </div>
              )}
            </>
          )}
          {error != null && <ErrorNotice error={error} />}
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={() => close(false)}>Cancel</Button>
            <Button variant="primary" disabled={!pasted || Object.keys(errors).length > 0 || busy} onClick={() => void check()}>{busy ? "Checking…" : "Check the rows"}</Button>
          </div>
        </div>
      ) : (
        <div className="space-y-3" data-testid="paste-result">
          <p className="text-sm font-medium text-ink" role="status" data-testid="paste-result-summary">
            {result.wouldAdd} will be added, {result.wouldUpdate} updated, {result.rejected.length} set aside.
          </p>
          {result.good.length > 0 && <ul className="max-h-40 overflow-y-auto text-sm text-ink-muted" aria-label="Rows that will be stored">
            {result.good.map((g) => <li key={g.row}>Row {g.row}: {g.label} <span className="text-ink-faint">({g.action === "add" ? "new" : "updates the one you have"})</span></li>)}</ul>}
          {result.rejected.length > 0 && (
            <div data-testid="paste-rejected">
              <h3 className="text-sm font-semibold text-ink">Set aside, with why</h3>
              <ul className="max-h-40 overflow-y-auto text-sm text-ink-muted">{result.rejected.map((r) => <li key={r.row}>Row {r.row}: {r.message}</li>)}</ul>
            </div>
          )}
          {error != null && <ErrorNotice error={error} />}
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setResult(null)} disabled={busy}>Back</Button>
            <Button variant="primary" onClick={() => void store()} disabled={busy || result.wouldAdd + result.wouldUpdate === 0}>
              {busy ? "Importing…" : `Import ${result.wouldAdd + result.wouldUpdate} ${result.wouldAdd + result.wouldUpdate === 1 ? label.noun.one : label.noun.many}`}
            </Button>
          </div>
        </div>
      )}
    </Dialog>
  );
}
