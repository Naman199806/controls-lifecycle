"use client";
/** One position: who holds it, where it sits, its dotted lines, what it owns and its history (brief 223). */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { FormField } from "@/components/form";
import { Button, Field, Input, Select } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { ConfirmDialog, Dialog } from "@/features/tenants/settings-ui";
import { createPosition, getHistory, movePosition, removePosition, setDotted, setOwnership, updatePosition } from "./api";
import { canMove, LEVEL_LABEL, LEVELS, personName } from "./logic";
import type { Level, LinkRef, OrgView, PositionInput, PositionView } from "./types";

const DOTTED_KINDS = ["line", "project", "area"];
const OWN_KINDS = ["line", "machine", "area", "process", "launch", "department", "team"];
const day = (iso: string) => new Date(iso).toLocaleDateString(undefined, { dateStyle: "medium" });

function Links({ title, kinds, items, onChange, view, readOnly }: {
  title: string; kinds: string[]; items: LinkRef[]; onChange: (items: LinkRef[]) => void; view: OrgView; readOnly: boolean;
}) {
  const [kind, setKind] = useState(kinds[0]);
  const [target, setTarget] = useState("");
  const t = view.targets;
  const choices = kind === "line" ? t.lines : kind === "machine" ? t.machines : kind === "project" ? t.projects
    : kind === "team" ? t.teams : kind === "department" ? view.departments : null;
  const add = () => {
    const id = target.trim();
    if (!id || items.some((i) => i.kind === kind && i.target_id === id)) return;
    onChange([...items, { kind, target_id: id, label: choices?.find((c) => c.id === id)?.name ?? id }]);
    setTarget("");
  };
  return (
    <fieldset className="space-y-2">
      <legend className="text-xs font-medium text-ink">{title}</legend>
      {items.length === 0 && <p className="text-xs text-ink-faint">None</p>}
      <ul className="space-y-1">
        {items.map((i) => (
          <li key={`${i.kind}:${i.target_id}`} className="flex items-center justify-between gap-2 text-sm">
            <span><span className="text-ink-muted">{i.kind}:</span> {i.label}</span>
            {!readOnly && <Button size="sm" variant="ghost" aria-label={`Remove ${i.kind} ${i.label}`}
              onClick={() => onChange(items.filter((x) => x !== i))}>Remove</Button>}
          </li>
        ))}
      </ul>
      {!readOnly && (
        <div className="flex gap-2">
          <Select aria-label={`${title}: kind`} value={kind} className="!w-32" onChange={(e) => { setKind(e.target.value); setTarget(""); }}>
            {kinds.map((k) => <option key={k}>{k}</option>)}
          </Select>
          {choices ? (
            <Select aria-label={`${title}: which`} value={target} onChange={(e) => setTarget(e.target.value)}>
              <option value="">Choose…</option>
              {choices.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </Select>
          ) : <Input aria-label={`${title}: name`} value={target} maxLength={120} placeholder="Name" onChange={(e) => setTarget(e.target.value)} />}
          <Button onClick={add} disabled={!target.trim()}>Add</Button>
        </div>
      )}
    </fieldset>
  );
}

export function PositionDialog({ view, position, onClose, onSaved }: {
  view: OrgView; position: PositionView | null; onClose: () => void; onSaved: (message: string) => void;
}) {
  const readOnly = !view.me.can_edit;
  const deptValue = (id: string | null | undefined) => {
    const d = view.departments.find((x) => x.id === id);
    return d ? (d.scope === "company" ? d.key : d.id) : "";
  };
  const [title, setTitle] = useState(position?.title ?? "");
  const [department, setDepartment] = useState(deptValue(position?.department_id));
  const [plant, setPlant] = useState(position?.plant_id ?? "");
  const [level, setLevel] = useState<Level>(position?.level ?? "individual");
  const [reportsTo, setReportsTo] = useState(position?.reports_to_position_id ?? "");
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [vacate, setVacate] = useState(false);
  const [dotted, setDottedItems] = useState<LinkRef[]>(position?.dotted_lines ?? []);
  const [owns, setOwns] = useState<LinkRef[]>(position?.owns ?? []);
  const [busy, setBusy] = useState(false);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [titleTouched, setTitleTouched] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const history = useLoad(() => (position?.user_id ? getHistory(position.user_id) : Promise.resolve([])), [position?.id]);

  const dirty = !readOnly && (title !== (position?.title ?? "") || department !== deptValue(position?.department_id) || plant !== (position?.plant_id ?? "")
    || level !== (position?.level ?? "individual") || reportsTo !== (position?.reports_to_position_id ?? "") || email !== "" || name !== "" || vacate
    || JSON.stringify(dotted) !== JSON.stringify(position?.dotted_lines ?? []) || JSON.stringify(owns) !== JSON.stringify(position?.owns ?? []));
  const titleError = titleTouched && !title.trim() ? "Title is required." : null;

  async function run(work: () => Promise<string>) {
    setBusy(true); setError(null);
    try { onSaved(await work()); } catch (e) { setError(e); } finally { setBusy(false); }
  }

  const save = () => run(async () => {
    const fields: PositionInput = { title: title.trim(), level, department: department || null, plant_id: plant || null };
    if (email.trim()) Object.assign(fields, { email: email.trim(), name: name.trim() || undefined });
    else if (vacate) fields.vacate = true;
    const to = reportsTo || null;
    let id = position?.id;
    if (id) {
      await updatePosition(id, fields);
      if (to !== position?.reports_to_position_id) await movePosition(id, to);
    } else id = await createPosition({ ...fields, title: title.trim(), reports_to_position_id: to });
    await setDotted(id, dotted);
    await setOwnership(id, owns);
    return "Saved.";
  });

  return (
    <Dialog open dirty={dirty && !busy} onClose={onClose} title={position ? `${personName(position)}: ${position.title}` : "Add a position"}
      description={position?.manager_name ? `Reports to ${position.manager_name}` : undefined}
      footer={readOnly ? <Button onClick={onClose}>Close</Button> : <>
        {position && <Button variant="danger" disabled={busy} className="mr-auto"
          onClick={() => setConfirmRemove(true)}>Remove position</Button>}
        <Button onClick={onClose} disabled={busy}>Cancel</Button>
        <Button variant="primary" onClick={save} disabled={busy || !title.trim()}>{busy ? "Saving…" : "Save"}</Button>
      </>}>
      <div className="max-h-[60vh] space-y-3 overflow-y-auto pr-1">
        {error != null && <ErrorNotice error={error} />}
        <fieldset disabled={readOnly} className="grid gap-3 sm:grid-cols-2">
          <FormField id="position-title" label="Title" required error={titleError}><Input value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} onBlur={() => setTitleTouched(true)} /></FormField>
          <Field label="Department">
            <Select value={department} onChange={(e) => setDepartment(e.target.value)}>
              <option value="">Not set</option>
              {view.departments.filter((d) => !d.hidden || d.id === position?.department_id).map((d) => (
                <option key={d.id} value={deptValue(d.id)}>
                  {d.scope === "plant" ? `${d.name} (${view.targets.plants.find((p) => p.id === d.plant_id)?.name})` : d.name}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Plant">
            <Select value={plant} onChange={(e) => setPlant(e.target.value)}>
              <option value="">Whole company</option>
              {view.targets.plants.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </Select>
          </Field>
          <Field label="Level">
            <Select value={level} onChange={(e) => setLevel(e.target.value as Level)}>
              {LEVELS.map((l) => <option key={l} value={l}>{LEVEL_LABEL[l]}</option>)}
            </Select>
          </Field>
          <Field label="Reports to">
            <Select value={reportsTo} onChange={(e) => setReportsTo(e.target.value)}>
              <option value="">Nobody (top of the chart)</option>
              {view.positions.filter((p) => !position || canMove(view.positions, position.id, p.id))
                .map((p) => <option key={p.id} value={p.id}>{personName(p)}, {p.title}</option>)}
            </Select>
          </Field>
          {!readOnly && <>
            <Field label={position?.user_id ? "Give this position to (email)" : "Person (email)"}>
              <Input type="email" value={email} maxLength={320} onChange={(e) => setEmail(e.target.value)} />
            </Field>
            <Field label="Their name"><Input value={name} maxLength={120} onChange={(e) => setName(e.target.value)} /></Field>
          </>}
          {!readOnly && position?.user_id && (
            <label className="flex min-h-9 items-center gap-2 text-sm text-ink">
              <input type="checkbox" checked={vacate} onChange={(e) => setVacate(e.target.checked)} /> Leave this position vacant
            </label>
          )}
        </fieldset>
        <Links title="Dotted lines" kinds={DOTTED_KINDS} items={dotted} onChange={setDottedItems} view={view} readOnly={readOnly} />
        <Links title="Owns" kinds={OWN_KINDS} items={owns} onChange={setOwns} view={view} readOnly={readOnly} />
        {history.data && history.data.length > 0 && (
          <div>
            <h3 className="text-xs font-medium text-ink">History</h3>
            <ul className="mt-1 space-y-1 text-xs text-ink-muted">
              {history.data.map((h, i) => (
                <li key={i}>{h.title}{h.manager_name ? `, under ${h.manager_name}` : ""}: {day(h.started_at)} to {h.ended_at ? day(h.ended_at) : "now"}</li>
              ))}
            </ul>
          </div>
        )}
      </div>
      {position && (
        <ConfirmDialog open={confirmRemove} busy={busy} confirmLabel="Remove position" onClose={() => setConfirmRemove(false)}
          title={`Remove ${position.title}?`}
          body={`${position.user_id ? `${personName(position)} will no longer hold it. ` : ""}People who report to it move up${position.manager_name ? ` to ${position.manager_name}` : ""}. This changes the org chart for everyone.`}
          onConfirm={() => { setConfirmRemove(false); void run(async () => { await removePosition(position.id); return "Position removed. Its reports moved up."; }); }} />
      )}
    </Dialog>
  );
}
