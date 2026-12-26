"use client";
/** My alerts on the phone (brief 129): the right alert when the line needs me, and approvals in one tap.
 *  Inbox: alerts sent to me (a stop, a review waiting ...), newest and escalations first; a review can be approved or
 *  sent back from here (the Line Hub review endpoint), and acknowledging stops the escalation to the backup steward.
 *  Settings: thresholds, quiet hours, escalate-after and the daily cap per line; defaults follow my role.
 *  Rules decide who gets what (rules.alerting); nothing here says a part is safe, and nothing writes to a plant system. */
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { optimistic } from "@/lib/api/optimistic";
import { Badge, Button, Card, EmptyState, Field, Input, PageHeader, Select } from "@/components/ui/primitives";
import { NONE, type AreaFilterData } from "@/features/line-areas/logic";
import { useLineArea } from "@/features/line-areas/use-line-area";
import { useT } from "@/lib/i18n/use-locale";
import { listLines, listPlants } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { ackAlert, decideReview, getAlertRules, listAlerts, resolveAlert, saveAlertRules } from "./api";
import { KIND_ORDER, ageLabel, hasThreshold, offsetFromBrowser, quietLabel, ruleSentence, safeLink, sortInbox, toBody, validateRule } from "./logic";
import { disablePush, enablePush, pushState, type PushState } from "./push";
import type { AlertEvent, AlertRule } from "./types";

/** About the line as a whole: no area to limit them to (routes/alerts_rules.py). */
const LINE_WIDE: AlertRule["kind"][] = ["oee_below_target", "review_waiting"];

const PUSH_TEXT: Record<PushState, string> = {
  unsupported: "This browser cannot receive push alerts. Alerts still appear here.",
  no_key: "Push is not set up for this site yet. Alerts still appear here.",
  denied: "Notifications are blocked for this site in the browser settings.",
  off: "Push alerts are off on this phone.",
  on: "Push alerts are on for this phone.",
};

function PushCard() {
  const st = useLoad(pushState, []);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const state = st.data;
  async function toggle(fn: () => Promise<PushState>) {
    setBusy(true); setErr(null);
    try { await fn(); st.reload(); } catch (e) { setErr(e); } finally { setBusy(false); }
  }
  return (
    <Card aria-label="Push alerts" className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
      <p className="text-sm text-ink-muted">{state ? PUSH_TEXT[state] : "Checking push alerts…"}</p>
      {state === "off" && <Button variant="primary" disabled={busy} onClick={() => toggle(enablePush)}>Turn on push alerts</Button>}
      {state === "on" && <Button variant="secondary" disabled={busy} onClick={() => toggle(disablePush)}>Turn off</Button>}
      {err != null && <div className="w-full"><ErrorNotice error={err} /></div>}
    </Card>
  );
}

function AlertCard({ e: fromServer, onChanged }: { e: AlertEvent; onChanged: () => void }) {
  // Brief 260: "I've got it" and "Resolved" show at once; `patch` is what the person just did, dropped if the server refuses.
  const [patch, setPatch] = useState<Partial<AlertEvent>>({});
  const [refused, setRefused] = useState("");
  const e: AlertEvent = { ...fromServer, ...patch };
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const [asking, setAsking] = useState(false);
  const [comment, setComment] = useState("");
  const [done, setDone] = useState<string | null>(null);
  const open = e.acknowledged_at == null;
  async function mark(change: Partial<AlertEvent>, call: () => Promise<AlertEvent>) {
    setRefused("");
    const r = await optimistic({ apply: () => setPatch(change), rollback: () => setPatch({}), commit: call });
    if (r.ok) onChanged(); else setRefused(r.error);
  }
  async function run(fn: () => Promise<unknown>) {
    setBusy(true); setErr(null);
    try { await fn(); onChanged(); } catch (x) { setErr(x); } finally { setBusy(false); }
  }
  return (
    <Card aria-label={e.title} className="space-y-2 px-4 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={e.escalated ? "danger" : open ? "accent" : "neutral"}>{e.escalated ? "Owner did not respond" : e.label}</Badge>
        {e.state === "resolved" ? <Badge tone="neutral">Resolved</Badge> : !open && <Badge tone="success">Acknowledged</Badge>}
        {(e.occurrence_count ?? 1) > 1 && <Badge tone="info">{e.occurrence_count} times</Badge>}
        {e.chattering && <Badge tone="danger">Chattering</Badge>}
        {e.escalated_to_manager && <Badge tone="danger">Sent to your manager</Badge>}
        <span className="text-xs text-ink-muted">{e.line_name ? `${e.line_name} · ` : ""}{ageLabel(e.created_at, new Date())}</span>
      </div>
      <h3 className="text-base font-semibold text-ink">{e.title}</h3>
      {e.detail && <p className="text-sm text-ink-muted">{e.detail}</p>}
      {e.reason_note && <p className="text-xs text-ink-faint">{e.reason_note}</p>}
      {e.why && (
        <p aria-label="Why this fired" className="text-xs text-ink-muted">
          Why: {e.why}{" "}
          {e.tune_link && <Link className="font-medium text-accent underline-offset-2 hover:underline" href={e.tune_link}>Tune this rule</Link>}
        </p>
      )}
      {done && <p role="status" className="rounded-md bg-success-soft px-3 py-2 text-sm text-success">{done}</p>}
      {asking && (
        <Field label="What should change?">
          <Input aria-label="What should change?" value={comment} onChange={(ev) => setComment(ev.target.value)} placeholder="Step 2 needs the hook tool" />
        </Field>
      )}
      {err != null && <ErrorNotice error={err} />}
      {refused && <p role="alert" className="text-sm text-danger">{refused} Nothing was changed.</p>}
      <div className="flex flex-wrap gap-2">
        {e.change_request_id && open && !done && !asking && (
          <>
            <Button variant="primary" disabled={busy} className="min-h-10" onClick={() => run(async () => {
              const status = await decideReview(e, "approve", null);
              setDone(status === "merged" ? "Approved. It is now in line main with your name as the approver." : `Approved (${status}).`);
            })}>Approve</Button>
            <Button variant="secondary" disabled={busy} className="min-h-10" onClick={() => setAsking(true)}>Request changes</Button>
          </>
        )}
        {asking && (
          <Button variant="primary" disabled={busy || !comment.trim()} className="min-h-10" onClick={() => run(async () => {
            await decideReview(e, "request_changes", comment.trim()); setAsking(false); setDone("Sent back to the author with your note.");
          })}>Send back</Button>
        )}
        <Link className="inline-flex min-h-10 items-center rounded-md border border-line-strong bg-surface px-3 text-sm font-medium text-ink hover:bg-surface-sunken focus-visible:outline-2 focus-visible:outline-accent"
          href={safeLink(e.deep_link)}>Open</Link>
        {open && !asking && <Button variant="primary" disabled={busy} className="min-h-10" onClick={() => void mark({ acknowledged_at: new Date().toISOString() }, () => ackAlert(e.id))}>I&apos;ve got it</Button>}
        {!open && e.state !== "resolved" && !asking && <Button variant="secondary" disabled={busy} className="min-h-10" onClick={() => void mark({ state: "resolved" }, () => resolveAlert(e.id))}>Resolved</Button>}
      </div>
      <p className="text-xs text-ink-faint">Rule {e.rule}. {e.source}</p>
    </Card>
  );
}

function Inbox() {
  const [openOnly, setOpenOnly] = useState(false);
  const page = useLoad(() => listAlerts(openOnly), [openOnly]);
  return (
    <section aria-label="Alert inbox" className="space-y-3">
      <PushCard />
      <label className="flex items-center gap-2 text-sm text-ink-muted">
        <input type="checkbox" checked={openOnly} onChange={(e) => setOpenOnly(e.target.checked)} className="size-4" />
        Only what I have not acknowledged{page.data ? ` (${page.data.unread})` : ""}
      </label>
      {page.error != null && <ErrorNotice error={page.error} />}
      {page.data == null && page.error == null && <SkeletonRows rows={3} />}
      {page.data && page.data.items.length === 0 && (
        <EmptyState title="No alerts" body="When your line is down longer than normal, or a review waits on you, it shows here and on your phone." />
      )}
      {page.data && sortInbox(page.data.items).map((e) => <AlertCard key={e.id} e={e} onChanged={page.reload} />)}
    </section>
  );
}

function RuleRow({ rule, areas, onChange }: { rule: AlertRule; areas: AreaFilterData; onChange: (r: AlertRule) => void }) {
  const { t } = useT();
  const set = (p: Partial<AlertRule>) => onChange({ ...rule, ...p });
  return (
    <Card aria-label={rule.label} className="space-y-2 px-4 py-3">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-ink">{rule.label}</h3>
        <label className="flex items-center gap-2 text-sm text-ink-muted">
          <input type="checkbox" className="size-4" checked={rule.enabled} onChange={(e) => set({ enabled: e.target.checked })} aria-label={`${rule.label} on`} />
          On
        </label>
      </div>
      <p className="text-sm text-ink-muted">{ruleSentence(rule)}{rule.saved ? "" : " (default for your role)"}</p>
      {rule.enabled && (
        <div className="grid gap-2 sm:grid-cols-4">
          {hasThreshold(rule.kind) && (
            <Field label={`Threshold (${rule.unit})`}>
              <Input aria-label={`${rule.label} threshold`} type="number" inputMode="decimal" min={0} value={rule.threshold ?? ""}
                onChange={(e) => set({ threshold: e.target.value === "" ? null : Number(e.target.value) })} />
            </Field>
          )}
          <Field label="Escalate after (min)">
            <Input aria-label={`${rule.label} escalate after`} type="number" inputMode="numeric" min={1} max={1440} value={rule.escalate_after_minutes}
              onChange={(e) => set({ escalate_after_minutes: Number(e.target.value) })} />
          </Field>
          <Field label="Quiet from">
            <Input aria-label={`${rule.label} quiet from`} type="time" value={rule.quiet_start ?? ""}
              onChange={(e) => set({ quiet_start: e.target.value || null, utc_offset_minutes: offsetFromBrowser() })} />
          </Field>
          <Field label="Quiet until">
            <Input aria-label={`${rule.label} quiet until`} type="time" value={rule.quiet_end ?? ""}
              onChange={(e) => set({ quiet_end: e.target.value || null, utc_offset_minutes: offsetFromBrowser() })} />
          </Field>
        </div>
      )}
      {areas.offered && rule.enabled && (LINE_WIDE.includes(rule.kind) ? <p className="text-xs text-ink-muted">{t("area.alert_line_only")}</p> : (
        <Field label={t("area.alert_where")} hint={rule.area_id ? t("area.alert_hint") : undefined}>
          <Select aria-label={`${rule.label} ${t("area.alert_where")}`} value={areas.areas.some((a) => a.id === rule.area_id) || rule.area_id === NONE ? rule.area_id! : ""}
            onChange={(e) => set({ area_id: e.target.value || null })}>
            <option value="">{t("area.whole")}</option>
            {areas.areas.map((a) => <option key={a.id} value={a.id}>{t("area.scope", { area: a.name, n: a.machine_ids.length, total: areas.total })}</option>)}
          </Select>
        </Field>
      ))}
      <p className="text-xs text-ink-faint">{quietLabel(rule)}. At most {rule.daily_cap} alerts a day to you.</p>
    </Card>
  );
}

function Settings() {
  const lines = useLoad(async () => {
    const plants = await listPlants();
    return (await Promise.all(plants.map((p) => listLines(p.id)))).flat().map((l) => ({ id: l.id, name: l.name }));
  }, []);
  const [lineId, setLineId] = useState("");
  const current = lineId || lines.data?.[0]?.id || "";
  const loaded = useLoad(async () => (current ? getAlertRules(current) : null), [current]);
  const [edits, setEdits] = useState<Record<string, AlertRule>>({});
  const { data: areas } = useLineArea(current || null);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const rules = (loaded.data?.rules ?? []).map((r) => edits[r.kind] ?? r)
    .sort((a, b) => KIND_ORDER.indexOf(a.kind) - KIND_ORDER.indexOf(b.kind));
  const problem = rules.map((r) => validateRule(toBody(r))).find(Boolean) ?? null;
  async function save() {
    setBusy(true); setErr(null); setMsg(null);
    try {
      await saveAlertRules(current, rules.map(toBody));
      setEdits({}); loaded.reload(); setMsg("Saved. These apply from the next check.");
    } catch (e) { setErr(e); } finally { setBusy(false); }
  }
  return (
    <section aria-label="Alert settings" className="space-y-3">
      {lines.error != null && <ErrorNotice error={lines.error} />}
      {lines.data && lines.data.length === 0 && <EmptyState title="No lines yet" body="Add a line, then choose when it should alert you." />}
      {lines.data && lines.data.length > 0 && (
        <Field label="Line">
          <Select aria-label="Line" value={current} onChange={(e) => { setLineId(e.target.value); setEdits({}); setMsg(null); }}>
            {lines.data.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
          </Select>
        </Field>
      )}
      {loaded.data && <p className="text-sm text-ink-muted">Your role on this line: <strong className="text-ink">{loaded.data.role}</strong>. Defaults follow your role; change what you need.</p>}
      {loaded.error != null && <ErrorNotice error={loaded.error} />}
      {rules.map((r) => <RuleRow key={r.kind} rule={r} areas={areas} onChange={(x) => setEdits((m) => ({ ...m, [x.kind]: x }))} />)}
      {loaded.data && (
        <>
          <p className="text-xs text-ink-faint">If you do not respond, the backup steward is alerted after the escalate time. One alert per event; a daily cap per person. {loaded.data.source}</p>
          {problem && <p role="alert" className="text-sm text-danger">{problem}</p>}
          {err != null && <ErrorNotice error={err} />}
          {msg && <p role="status" className="text-sm text-success">{msg}</p>}
          <Button variant="primary" className="min-h-10" disabled={busy || problem != null || Object.keys(edits).length === 0} onClick={save}>Save alert settings</Button>
        </>
      )}
    </section>
  );
}

export default function AlertsMobilePage() {
  const [tab, setTab] = useState<"inbox" | "settings">("inbox");
  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <PageHeader title="My alerts" description="Told when the line needs you. Approve a review in one tap."
        actions={<Link className="text-sm font-medium text-accent underline-offset-2 hover:underline" href="/alerts/health">Alert health</Link>} />
      <div role="tablist" aria-label="My alerts" className="flex gap-1 border-b border-line">
        {(["inbox", "settings"] as const).map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
            className={`min-h-10 px-4 text-sm font-medium focus-visible:outline-2 focus-visible:outline-accent ${tab === t ? "border-b-2 border-accent text-ink" : "text-ink-muted hover:text-ink"}`}>
            {t === "inbox" ? "Inbox" : "Settings"}
          </button>
        ))}
      </div>
      {tab === "inbox" ? <Inbox /> : <Settings />}
    </div>
  );
}
