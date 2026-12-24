"use client";
/** The line's skills matrix: gaps first (a machine nobody on nights can fix), then people (by shift) against skills
 *  (by machine) with confirmed levels 0-4 and the level the evidence proposes. A supervisor opens a cell, looks at
 *  the evidence and confirms a level; nothing is promoted automatically. */
import Link from "next/link";
import { Fragment, useState } from "react";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, Select, Stat, cx } from "@/components/ui/primitives";
import { addPerson, confirmLevel, setPersonActive } from "./api";
import { cellOf, formatUtc, gapFor, peopleByShift, proposalCount, shiftLabel, shortSkillName, skillGroups } from "./logic";
import type { Cell, Matrix, Person, Skill } from "./types";
import { NamedTable } from "@/components/ui/named-table";
import { Needs } from "@/features/write-access/needs";

const LEVEL_BG = ["bg-surface-sunken text-ink-faint", "bg-info-soft text-info", "bg-success-soft text-success",
  "bg-success text-surface", "bg-accent text-ink"];
const EVIDENCE_LABEL = { incident_fixed: "Fixed", incident_assisted: "Helped on", sop_signoff: "Signed off", trained_other: "Trained" } as const;

function LevelChip({ cell }: { cell: Cell | undefined }) {
  const lv = cell?.level ?? 0;
  return (
    <span className="inline-flex items-center gap-1">
      <span className={cx("inline-flex size-7 items-center justify-center rounded-md text-sm font-semibold tabular-nums", LEVEL_BG[lv])}
        title={`Level ${lv}: ${cell?.label ?? "Aware"}`}>{lv}</span>
      {cell?.proposed_level != null && <span className="text-xs font-medium text-accent-strong" title={`Evidence proposes level ${cell.proposed_level}`}>→{cell.proposed_level}</span>}
    </span>
  );
}

function CellPanel({ m, person, skill, onDone, onClose }: { m: Matrix; person: Person; skill: Skill; onDone: () => void; onClose: () => void }) {
  const cell = cellOf(m, person.id, skill.key);
  const [level, setLevel] = useState(cell?.proposed_level ?? cell?.level ?? 0);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function save() {
    setBusy(true); setError(null);
    try { await confirmLevel(m.line_id, person.id, skill.key, level, note); onDone(); }
    catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  return (
    <Card aria-label="Confirm a level">
      <CardHeader title={`${person.name} · ${skill.name}`} subtitle={`Confirmed: ${cell?.level ?? 0} (${cell?.label ?? "Aware"})${cell?.confirmed_at ? ` on ${formatUtc(cell.confirmed_at)}` : ""}`}
        actions={<Button size="sm" variant="ghost" onClick={onClose}>Close</Button>} />
      <div className="space-y-3 px-4 py-3 text-sm">
        <div>
          <p className="text-xs font-medium text-ink-muted">Evidence</p>
          {cell?.evidence.length ? (
            <ul className="mt-1 space-y-1">{cell.evidence.map((e, i) => (
              <li key={i}><Badge>{EVIDENCE_LABEL[e.kind]}</Badge> {e.label}{e.at && <span className="text-xs text-ink-faint"> · {formatUtc(e.at)}</span>}</li>
            ))}</ul>
          ) : <p className="mt-1 text-ink-faint">No incidents fixed or sign-offs recorded for this skill.</p>}
          {cell?.proposed_level != null && <p className="mt-2 text-accent-strong">The evidence proposes level {cell.proposed_level} ({cell.proposed_label}): {cell.reasons.join(", ")}. It is not applied until you confirm.</p>}
        </div>
        <Field label="Confirm level">
          <Select value={level} onChange={(e) => setLevel(Number(e.target.value))}>
            {m.levels.map((l) => <option key={l.level} value={l.level}>{l.level} · {l.label}</option>)}
          </Select>
        </Field>
        <Field label="Note"><Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="What you observed" /></Field>
        {error && <p role="alert" className="text-danger">{error}</p>}
        <Needs action="plant_settings.lines"><Button variant="primary" disabled={busy} onClick={save}>Confirm level</Button></Needs>
        <p className="text-xs text-ink-muted">Supervisors only (review access). The evidence shown is stored with the level.</p>
      </div>
    </Card>
  );
}

export function SkillsMatrix({ m, onChange }: { m: Matrix; onChange: () => void }) {
  const [open, setOpen] = useState<{ person: Person; skill: Skill } | null>(null);
  const [name, setName] = useState("");
  const [shift, setShift] = useState("");
  const [error, setError] = useState<string | null>(null);
  const groups = skillGroups(m);
  const shifts = peopleByShift(m);
  const nobody = m.gaps.filter((g) => g.severity === "nobody");
  const single = m.gaps.filter((g) => g.severity === "single");

  async function add() {
    setError(null);
    try { await addPerson(m.line_id, name.trim(), shift.trim()); setName(""); setShift(""); onChange(); }
    catch (e) { setError((e as Error).message); }
  }

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="People" value={m.people.length} />
        <Stat label="Skills" value={m.skills.length} />
        <Stat label="Nobody can fix" value={nobody.length} tone={nobody.length ? "danger" : undefined} hint="per shift" />
        <Stat label="Proposals to confirm" value={proposalCount(m)} tone={proposalCount(m) ? "accent" : undefined} />
      </div>

      {m.gaps.length > 0 && (
        <Card>
          <CardHeader title="Gaps" subtitle={`Per shift: nobody, or only one person, at level ${m.min_level} (can do it alone)`} />
          <ul className="divide-y divide-line">
            {[...nobody, ...single].slice(0, 12).map((g, i) => (
              <li key={i} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-sm">
                <span className="flex items-center gap-2"><Badge tone={g.severity === "nobody" ? "danger" : "accent"}>{g.severity === "nobody" ? "Nobody" : "One person"}</Badge>{g.message}</span>
                {g.sop_href ? <Link className="text-accent-strong hover:underline" href={g.sop_href}>Train with the SOP</Link>
                  : <span className="text-xs text-ink-faint">No approved SOP yet</span>}
              </li>
            ))}
          </ul>
        </Card>
      )}

      {m.people.length === 0 || m.skills.length === 0 ? (
        <EmptyState title={m.skills.length === 0 ? "No skills yet" : "Add the crew"}
          body={m.skills.length === 0 ? "Skills come from the line's machines and their fault codes. Add machines to the line first." : "Add the people who run and fix this line, with their shift."} />
      ) : (
        <>
          <Card className="hidden overflow-x-auto md:block">
            <NamedTable className="w-full border-collapse text-sm">
              <thead>
                <tr className="border-b border-line">
                  <th className="sticky left-0 bg-surface px-3 py-2 text-left text-xs text-ink-muted" rowSpan={2}>Person</th>
                  {groups.map((g) => <th key={g.title} colSpan={g.skills.length} className="border-l border-line px-2 py-1.5 text-left text-xs font-semibold text-ink">{g.title}</th>)}
                </tr>
                <tr className="border-b border-line">
                  {groups.flatMap((g) => g.skills.map((s, i) => (
                    <th key={s.key} className={cx("px-2 py-1.5 text-left align-bottom text-xs font-normal text-ink-muted", i === 0 && "border-l border-line")}>
                      {shortSkillName(s)}{s.sop_href && <Link href={s.sop_href} className="ml-1 text-accent-strong" title="Open the SOP">SOP</Link>}
                    </th>
                  )))}
                </tr>
              </thead>
              <tbody>
                {shifts.map(({ shift: sh, people }) => (
                  <Fragment key={sh || "none"}>
                    <tr className="bg-surface-sunken"><td colSpan={1 + m.skills.length} className="px-3 py-1 text-xs font-semibold text-ink-muted">{shiftLabel(sh)}</td></tr>
                    {people.map((p) => (
                      <tr key={p.id} className="border-b border-line">
                        <td className="sticky left-0 bg-surface px-3 py-2"><span className="font-medium">{p.name}</span>{p.role && <span className="block text-xs text-ink-muted">{p.role}</span>}</td>
                        {groups.flatMap((g) => g.skills.map((s, i) => {
                          const gap = gapFor(m, s.key, sh);
                          return (
                            <td key={s.key} className={cx("px-2 py-1.5", i === 0 && "border-l border-line", gap?.severity === "nobody" && "bg-danger-soft")}>
                              <button type="button" className="rounded-md p-0.5 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                                aria-label={`${cellOf(m, p.id, s.key)?.level ?? 0}${cellOf(m, p.id, s.key)?.proposed_level != null ? `→${cellOf(m, p.id, s.key)?.proposed_level}` : ""} ${p.name}, ${s.name}`} onClick={() => setOpen({ person: p, skill: s })}>
                                <LevelChip cell={cellOf(m, p.id, s.key)} />
                              </button>
                            </td>
                          );
                        }))}
                      </tr>
                    ))}
                  </Fragment>
                ))}
              </tbody>
            </NamedTable>
          </Card>
          <div className="space-y-3 md:hidden">
            {m.people.map((p) => (
              <Card key={p.id} className="px-4 py-3">
                <p className="font-medium">{p.name} <span className="text-sm font-normal text-ink-muted">· {shiftLabel(p.shift)}</span></p>
                <ul className="mt-2 space-y-1.5">
                  {m.skills.map((s) => (
                    <li key={s.key}>
                      <button type="button" className="flex min-h-10 w-full items-center justify-between gap-2 text-left text-sm" onClick={() => setOpen({ person: p, skill: s })}>
                        <span className="min-w-0">{s.name}</span><LevelChip cell={cellOf(m, p.id, s.key)} />
                      </button>
                    </li>
                  ))}
                </ul>
              </Card>
            ))}
          </div>
        </>
      )}

      {open && <CellPanel key={`${open.person.id}|${open.skill.key}`} m={m} person={open.person} skill={open.skill} onClose={() => setOpen(null)} onDone={() => { setOpen(null); onChange(); }} />}

      <Card>
        <CardHeader title="Crew" subtitle="People on this line and their shift. They do not need an app account." />
        <div className="space-y-3 px-4 py-3">
          <div className="flex flex-wrap items-end gap-2">
            <Field label="Name"><Input value={name} onChange={(e) => setName(e.target.value)} className="w-56" /></Field>
            <Field label="Shift"><Input value={shift} onChange={(e) => setShift(e.target.value)} placeholder="day, night…" className="w-36" /></Field>
            <Needs action="plant_settings.lines"><Button disabled={!name.trim()} onClick={add}>Add person</Button></Needs>
          </div>
          {error && <p role="alert" className="text-sm text-danger">{error}</p>}
          <ul className="flex flex-wrap gap-2">
            {m.people.map((p) => (
              <li key={p.id} className="inline-flex items-center gap-1 rounded-md border border-line px-2 py-1 text-sm">
                {p.name} <span className="text-ink-muted">({shiftLabel(p.shift)})</span>
                <Button size="sm" variant="ghost" aria-label={`Remove ${p.name} from the crew`} onClick={() => setPersonActive(p.id, false).then(onChange, (e) => setError((e as Error).message))}>×</Button>
              </li>
            ))}
          </ul>
        </div>
      </Card>

      <Card className="px-4 py-3 text-sm text-ink-muted">
        <p>Levels: {m.levels.map((l) => `${l.level} ${l.label}`).join(" · ")}. {m.note}</p>
        <details className="mt-1 text-xs text-ink-faint"><summary className="cursor-pointer">Sources</summary><p className="mt-1">{m.source}</p></details>
      </Card>
    </div>
  );
}
