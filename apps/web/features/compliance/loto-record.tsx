"use client";
/** One LOTO record: the steps (locked -> verified -> released), energy sources, padlocks, and a print layout. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, Field, Input, Td, Th, cx } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import { getLoto, releaseLoto, verifyLoto } from "./api";
import { energyLabel, fmtTime, nextLotoStep, personLabel, releaseNeedsNote } from "./logic";
import { LotoStatusBadge, NEVER_CONTROLS } from "./loto-view";
import { MOCK_PEOPLE } from "./mock";
import type { LotoRecord } from "./types";
import { API_CONFIGURED } from "@/lib/api";
import { NamedTable } from "@/components/ui/named-table";

function Step({ n, title, done, when, who, note }: { n: number; title: string; done: boolean; when?: string | null; who?: string; note?: string | null }) {
  return (
    <li className="flex gap-3">
      <span aria-hidden className={cx("mt-0.5 inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full border text-xs font-semibold",
        done ? "border-accent bg-accent text-ink" : "border-line-strong text-ink-faint")}>{done ? "✓" : n}</span>
      <div className="min-w-0">
        <p className={cx("text-sm font-medium", done ? "text-ink" : "text-ink-muted")}>{title}{!done && <span className="sr-only"> (not done)</span>}</p>
        {done && <p className="text-xs tabular-nums text-ink-muted">{fmtTime(when)}{who ? ` · ${who}` : ""}</p>}
        {note && <p className="mt-0.5 text-sm text-ink">{note}</p>}
      </div>
    </li>
  );
}

export function LotoRecordView({ recordId, machineName }: { recordId: string; machineName: (id: string) => string }) {
  const rec = useLoad(() => getLoto(recordId), [recordId]);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [current, setCurrent] = useState<LotoRecord | null>(null);
  const people = API_CONFIGURED ? {} : MOCK_PEOPLE;
  if (rec.error != null) return <ErrorNotice error={rec.error} />;
  const r = current ?? rec.data;
  if (!r) return <ListSkeleton rows={6} label="Loading lockout" />;
  const next = nextLotoStep(r);
  const needNote = next === "verify" || (next === "release" && releaseNeedsNote(r));

  async function act() {
    if (!r || !next) return;
    setBusy(true); setError(null);
    try { setCurrent(await (next === "verify" ? verifyLoto(r.id, note) : releaseLoto(r.id, note))); setNote(""); }
    catch (e) { setError(e); } finally { setBusy(false); }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <LotoStatusBadge status={r.status} />
          <h2 className="text-lg font-semibold text-ink">{machineName(r.machine_id)} · {r.reason}</h2>
        </div>
        <Button className="print:hidden" onClick={() => window.print()}>Print record</Button>
      </div>
      <p className="hidden text-xs text-ink-muted print:block">Record {r.id} · printed {fmtTime(new Date().toISOString())}</p>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[1fr_22rem]">
        <div className="space-y-4">
          <Card>
            <CardHeader title="Energy sources isolated" subtitle="Frozen on this record when it was locked." />
            <div className="px-4 py-3">
              <ul className="space-y-2 md:hidden">
                {r.energy_sources.map((s, i) => (
                  <li key={i} className="rounded-md border border-line px-3 py-2 text-sm">
                    <p className="font-medium">{i + 1}. {s.label} <span className="text-xs text-ink-muted">({energyLabel(s.kind)})</span></p>
                    <p className="text-xs text-ink-muted">Isolate at {s.isolation_point}</p>
                    {s.method && <p className="text-xs text-ink-muted">{s.method}</p>}
                  </li>
                ))}
              </ul>
              <div className="hidden overflow-hidden rounded-lg border border-line md:block print:block">
                <NamedTable className="w-full border-collapse text-sm">
                  <thead><tr><Th>#</Th><Th>Source</Th><Th>Kind</Th><Th>Isolation point</Th><Th>Method and check</Th></tr></thead>
                  <tbody>{r.energy_sources.map((s, i) => (
                    <tr key={i} className="last:[&>td]:border-b-0">
                      <Td className="tabular-nums text-ink-muted">{i + 1}</Td><Td className="font-medium">{s.label}</Td>
                      <Td>{energyLabel(s.kind)}</Td><Td>{s.isolation_point}</Td><Td className="text-ink-muted">{s.method || "–"}</Td>
                    </tr>))}
                  </tbody>
                </NamedTable>
              </div>
            </div>
          </Card>
          <Card>
            <CardHeader title="Padlocks" subtitle="Each person removes only their own lock." />
            <ul className="divide-y divide-line px-4">
              {r.locks.map((l, i) => (
                <li key={i} className="flex items-center justify-between py-2 text-sm">
                  <span>{l.person}</span><span className="font-mono text-xs text-ink-muted">{l.lock_no}</span>
                </li>
              ))}
            </ul>
          </Card>
        </div>

        <Card className="h-fit">
          <CardHeader title="Steps" />
          <div className="space-y-4 px-4 py-3">
            <ol className="space-y-3">
              <Step n={1} title="Locked out" done when={r.locked_at} who={personLabel(r.locked_by, people)} />
              <Step n={2} title="Zero energy verified" done={!!r.verified_at} when={r.verified_at} who={personLabel(r.verified_by, people)} note={r.verification_note} />
              <Step n={3} title="Released" done={!!r.released_at} when={r.released_at} who={personLabel(r.released_by, people)} note={r.release_note} />
            </ol>
            {next && (
              <form className="space-y-2 border-t border-line pt-3 print:hidden" onSubmit={(e) => { e.preventDefault(); act(); }}>
                <Field label={next === "verify" ? "What did you check to prove zero energy?" : needNote ? "Why release without verification?" : "Release note (optional)"}
                  hint={next === "verify" ? "Try-start, gauge at 0 bar, test for absence of voltage…" : "Guards back, area clear, people informed."}>
                  <Input value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} />
                </Field>
                <Button type="submit" variant="primary" disabled={busy || (needNote && !note.trim())}>
                  {busy ? "Saving…" : next === "verify" ? "Record verification" : "Record release"}
                </Button>
              </form>
            )}
            {error != null && <ErrorNotice error={error} />}
            {!next && <Notice tone="success">Closed. A released record cannot be changed.</Notice>}
          </div>
        </Card>
      </div>
      <p className="text-xs text-ink-faint">{NEVER_CONTROLS}</p>
    </div>
  );
}
