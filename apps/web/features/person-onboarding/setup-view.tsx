"use client";
/**
 * /welcome/setup (brief 228): the admin invites a department or plant at once, answers "my patch is wrong" requests and
 * names champions; admins and champions edit the department templates. The server checks who may do what.
 */
import { useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, Field, PageHeader, Select } from "@/components/ui/primitives";
import { DEPARTMENTS } from "@/features/org/fake";
import { listPlants } from "@/features/plants/api";
import { API_CONFIGURED } from "@/lib/api";
import * as api from "./api";
import { fullLink, itemsFromText, mailtoHref, smsHref } from "./logic";
import type { ChangeRequest, Champion, InviteBatch, TeamStatus, Template } from "./types";
import { Needs } from "@/features/write-access/needs";
import { MayRead } from "@/features/access/may-read";

type Fail = (e: unknown) => void;

function Invites({ plants, fail }: { plants: { id: string; name: string }[]; fail: Fail }) {
  const [department, setDepartment] = useState("");
  const [plant, setPlant] = useState("");
  const [result, setResult] = useState<InviteBatch | null>(null);
  const [busy, setBusy] = useState(false);
  async function send(channel: "email" | "link") {
    setBusy(true); fail(null);
    try { setResult(await api.sendInvites({ department_key: department || null, plant_id: plant || null, channel })); }
    catch (e) { fail(e); }
    finally { setBusy(false); }
  }
  const origin = typeof window === "undefined" ? "" : window.location.origin;
  return (
    <Needs action="company.settings" block><Card aria-label="Invite from the org chart">
      <CardHeader title="Invite from the org chart" subtitle="Everyone in the department or plant who has not signed in. The invite says who added them and why." />
      <div className="space-y-3 px-4 py-3">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Department"><Select value={department} onChange={(e) => setDepartment(e.target.value)}>
            <option value="">All departments</option>{DEPARTMENTS.map(([k, n]) => <option key={k} value={k}>{n}</option>)}</Select></Field>
          <Field label="Plant"><Select value={plant} onChange={(e) => setPlant(e.target.value)}>
            <option value="">All plants</option>{plants.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select></Field>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="primary" disabled={busy} onClick={() => send("email")}>Invite by email</Button>
          <Button disabled={busy} onClick={() => send("link")}>Make text links</Button>
        </div>
        {result && (
          <div role="status" className="space-y-2 text-sm">
            <p className="text-ink">{result.invited.length} invited{result.emailed ? ", emails are on their way" : ""}. {result.already_in} already in, {result.no_email} without an email.</p>
            <ul className="divide-y divide-line">
              {result.invited.map((i) => {
                const link = fullLink(origin, i.path);
                return (
                  <li key={i.person_id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
                    <span className="min-w-0 flex-1 basis-64 text-ink">{i.name}{i.champion ? " (champion)" : ""}<span className="block text-ink-muted">{i.reason}</span></span>
                    <a className="text-accent-strong underline" href={mailtoHref(i.email, i.reason, link)}>Email</a>
                    <a className="text-accent-strong underline" href={smsHref(i.reason, link)}>Text</a>
                    <Button size="sm" onClick={() => void navigator.clipboard?.writeText(link)}>Copy link</Button>
                  </li>
                );
              })}
            </ul>
          </div>
        )}
      </div>
    </Card></Needs>
  );
}

function Requests({ fail }: { fail: Fail }) {
  const [items, setItems] = useState<ChangeRequest[]>([]);
  useEffect(() => { let live = true; api.getChangeRequests().then((r) => { if (live) setItems(r); }, () => {}); return () => { live = false; }; }, []);
  async function resolve(id: string, status: "done" | "dismissed") {
    try { await api.resolveRequest(id, status); setItems((x) => x.filter((r) => r.id !== id)); } catch (e) { fail(e); }
  }
  return (
    <Card>
      <CardHeader title="Change requests" subtitle="Fix the chart under Settings, then mark the request done." />
      <Needs action="company.settings" block><ul className="divide-y divide-line px-4 text-sm">
        {items.length === 0 && <li className="py-3 text-ink-muted">Nobody has asked for a change.</li>}
        {items.map((r) => (
          <li key={r.id} className="flex flex-wrap items-center gap-2 py-3">
            <span className="min-w-0 flex-1 basis-64 text-ink">{r.name}: {r.note}<span className="block text-ink-muted">{r.kind} {r.target_label}</span></span>
            <Button size="sm" onClick={() => resolve(r.id, "done")}>Done</Button>
            <Button size="sm" variant="ghost" onClick={() => resolve(r.id, "dismissed")}>Dismiss</Button>
          </li>
        ))}
      </ul></Needs>
    </Card>
  );
}

function Champions({ plant, people, fail }: { plant: string; people: TeamStatus[]; fail: Fail }) {
  const [items, setItems] = useState<Champion[]>([]);
  useEffect(() => { let live = true; api.getChampions().then((r) => { if (live) setItems(r); }, () => {}); return () => { live = false; }; }, []);
  return (
    <Card>
      <CardHeader title="Champions" subtitle="One per department per plant. They get the setup checklist first and see their department's progress." />
      <Needs action="company.settings" block><div className="grid gap-3 px-4 py-3 sm:grid-cols-2">
        {DEPARTMENTS.map(([key, name]) => (
          <Field key={key} label={name}>
            <Select value={items.find((c) => c.plant_id === plant && c.department_key === key)?.person_id ?? ""} disabled={!plant}
              onChange={(e) => { api.setChampion(plant, key, e.target.value || null).then(setItems, fail); }}>
              <option value="">No champion</option>
              {people.filter((p) => p.department_key === key && (!p.plant_id || p.plant_id === plant)).map((p) => <option key={p.person_id} value={p.person_id}>{p.name}</option>)}
            </Select>
          </Field>
        ))}
      </div></Needs>
    </Card>
  );
}

function TemplateEditor({ plant, template, fail }: { plant: string; template: Template; fail: Fail }) {
  const [sections, setSections] = useState(() => template.sections.map((s) => ({ title: s.title, text: (s.items ?? []).join("\n") })));
  const [saved, setSaved] = useState(false);
  return (
    <details className="rounded-md border border-line px-3 py-2">
      <summary className="cursor-pointer py-1 text-sm font-medium text-ink">{template.title}</summary>
      <form className="space-y-2 py-2" onSubmit={async (e) => {
        e.preventDefault();
        try {
          await api.saveTemplate(plant, { ...template, sections: sections.map((s) => ({ title: s.title, items: itemsFromText(s.text) })) });
          setSaved(true);
        } catch (err) { fail(err); }
      }}>
        {sections.map((s, i) => (
          <Field key={i} label={`${s.title} (one item per line)`}>
            <textarea value={s.text} rows={Math.min(8, s.text.split("\n").length + 1)} onChange={(e) => { setSaved(false); setSections(sections.map((x, j) => (j === i ? { ...x, text: e.target.value } : x))); }}
              className="block w-full rounded-md border border-line bg-surface px-2 py-1 text-sm text-ink" />
          </Field>
        ))}
        <Button type="submit">Save</Button>
        {saved && <span role="status" className="ml-2 text-sm text-ink-muted">Saved</span>}
      </form>
    </details>
  );
}

export function SetupView() {
  const [plants, setPlants] = useState<{ id: string; name: string }[]>([]);
  const [plant, setPlant] = useState("");
  const [people, setPeople] = useState<TeamStatus[]>([]);
  const [templates, setTemplates] = useState<Template[]>([]);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    let live = true;
    (API_CONFIGURED ? listPlants() : Promise.resolve([{ id: "plant-akron", name: "Akron (sample)" }])).then((p) => {
      if (live) { setPlants(p); setPlant(p[0]?.id ?? ""); }
    }, setError);
    api.getStatus().then((r) => { if (live) setPeople(r); }, () => {});
    return () => { live = false; };
  }, []);
  useEffect(() => {
    if (!plant) return;
    let live = true;
    api.getTemplates(plant).then((t) => { if (live) setTemplates(t); }, setError);
    return () => { live = false; };
  }, [plant]);

  return (
    <div className="space-y-4">
      <PageHeader title="Set up people" description="Invites, change requests, champions and each department's starting template." />
      {error != null && <ErrorNotice error={error} />}
      <Invites plants={plants} fail={setError} />
      <MayRead read="/onboarding/change-requests"><Requests fail={setError} /></MayRead>
      <Card>
        <CardHeader title="Plant" />
        <div className="px-4 py-3"><Field label="Champions and templates for"><Select value={plant} onChange={(e) => setPlant(e.target.value)}>
          {plants.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select></Field></div>
      </Card>
      <Champions plant={plant} people={people} fail={setError} />
      <Card>
        <CardHeader title="Department templates" subtitle="Seeded once for this plant. Your edits are kept." />
        <div className="space-y-2 px-4 py-3">
          {templates.map((t) => <TemplateEditor key={`${plant}-${t.key}`} plant={plant} template={t} fail={setError} />)}
        </div>
      </Card>
    </div>
  );
}

