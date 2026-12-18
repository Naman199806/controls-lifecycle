"use client";
/**
 * New ticket: title, description, kind, line/machine, priority, owner, assignee, labels, files. Usually opened from a stop,
 * an alarm, a fix check or an Ask the line answer with the problem already filled in and linked. The owner starts as the
 * machine's owner, else the line's owner; a ticket cannot be made without one. "Create more" keeps the form open.
 */
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button, Card, CardHeader, Field, Input, PageHeader, Select } from "@/components/ui/primitives";
import { Loading } from "@/components/ui/states";
import { DraftNotice, FromHint, MoreFields, UnsavedGuard, shouldOpen, useDraft } from "@/components/form";
import { hintText, resolveDefaults, type Resolved, type Template } from "@/features/smart-defaults/logic";
import { TemplateBar } from "@/features/smart-defaults/template-bar";
import { useSmartDefaults } from "@/features/smart-defaults/use-smart-defaults";
import { formatDowntime } from "@/features/work-orders/logic";
import { AttachmentView, FilePicker, pastedFiles, toAttachment } from "./attachments";
import { defaultOwner, KIND_LABEL, prefillFromQuery, PRIORITY_LABEL, TicketError } from "./logic";
import { ME, ownerFor, useMe, usePeople, usePlaces, useTickets } from "./store";
import { PRIORITIES, TICKET_KINDS, type Attachment, type Priority, type TicketKind } from "./types";

export function NewTicketView() {
  const q = useSearchParams();
  const router = useRouter();
  const places = usePlaces();
  const people = usePeople();
  const { create } = useTickets();
  const byId = new Map((places.data ?? []).map((p) => [p.machine_id, p]));
  const prefill = prefillFromQuery(new URLSearchParams(q.toString()), (id) => byId.get(id)?.machine ?? null);
  const [title, setTitle] = useState<string | null>(null);
  const [description, setDescription] = useState("");
  const [kind, setKind] = useState<TicketKind | null>(null);
  const [machine, setMachine] = useState<string | null>(null);
  const [priority, setPriority] = useState<Priority | null>(null);
  const [owner, setOwner] = useState<string | null>(null);
  const [assignee, setAssignee] = useState<string | null>(null);
  const [labels, setLabels] = useState<string | null>(null);
  const [due, setDue] = useState("");
  const [files, setFiles] = useState<Attachment[]>([]);
  const [more, setMore] = useState(false);
  const [error, setError] = useState("");
  const [titleTouched, setTitleTouched] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const [made, setMade] = useState<{ id: string; number: string } | null>(null);
  const draft = useDraft("ticket-description", description, setDescription);
  const me = useMe();
  const sd = useSmartDefaults("ticket", me.id);
  const [cleared, setCleared] = useState<Record<string, boolean>>({});
  const q2 = q.toString();
  const known = places.data ?? [];
  // Machine first (page link, then my last one); the other fields look at my last ticket on that machine first.
  const machineDefault = useMemo(() => {
    const r = resolveDefaults({ fields: ["machine"], user: me.id, now: sd.now, entries: sd.entries, noun: "ticket",
      context: prefill.machine_id ? { machine: { value: prefill.machine_id, label: "this page" } } : {} }).machine;
    return r && known.some((p) => p.machine_id === r.value) ? r : undefined;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q2, sd.entries, sd.now, me.id, known.length]);
  const machineId = machine ?? (cleared.machine ? "" : machineDefault?.value ?? "");
  const place = byId.get(machineId);
  const machineOwner = defaultOwner(ownerFor(machineId || null, place?.line_id ?? null), null);
  const startOwner = machineOwner ?? ME;
  const wantedKind = new URLSearchParams(q2).get("kind");
  const defaults = useMemo(() => resolveDefaults({
    fields: ["kind", "priority", "owner", "assignee"], user: me.id, now: sd.now, entries: sd.entries, noun: "ticket",
    scope: machineId ? { machine: machineId } : undefined,
    context: {
      kind: wantedKind || prefill.source.kind === "fix_check" ? { value: prefill.kind, label: "this page" } : undefined,
      priority: prefill.fault_code ? { value: "high", label: "this fault" } : undefined,
      owner: machineOwner ? { value: machineOwner.id, label: "this machine's owner" } : undefined,
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }), [sd.entries, sd.now, me.id, machineId, q2, machineOwner?.id]);
  const valid1 = (f: string, ok: (v: string) => boolean): Resolved | undefined => { const r = defaults[f]; return r && !cleared[f] && ok(r.value) ? r : undefined; };
  const dKind = valid1("kind", (v) => (TICKET_KINDS as readonly string[]).includes(v));
  const dPriority = valid1("priority", (v) => (PRIORITIES as readonly string[]).includes(v));
  const dOwner = valid1("owner", (v) => people.some((p) => p.id === v));
  const dAssignee = valid1("assignee", (v) => people.some((p) => p.id === v));
  if (!places.data && !places.error) return <Loading label="Loading machines…" />;

  const ownerId = owner ?? dOwner?.value ?? startOwner.id;
  const effectiveTitle = title ?? prefill.title;
  const effectiveKind = kind ?? (dKind?.value as TicketKind | undefined) ?? prefill.kind;
  const effectivePriority = priority ?? (dPriority?.value as Priority | undefined) ?? (prefill.fault_code ? "high" : "normal");
  const assigneeId = assignee ?? dAssignee?.value ?? "";
  const labelsText = labels ?? "";
  const clear = (f: string, reset: () => void) => { reset(); setCleared((c) => ({ ...c, [f]: true })); };
  const shown = (r: Resolved | undefined, touched: unknown) => (r && touched === null ? hintText(r) : null);
  const machineHint = machine === null && machineDefault && !cleared.machine ? hintText(machineDefault) : null;
  const formValues = (): Record<string, string> => ({ kind: effectiveKind, priority: effectivePriority, machine: machineId, owner: ownerId, assignee: assigneeId });
  const applyTemplate = (t: Template) => {
    const v = t.values;
    setTitle(v.title ?? ""); setDescription(v.description ?? ""); setKind((v.kind as TicketKind) || null); setMachine(v.machine ?? ""); setPriority((v.priority as Priority) || null);
    setOwner(v.owner || null); setAssignee(v.assignee ?? ""); setLabels(v.labels ?? ""); setDue(v.due ?? ""); setCleared({});
  };
  const moreOpen = shouldOpen([{ value: due }, { value: labelsText }, { value: assigneeId }]);
  const titleError = (titleTouched || submitted) && !effectiveTitle.trim() ? "Title is required." : null;
  const dirty = (title !== null && title !== prefill.title) || description !== "" || files.length > 0 || (labels ?? "") !== "" || due !== "";
  const valid = effectiveTitle.trim().length > 0 && !!people.find((p) => p.id === ownerId);
  const src = prefill.source;
  const label = place && src.kind !== "manual" ? src.label.replace(/^Machine$/, place.machine) : src.label;

  const addFiles = async (list: File[]) => {
    const at = new Date().toISOString();
    const out: Attachment[] = []; const errs: string[] = [];
    for (const f of list.slice(0, 10)) { const r = await toAttachment(f, ME, at); if (r.attachment) out.push(r.attachment); else if (r.error) errs.push(r.error); }
    setFiles((p) => [...p, ...out]); setError(errs.join(" "));
  };

  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <Breadcrumbs items={[{ label: "Tickets", href: "/tickets" }, { label: "New" }]} />
      <PageHeader title="New ticket" description={src.kind === "manual" ? "Describe the problem. Everyone in the plant can see it." : `From ${label}. Nothing here is sent to your CMMS.`} />
      {made && (
        <p role="status" className="rounded-md border border-line bg-surface-sunken px-3 py-2 text-sm text-ink">
          Made <Link className="font-medium text-accent-strong underline" href={`/tickets/${encodeURIComponent(made.id)}`}>{made.number}</Link>. Make another below.
        </p>
      )}
      <UnsavedGuard dirty={dirty && !made} />
      <form onSubmit={async (e) => {
        e.preventDefault();
        setSubmitted(true);
        if (!valid) return;
        try {
          const t = await create({
            title: effectiveTitle, description, kind: effectiveKind, priority: effectivePriority,
            owner: people.find((p) => p.id === ownerId) ?? null, assignees: assigneeId ? people.filter((p) => p.id === assigneeId) : [],
            labels: labelsText.split(",").map((l) => l.trim()).filter(Boolean), due_on: due || null, attachments: files,
            machine_id: machineId || null, machine_name: place?.machine ?? null, line_id: place?.line_id ?? null, line_name: place?.line ?? null,
            source: { ...src, label }, fault_code: prefill.fault_code, stop_minutes: prefill.stop_minutes, cause: prefill.cause, cause_source: prefill.cause_source,
          });
          setError(""); draft.clear(); sd.remember(formValues());
          if (more) {
            setMade({ id: t.id, number: t.number }); setTitle(""); setDescription(""); setFiles([]); setLabels(null); setDue(""); setAssignee(null); setMachine(null); setKind(null); setPriority(null); setOwner(null); setCleared({});
          } else router.push(`/tickets/${encodeURIComponent(t.id)}`);
        } catch (x) { setError(x instanceof TicketError ? x.message : "Could not make the ticket."); }
      }}>
        <Card>
          <CardHeader title="The problem" />
          <TemplateBar templates={sd.templates} me={me.id} canSave={effectiveTitle.trim().length > 0}
            onApply={applyTemplate} onDelete={sd.removeTemplate}
            onSave={(name, shared) => { sd.saveAs(name, { ...formValues(), title: effectiveTitle, description, due }, shared); }} />
          <div className="grid gap-4 px-4 py-4 sm:grid-cols-2">
            <div className="sm:col-span-2">
              <Field label="Title (required)"><Input value={effectiveTitle} onChange={(e) => setTitle(e.target.value)} onBlur={() => setTitleTouched(true)} maxLength={200} required aria-invalid={titleError ? true : undefined} aria-describedby={titleError ? "ticket-title-error" : undefined} /></Field>
              {titleError && <p id="ticket-title-error" role="alert" className="mt-1 text-xs font-medium text-danger">{titleError}</p>}
            </div>
            <div className="sm:col-span-2"><DraftNotice text={draft.offerText} onRestore={draft.restore} onDiscard={draft.discard} /></div>
            <div className="sm:col-span-2">
              <Field label="Description (optional)" hint="Plain text. **bold**, - lists, @Name and #1042 work here too.">
                <textarea aria-label="Description (optional)" value={description} rows={4} maxLength={4000} onChange={(e) => setDescription(e.target.value)}
                  onPaste={(e) => { const f = pastedFiles(e); if (f.length) { e.preventDefault(); void addFiles(f); } }}
                  className="w-full rounded-md border border-line-strong bg-surface p-2 text-sm text-ink focus:border-accent focus:outline-none" />
              </Field>
            </div>
            <div>
              <Field label="Kind">
                <Select aria-label="Kind" value={effectiveKind} onChange={(e) => setKind(e.target.value as TicketKind)}>
                  {TICKET_KINDS.map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}
                </Select>
              </Field>
              <FromHint field="kind" text={shown(dKind, kind)} onClear={() => clear("kind", () => setKind("work_order"))} />
            </div>
            <div>
              <Field label="Machine">
                <Select aria-label="Machine" value={machineId} onChange={(e) => { setMachine(e.target.value); setOwner(null); }}>
                  <option value="">Not tied to a machine</option>
                  {(places.data ?? []).map((p) => <option key={p.machine_id} value={p.machine_id}>{p.machine} · {p.line}</option>)}
                </Select>
              </Field>
              <FromHint field="machine" text={machineHint} onClear={() => clear("machine", () => { setMachine(""); setOwner(null); })} />
            </div>
            <div>
              <Field label="Priority">
                <Select value={effectivePriority} onChange={(e) => setPriority(e.target.value as Priority)}>
                  {PRIORITIES.map((p) => <option key={p} value={p}>{PRIORITY_LABEL[p]}</option>)}
                </Select>
              </Field>
              <FromHint field="priority" text={shown(dPriority, priority)} onClear={() => clear("priority", () => setPriority("normal"))} />
            </div>
            <div>
              <Field label="Owner (accountable)" hint={ownerFor(machineId || null, place?.line_id ?? null) ? "Starts as the machine or line owner." : "Starts as you. Pick the person accountable."}>
                <Select aria-label="Owner (accountable)" value={ownerId} onChange={(e) => setOwner(e.target.value)} required>
                  {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                </Select>
              </Field>
              <FromHint field="owner" text={shown(dOwner, owner)} onClear={() => clear("owner", () => setOwner(ME.id))} />
            </div>
            <MoreFields forceOpen={moreOpen} count={3} className="sm:col-span-2">
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Due date"><Input type="date" value={due} onChange={(e) => setDue(e.target.value)} /></Field>
                <div>
                  <Field label="Assignee (doing the work, optional)">
                    <Select value={assigneeId} onChange={(e) => setAssignee(e.target.value)}>
                      <option value="">No assignee yet</option>
                      {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                    </Select>
                  </Field>
                  <FromHint field="assignee" text={shown(dAssignee, assignee)} onClear={() => clear("assignee", () => setAssignee(""))} />
                </div>
                <div className="sm:col-span-2">
                  <Field label="Labels (optional)" hint="Separate with commas, e.g. safety, PM"><Input value={labelsText} onChange={(e) => setLabels(e.target.value)} maxLength={120} /></Field>
                </div>
              </div>
            </MoreFields>
            <div className="space-y-2 sm:col-span-2">
              {files.length > 0 && <div className="flex flex-wrap gap-2" aria-label="Files to attach">{files.map((a) => <AttachmentView key={a.id} a={a} onRemove={() => setFiles((p) => p.filter((x) => x.id !== a.id))} />)}</div>}
              <FilePicker onFiles={(f) => void addFiles(f)} />
            </div>
          </div>
          {(prefill.fault_code || prefill.stop_minutes != null || prefill.cause) && (
            <dl className="grid gap-2 border-t border-line px-4 py-3 text-sm sm:grid-cols-3" aria-label="Carried from the problem">
              {prefill.fault_code && <div><dt className="text-xs text-ink-muted">Fault code</dt><dd className="font-mono">{prefill.fault_code}</dd></div>}
              {prefill.stop_minutes != null && <div><dt className="text-xs text-ink-muted">Stop length</dt><dd>{formatDowntime(prefill.stop_minutes)}</dd></div>}
              {prefill.cause && <div><dt className="text-xs text-ink-muted">Cause (cited)</dt><dd>{prefill.cause}{prefill.cause_source && <span className="text-ink-muted"> · {prefill.cause_source}</span>}</dd></div>}
            </dl>
          )}
          {error && <p role="alert" className="px-4 pb-2 text-sm text-danger">{error}</p>}
          <div className="flex flex-wrap items-center justify-end gap-3 border-t border-line px-4 py-3">
            <label className="mr-auto flex min-h-10 items-center gap-2 text-sm text-ink">
              <input type="checkbox" className="h-5 w-5" checked={more} onChange={(e) => setMore(e.target.checked)} /> Create more
            </label>
            <Link href="/tickets" className="inline-flex h-10 items-center rounded-md px-3 text-sm text-ink-muted hover:text-ink md:h-9">Cancel</Link>
            <Button type="submit" variant="primary" disabled={!valid}>Create ticket</Button>
          </div>
        </Card>
      </form>
    </div>
  );
}
