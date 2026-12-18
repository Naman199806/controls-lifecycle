"use client";
/** Propose my own goal, or set one for a report (under `parent` when splitting a goal down). */
import { useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Form, FormField, FromHint, SaveBar, UnsavedGuard, isNumber, maxLen, useForm, type Schema } from "@/components/form";
import { hintText, resolveDefaults, type Resolved } from "@/features/smart-defaults/logic";
import { useSmartDefaults } from "@/features/smart-defaults/use-smart-defaults";
import { Input, Select } from "@/components/ui/primitives";
import { createGoal } from "./api";
import type { Goal, Meta, NewGoal, OwnerKind } from "./types";

const SCHEMA: Schema<GoalValues> = {
  title: { label: "Goal", required: true, rules: [maxLen(200)] },
  kpi: { label: "Measure", required: true, rules: [maxLen(80)] },
  baseline: { label: "Starting value", required: true, rules: [isNumber] },
  target: { label: "Target", required: true, rules: [isNumber] },
};
interface GoalValues extends Record<string, string> { who: string; title: string; kpi: string; unit: string; baseline: string; target: string; due: string }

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
  const form = useForm<GoalValues>("goal", SCHEMA, {
    who: options[0]?.key ?? "", title: parent?.title ?? "", kpi: parent?.kpi_key ?? "downtime_minutes", unit: parent?.unit ?? "min",
    baseline: "", target: "", due: parent?.due ?? "",
  });
  const { who, title, kpi, unit, baseline, target, due } = form.values;
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  // Who, measure and unit start from the goal being split, else my last goal, else the team's usual. Never overwrites what was typed.
  const sd = useSmartDefaults("goal", meta.me);
  const [from, setFrom] = useState<Record<string, Resolved>>({});
  useEffect(() => {
    if (!sd.ready || !sd.now || parent) return;
    const r = resolveDefaults({ fields: ["who", "kpi", "unit"], context: {}, entries: sd.entries, user: meta.me, now: sd.now, noun: "goal" });
    const used: Record<string, Resolved> = {}; const part: Partial<GoalValues> = {};
    for (const f of ["who", "kpi", "unit"] as const) {
      if (!r[f] || (f === "who" && !options.some((o) => o.key === r[f].value))) continue;
      part[f] = r[f].value; used[f] = r[f];
    }
    form.prefill(part);
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setFrom(used);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sd.ready, sd.now]);
  const forget = (f: "who" | "kpi" | "unit", neutral: string) => { form.prefill({ [f]: neutral } as Partial<GoalValues>); setFrom((x) => { const n = { ...x }; delete n[f]; return n; }); };
  const hint = (f: "who" | "kpi" | "unit", neutral: string) => from[f] && form.values[f] === from[f].value
    ? <FromHint field={f} text={hintText(from[f])} onClear={() => forget(f, neutral)} /> : null;
  if (!options.length) return <p className="text-sm text-ink-muted">Nobody reports to you, so there is nobody to split this to.</p>;
  const save = form.handleSubmit(async () => {
    const c = options.find((o) => o.key === who)!;
    const body: NewGoal = {
      owner_kind: c.kind, owner_id: c.id, title: title.trim(), kpi_key: kpi.trim() || null, unit: unit.trim(),
      baseline: Number(baseline), target: Number(target), due: due || undefined, parent_goal_id: parent?.id,
      person_name: c.kind === "person" || c.kind === "team" ? c.name : undefined, owner_name: c.name,
    };
    setBusy(true); setErr(null);
    try { await createGoal(body); sd.remember({ who: who, kpi, unit }); form.markSaved(); onSaved(); } catch (x) { setErr(x); } finally { setBusy(false); }
  });
  const f = form.fieldId;
  return (
    <Form onSubmit={save} summary={form.summary} summaryRef={form.summaryRef} label={parent ? "Split goal" : "New goal"}>
      <UnsavedGuard dirty={form.dirty} />
      <div><FormField id={f("who")} label="For" required><Select {...form.bind("who")}>{options.map((o) => <option key={o.key} value={o.key}>{o.label}</option>)}</Select></FormField>{hint("who", options[0]?.key ?? "")}</div>
      <FormField id={f("title")} label="Goal" required error={form.errorFor("title")}><Input {...form.bind("title")} maxLength={200} /></FormField>
      <div className="grid grid-cols-2 gap-3">
        <div><FormField id={f("kpi")} label="Measure (KPI key)" required error={form.errorFor("kpi")}><Input {...form.bind("kpi")} maxLength={80} /></FormField>{hint("kpi", "")}</div>
        <div><FormField id={f("unit")} label="Unit"><Input {...form.bind("unit")} maxLength={20} /></FormField>{hint("unit", "")}</div>
        <FormField id={f("baseline")} label="Starting value" required error={form.errorFor("baseline")}><Input type="number" step="any" {...form.bind("baseline")} /></FormField>
        <FormField id={f("target")} label="Target" required error={form.errorFor("target")}><Input type="number" step="any" {...form.bind("target")} /></FormField>
      </div>
      <FormField id={f("due")} label="By (empty: end of the period)"><Input type="date" {...form.bind("due")} /></FormField>
      {err != null && <ErrorNotice error={err} />}
      <SaveBar busy={busy} label="Save goal" />
    </Form>
  );
}
