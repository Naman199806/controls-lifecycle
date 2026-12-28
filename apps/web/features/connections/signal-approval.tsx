"use client";
/**
 * Approve a line's signals (brief 365). What does not fit comes first, one by one, each with why; the rest in groups
 * that are the same decision. Nothing is preselected and no button approves everything: one approval covers one
 * group, a person can take a machine out first, and can undo afterwards.
 */
import { useCallback, useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, Input, Select } from "@/components/ui/primitives";
import { ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import { useConnectT } from "@/lib/i18n/connect";
import { answerMachineName, approveSignals, getSignalPlan, readWaitingSignals, turnOnApproved, undoApproval } from "./api";
import {
  approveBody, cycleFor, groupNow, groupRule, groupTitle, heldText, itemKey, roleName, toTurnOn, valuesMissing, waitingCount,
  whyText, type Cycles, type SignalItem, type SignalPlan,
} from "./signal-groups";

const SOON_MS = 5_000;
const LATER_MS = 20_000;
const READ_AGAIN_MS = 10 * 60_000;

function Tag({ item }: { item: SignalItem }) {
  const { t } = useConnectT();
  return (
    <span className="min-w-0">
      <span className="block text-sm font-medium text-ink">{item.machine_name ?? t("signals.no_machine")}</span>
      <span className="block break-all font-mono text-xs text-ink-faint">{item.name} · {item.connection}</span>
    </span>
  );
}

function Value({ item }: { item: SignalItem }) {
  const { t } = useConnectT();
  return (
    <span className="text-sm tabular-nums text-ink" data-testid="signal-value">
      {item.value == null ? <span className="text-ink-muted">{t("signals.no_value")}</span> : t("signals.value_now", { value: item.value || "“”" })}
    </span>
  );
}

function CycleInput({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) {
  return <Input aria-label={label} placeholder={label} className="h-11 w-full sm:w-64" inputMode="decimal" value={value} onChange={(e) => onChange(e.target.value)} />;
}

export function SignalApproval({ lineId, onTurnedOn }: { lineId: string; onTurnedOn?: () => void }) {
  const { t } = useConnectT();
  const [plan, setPlan] = useState<SignalPlan | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [out, setOut] = useState<ReadonlySet<string>>(new Set());
  const [cycles, setCycles] = useState<Cycles>({});
  const [picked, setPicked] = useState<Record<string, string>>({});

  const load = useCallback(() => getSignalPlan(lineId).then((p) => { setPlan(p); }, setError), [lineId]);
  const waiting = plan ? waitingCount(plan) > 0 : false;
  const soon = plan ? valuesMissing(plan) : false;
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    const timer = window.setInterval(() => { if (document.visibilityState !== "hidden") load(); }, soon ? SOON_MS : LATER_MS);
    return () => window.clearInterval(timer);
  }, [load, soon]);
  useEffect(() => {
    if (!waiting) return;
    const ask = () => { readWaitingSignals(lineId).catch(() => {}); };   // a person who may only look sees what is read
    ask();
    const timer = window.setInterval(ask, READ_AGAIN_MS);
    return () => window.clearInterval(timer);
  }, [lineId, waiting]);

  async function act(what: () => Promise<void>) {
    setBusy(true); setError(null);
    try { await what(); } catch (e) { setError(e); } finally { await load(); setBusy(false); }
  }
  const approve = (body: ReturnType<typeof approveBody>) => act(() => approveSignals(lineId, body));

  if (!plan) return error != null ? <ErrorNotice error={error} /> : <ListSkeleton rows={5} label={t("signals.loading")} />;

  const takenOut = plan.groups.flatMap((g) => g.items.filter((i) => out.has(itemKey(i))).map((item) => ({ item, group: g })));
  const alone = [...plan.singles.map((item) => ({ item, group: undefined })), ...takenOut];
  const turnOn = toTurnOn(plan);

  return (
    <div className="space-y-4" data-testid="signal-approval">
      <Card>
        <CardHeader title={t("signals.title", { line: plan.line_name })} subtitle={t("signals.intro")} />
        <p className="px-4 py-3 text-sm text-ink" role="status">
          {waitingCount(plan) ? t("signals.waiting", { n: waitingCount(plan) }) : t("signals.nothing_waiting")}
          {plan.by_hand > 0 && ` ${t("signals.by_hand", { n: plan.by_hand })}`}
        </p>
      </Card>
      {error != null && <ErrorNotice error={error} />}

      {(plan.names.length > 0 || alone.length > 0) && (
        <section aria-label={t("signals.first")} className="space-y-3">
          <h3 className="text-sm font-semibold text-ink">{t("signals.first")}</h3>
          {plan.names.map((q) => {
            const closest = plan.machines.find((m) => m.id === q.closest_machine_id);
            return (
              <Card key={q.name} role="group" aria-label={t("signals.name.title", { name: q.name })}>
                <CardHeader title={t("signals.name.title", { name: q.name })} subtitle={t("signals.name.why", { name: q.name, n: q.items.length })} />
                <ul className="divide-y divide-line">
                  {q.items.map((i) => (
                    <li key={itemKey(i)} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2">
                      <span className="min-w-0 break-all font-mono text-xs text-ink-faint">{i.name} · {i.connection}</span><Value item={i} />
                    </li>
                  ))}
                </ul>
                <div className="flex flex-wrap items-center gap-2 border-t border-line px-4 py-3">
                  {closest && <Button variant="primary" className="min-h-11" disabled={busy} onClick={() => act(() => answerMachineName(q.name, closest.id))}>{t("signals.name.yes", { machine: closest.name })}</Button>}
                  <Select aria-label={t("signals.name.other", { name: q.name })} className="h-11" value={picked[q.name] ?? ""} onChange={(e) => setPicked({ ...picked, [q.name]: e.target.value })}>
                    <option value="">{t("signals.name.other", { name: q.name })}</option>
                    {plan.machines.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
                  </Select>
                  <Button className="min-h-11" disabled={busy || !picked[q.name]} onClick={() => act(() => answerMachineName(q.name, picked[q.name]))}>{t("signals.name.use")}</Button>
                </div>
              </Card>
            );
          })}
          {alone.map(({ item, group }) => {
            const key = itemKey(item);
            const machine = item.machine_id ?? picked[key];
            const needsCycle = item.role === "good_count" && cycleFor(item, cycles, group) == null;
            const title = t("signals.one.title", { role: roleName(t, item.role), machine: item.machine_name ?? item.name });
            return (
              <Card key={key} role="group" aria-label={title}>
                <CardHeader title={title} />
                <div className="space-y-2 px-4 py-3">
                  <div className="flex flex-wrap items-start justify-between gap-2"><Tag item={item} /><Value item={item} /></div>
                  <ul className="list-disc pl-5 text-sm text-ink">
                    {(group ? [t("signals.why.taken_out")] : whyText(t, item)).map((w) => <li key={w}>{w}</li>)}
                  </ul>
                  <div className="flex flex-wrap items-center gap-2">
                    {!item.machine_id && (
                      <Select aria-label={t("signals.one.machine", { tag: item.name })} className="h-11" value={picked[key] ?? ""} onChange={(e) => setPicked({ ...picked, [key]: e.target.value })}>
                        <option value="">{t("signals.one.machine", { tag: item.name })}</option>
                        {plan.machines.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
                      </Select>
                    )}
                    {item.role === "good_count" && <CycleInput label={t("signals.cycle_one", { machine: item.machine_name ?? item.name })} value={cycles[key] ?? ""} onChange={(v) => setCycles({ ...cycles, [key]: v })} />}
                    <Button className="min-h-11" disabled={busy || !machine || needsCycle} onClick={() => approve(approveBody([item], cycles, undefined, machine))}>{t("signals.one.approve")}</Button>
                    {group && <Button className="min-h-11" onClick={() => setOut(new Set([...out].filter((k) => k !== key)))}>{t("signals.one.put_back")}</Button>}
                  </div>
                </div>
              </Card>
            );
          })}
        </section>
      )}

      {plan.groups.length > 0 && (
        <section aria-label={t("signals.groups")} className="space-y-3">
          <h3 className="text-sm font-semibold text-ink">{t("signals.groups")}</h3>
          {plan.groups.map((g) => {
            const now = groupNow(g, out, cycles);
            if (!now.items.length) return null;
            const title = groupTitle(t, g, now.items.length);
            return (
              <Card key={g.key} role="group" aria-label={title} data-testid="signal-group">
                <CardHeader title={title} subtitle={groupRule(t, g)} />
                <ul className="divide-y divide-line">
                  {now.items.map((i) => (
                    <li key={itemKey(i)} className="grid gap-2 px-4 py-2 sm:grid-cols-[minmax(0,1fr)_auto_auto] sm:items-center">
                      <Tag item={i} />
                      <Value item={i} />
                      <Button size="sm" className="min-h-11 justify-self-start" aria-label={t("signals.group.take_out_of", { machine: i.machine_name ?? "" })}
                        onClick={() => setOut(new Set([...out, itemKey(i)]))}>{t("signals.group.take_out")}</Button>
                    </li>
                  ))}
                </ul>
                <div className="space-y-2 border-t border-line px-4 py-3">
                  {now.held.length > 0 && <Notice tone="danger">{t("signals.held.intro")} {heldText(t, now.held).join(" ")}</Notice>}
                  <div className="flex flex-wrap items-center gap-2">
                    {g.role === "good_count" && <CycleInput label={t("signals.cycle_group")} value={cycles[g.key] ?? (g.ideal_cycle_seconds ? String(g.ideal_cycle_seconds) : "")} onChange={(v) => setCycles({ ...cycles, [g.key]: v })} />}
                    <Button variant="primary" className="min-h-11" disabled={busy || !now.ready} aria-label={t("signals.group.approve_named", { title })}
                      onClick={() => approve(approveBody(now.items, cycles, g))}>{t("signals.group.approve", { n: now.items.length })}</Button>
                  </div>
                </div>
              </Card>
            );
          })}
        </section>
      )}

      {plan.approved.length > 0 && (
        <section aria-label={t("signals.approved")} className="space-y-3">
          <h3 className="text-sm font-semibold text-ink">{t("signals.approved")}</h3>
          {plan.approved.map((a) => {
            const title = t("signals.group.title", { role: roleName(t, a.role), tag: a.tag, n: a.items.length });
            return (
              <Card key={a.approval_id} role="group" aria-label={title}>
                <CardHeader title={title} actions={<Button className="min-h-11" disabled={busy} aria-label={t("signals.undo_named", { title })} onClick={() => act(() => undoApproval(lineId, a.approval_id))}>{t("signals.undo")}</Button>} />
                <details className="px-4 py-2" open={a.items.some((i) => (i.why ?? []).length > 0)}>
                  <summary className="min-h-11 cursor-pointer py-3 text-sm text-ink-muted">{t("signals.show_tags", { n: a.items.length })}</summary>
                  <ul className="divide-y divide-line">
                    {a.items.map((i) => (
                      <li key={itemKey(i)} className="grid gap-2 py-2 sm:grid-cols-[minmax(0,1fr)_auto_auto] sm:items-center">
                        <span><Tag item={i} />{(i.why ?? []).map((w) => <span key={w.code} className="block text-xs text-danger">{t(`signals.held.${w.code}`, { machine: i.machine_name ?? "" })}</span>)}</span>
                        <Value item={i} />
                        <Button size="sm" className="min-h-11 justify-self-start" disabled={busy} aria-label={t("signals.group.take_out_of", { machine: i.machine_name ?? "" })}
                          onClick={() => act(() => undoApproval(lineId, a.approval_id, i.machine_id))}>{t("signals.group.take_out")}</Button>
                      </li>
                    ))}
                  </ul>
                </details>
              </Card>
            );
          })}
        </section>
      )}

      {turnOn.length > 0 && (
        <Card>
          <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
            <p className="text-sm text-ink">{t("signals.turn_on.text", { sources: turnOn.map((c) => c.label).join(", ") })}</p>
            <Button variant="primary" className="min-h-11" disabled={busy} onClick={() => act(async () => { await turnOnApproved(turnOn.map((c) => c.id)); onTurnedOn?.(); })}>{t("signals.turn_on.button", { n: turnOn.length })}</Button>
          </div>
        </Card>
      )}
    </div>
  );
}
