"use client";
import { Badge, Button, Card, Input, Select } from "@/components/ui/primitives";
import { OriginBadge, TextArea } from "./bits";
import { actionIssues, citesOf, disciplineDone, fieldOrigin, issuesFor, newId } from "./logic";
import type { Discipline, DisciplineSpec, Issue, ProblemReport, ReportAction, TeamMember } from "./types";

const KIND_TEXT = { containment: "Containment", corrective: "Corrective", preventive: "Preventive" } as const;

function ActionsEditor({ actions, issues, editable, defaultKind, onChange }: {
  actions: ReportAction[]; issues: Issue[]; editable: boolean; defaultKind: ReportAction["kind"];
  onChange: (next: ReportAction[]) => void;
}) {
  const patch = (id: string, p: Partial<ReportAction>) => onChange(actions.map((a) => {
    if (a.id !== id) return a;
    const next = { ...a, ...p };
    if (next.kind === "containment") next.term = "short";      // containment is short-term (rule)
    return next;
  }));
  return (
    <div className="space-y-2">
      <div className="text-xs font-medium text-ink">Actions</div>
      {actions.length === 0 && <p className="text-xs text-ink-faint">No actions yet.</p>}
      {actions.map((a) => {
        const errs = actionIssues(issues, a.id);
        return (
          <div key={a.id} className="rounded-md border border-line bg-surface-sunken/50 p-2.5">
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge tone={a.term === "long" ? "accent" : "info"}>{a.term === "long" ? "Long-term · permanent" : "Short-term"}</Badge>
              <Badge>{KIND_TEXT[a.kind]}</Badge>
              {a.incident_action_id && <span className="text-xs text-ink-faint">From the incident&apos;s action items</span>}
              {a.proposal_id && <span className="text-xs text-ink-faint">Linked improvement proposal</span>}
            </div>
            {editable ? (
              <div className="mt-2 grid gap-2 sm:grid-cols-[1fr_auto_auto]">
                <Input aria-label="Action" value={a.title} onChange={(e) => patch(a.id, { title: e.target.value })} />
                <Select aria-label="Kind" value={a.kind} onChange={(e) => patch(a.id, { kind: e.target.value as ReportAction["kind"] })}>
                  <option value="containment">Containment</option>
                  <option value="corrective">Corrective</option>
                  <option value="preventive">Preventive</option>
                </Select>
                <Select aria-label="Term" value={a.term} disabled={a.kind === "containment"}
                  onChange={(e) => patch(a.id, { term: e.target.value as ReportAction["term"] })}>
                  <option value="short">Short-term</option>
                  <option value="long">Long-term (permanent)</option>
                </Select>
                <Input aria-label="Owner" placeholder="Owner" value={a.owner ?? ""} aria-invalid={errs.some((i) => i.code.endsWith("owner"))}
                  onChange={(e) => patch(a.id, { owner: e.target.value || null })} />
                <Input aria-label="Due date" type="date" value={a.due_on ?? ""} aria-invalid={errs.some((i) => i.code.endsWith("due"))}
                  onChange={(e) => patch(a.id, { due_on: e.target.value || null })} />
                <Select aria-label="Status" value={a.status} onChange={(e) => patch(a.id, { status: e.target.value as ReportAction["status"] })}>
                  <option value="open">Open</option>
                  <option value="done">Done</option>
                  <option value="cancelled">Cancelled</option>
                </Select>
              </div>
            ) : (
              <div className="mt-1.5 text-sm text-ink">
                {a.title}
                <span className="block text-xs text-ink-muted">
                  {a.owner ?? "No owner"} · {a.due_on ? `due ${a.due_on}` : "no due date"} · {a.status}
                </span>
              </div>
            )}
            {errs.map((i, n) => <p key={n} className="mt-1 text-xs text-danger">{i.message}</p>)}
          </div>
        );
      })}
      {editable && (
        <Button size="sm" variant="ghost" onClick={() => onChange([...actions, {
          id: newId("act"), title: "New action", kind: defaultKind, term: defaultKind === "containment" ? "short" : "long",
          owner: null, due_on: null, status: "open", part_ids: [], note: "" }])}>Add action</Button>
      )}
    </div>
  );
}

function TeamEditor({ team, editable, onChange }: { team: TeamMember[]; editable: boolean; onChange: (t: TeamMember[]) => void }) {
  return (
    <div className="space-y-2">
      <div className="text-xs font-medium text-ink">Team</div>
      {team.map((m, i) => editable ? (
        <div key={i} className="grid grid-cols-[1fr_1fr_auto] gap-2">
          <Input aria-label="Name" value={m.name} onChange={(e) => onChange(team.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))} />
          <Input aria-label="Role" placeholder="Role" value={m.role} onChange={(e) => onChange(team.map((x, j) => (j === i ? { ...x, role: e.target.value } : x)))} />
          <Button size="sm" variant="ghost" aria-label={`Remove ${m.name}`} onClick={() => onChange(team.filter((_, j) => j !== i))}>Remove</Button>
        </div>
      ) : <div key={i} className="text-sm text-ink">{m.name} <span className="text-ink-muted">· {m.role}</span></div>)}
      {team.length === 0 && <p className="text-xs text-ink-faint">No team members yet.</p>}
      {editable && <Button size="sm" variant="ghost" onClick={() => onChange([...team, { name: "Name", role: "" }])}>Add member</Button>}
    </div>
  );
}

const HAS_ACTIONS: Record<string, ReportAction["kind"]> = { "3d:D2": "containment", "3d:D3": "corrective", "8d:D3": "containment", "8d:D5": "corrective", "8d:D6": "corrective" };

/** One discipline: its fields (AI draft and record lines marked until a person edits them), team, actions. */
export function DisciplineCard({ report, spec, value, issues, editable, onChange }: {
  report: ProblemReport; spec: DisciplineSpec; value: Discipline; issues: Issue[]; editable: boolean;
  onChange: (d: Discipline) => void;
}) {
  const mine = issuesFor(issues, spec.key);
  const done = disciplineDone(spec, issues);
  const actionKind = HAS_ACTIONS[`${report.kind}:${spec.key}`];
  return (
    <Card id={`d-${spec.key}`} className="scroll-mt-24">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-3">
        <h3 className="text-sm font-semibold text-ink"><span className="mr-2 font-mono text-ink-muted">{spec.key}</span>{spec.title}</h3>
        {done ? <Badge tone="success">Complete</Badge> : <Badge tone="danger">Needs input</Badge>}
      </div>
      <div className="space-y-4 px-4 py-3">
        {spec.help && <p className="text-xs text-ink-muted">{spec.help}</p>}
        {spec.fields.map((f) => {
          const text = value.text[f.key] ?? "";
          const origin = fieldOrigin(report, spec.key, f.key, text);
          const cites = origin === "ai" || origin === "record" ? citesOf(report, spec.key, f.key) : [];
          const missing = mine.some((i) => i.field === f.key && i.blocking);
          return (
            <div key={f.key}>
              <div className="mb-1 flex flex-wrap items-center gap-1.5">
                <label htmlFor={`${spec.key}-${f.key}`} className="text-xs font-medium text-ink">
                  {f.label}{f.required ? "" : " (optional)"}
                </label>
                <OriginBadge origin={origin} />
                {cites.length > 0 && <span className="text-xs text-ink-faint">cites {cites.length === 1 ? cites[0].replace(/^ev:(.{8}).*/, "event $1…") : `${cites.length} log entries`}</span>}
              </div>
              {editable ? (
                <TextArea id={`${spec.key}-${f.key}`} value={text} placeholder={f.hint || undefined} aria-invalid={missing}
                  onChange={(e) => onChange({ ...value, text: { ...value.text, [f.key]: e.target.value } })} />
              ) : (
                <p className="whitespace-pre-wrap text-sm text-ink">{text || <span className="text-ink-faint">—</span>}</p>
              )}
              {missing && <p className="mt-1 text-xs text-danger">Required. {f.hint}</p>}
            </div>
          );
        })}
        {report.kind === "8d" && spec.key === "D1" && (
          <TeamEditor team={value.team} editable={editable} onChange={(team) => onChange({ ...value, team })} />
        )}
        {(actionKind || value.actions.length > 0) && (
          <ActionsEditor actions={value.actions} issues={issues} editable={editable} defaultKind={actionKind ?? "corrective"}
            onChange={(actions) => onChange({ ...value, actions })} />
        )}
        {mine.filter((i) => !i.field || !spec.fields.some((f) => f.key === i.field)).filter((i) => !i.field?.startsWith("actions[")).map((i, n) => (
          <p key={n} className="text-xs text-danger">{i.message}</p>
        ))}
      </div>
    </Card>
  );
}
