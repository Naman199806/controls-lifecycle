"use client";
/** The approval matrix (brief 202): which section types are General or Controlled and which teams (brief 200) must approve each. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Field } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { useIsAdmin } from "@/features/teams/use-admin";
import { book } from "./api";
import { errText, useActor } from "./bits";
import type { TypeRule } from "./types";
import Link from "next/link";

export function SettingsPanel({ plantId }: { plantId: string }) {
  const admin = useIsAdmin();
  const actor = useActor();
  const { data, error, reload } = useLoad(() => book.settings(plantId), [plantId, actor.id]);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [asking, setAsking] = useState<TypeRule | null>(null);
  const [why, setWhy] = useState("");
  if (error != null) return <ErrorNotice error={error} />;
  if (!data) return <SkeletonRows rows={6} label="Loading settings" />;

  async function run(fn: () => Promise<unknown>, ok: string) { setErr(""); setMsg(""); try { const r = await fn(); setMsg(typeof r === "string" ? r : ok); reload(); } catch (e) { setErr(errText(e)); } }
  const toggleTeam = (t: TypeRule, id: string) => run(() => book.setType(plantId, t.key, { team_ids: t.team_ids.includes(id) ? t.team_ids.filter((x) => x !== id) : [...t.team_ids, id] }), `Updated who approves ${t.label}.`);

  return (
    <Card data-testid="book-settings">
      <CardHeader title="Which sections need approval" subtitle={admin ? "The teams are the ones of the Teams page. All of them must approve." : "Only owners and admins change this."} />
      <div className="overflow-x-auto px-4 pb-2">
        <table className="w-full min-w-[40rem] text-left text-sm" aria-label="Approval matrix">
          <thead><tr className="border-b border-line text-xs text-ink-muted"><th className="py-2 pr-3 font-medium">Section type</th><th className="py-2 pr-3 font-medium">Kind</th><th className="py-2 pr-3 font-medium">Approved by (all of)</th><th className="py-2 font-medium">Acknowledge</th></tr></thead>
          <tbody>{data.types.map((t) => (
            <tr key={t.key} className="border-b border-line align-top last:border-0" data-testid="type-row" data-type={t.key}>
              <td className="py-2 pr-3 text-ink">{t.label}</td>
              <td className="py-2 pr-3">
                {t.controlled ? <Badge tone="accent">Controlled</Badge> : <Badge>General</Badge>}
                {admin && (t.controlled
                  ? <Button size="sm" variant="ghost" onClick={() => setAsking(t)}>Make General…</Button>
                  : <Button size="sm" variant="ghost" onClick={() => void run(() => book.setType(plantId, t.key, { controlled: true, team_ids: t.team_ids.length ? t.team_ids : data.teams.slice(0, 1).map((x) => x.id) }), `${t.label} is now Controlled.`)}>Make Controlled</Button>)}
              </td>
              <td className="py-2 pr-3">
                {t.controlled ? (admin ? (
                  <div className="flex flex-wrap gap-x-3 gap-y-1">{data.teams.map((team) => (
                    <label key={team.id} className="flex items-center gap-1 text-xs text-ink"><input type="checkbox" checked={t.team_ids.includes(team.id)} onChange={() => void toggleTeam(t, team.id)} aria-label={`${team.name} approves ${t.label}`} />{team.name}</label>))}</div>
                ) : t.team_names.join(", ")) : <span className="text-ink-muted">Nobody: saved at once</span>}
              </td>
              <td className="py-2">{t.controlled ? (admin
                ? <label className="flex items-center gap-1 text-xs text-ink"><input type="checkbox" checked={t.ack} onChange={() => void run(() => book.setType(plantId, t.key, { ack: !t.ack }), `Updated acknowledgements for ${t.label}.`)} aria-label={`People acknowledge changes to ${t.label}`} />Required</label>
                : t.ack ? "Required" : "No") : "—"}</td>
            </tr>))}</tbody>
        </table>
      </div>
      {asking && (
        <form className="space-y-2 border-t border-line p-4" aria-label="Make a section type General" onSubmit={(e) => { e.preventDefault(); if (why.trim()) void run(async () => { const c = await book.makeGeneral(plantId, asking.key, why); setAsking(null); setWhy(""); return `Sent for approval as ${c.ref}.`; }, ""); }}>
          <p className="text-sm text-ink">Turning {asking.label} into a General section needs approval from {asking.team_names.join(", ")}.</p>
          <Field label="Why should it stop needing approval?"><textarea aria-label="Reason to make it General" value={why} onChange={(e) => setWhy(e.target.value)} rows={2} maxLength={2000} className="w-full rounded-md border border-line-strong bg-surface p-2 text-sm text-ink focus:border-accent focus:outline-none" /></Field>
          <div className="flex gap-2"><Button type="submit" variant="primary" disabled={!why.trim()}>Ask for approval</Button><Button type="button" variant="ghost" onClick={() => setAsking(null)}>Cancel</Button></div>
        </form>)}
      <div className="space-y-1 border-t border-line px-4 py-3 text-xs text-ink-muted">
        <p>{data.source}</p>
        <p>Fixed rules only: Racklore never decides a change is safe, and an approved setpoint is a record and an instruction to people, not a write to a PLC or MES. <Link href={`/tickets/teams`} className="font-medium text-accent-strong hover:underline">Edit teams and who is on them</Link>.</p>
      </div>
      {msg && <p role="status" className="px-4 pb-3 text-sm text-ink">{msg}</p>}
      {err && <p role="alert" className="px-4 pb-3 text-sm text-danger">{err}</p>}
    </Card>
  );
}
