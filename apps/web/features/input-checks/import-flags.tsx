"use client";
/** After an import (brief 153): the rows the fixed rules flagged, each with its rule, numbers and source, and a
 *  person's decision: keep it, fix it (our copy is corrected, the file's value is kept), or exclude it from the
 *  impact number. Read-only toward plant systems. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, cx, EmptyState, Field, Input, Skeleton, Stat } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { decide, importFlags } from "./api";
import {
  DECISION_LABEL, decisionBody, fixLabel, fixProblem, formatValue, importSummary, importTitle, NOTHING_BLOCKED,
  RULE_SHORT, withDecision,
} from "./logic";
import type { InputCheckDecisionName, InputCheckImportKind, InputChecksImport, InputChecksRow } from "./types";

export function ImportFlagsPanel({ lineId, kind, importId }: { lineId: string; kind: InputCheckImportKind; importId: string }) {
  const load = useLoad(() => importFlags(lineId, kind, importId), [lineId, kind, importId]);
  const [edited, setImp] = useState<InputChecksImport | null>(null);
  const fresh = load.data?.import_id === importId ? load.data : null;
  const imp = edited?.import_id === importId ? edited : fresh;
  const error = load.error;

  if (error) {
    return (
      <div className="space-y-2">
        <ErrorNotice error={error} />
        <Button onClick={load.reload}>Try again</Button>
      </div>
    );
  }
  if (!imp) {
    return (
      <div className="space-y-3" aria-busy="true">
        <div className="grid grid-cols-2 gap-4 md:grid-cols-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-20" />)}</div>
        {[0, 1, 2].map((i) => <Skeleton key={i} className="h-24" />)}
      </div>
    );
  }
  return <ImportFlags imp={imp} onChange={setImp} />;
}

export function ImportFlags({ imp, onChange }: { imp: InputChecksImport; onChange: (i: InputChecksImport) => void }) {
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <Stat label="Rows checked" value={imp.checked} />
        <Stat label="Flagged" value={imp.flagged} tone={imp.flagged ? "accent" : undefined} />
        <Stat label="Still to decide" value={imp.decisions.undecided} />
        <Stat label="Left out of the impact number" value={imp.decisions.exclude} />
      </div>
      <Card>
        <CardHeader
          title={`${importTitle(imp.detail)} · ${imp.filename}`}
          subtitle={importSummary(imp)}
        />
        <div className="px-4 py-3 text-xs text-ink-muted">{NOTHING_BLOCKED}</div>
        {imp.rows.length === 0 ? (
          <div className="px-4 pb-4">
            <EmptyState title="Nothing looks unusual"
              body="Every row of this import is within the line's own history, the machines' rated rates and physical limits." />
          </div>
        ) : (
          <ul className="divide-y divide-line border-t border-line">
            {imp.rows.map((r) => <FlaggedRow key={r.record_id} imp={imp} row={r} onChange={onChange} />)}
          </ul>
        )}
        {imp.truncated && <p className="border-t border-line px-4 py-2 text-xs text-ink-muted">Showing the first {imp.rows.length} of {imp.flagged} flagged rows.</p>}
      </Card>
      {imp.notes.length > 0 && (
        <Card className="px-4 py-3">
          <h3 className="text-sm font-semibold text-ink">What the checks could not judge</h3>
          <ul className="mt-1 list-disc space-y-0.5 pl-5 text-xs text-ink-muted">{imp.notes.map((n) => <li key={n}>{n}</li>)}</ul>
        </Card>
      )}
    </div>
  );
}

function FlaggedRow({ imp, row, onChange }: { imp: InputChecksImport; row: InputChecksRow; onChange: (i: InputChecksImport) => void }) {
  const [fixing, setFixing] = useState(false);
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState<InputCheckDecisionName | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [tried, setTried] = useState(false);
  const problem = fixProblem(row, value);
  const d = row.decision;

  async function send(decision: InputCheckDecisionName) {
    if (decision === "fix") { setTried(true); if (problem) return; }
    setBusy(decision); setError(null);
    try {
      const got = await decide(decisionBody(imp, row, decision, value));
      onChange(withDecision(imp, got));
      setFixing(false); setValue(""); setTried(false);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(null);
    }
  }

  const inputId = `fix-${row.record_id}`;
  return (
    <li className="px-4 py-3">
      <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
        <div className="min-w-0 space-y-1.5">
          <div className="flex flex-wrap items-center gap-2">
            {row.source_row !== null && <span className="font-mono text-xs text-ink-muted">Row {row.source_row}</span>}
            <span className="text-sm font-medium text-ink">{row.label}</span>
            <span className="text-sm tabular-nums text-ink-muted">{formatValue(row.value, row.value_unit)}</span>
            {d && <Badge tone={d.decision === "exclude" ? "neutral" : "success"}>{DECISION_LABEL[d.decision]}</Badge>}
          </div>
          {row.flags.map((f) => (
            <div key={f.rule} className="text-sm">
              <span className="mr-1.5"><Badge tone="accent">{RULE_SHORT[f.rule] ?? f.rule_label}</Badge></span>
              <span className="text-ink">{f.message}</span>
              <details className="mt-0.5 text-xs text-ink-muted">
                <summary className="cursor-pointer underline decoration-dotted underline-offset-2">Rule and numbers</summary>
                <p className="mt-1 max-w-prose text-ink-faint">{f.source}</p>
                <dl className="mt-1 flex flex-wrap gap-x-4 gap-y-0.5">
                  {Object.entries(f.numbers).filter(([k]) => !k.startsWith("other_")).map(([k, v]) => (
                    <div key={k} className="flex gap-1"><dt>{k.replaceAll("_", " ")}</dt><dd className="font-mono text-ink">{String(v)}</dd></div>
                  ))}
                </dl>
              </details>
            </div>
          ))}
          {d?.decision === "fix" && d.old_value !== null && (
            <p className="text-xs text-ink-muted">Was {formatValue(d.old_value, row.value_unit)} in the file, now {formatValue(d.new_value, row.value_unit)}.</p>
          )}
        </div>
        <div className="flex shrink-0 flex-wrap gap-2 md:justify-end" role="group" aria-label={`Decide row ${row.source_row ?? ""}`}>
          <Button size="sm" className="h-10 md:h-8" onClick={() => send("keep")} disabled={busy !== null}
            aria-pressed={d?.decision === "keep"}>Keep</Button>
          <Button size="sm" className="h-10 md:h-8" onClick={() => setFixing((x) => !x)} disabled={busy !== null}
            aria-expanded={fixing} aria-controls={inputId}>Fix</Button>
          <Button size="sm" className="h-10 md:h-8" onClick={() => send("exclude")} disabled={busy !== null}
            aria-pressed={d?.decision === "exclude"}>Exclude</Button>
        </div>
      </div>
      {fixing && (
        <form className="mt-3 flex flex-col gap-2 sm:flex-row sm:items-end" onSubmit={(e) => { e.preventDefault(); send("fix"); }}>
          <div className="sm:w-56">
            <Field label={fixLabel(row)} hint={tried && problem ? undefined : "Our copy is corrected; the file's value is kept."}>
              <Input id={inputId} inputMode="decimal" value={value} autoFocus aria-invalid={tried && !!problem}
                onChange={(e) => setValue(e.target.value)} />
            </Field>
            {tried && problem && <p className="mt-1 text-xs text-danger">{problem}</p>}
          </div>
          <div className="flex gap-2">
            <Button type="submit" variant="primary" disabled={busy !== null}>{busy === "fix" ? "Saving" : "Save fix"}</Button>
            <Button variant="ghost" onClick={() => { setFixing(false); setValue(""); setTried(false); }}>Cancel</Button>
          </div>
        </form>
      )}
      {error !== null && <ErrorNotice className={cx("mt-2")} error={error} />}
    </li>
  );
}
