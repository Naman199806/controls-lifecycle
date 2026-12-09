"use client";
/** Settings > References (brief 119): the design-partner program, reference stories drafted from an ended pilot's
 *  confirmed results, the plant's review and approval, and the agreement to take reference calls. Every number in a
 *  story comes from a confirmed result; nothing is public before a person approves it with their name. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, Select } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import { approveStory, draftStory, getReferences, moveStory, patchStory, REFERENCES_USE_API, setReferenceCall, setReferenceCallStatus } from "./api";
import { DesignPartnerTerms } from "./design-partner-terms";
import { dateLabel, editable, metricLine, sourceLabel, statusBadge, storyChecks, validateApprove, validateCall } from "./logic";
import type { EndedPilot, ReferenceCall, ReferenceCallIn, References, Story, StoryDraft } from "./types";

const area = "w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-faint focus:border-accent-strong focus:outline-none focus:ring-2 focus:ring-accent/30";

function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  async function run(fn: () => Promise<unknown>) {
    setBusy(true); setError(null);
    try { await fn(); return true; } catch (e) { setError(e); return false; } finally { setBusy(false); }
  }
  return { busy, error, run, setError };
}

/* ---------- Draft from an ended pilot ---------- */
function EndedPilots({ pilots, onDrafted }: { pilots: EndedPilot[]; onDrafted: (d: StoryDraft) => void }) {
  const act = useAction();
  return (
    <Card>
      <CardHeader title="Ended pilots" subtitle="Draft a one-page story from a pilot's confirmed results. Results nobody confirmed are left out." />
      {pilots.length === 0 ? (
        <div className="px-4 py-3"><EmptyState title="No ended pilot yet" body="When a pilot ends and its results are confirmed, you can draft its story here." /></div>
      ) : (
        <ul className="divide-y divide-line">
          {pilots.map((p) => (
            <li key={p.plan_id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-sm">
              <span className="text-ink">Pilot {dateLabel(p.start_date)} to {dateLabel(p.end_date)}
                <span className="ml-2 text-ink-muted">{p.stories === 0 ? "no story yet" : `${p.stories} ${p.stories === 1 ? "story" : "stories"}`}</span></span>
              <Button size="sm" variant="primary" disabled={act.busy}
                onClick={() => act.run(async () => onDrafted(await draftStory(p.plan_id)))}>Draft story</Button>
            </li>
          ))}
        </ul>
      )}
      {act.error != null && <div className="px-4 pb-3"><ErrorNotice error={act.error} /></div>}
    </Card>
  );
}

/* ---------- One story ---------- */
function Facts({ story }: { story: Story }) {
  return (
    <div className="rounded-md border border-line bg-surface-sunken px-3 py-2">
      <p className="text-xs font-semibold uppercase tracking-wide text-ink-muted">Confirmed facts the story may use</p>
      <ul className="mt-1.5 space-y-1 text-sm">
        {story.metrics.map((m) => (
          <li key={m.key} className="flex flex-wrap items-baseline gap-x-2">
            <span className="font-semibold tabular-nums text-ink">{metricLine(m)}</span>
            <span className="text-ink">{m.label}</span>
            <span className="text-xs text-ink-muted">{sourceLabel(m.source)}{m.evidence.length ? ` · evidence: ${m.evidence.slice(0, 3).join(", ")}${m.evidence.length > 3 ? "…" : ""}` : ""}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function StoryCard({ story, onChanged }: { story: Story; onChanged: () => void }) {
  const [s, setS] = useState(story);
  const [approver, setApprover] = useState("");
  const act = useAction();
  const canEdit = editable(s.status);
  const badge = statusBadge(s.status);
  const why = s.status === "draft" ? storyChecks(s, "submit") : s.status === "plant_review" ? storyChecks(s, "approve") : [];
  const set = (k: keyof Story, v: unknown) => setS((x) => ({ ...x, [k]: v }));

  async function save() {
    const next = await patchStory(s.id, { title: s.title, problem: s.problem, found: s.found, quote: s.quote || null,
      quote_by: s.quote_by || null, anonymised: s.anonymised, anonymised_label: s.anonymised_label || null,
      display_name: s.display_name || null });
    setS(next);
    return next;
  }
  const step = (fn: () => Promise<Story>) => act.run(async () => { setS(await fn()); onChanged(); });

  return (
    <Card>
      <CardHeader title={<span className="flex flex-wrap items-center gap-2">{s.title || "Untitled story"} <Badge tone={badge.tone}>{badge.label}</Badge></span>}
        subtitle={s.status === "approved" ? <>Approved by {s.approved_by_name} on {dateLabel(s.approved_at)}. Shown as <span className="font-medium text-ink">{s.who}</span> on the Customers page.</>
          : s.status === "withdrawn" ? <>Withdrawn {dateLabel(s.withdrawn_at)}. It is not shown anywhere.</>
          : <>{s.label}{s.ai_model ? ` AI draft (${s.ai_model}).` : ""}</>} />
      <div className="space-y-3 px-4 py-3">
        <Facts story={s} />
        <Field label="Title"><Input value={s.title} maxLength={160} disabled={!canEdit} onChange={(e) => set("title", e.target.value)} /></Field>
        <Field label="The problem"><textarea className={area} rows={2} maxLength={1500} value={s.problem} disabled={!canEdit} onChange={(e) => set("problem", e.target.value)} /></Field>
        <Field label="What Racklore found" hint="Use only numbers from the confirmed facts above"><textarea className={area} rows={3} maxLength={2500} value={s.found} disabled={!canEdit} onChange={(e) => set("found", e.target.value)} /></Field>
        <div className="grid gap-3 sm:grid-cols-[2fr_1fr]">
          <Field label="Quote (optional)" hint="In your own words; we never write one for you"><Input value={s.quote ?? ""} maxLength={600} disabled={!canEdit} onChange={(e) => set("quote", e.target.value)} /></Field>
          <Field label="Who said it" hint="A role, e.g. Maintenance manager"><Input value={s.quote_by ?? ""} maxLength={120} disabled={!canEdit} onChange={(e) => set("quote_by", e.target.value)} /></Field>
        </div>
        <fieldset className="grid gap-3 sm:grid-cols-[auto_1fr] sm:items-end" disabled={!canEdit}>
          <Field label="How the story names you">
            <Select value={s.anonymised ? "anon" : "named"} onChange={(e) => set("anonymised", e.target.value === "anon")}>
              <option value="anon">Anonymised</option>
              <option value="named">Named</option>
            </Select>
          </Field>
          {s.anonymised
            ? <Field label="Anonymised label" hint="Kind of plant and region, never the company"><Input placeholder="Tier 1 automotive supplier, Ohio" value={s.anonymised_label ?? ""} maxLength={120} onChange={(e) => set("anonymised_label", e.target.value)} /></Field>
            : <Field label="Company name to show"><Input value={s.display_name ?? ""} maxLength={120} onChange={(e) => set("display_name", e.target.value)} /></Field>}
        </fieldset>
        {canEdit && why.length > 0 && <Notice tone="accent">{why[0]}</Notice>}
        <div className="flex flex-wrap items-end gap-2">
          {canEdit && <Button disabled={act.busy} onClick={() => act.run(save)}>Save edits</Button>}
          {s.status === "draft" && <Button variant="primary" disabled={act.busy} onClick={() => step(async () => { await save(); return moveStory(s.id, "submit"); })}>Send to the plant for review</Button>}
          {s.status === "plant_review" && (
            <>
              <Field label="Approved by" hint="The person at the plant approving it"><Input value={approver} maxLength={120} onChange={(e) => setApprover(e.target.value)} /></Field>
              <Button variant="primary" disabled={act.busy || !!validateApprove(approver)} title={validateApprove(approver) ?? ""}
                onClick={() => step(async () => { await save(); return approveStory(s.id, approver); })}>Approve and publish</Button>
              <Button variant="ghost" disabled={act.busy} onClick={() => step(() => moveStory(s.id, "send-back"))}>Back to draft</Button>
            </>
          )}
          {s.status !== "withdrawn" && <Button variant="danger" disabled={act.busy} onClick={() => step(() => moveStory(s.id, "withdraw"))}>Withdraw</Button>}
        </div>
        {act.error != null && <ErrorNotice error={act.error} />}
      </div>
    </Card>
  );
}

/* ---------- Reference calls ---------- */
function CallCard({ call, stories, onChanged }: { call: ReferenceCall | null; stories: Story[]; onChanged: () => void }) {
  const [editing, setEditing] = useState(call === null);
  const [f, setF] = useState<ReferenceCallIn>({
    contact_name: call?.contact_name ?? "", contact_role: call?.contact_role ?? "", contact_email: call?.contact_email ?? "",
    consent: true, consent_by_name: call?.consent_by_name ?? "", availability: call?.availability ?? "",
    max_calls_per_quarter: call?.max_calls_per_quarter ?? 2, story_id: call?.story_id ?? null,
  });
  const [agree, setAgree] = useState(false);
  const act = useAction();
  const invalid = validateCall(f) ?? (agree ? null : "Tick the consent box.");
  const set = (k: keyof ReferenceCallIn, v: unknown) => setF((x) => ({ ...x, [k]: v }));
  const live = stories.filter((s) => s.status !== "withdrawn");
  return (
    <Card>
      <CardHeader title="Reference calls"
        subtitle={call ? <>Status: <span className="font-medium text-ink">{call.status}</span>. {call.contact_name} ({call.contact_role}), at most {call.max_calls_per_quarter} a quarter, {call.availability}. Consent given by {call.consent_by_name} on {dateLabel(call.consented_at)}.</>
          : "Agree to take a call from a plant considering Racklore. Requests go to the founder, who asks you first; prospects never get your details."}
        actions={call && !editing && (
          <div className="flex gap-2">
            <Button size="sm" onClick={() => setEditing(true)}>Change</Button>
            {call.status === "active"
              ? <Button size="sm" disabled={act.busy} onClick={() => act.run(async () => { await setReferenceCallStatus("paused"); onChanged(); })}>Pause</Button>
              : call.status === "paused" && <Button size="sm" disabled={act.busy} onClick={() => act.run(async () => { await setReferenceCallStatus("active"); onChanged(); })}>Resume</Button>}
            {call.status !== "withdrawn" && <Button size="sm" variant="danger" disabled={act.busy} onClick={() => act.run(async () => { await setReferenceCallStatus("withdrawn"); onChanged(); })}>Withdraw</Button>}
          </div>
        )} />
      {editing && (
        <form className="grid gap-3 px-4 py-3 sm:grid-cols-2" onSubmit={async (e) => {
          e.preventDefault();
          if (invalid) { act.setError(new Error(invalid)); return; }
          if (await act.run(() => setReferenceCall({ ...f, contact_email: f.contact_email?.trim() || null }))) { setEditing(false); onChanged(); }
        }}>
          <Field label="Who can be called"><Input required maxLength={120} value={f.contact_name} onChange={(e) => set("contact_name", e.target.value)} /></Field>
          <Field label="Their role"><Input required maxLength={120} value={f.contact_role} onChange={(e) => set("contact_role", e.target.value)} /></Field>
          <Field label="Email for the founder" hint="Optional; never shown to prospects"><Input type="email" maxLength={200} value={f.contact_email ?? ""} onChange={(e) => set("contact_email", e.target.value)} /></Field>
          <Field label="When calls suit"><Input required maxLength={300} placeholder="Tuesdays 2-4 pm Eastern" value={f.availability} onChange={(e) => set("availability", e.target.value)} /></Field>
          <Field label="Calls a quarter, at most"><Input type="number" min={1} max={12} value={f.max_calls_per_quarter} onChange={(e) => set("max_calls_per_quarter", Number(e.target.value))} /></Field>
          <Field label="About which story">
            <Select value={f.story_id ?? ""} onChange={(e) => set("story_id", e.target.value || null)}>
              <option value="">Any</option>
              {live.map((s) => <option key={s.id} value={s.id}>{s.title}</option>)}
            </Select>
          </Field>
          <Field label="Consent given by" hint="Their name; the date is recorded"><Input required maxLength={120} value={f.consent_by_name} onChange={(e) => set("consent_by_name", e.target.value)} /></Field>
          <label className="flex items-start gap-2 self-end text-sm text-ink">
            <input type="checkbox" className="mt-1" checked={agree} onChange={(e) => setAgree(e.target.checked)} />
            This person agrees to take reference calls the founder arranges, up to the limit above.
          </label>
          <div className="flex gap-2 sm:col-span-2">
            <Button type="submit" variant="primary" disabled={act.busy || !!invalid} title={invalid ?? ""}>Save</Button>
            {call && <Button variant="ghost" onClick={() => setEditing(false)}>Cancel</Button>}
          </div>
        </form>
      )}
      {act.error != null && <div className="px-4 pb-3"><ErrorNotice error={act.error} /></div>}
    </Card>
  );
}

/* ---------- Page ---------- */
function Loaded({ page, reload }: { page: References; reload: () => void }) {
  const [last, setLast] = useState<StoryDraft | null>(null);
  return (
    <div className="space-y-4">
      <DesignPartnerTerms />
      <EndedPilots pilots={page.ended_pilots} onDrafted={(d) => { setLast(d); reload(); }} />
      {last && last.ai_status !== "ok" && last.ai_message && <Notice tone="info">{last.ai_message}</Notice>}
      {page.stories.map((s) => <StoryCard key={`${s.id}:${s.updated_at}`} story={s} onChanged={reload} />)}
      <CallCard key={page.call?.updated_at ?? "none"} call={page.call} stories={page.stories} onChanged={reload} />
    </div>
  );
}

export function ReferencesView() {
  const page = useLoad(getReferences, []);
  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-base font-semibold text-ink">References</h2>
        <p className="mt-0.5 text-sm text-ink-muted">Stories and reference calls from your pilot. Nothing is published until a person here approves it; you can withdraw it at any time.</p>
      </div>
      {!REFERENCES_USE_API && <Notice tone="info">Sample data: one ended sample pilot. No story is published from it.</Notice>}
      {page.error != null ? <ErrorNotice error={page.error} />
        : !page.data ? <ListSkeleton rows={4} label="Loading references" />
        : <Loaded page={page.data} reload={page.reload} />}
    </div>
  );
}
