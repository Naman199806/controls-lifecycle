"use client";
/**
 * A department's queue (brief 227): its open work, oldest first, with ages and SLA breaches. Every row is a ticket and
 * opens the ticket page; the badges are the ticket list's own. Never ranks people: it lists work.
 */
import Link from "next/link";
import { useState } from "react";
import { Badge, Button, ButtonLink, Card, CardHeader, cx, EmptyState, Field, Input, PageHeader, Select } from "@/components/ui/primitives";
import { getMyAreas } from "@/features/line-areas/api";
import { AreaFilter, useScopeText } from "@/features/line-areas/area-filter";
import { useLineArea, useLineParam } from "@/features/line-areas/use-line-area";
import { useLoad } from "@/features/plants/use-load";
import { useT } from "@/lib/i18n/use-locale";
import { PageSkeleton } from "@/components/ui/skeleton";
import { Loading } from "@/components/ui/states";
import { PeopleStack, StatusBadge } from "@/features/tickets/bits";
import { ageText, KIND_LABEL } from "@/features/tickets/logic";
import { useNowMs, usePlaces } from "@/features/tickets/store";
import type { TicketKind } from "@/features/tickets/types";
import { CAUSE_DEPARTMENTS, causeTotals, DEPARTMENTS, IDEA_CATEGORIES, kindOf, kindsFor, PPAP_STATUSES, words, type DepartmentKey, type Kind } from "./logic";
import { useDepartmentQueue, type Queue, type Row } from "./use-department";
import { MayRead } from "@/features/access/may-read";

export function DepartmentQueue({ department }: { department: DepartmentKey }) {
  const all = useDepartmentQueue(department);
  // Brief 346: pick a line that has areas, then an area. No such line: the board is as before.
  const withAreas = useLoad(() => getMyAreas().catch(() => []), []).data ?? [];
  const [lineParam, setLine] = useLineParam();
  const lineId = withAreas.some((l) => l.line_id === lineParam) ? lineParam : null;
  const areas = useLineArea(lineId);
  const scopeText = useScopeText();
  const { t } = useT();
  const { scope } = areas;
  const only = scope ? scopeText(scope) : null;
  const here = (x: { line_id?: string | null; machine_id?: string | null }) => !lineId || (x.line_id === lineId && (!scope || scope.holds(x.machine_id)));
  const q: Queue = { ...all, rows: all.rows.filter(here), stops: all.stops.filter(here) };
  const places = usePlaces();
  const [adding, setAdding] = useState<Kind | null>(null);
  const nowMs = useNowMs();
  const lines = [...new Map((places.data ?? []).map((p) => [p.line_id, p.line])).entries()];
  if (!q.ready) return <PageSkeleton label="Loading the queue" heading />;
  const late = q.rows.filter((r) => r.breaches > 0).length;
  // Leadership raises an escalation by hand here; everyone else raises one from a row.
  const kinds = kindsFor(department);

  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Department queue" title={DEPARTMENTS[department]} description={`${only ? `${only}: ` : ""}${q.rows.length} open · ${late} past SLA`}
        actions={<>
          {department === "continuous_improvement" && <ButtonLink href="/departments/continuous_improvement/work/idea">Quick idea</ButtonLink>}
          <ButtonLink href="/tickets">All tickets</ButtonLink>
        </>} />

      <nav aria-label="Departments" className="flex flex-wrap gap-2">
        {Object.entries(DEPARTMENTS).map(([k, name]) => (
          <Link key={k} href={`/departments/${k}/work`} aria-current={k === department ? "page" : undefined}
            className={cx("flex min-h-10 items-center rounded-full border px-3 text-sm", k === department ? "border-accent bg-accent-soft font-semibold text-ink" : "border-line text-ink-muted hover:text-ink")}>{name}</Link>
        ))}
      </nav>

      {withAreas.length > 0 && (
        <label className="flex items-center gap-2 text-sm text-ink-muted">
          <span>{t("area.board_line")}</span>
          <Select aria-label={t("area.board_line")} className="h-11 w-56 md:h-9" value={lineId ?? ""} onChange={(e) => setLine(e.target.value || null)}>
            <option value="">{t("area.all_lines")}</option>
            {withAreas.map((l) => <option key={l.line_id} value={l.line_id}>{l.line_name}</option>)}
          </Select>
        </label>
      )}
      {lineId && <AreaFilter state={areas} className="mb-0" />}

      {kinds.length > 0 && (
        <div className="flex flex-wrap gap-2" role="group" aria-label="New request">
          {kinds.map((k) => <Button key={k.key} variant={adding?.key === k.key ? "primary" : "secondary"} onClick={() => setAdding(adding?.key === k.key ? null : k)}>New: {k.label}</Button>)}
        </div>
      )}
      {adding && <RequestForm key={adding.key} kind={adding} lines={lines} onSend={async (form, line) => { if (await q.create(adding.key, form, line)) setAdding(null); }} />}
      {q.error && (
        <div role="alert" className="flex flex-wrap items-center gap-2 rounded-md border border-danger/40 bg-danger/10 px-3 py-2 text-sm text-ink">
          <span>{q.error}</span><Button size="sm" onClick={() => window.location.reload()}>Try again</Button>
        </div>
      )}

      {q.rows.length === 0 ? <EmptyState title="Nothing open" body="Open work for this department shows here." /> : (
        <ul aria-label="Open work" className="divide-y divide-line overflow-hidden rounded-lg border border-line bg-surface">
          {q.rows.map((r) => <QueueRow key={r.id} r={r} q={q} department={department} lines={lines} nowMs={nowMs} />)}
        </ul>
      )}

      {CAUSE_DEPARTMENTS.includes(department) && <StopCauses q={q} department={department} only={only} />}
    </div>
  );
}

function RequestForm({ kind, lines, onSend }: { kind: Kind; lines: [string, string][]; onSend: (form: Record<string, string>, line: string) => void }) {
  const [form, setForm] = useState<Record<string, string>>(kind.key === "ppap_item" ? { status: "not_started" } : {});
  const [line, setLine] = useState("");
  const set = (k: string, v: string) => setForm((f) => ({ ...f, [k]: v }));
  return (
    <Card>
      <CardHeader title={kind.label} subtitle={`Goes to the ${kind.team} team · due in ${kind.slaHours / 24} days${kind.key === "eng_change" ? " · Quality and Production approve" : ""}`} />
      <form className="grid gap-3 p-4 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); onSend(form, line); }}>
        {kind.fields.filter((f) => f.key !== "project_id").map((f) => (
          <Field key={f.key} label={f.label}>
            {f.type === "choice"
              ? <Select aria-label={f.label} value={form[f.key] ?? ""} onChange={(e) => set(f.key, e.target.value)}><option value="">Pick one</option>{f.choices.map((c) => <option key={c} value={c}>{words(c)}</option>)}</Select>
              : <Input aria-label={f.label} type={f.type === "date" ? "date" : "text"} maxLength={1000} required={f.required} value={form[f.key] ?? ""} onChange={(e) => set(f.key, e.target.value)} />}
          </Field>
        ))}
        <Field label="Line (optional)">
          <Select aria-label="Line" value={line} onChange={(e) => setLine(e.target.value)}><option value="">No line</option>{lines.map(([id, name]) => <option key={id} value={id}>{name}</option>)}</Select>
        </Field>
        <div className="sm:col-span-2"><Button type="submit" variant="primary">Send request</Button></div>
      </form>
    </Card>
  );
}

function QueueRow({ r, q, department, lines, nowMs }: { r: Row; q: Queue; department: DepartmentKey; lines: [string, string][]; nowMs: number }) {
  const [line, setLine] = useState("");
  const [comment, setComment] = useState("");
  const label = kindOf(r.kind_key)?.label ?? KIND_LABEL[r.kind_key as TicketKind] ?? r.kind_key;
  const projectLine = r.line_id ?? line;
  return (
    <li data-testid="department-row" className="space-y-2 px-3 py-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <Link href={`/tickets/${encodeURIComponent(r.id)}`} className="font-semibold text-ink hover:text-accent-strong hover:underline"><span className="text-ink-muted">{r.number}</span> {r.title}</Link>
          <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-ink-muted">
            <Badge>{label}</Badge><StatusBadge t={r} />
            {nowMs > 0 && <span>Open {ageText(r.created_at, new Date(nowMs))}</span>}
            {r.breaches > 0 && <Badge tone="danger">{r.breaches > 1 ? `Past SLA ×${r.breaches}` : "Past SLA"}</Badge>}
            <span>Asked by {r.author_name}</span>
          </p>
        </div>
        <div className="flex items-center gap-2">
          <PeopleStack owner={r.owner} assignees={r.assignees} />
          {r.kind_key !== "escalation" && (
            <Button size="sm" variant="ghost" onClick={() => { void q.create("escalation", { reason: `${r.number} raised by hand from the ${DEPARTMENTS[department]} queue.` }, r.line_id, r.id); }}>Escalate</Button>
          )}
        </div>
      </div>

      {r.approval && (
        <div className="space-y-2 rounded-md border border-line bg-surface-sunken p-2 text-sm" role="group" aria-label={`Approval of ${r.number}`}>
          <p className="font-medium text-ink">Approval: {r.approval.state === "changes" ? "changes requested" : r.approval.state}</p>
          {r.approval.teams.map((t) => (
            <div key={t.name} className="flex flex-wrap items-center gap-2">
              <span className="w-28">{t.name}</span>
              <Badge tone={t.state === "approved" ? "success" : t.state === "pending" ? "neutral" : "danger"}>{words(t.state)}</Badge>
              {t.by_name && <span className="text-xs text-ink-muted">{t.by_name}{t.comment ? `: ${t.comment}` : ""}</span>}
              {r.approval!.state !== "approved" && r.approval!.state !== "rejected" && (
                <span className="flex gap-1">
                  <Button size="sm" aria-label={`Approve for ${t.name}`} onClick={() => { void q.decide(r, t.team_id, "approve", comment); }}>Approve</Button>
                  <Button size="sm" variant="ghost" aria-label={`Ask for changes for ${t.name}`} onClick={() => { void q.decide(r, t.team_id, "changes", comment); }}>Changes</Button>
                  <Button size="sm" variant="ghost" aria-label={`Reject for ${t.name}`} onClick={() => { void q.decide(r, t.team_id, "reject", comment); }}>Reject</Button>
                </span>
              )}
            </div>
          ))}
          {r.approval.state !== "approved" && <Input aria-label={`Reason or changes for ${r.number}`} placeholder="Reason or what to change (needed to reject or ask for changes)" maxLength={1000} value={comment} onChange={(e) => setComment(e.target.value)} />}
        </div>
      )}

      {r.kind_key === "ci_idea" && (r.project_id ? (
        <p className="text-sm text-ink">
          <Link className="text-accent-strong hover:underline" href={`/projects/${r.project_id}`}>Project</Link>
          {" · "}{r.outcome?.state === "verified"
            ? `${r.outcome.minutes_per_month} verified minutes a month${r.outcome.savings_per_month != null ? `, $${Math.round(r.outcome.savings_per_month)} a month` : ""}`
            : "Savings and minutes: no data yet"}
        </p>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          {!r.line_id && (
            <Select aria-label={`Line for ${r.number}`} className="w-48" value={line} onChange={(e) => setLine(e.target.value)}>
              <option value="">Pick a line</option>{lines.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
            </Select>
          )}
          <Button size="sm" disabled={!projectLine} onClick={() => { void q.toProject(r, projectLine); }}>Make it a project</Button>
        </div>
      ))}

      {r.kind_key === "ppap_item" && (
        <label className="flex flex-wrap items-center gap-2 text-sm">PPAP status
          <Select aria-label={`PPAP status of ${r.number}`} className="w-44" value={r.details.status ?? "not_started"} onChange={(e) => { void q.setPpap(r, e.target.value); }}>
            {PPAP_STATUSES.map((s) => <option key={s} value={s}>{words(s)}</option>)}
          </Select>
          <span className="text-xs text-ink-muted">Due {r.details.due_on}</span>
        </label>
      )}
    </li>
  );
}

function StopCauses({ q, department, only }: { q: Queue; department: DepartmentKey; only: string | null }) {
  const minutes = causeTotals(q.stops)[department] ?? 0;
  return (
    <Card>
      <CardHeader title={`Stops caused by ${DEPARTMENTS[department]}`} subtitle={`${only ? `${only}: ` : ""}${Math.round(minutes)} minutes tagged here in the stops below. Each tagged stop counts its own minutes.`} />
      {q.stops.length === 0 ? <p className="p-4 text-sm text-ink-muted">No data yet: no stops in the last 28 days.</p> : (
        <ul aria-label="Recent stops" className="divide-y divide-line">
          {q.stops.map((s) => (
            <li key={`${s.stop_id}-${s.segment}`} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2 text-sm">
              <span className="min-w-0">{s.line_name}{s.machine_name ? ` › ${s.machine_name}` : ""} · {s.reason ?? "no reason yet"} · <span className="tabular-nums">{Math.round(s.minutes)} min</span></span>
              {s.department_key === department
                ? <Button size="sm" variant="ghost" onClick={() => { void q.tagStop(s, null); }}>Remove tag</Button>
                : <span className="flex items-center gap-2">
                    {s.department_key && <Badge>{DEPARTMENTS[s.department_key as DepartmentKey]}</Badge>}
                    <Button size="sm" onClick={() => { void q.tagStop(s, department); }}>Caused by us</Button>
                  </span>}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

const TAP = "flex min-h-16 w-full items-center justify-center rounded-lg border-2 border-ink/70 bg-surface px-4 text-lg font-bold text-ink";

/** The 3-tap idea form for a floor phone: what it helps, where, send. Words are optional. */
export function IdeaForm() {
  const q = useDepartmentQueue("continuous_improvement");
  const places = usePlaces();
  const [category, setCategory] = useState("");
  const [line, setLine] = useState<string | null>(null);
  const [idea, setIdea] = useState("");
  const [sent, setSent] = useState(false);
  const lines = [...new Map((places.data ?? []).map((p) => [p.line_id, p.line])).entries()].slice(0, 8);
  if (!q.ready) return <Loading label="Loading…" />;
  if (sent) {
    return (
      <div className="mx-auto max-w-md space-y-3">
        <p role="status" className="rounded-lg border-2 border-accent bg-accent-soft p-4 text-lg font-bold text-ink">Idea sent. It has your name on it.</p>
        <button type="button" className={TAP} onClick={() => { setSent(false); setCategory(""); setLine(null); setIdea(""); }}>Another idea</button>
        <MayRead read="/departments/continuous_improvement/work"><Link className={TAP} href="/departments/continuous_improvement/work">See the ideas</Link></MayRead>
      </div>
    );
  }
  return (
    <div className="mx-auto max-w-md space-y-3">
      <PageHeader title="I have an idea" description={category === "" ? "1 of 3: what does it help?" : line === null ? "2 of 3: where?" : "3 of 3: send it"} />
      {q.error && <p role="alert" className="rounded-md border border-danger/40 bg-danger/10 px-3 py-2 text-sm text-ink">{q.error}</p>}
      {category === "" ? IDEA_CATEGORIES.map((c) => <button key={c} type="button" className={TAP} onClick={() => setCategory(c)}>{words(c)}</button>)
        : line === null ? (
          <>
            {lines.map(([id, name]) => <button key={id} type="button" className={TAP} onClick={() => setLine(id)}>{name}</button>)}
            <button type="button" className={TAP} onClick={() => setLine("")}>Somewhere else</button>
          </>
        ) : (
          <>
            <Input aria-label="Say it in a few words (optional)" placeholder="Say it in a few words (optional)" maxLength={1000} value={idea} onChange={(e) => setIdea(e.target.value)} />
            <button type="button" className={cx(TAP, "border-transparent bg-accent text-accent-ink")}
              onClick={async () => { if (await q.create("ci_idea", idea.trim() ? { category, idea } : { category }, line || null)) setSent(true); }}>Send idea</button>
          </>
        )}
    </div>
  );
}
