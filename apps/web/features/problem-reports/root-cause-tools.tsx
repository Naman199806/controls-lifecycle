"use client";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { Badge, Button, Card, CardHeader, Input, Select, cx } from "@/components/ui/primitives";
import { suggestCauses } from "./api";
import { EvidenceList, TextArea } from "./bits";
import {
  SIX_M, SIX_M_LABEL, addSuggestion, groupCauses, hasRealEvidence, newId, promoteCause, rcaIssues, setCause,
} from "./logic";
import type { Cause, Issue, IsIsNot, ProblemReport, Rca, SixM, SuggestResult, Why } from "./types";

const CAUSE_TONE = { suggested: "accent", accepted: "success", rejected: "neutral" } as const;
const DIMENSIONS: IsIsNot["dimension"][] = ["what", "where", "when", "how_much"];

function SixMSelect({ value, onChange, label }: { value: SixM; onChange: (m: SixM) => void; label: string }) {
  return (
    <div className="w-44 shrink-0">
      <Select aria-label={label} value={value} onChange={(e) => onChange(e.target.value as SixM)}>
        {SIX_M.map((m) => <option key={m} value={m}>{SIX_M_LABEL[m]}</option>)}
      </Select>
    </div>
  );
}

function RootCauses({ rca, incidentId, editable, onChange }: { rca: Rca; incidentId: string; editable: boolean; onChange: (r: Rca) => void }) {
  const set = (i: number, p: Partial<Rca["root_causes"][number]>) =>
    onChange({ ...rca, root_causes: rca.root_causes.map((x, j) => (j === i ? { ...x, ...p } : x)) });
  return (
    <div className="space-y-3">
      {rca.root_causes.length === 0 && <p className="text-sm text-ink-muted">No root cause yet. Accept a fishbone cause and promote it, or add one.</p>}
      {rca.root_causes.map((rc, i) => (
        <div key={i} className={cx("rounded-md border p-3", hasRealEvidence(rc.evidence) ? "border-line" : "border-danger/40")}>
          {editable ? (
            <div className="grid gap-2 sm:grid-cols-[1fr_auto_auto]">
              <Input aria-label="Root cause statement" value={rc.statement} onChange={(e) => set(i, { statement: e.target.value })} />
              <SixMSelect label="6M category" value={rc.category} onChange={(category) => set(i, { category })} />
              <Select aria-label="Occurrence or escape" value={rc.kind} onChange={(e) => set(i, { kind: e.target.value as "occurrence" | "escape" })} className="sm:w-44">
                <option value="occurrence">Why it happened</option>
                <option value="escape">Why not detected</option>
              </Select>
            </div>
          ) : (
            <p className="text-sm font-medium text-ink">{rc.statement} <span className="font-normal text-ink-muted">· {SIX_M_LABEL[rc.category]}</span></p>
          )}
          <div className="mt-2">
            <EvidenceList items={rc.evidence} incidentId={incidentId} editable={editable} onChange={(evidence) => set(i, { evidence })} />
          </div>
          {!hasRealEvidence(rc.evidence) && <p className="mt-1 text-xs text-danger">A root cause needs evidence before review.</p>}
          {editable && <Button size="sm" variant="ghost" className="mt-1" onClick={() => onChange({ ...rca, root_causes: rca.root_causes.filter((_, j) => j !== i) })}>Remove</Button>}
        </div>
      ))}
      {editable && <Button size="sm" variant="secondary" onClick={() => onChange({ ...rca, root_causes: [...rca.root_causes, { statement: "Root cause", category: "machine", kind: "occurrence", evidence: [] }] })}>Add root cause</Button>}
    </div>
  );
}

function FiveWhy({ rca, incidentId, editable, onChange }: { rca: Rca; incidentId: string; editable: boolean; onChange: (r: Rca) => void }) {
  const fw = rca.five_why;
  if (!fw) {
    return editable
      ? <Button size="sm" variant="secondary" onClick={() => onChange({ ...rca, five_why: { problem: rca.fishbone.effect, whys: [{ text: "", evidence: [], hypothesis: false }] } })}>Start a 5-Why</Button>
      : <p className="text-sm text-ink-muted">No 5-Why recorded.</p>;
  }
  const setWhy = (i: number, p: Partial<Why>) => onChange({ ...rca, five_why: { ...fw, whys: fw.whys.map((w, j) => (j === i ? { ...w, ...p } : w)) } });
  return (
    <div className="space-y-3">
      {editable
        ? <Input aria-label="Problem" value={fw.problem} placeholder="The problem" onChange={(e) => onChange({ ...rca, five_why: { ...fw, problem: e.target.value } })} />
        : <p className="text-sm text-ink"><span className="text-ink-muted">Problem:</span> {fw.problem}</p>}
      <ol className="space-y-2">
        {fw.whys.map((w, i) => {
          const status = hasRealEvidence(w.evidence) ? "evidence" : w.hypothesis ? "hypothesis" : "missing";
          return (
            <li key={i} className={cx("rounded-md border p-2.5", status === "missing" ? "border-danger/40" : status === "hypothesis" ? "border-dashed border-line-strong" : "border-line")}>
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-xs text-ink-muted">Why {i + 1}</span>
                {status === "evidence" && <Badge tone="success">Evidence</Badge>}
                {status === "hypothesis" && <Badge tone="accent">Hypothesis · check it</Badge>}
                {status === "missing" && <Badge tone="danger">Needs evidence or mark hypothesis</Badge>}
              </div>
              {editable
                ? <Input aria-label={`Why ${i + 1}`} className="mt-1.5" value={w.text} onChange={(e) => setWhy(i, { text: e.target.value })} />
                : <p className="mt-1 text-sm text-ink">{w.text}</p>}
              <div className="mt-1.5 flex flex-wrap items-center gap-3">
                <EvidenceList items={w.evidence} incidentId={incidentId} editable={editable} onChange={(evidence) => setWhy(i, { evidence })} />
                {editable && (
                  <label className="flex items-center gap-1.5 text-xs text-ink-muted">
                    <input type="checkbox" checked={w.hypothesis} onChange={(e) => setWhy(i, { hypothesis: e.target.checked })} className="size-4 accent-accent" />
                    Hypothesis (not checked yet)
                  </label>
                )}
              </div>
            </li>
          );
        })}
      </ol>
      {editable && fw.whys.length < 7 && (
        <Button size="sm" variant="ghost" onClick={() => onChange({ ...rca, five_why: { ...fw, whys: [...fw.whys, { text: "", evidence: [], hypothesis: false }] } })}>Ask why again</Button>
      )}
    </div>
  );
}

function CauseRow({ c, incidentId, editable, onPatch, onPromote }: {
  c: Cause; incidentId: string; editable: boolean; onPatch: (p: Partial<Cause>) => void; onPromote: () => void;
}) {
  return (
    <li className={cx("rounded-md border p-2", c.status === "rejected" ? "border-line opacity-70" : "border-line bg-surface")}>
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge tone={CAUSE_TONE[c.status]}>{c.status === "suggested" ? "Suggested" : c.status === "accepted" ? "Accepted" : "Rejected"}</Badge>
        {c.origin === "ai" && <span className="text-xs text-ink-faint">AI suggestion</span>}
      </div>
      <p className={cx("mt-1 text-sm", c.status === "rejected" ? "text-ink-muted line-through" : "text-ink")}>{c.text}</p>
      {c.note && <p className="text-xs text-ink-muted">{c.note}</p>}
      <div className="mt-1.5"><EvidenceList items={c.evidence} incidentId={incidentId} editable={editable} onChange={(evidence) => onPatch({ evidence })} /></div>
      {c.status === "accepted" && !hasRealEvidence(c.evidence) && <p className="mt-1 text-xs text-danger">An accepted cause needs evidence.</p>}
      {editable && (
        <div className="mt-1.5 flex flex-wrap gap-1.5">
          {c.status !== "accepted" && <Button size="sm" variant="secondary" onClick={() => onPatch({ status: "accepted" })}>Accept</Button>}
          {c.status !== "rejected" && <Button size="sm" variant="ghost" onClick={() => onPatch({ status: "rejected" })}>Reject</Button>}
          {c.status === "accepted" && <Button size="sm" variant="ghost" onClick={onPromote}>Use as root cause</Button>}
        </div>
      )}
    </li>
  );
}

function Fishbone({ report, rca, editable, onChange }: { report: ProblemReport; rca: Rca; editable: boolean; onChange: (r: Rca) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [got, setGot] = useState<SuggestResult | null>(null);
  const [draft, setDraft] = useState<{ category: SixM; text: string }>({ category: "machine", text: "" });
  const grouped = groupCauses(rca.fishbone.causes);

  async function suggest() {
    setBusy(true); setError(null);
    try { setGot(await suggestCauses(report.id)); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  return (
    <div className="space-y-4">
      {editable
        ? <Field2 label="Effect (the problem)"><Input value={rca.fishbone.effect} onChange={(e) => onChange({ ...rca, fishbone: { ...rca.fishbone, effect: e.target.value } })} /></Field2>
        : <p className="text-sm text-ink"><span className="text-ink-muted">Effect:</span> {rca.fishbone.effect || "—"}</p>}
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {SIX_M.map((m) => (
          <div key={m} className="rounded-lg border border-line bg-surface-sunken/60 p-2.5">
            <div className="mb-1.5 flex items-center justify-between">
              <span className="text-xs font-semibold uppercase tracking-wide text-ink-muted">{SIX_M_LABEL[m]}</span>
              <span className="text-xs tabular-nums text-ink-faint">{grouped[m].length}</span>
            </div>
            <ul className="space-y-1.5">
              {grouped[m].map((c) => (
                <CauseRow key={c.id} c={c} incidentId={report.incident_id} editable={editable}
                  onPatch={(p) => onChange(setCause(rca, c.id, p))} onPromote={() => onChange(promoteCause(rca, c.id))} />
              ))}
              {grouped[m].length === 0 && <li className="text-xs text-ink-faint">No causes</li>}
            </ul>
          </div>
        ))}
      </div>
      {editable && (
        <div className="flex flex-wrap items-end gap-2">
          <SixMSelect label="Category of the new cause" value={draft.category} onChange={(category) => setDraft({ ...draft, category })} />
          <Input aria-label="New cause" placeholder="Add a cause" value={draft.text} onChange={(e) => setDraft({ ...draft, text: e.target.value })} className="min-w-48 flex-1" />
          <Button size="md" variant="secondary" disabled={!draft.text.trim()} onClick={() => {
            onChange({ ...rca, fishbone: { ...rca.fishbone, causes: [...rca.fishbone.causes, { id: newId("c"), category: draft.category, text: draft.text.trim(), evidence: [], status: "accepted", origin: "person", note: "" }] } });
            setDraft({ ...draft, text: "" });
          }}>Add cause</Button>
          <Button size="md" variant="secondary" disabled={busy} onClick={suggest}>{busy ? "Asking…" : "Suggest causes"}</Button>
        </div>
      )}
      {error && <p className="text-sm text-danger">{error}</p>}
      {got && (
        <div className="space-y-3 rounded-lg border border-line p-3">
          {got.confirmed.length > 0 && (
            <div>
              <h4 className="text-xs font-semibold uppercase tracking-wide text-ink-muted">Confirmed before on this machine</h4>
              <ul className="mt-1.5 space-y-1.5">
                {got.confirmed.map((k) => (
                  <li key={k.report_id} className="text-sm">
                    <Badge tone="success">Confirmed</Badge>{" "}
                    <span className="text-ink">{k.root_cause}</span>{" "}
                    <Link href={k.href} className="text-xs text-ink-muted underline underline-offset-2">{k.label}</Link>
                  </li>
                ))}
              </ul>
              <p className="mt-1 text-xs text-ink-faint">{got.note}</p>
            </div>
          )}
          <div>
            <h4 className="text-xs font-semibold uppercase tracking-wide text-ink-muted">{got.label}</h4>
            {got.message && <p className="text-sm text-ink-muted">{got.message}</p>}
            <ul className="mt-1.5 space-y-1.5">
              {got.suggestions.map((s) => {
                const added = rca.fishbone.causes.some((c) => c.id === s.id || c.text.toLowerCase() === s.text.toLowerCase());
                return (
                  <li key={s.id} className="flex flex-wrap items-center gap-2 text-sm">
                    <Badge>{SIX_M_LABEL[s.category]}</Badge>
                    <span className="text-ink">{s.text}</span>
                    <span className="text-xs text-ink-faint">cites {s.evidence.map((e) => e.label).join("; ")}</span>
                    <Button size="sm" variant="ghost" disabled={added} onClick={() => onChange(addSuggestion(rca, s))}>{added ? "In the fishbone" : "Add to fishbone"}</Button>
                  </li>
                );
              })}
            </ul>
            {got.dropped.length > 0 && <p className="mt-1 text-xs text-ink-faint">Removed by the rules: {got.dropped.join(" · ")}</p>}
          </div>
        </div>
      )}
    </div>
  );
}

function Field2({ label, children }: { label: string; children: ReactNode }) {
  return <label className="block"><span className="mb-1 block text-xs font-medium text-ink">{label}</span>{children}</label>;
}

function IsIsNotTable({ rca, editable, onChange }: { rca: Rca; editable: boolean; onChange: (r: Rca) => void }) {
  const rows = DIMENSIONS.map((d) => rca.is_is_not.find((x) => x.dimension === d) ?? { dimension: d, is_: "", is_not: "" });
  const set = (d: IsIsNot["dimension"], p: Partial<IsIsNot>) => {
    const next = rows.map((r) => (r.dimension === d ? { ...r, ...p } : r)).filter((r) => r.is_.trim() || r.is_not.trim());
    onChange({ ...rca, is_is_not: next });
  };
  return (
    <div className="space-y-2">
      <div className="hidden grid-cols-[7rem_1fr_1fr] gap-2 text-xs font-semibold uppercase tracking-wide text-ink-muted md:grid">
        <span /><span>Is</span><span>Is not</span>
      </div>
      {rows.map((r) => (
        <div key={r.dimension} className="grid gap-2 md:grid-cols-[7rem_1fr_1fr]">
          <span className="pt-2 text-xs font-medium text-ink">{r.dimension === "how_much" ? "How much" : r.dimension[0].toUpperCase() + r.dimension.slice(1)}</span>
          {editable ? (
            <>
              <TextArea aria-label={`${r.dimension}: is`} placeholder="Is" className="min-h-10" value={r.is_} onChange={(e) => set(r.dimension, { is_: e.target.value })} />
              <TextArea aria-label={`${r.dimension}: is not`} placeholder="Is not" className="min-h-10" value={r.is_not} onChange={(e) => set(r.dimension, { is_not: e.target.value })} />
            </>
          ) : (
            <>
              <p className="text-sm text-ink">{r.is_ || "—"}</p>
              <p className="text-sm text-ink-muted">{r.is_not || "—"}</p>
            </>
          )}
        </div>
      ))}
    </div>
  );
}

/** Root cause work: the statements with evidence (what review needs), the guided 5-Why, the 6M fishbone with AI
 *  suggestions to accept or reject, and is / is-not. */
export function RootCauseTools({ report, rca, issues, editable, onChange }: {
  report: ProblemReport; rca: Rca; issues: Issue[]; editable: boolean; onChange: (r: Rca) => void;
}) {
  const mine = rcaIssues(issues).filter((i) => i.blocking);
  return (
    <div className="space-y-4">
      {mine.length > 0 && (
        <ul className="rounded-lg border border-danger/30 bg-danger-soft px-3 py-2 text-sm text-danger">
          {mine.map((i, n) => <li key={n}>{i.message}</li>)}
        </ul>
      )}
      <Card>
        <CardHeader title="Root cause" subtitle="What review needs: each root cause with the evidence that proves it." />
        <div className="px-4 py-3"><RootCauses rca={rca} incidentId={report.incident_id} editable={editable} onChange={onChange} /></div>
      </Card>
      <Card>
        <CardHeader title="Fishbone (6M)" subtitle="Causes by category. AI suggestions stay suggestions until you accept or reject them." />
        <div className="px-4 py-3"><Fishbone report={report} rca={rca} editable={editable} onChange={onChange} /></div>
      </Card>
      <div className="grid gap-4 xl:grid-cols-2">
        <Card>
          <CardHeader title="5-Why" subtitle="Each why rests on evidence or is marked a hypothesis." />
          <div className="px-4 py-3"><FiveWhy rca={rca} incidentId={report.incident_id} editable={editable} onChange={onChange} /></div>
        </Card>
        <Card>
          <CardHeader title="Is / is not" subtitle="Where the problem shows and where it could but does not." />
          <div className="px-4 py-3"><IsIsNotTable rca={rca} editable={editable} onChange={onChange} /></div>
        </Card>
      </div>
    </div>
  );
}
