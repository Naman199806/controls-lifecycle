"use client";
/** Admin › Adoption funnel (brief 192): where new users stop. Counts and drop-off per step, per plant and per role,
 *  last 30 days. Click a step to see which accounts are stuck there, by role and line (no names). */
import { useState } from "react";
import { Badge, Card, CardHeader, EmptyState, PageHeader, Select, Stat, Table, Td, Th } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getFunnelData } from "./api";
import { dayAgo, easeSummary, funnel, funnelBy, pct, roleLabel, stuckAt } from "./logic";
import { STEPS, type StepKey } from "./types";

export function FunnelPanel() {
  const { data } = useLoad(async () => { const now = new Date(); return { ...(await getFunnelData(now)), now }; }, []);
  const [plant, setPlant] = useState("");
  const [role, setRole] = useState("");
  const [step, setStep] = useState<StepKey>("invited");
  if (!data) return <div className="mx-auto max-w-5xl"><PageHeader title="Adoption funnel" /><SkeletonRows /></div>;

  const now = data.now;
  const plants = [...new Set(data.events.map((e) => e.plant))].sort();
  const roles = [...new Set(data.events.map((e) => e.role))].sort();
  const f = { now, days: 30, plant: plant || undefined, role: role || undefined };
  const steps = funnel(data.events, f);
  const max = Math.max(1, ...steps.map((s) => s.count));
  const stuck = stuckAt(data.events, step, f);
  const stepLabel = STEPS.find((s) => s.key === step)!.label;
  const ease = easeSummary(data.ease);

  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <PageHeader title="Adoption funnel" description="Where new people stop, last 30 days. Product events only: a step, a role, a line and a time. No names, no screen recording." />
      {!data.events.length ? (
        <EmptyState title="Nothing recorded yet" body="Events appear here once people are invited and start using the app. If your company switched recording off in Settings › Product analytics, nothing is collected." />
      ) : (
        <>
          {data.sample && <p className="text-xs text-ink-faint" data-testid="funnel-sample">Sample data plus anything recorded in this browser.</p>}
          <div className="flex flex-wrap gap-3">
            <label className="text-sm text-ink-muted">Plant{" "}
              <Select aria-label="Filter by plant" value={plant} onChange={(e) => setPlant(e.target.value)}>
                <option value="">All plants</option>{plants.map((p) => <option key={p} value={p}>{p}</option>)}
              </Select></label>
            <label className="text-sm text-ink-muted">Role{" "}
              <Select aria-label="Filter by role" value={role} onChange={(e) => setRole(e.target.value)}>
                <option value="">All roles</option>{roles.map((r) => <option key={r} value={r}>{roleLabel(r)}</option>)}
              </Select></label>
          </div>

          <Card aria-label="Funnel">
            <CardHeader title="Steps" subtitle="Accounts that did each step. Click a step to see who is stuck there." />
            <ol className="divide-y divide-line">
              {steps.map((s, i) => (
                <li key={s.key}>
                  <button type="button" data-testid="funnel-step" data-step={s.key} data-count={s.count} aria-pressed={step === s.key}
                    onClick={() => setStep(s.key)}
                    className={`flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-surface-sunken ${step === s.key ? "bg-surface-sunken" : ""}`}>
                    <span className="w-6 text-xs text-ink-faint">{i + 1}</span>
                    <span className="w-44 shrink-0 text-sm font-medium text-ink">{s.label}</span>
                    <span className="h-2 flex-1 rounded-full bg-surface-sunken" aria-hidden>
                      <span className="block h-2 rounded-full bg-accent" style={{ width: `${Math.round((s.count / max) * 100)}%` }} />
                    </span>
                    <span className="w-10 text-right text-sm font-semibold tabular-nums text-ink">{s.count}</span>
                    <span className="w-44 text-right text-xs text-ink-muted">
                      {s.kept == null ? "" : s.dropped ? `${s.dropped} dropped · ${pct(s.kept)} kept` : `${pct(s.kept)} kept`}
                    </span>
                  </button>
                </li>
              ))}
            </ol>
          </Card>

          <Card aria-label="Stuck accounts">
            <CardHeader title={`Stuck after “${stepLabel}”`} subtitle="Reached this step, not the next. Role and line only; names are on the Team page." />
            {stuck.length ? (
              <Table>
                <thead><tr><Th>Account</Th><Th>Role</Th><Th>Plant</Th><Th>Line</Th><Th>Last step</Th></tr></thead>
                <tbody>
                  {stuck.map((a) => (
                    <tr key={a.account} data-testid="stuck-row">
                      <Td className="font-mono text-xs">{a.account}</Td><Td>{roleLabel(a.role)}</Td><Td>{a.plant}</Td><Td>{a.line}</Td><Td>{dayAgo(a.lastAt, now)}</Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            ) : <p className="px-4 py-3 text-sm text-ink-muted" data-testid="stuck-none">{step === "first_result_viewed" ? "This is the last step, so nobody is stuck after it." : "Nobody is stuck here."}</p>}
          </Card>

          <div className="grid gap-4 md:grid-cols-2">
            {(["plant", "role"] as const).map((field) => (
              <Card key={field} aria-label={`By ${field}`}>
                <CardHeader title={`By ${field}`} subtitle="Accounts per step" />
                <Table>
                  <thead><tr><Th>{field === "plant" ? "Plant" : "Role"}</Th>{STEPS.map((s, i) => <Th key={s.key} className="text-right" title={s.label}>{i + 1}</Th>)}</tr></thead>
                  <tbody>
                    {funnelBy(data.events, field, f).map((g) => (
                      <tr key={g.key}><Td>{field === "role" ? roleLabel(g.key) : g.key}</Td>{g.counts.map((c, i) => <Td key={i} className="text-right tabular-nums">{c}</Td>)}</tr>
                    ))}
                  </tbody>
                </Table>
              </Card>
            ))}
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            {(["first_upload", "first_fix_logged"] as const).map((t) => (
              <Stat key={t} label={`Was this easy? after ${t === "first_upload" ? "first upload" : "first fix"}`}
                value={ease[t].average == null ? "—" : `${ease[t].average.toFixed(1)} / 5`}
                hint={<><Badge>{ease[t].count} answers</Badge> {ease[t].comments} comments</>} />
            ))}
          </div>
        </>
      )}
    </div>
  );
}
