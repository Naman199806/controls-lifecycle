"use client";
/** The ticket's side panel: owner, assignees, team, kind, priority, due, place, labels, links, parts, project, following. */
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { Button, Card, Field, Input, Select } from "@/components/ui/primitives";
import { useTicketProjects } from "@/features/projects/board-store";
import { Avatar } from "./bits";
import { KIND_LABEL, LINK_LABEL, PRIORITY_LABEL, type Change } from "./logic";
import { ME, usePeople, usePlaces } from "./store";
import { LINK_KINDS, PRIORITIES, TICKET_KINDS, type LinkKind, type Ticket, type TicketLink } from "./types";

const DEFAULT_LABELS = ["safety", "PM", "changeover", "recurring"];

function Row({ label, children }: { label: string; children: ReactNode }) {
  return <div className="space-y-1 px-4 py-3"><h3 className="text-xs font-medium text-ink-muted">{label}</h3>{children}</div>;
}

export function SidePanel({ t, all, apply, canEdit }: {
  t: Ticket; all: Ticket[]; apply: (c: Change) => string | null; canEdit: boolean;
}) {
  const people = usePeople();
  const places = usePlaces();
  const [team, setTeam] = useState<string | null>(null);
  const [label, setLabel] = useState("");
  const [parts, setParts] = useState<string | null>(null);
  const [linkKind, setLinkKind] = useState<LinkKind>("related");
  const [linkTo, setLinkTo] = useState("");
  const [linkText, setLinkText] = useState("");
  const [error, setError] = useState("");
  const projects = useTicketProjects(t.id);
  const run = (c: Change) => setError(apply(c) ?? "");
  const following = t.followers.some((f) => f.id === ME.id);
  const labelPool = [...new Set([...DEFAULT_LABELS, ...all.flatMap((x) => x.labels)])].sort();

  const addLink = () => {
    const n = linkTo.trim().replace(/^#/, "");
    if (/^\d+$/.test(n)) {
      const other = all.find((x) => x.number === `#${Number(n)}`);
      if (!other) { setError(`There is no ticket #${Number(n)}.`); return; }
      if (other.id === t.id) { setError("A ticket cannot link to itself."); return; }
      const link: TicketLink = { id: crypto.randomUUID(), kind: linkKind, target: "ticket", ref: other.id, label: `${other.number} ${other.title}`, href: `/tickets/${encodeURIComponent(other.id)}` };
      run({ kind: "link", link }); setLinkTo(""); return;
    }
    if (linkText.trim()) {
      const link: TicketLink = { id: crypto.randomUUID(), kind: linkKind, target: "stop", ref: linkText.trim(), label: linkText.trim().slice(0, 120), href: null };
      run({ kind: "link", link }); setLinkText(""); return;
    }
    setError("Type a ticket number like #1042, or a stop or alarm to link.");
  };

  return (
    <aside aria-label="Ticket details" className="space-y-4">
      <Card className="divide-y divide-line">
        <Row label="Owner (accountable)">
          {canEdit ? (
            <Select aria-label="Owner" value={t.owner.id} onChange={(e) => { const p = people.find((x) => x.id === e.target.value); if (p) run({ kind: "owner", to: p }); }}>
              {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </Select>
          ) : <p className="flex items-center gap-2 text-sm"><Avatar person={t.owner} />{t.owner.name}</p>}
        </Row>
        <Row label="Assignees (doing the work)">
          <ul className="space-y-1" aria-label="Assignees">
            {people.map((p) => {
              const on = t.assignees.some((a) => a.id === p.id);
              return (
                <li key={p.id}>
                  <label className="flex min-h-9 items-center gap-2 text-sm">
                    <input type="checkbox" className="h-5 w-5" checked={on} disabled={!canEdit} aria-label={`Assignee ${p.name}`}
                      onChange={() => run({ kind: "assignees", to: on ? t.assignees.filter((a) => a.id !== p.id) : [...t.assignees, p] })} />
                    {p.name}
                  </label>
                </li>
              );
            })}
          </ul>
          {t.assignees.length === 0 && <p className="text-xs text-ink-muted">No assignee yet.</p>}
        </Row>
        <Row label="Team">
          <Input aria-label="Team" value={team ?? t.team} maxLength={80} disabled={!canEdit} placeholder="e.g. Controls, Quality"
            onChange={(e) => setTeam(e.target.value)} onBlur={() => { if (team !== null && team.trim() !== t.team) run({ kind: "team", to: team }); setTeam(null); }}
            onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} />
          <p className="text-xs text-ink-faint">Free text for now. Routing to teams comes with brief 200.</p>
        </Row>
        <Row label="Kind and priority">
          <div className="grid grid-cols-2 gap-2">
            <Select aria-label="Kind" value={t.kind} disabled={!canEdit} onChange={(e) => run({ kind: "ticket_kind", to: e.target.value as Ticket["kind"] })}>
              {TICKET_KINDS.map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}
            </Select>
            <Select aria-label="Priority" value={t.priority} disabled={!canEdit} onChange={(e) => run({ kind: "priority", to: e.target.value as Ticket["priority"] })}>
              {PRIORITIES.map((p) => <option key={p} value={p}>{PRIORITY_LABEL[p]}</option>)}
            </Select>
          </div>
        </Row>
        <Row label="Due">
          <Input type="date" aria-label="Due date" value={t.due_on ?? ""} disabled={!canEdit} onChange={(e) => run({ kind: "due", to: e.target.value || null })} />
        </Row>
        <Row label="Line and machine">
          <Select aria-label="Machine" value={t.machine_id ?? ""} disabled={!canEdit} onChange={(e) => {
            const p = (places.data ?? []).find((x) => x.machine_id === e.target.value);
            run(p ? { kind: "place", machine_id: p.machine_id, machine_name: p.machine, line_id: p.line_id, line_name: p.line }
              : { kind: "place", machine_id: null, machine_name: null, line_id: t.line_id, line_name: t.line_name });
          }}>
            <option value="">Not tied to a machine</option>
            {t.machine_id && !(places.data ?? []).some((p) => p.machine_id === t.machine_id) && <option value={t.machine_id}>{t.machine_name ?? t.machine_id}</option>}
            {(places.data ?? []).map((p) => <option key={p.machine_id} value={p.machine_id}>{p.machine} · {p.line}</option>)}
          </Select>
        </Row>
        <Row label="Labels">
          <ul className="flex flex-wrap gap-1.5" aria-label="Labels">
            {t.labels.map((l) => (
              <li key={l} className="inline-flex items-center gap-1 rounded-full border border-line px-2 py-0.5 text-xs">
                {l}{canEdit && <button type="button" aria-label={`Remove label ${l}`} className="px-1 text-ink-muted hover:text-ink" onClick={() => run({ kind: "labels", to: t.labels.filter((x) => x !== l) })}>×</button>}
              </li>
            ))}
            {t.labels.length === 0 && <li className="text-xs text-ink-muted">None</li>}
          </ul>
          {canEdit && (
            <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (label.trim()) { run({ kind: "labels", to: [...t.labels, label] }); setLabel(""); } }}>
              <Input aria-label="Add a label" list="ticket-labels" value={label} maxLength={30} placeholder="safety, PM…" onChange={(e) => setLabel(e.target.value)} />
              <datalist id="ticket-labels">{labelPool.filter((l) => !t.labels.includes(l)).map((l) => <option key={l} value={l} />)}</datalist>
              <Button type="submit" disabled={!label.trim()}>Add</Button>
            </form>
          )}
        </Row>
        <Row label="Linked">
          <ul className="space-y-1 text-sm" aria-label="Linked">
            {t.links.map((l) => (
              <li key={l.id} className="flex items-start justify-between gap-2">
                <span><span className="text-ink-muted">{LINK_LABEL[l.kind]}</span> {l.href ? <Link className="text-accent-strong hover:underline" href={l.href}>{l.label}</Link> : l.label}</span>
                {canEdit && <button type="button" aria-label={`Remove link ${l.label}`} className="text-ink-muted hover:text-ink" onClick={() => run({ kind: "unlink", id: l.id })}>×</button>}
              </li>
            ))}
            {t.links.length === 0 && <li className="text-xs text-ink-muted">Nothing linked.</li>}
          </ul>
          {canEdit && (
            <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); addLink(); }}>
              <Field label="Link another ticket, stop or alarm">
                <span className="grid grid-cols-[8rem_1fr] gap-2">
                  <Select aria-label="How it is linked" value={linkKind} onChange={(e) => setLinkKind(e.target.value as LinkKind)}>
                    {LINK_KINDS.map((k) => <option key={k} value={k}>{LINK_LABEL[k]}</option>)}
                  </Select>
                  <Input aria-label="Ticket number" value={linkTo} placeholder="#1042" onChange={(e) => setLinkTo(e.target.value)} />
                </span>
              </Field>
              <Input aria-label="Or a stop or alarm" value={linkText} placeholder="Or a stop or alarm, e.g. Alarm E-101" maxLength={120} onChange={(e) => setLinkText(e.target.value)} />
              <Button type="submit" disabled={!linkTo.trim() && !linkText.trim()}>Add link</Button>
            </form>
          )}
        </Row>
        <Row label="Parts">
          <Input aria-label="Parts note" value={parts ?? t.parts_note} maxLength={1000} disabled={!canEdit} placeholder="Parts needed, in a note"
            onChange={(e) => setParts(e.target.value)} onBlur={() => { if (parts !== null && parts !== t.parts_note) run({ kind: "parts", to: parts }); setParts(null); }}
            onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} />
          <p className="text-xs text-ink-faint">Spares for this line come with brief 198. Until then, a note.</p>
        </Row>
        <Row label="Project">
          {projects.length === 0
            ? <p className="text-sm text-ink-muted">{t.project ?? "Not in a project (brief 201). Add it from a project's board with #."}</p>
            : <ul aria-label="Projects" className="space-y-1">{projects.map((p) => (
              <li key={p.project_id} className="text-sm"><Link className="text-accent-strong hover:underline" href={p.href}>{p.title}</Link>
                <span className="block text-xs text-ink-muted">Status in the project: {p.status}</span></li>))}</ul>}
        </Row>
        <Row label="Visibility">
          <label className="flex min-h-9 items-start gap-2 text-sm">
            <input type="checkbox" className="mt-0.5 h-5 w-5" checked={t.restricted} disabled={!canEdit} onChange={(e) => run({ kind: "restricted", to: e.target.checked })} />
            <span>Restricted<span className="block text-xs text-ink-muted">Only the owner, assignees and admins can open it. Use for HR or a safety incident. Everyone in the plant sees tickets otherwise.</span></span>
          </label>
        </Row>
        <Row label="Following">
          <Button aria-pressed={following} onClick={() => run({ kind: "follow", on: !following })}>{following ? "Following · stop" : "Follow"}</Button>
          <p className="text-xs text-ink-muted">{t.followers.length} following: the owner, assignees, commenters and anyone @mentioned follow on their own.</p>
        </Row>
      </Card>
      {error && <p role="alert" className="rounded-md border border-danger/40 bg-danger-soft px-3 py-2 text-sm text-danger">{error}</p>}
    </aside>
  );
}
