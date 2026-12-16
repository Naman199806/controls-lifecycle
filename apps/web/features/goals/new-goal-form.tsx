"use client";
/** Propose my own goal, or set one for a report (under `parent` when splitting a goal down). */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Field, Input, Select } from "@/components/ui/primitives";
import { createGoal } from "./api";
import type { Goal, Meta, NewGoal, OwnerKind } from "./types";

interface Choice { key: string; label: string; kind: OwnerKind; id: string; name: string }

function choices(meta: Meta, parent?: Goal): Choice[] {
  const make = (kind: OwnerKind, id: string, name: string, label = name): Choice => ({ key: `${kind}:${id}`, label, kind, id, name });
  const all = [
    ...(parent ? [] : [make("person", meta.me, meta.my_name, "Me")]),
    ...meta.people.map((p) => make("person", p.user_id, p.name)),
    ...meta.people.map((p) => make("team", p.user_id, p.name, `${p.name}'s team`)),
    ...(meta.is_admin ? [
      ...meta.departments.map((d) => make("department", d.id, d.name, `${d.name} department`)),
      ...meta.plants.map((p) => make("plant", p.id, p.name)),
      make("company", meta.tenant_id, "Company"),
    ] : []),
  ];
  const rank = ["company", "plant", "department", "team", "person"];
  return parent ? all.filter((c) => rank.indexOf(c.kind) >= rank.indexOf(parent.owner_kind)) : all;
}

export function NewGoalForm({ meta, parent, onSaved }: { meta: Meta; parent?: Goal; onSaved: () => void }) {
  const options = choices(meta, parent);
  const [who, setWho] = useState(options[0]?.key ?? "");
  const [title, setTitle] = useState(parent?.title ?? "");
  const [kpi, setKpi] = useState(parent?.kpi_key ?? "downtime_minutes");
  const [unit, setUnit] = useState(parent?.unit ?? "min");
  const [baseline, setBaseline] = useState("");
  const [target, setTarget] = useState("");
  const [due, setDue] = useState(parent?.due ?? "");
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  if (!options.length) return <p className="text-sm text-ink-muted">Nobody reports to you, so there is nobody to split this to.</p>;
  async function save(e: React.FormEvent) {
    e.preventDefault();
    const c = options.find((o) => o.key === who)!;
    const body: NewGoal = {
      owner_kind: c.kind, owner_id: c.id, title: title.trim(), kpi_key: kpi.trim() || null, unit: unit.trim(),
      baseline: Number(baseline), target: Number(target), due: due || undefined, parent_goal_id: parent?.id,
      person_name: c.kind === "person" || c.kind === "team" ? c.name : undefined, owner_name: c.name,
    };
    setBusy(true); setErr(null);
    try { await createGoal(body); onSaved(); } catch (x) { setErr(x); } finally { setBusy(false); }
  }
  return (
    <form onSubmit={save} className="space-y-3" aria-label={parent ? "Split goal" : "New goal"}>
      <Field label="For"><Select value={who} onChange={(e) => setWho(e.target.value)}>{options.map((o) => <option key={o.key} value={o.key}>{o.label}</option>)}</Select></Field>
      <Field label="Goal"><Input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} required /></Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Measure (KPI key)"><Input value={kpi} onChange={(e) => setKpi(e.target.value)} maxLength={80} required /></Field>
        <Field label="Unit"><Input value={unit} onChange={(e) => setUnit(e.target.value)} maxLength={20} /></Field>
        <Field label="Starting value"><Input type="number" step="any" value={baseline} onChange={(e) => setBaseline(e.target.value)} required /></Field>
        <Field label="Target"><Input type="number" step="any" value={target} onChange={(e) => setTarget(e.target.value)} required /></Field>
      </div>
      <Field label="By (empty: end of the period)"><Input type="date" value={due} onChange={(e) => setDue(e.target.value)} /></Field>
      {err != null && <ErrorNotice error={err} />}
      <Button type="submit" variant="primary" disabled={busy}>Save goal</Button>
    </form>
  );
}
