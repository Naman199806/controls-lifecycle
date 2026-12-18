"use client";
/**
 * New ticket: title, description, kind, line/machine, priority, owner, assignee, labels, files. Usually opened from a stop,
 * an alarm, a fix check or an Ask the line answer with the problem already filled in and linked. The owner starts as the
 * machine's owner, else the line's owner; a ticket cannot be made without one. "Create more" keeps the form open.
 */
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button, Card, CardHeader, Field, Input, PageHeader, Select } from "@/components/ui/primitives";
import { Loading } from "@/components/ui/states";
import { DraftNotice, UnsavedGuard, useDraft } from "@/components/form";
import { formatDowntime } from "@/features/work-orders/logic";
import { AttachmentView, FilePicker, pastedFiles, toAttachment } from "./attachments";
import { defaultOwner, KIND_LABEL, prefillFromQuery, PRIORITY_LABEL, TicketError } from "./logic";
import { ME, ownerFor, usePeople, usePlaces, useTickets } from "./store";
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
  const [assignee, setAssignee] = useState("");
  const [labels, setLabels] = useState("");
  const [due, setDue] = useState("");
  const [files, setFiles] = useState<Attachment[]>([]);
  const [more, setMore] = useState(false);
  const [error, setError] = useState("");
  const [titleTouched, setTitleTouched] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const [made, setMade] = useState<{ id: string; number: string } | null>(null);
  const draft = useDraft("ticket-description", description, setDescription);
  if (!places.data && !places.error) return <Loading label="Loading machines…" />;

  const machineId = machine ?? prefill.machine_id ?? "";
  const place = byId.get(machineId);
  const startOwner = defaultOwner(ownerFor(machineId || null, place?.line_id ?? null), null) ?? ME;
  const ownerId = owner ?? startOwner.id;
  const effectiveTitle = title ?? prefill.title;
  const effectiveKind = kind ?? prefill.kind;
  const effectivePriority = priority ?? (prefill.fault_code ? "high" : "normal");
  const titleError = (titleTouched || submitted) && !effectiveTitle.trim() ? "Title is required." : null;
  const dirty = (title !== null && title !== prefill.title) || description !== "" || files.length > 0 || labels !== "" || due !== "";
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
            owner: people.find((p) => p.id === ownerId) ?? null, assignees: assignee ? people.filter((p) => p.id === assignee) : [],
            labels: labels.split(",").map((l) => l.trim()).filter(Boolean), due_on: due || null, attachments: files,
            machine_id: machineId || null, machine_name: place?.machine ?? null, line_id: place?.line_id ?? null, line_name: place?.line ?? null,
            source: { ...src, label }, fault_code: prefill.fault_code, stop_minutes: prefill.stop_minutes, cause: prefill.cause, cause_source: prefill.cause_source,
          });
          setError(""); draft.clear();
          if (more) {
            setMade({ id: t.id, number: t.number }); setTitle(""); setDescription(""); setFiles([]); setLabels(""); setDue(""); setAssignee("");
          } else router.push(`/tickets/${encodeURIComponent(t.id)}`);
        } catch (x) { setError(x instanceof TicketError ? x.message : "Could not make the ticket."); }
      }}>
        <Card>
          <CardHeader title="The problem" />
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
            <Field label="Kind">
              <Select aria-label="Kind" value={effectiveKind} onChange={(e) => setKind(e.target.value as TicketKind)}>
                {TICKET_KINDS.map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}
              </Select>
            </Field>
            <Field label="Machine">
              <Select aria-label="Machine" value={machineId} onChange={(e) => { setMachine(e.target.value); setOwner(null); }}>
                <option value="">Not tied to a machine</option>
                {(places.data ?? []).map((p) => <option key={p.machine_id} value={p.machine_id}>{p.machine} · {p.line}</option>)}
              </Select>
            </Field>
            <Field label="Priority">
              <Select value={effectivePriority} onChange={(e) => setPriority(e.target.value as Priority)}>
                {PRIORITIES.map((p) => <option key={p} value={p}>{PRIORITY_LABEL[p]}</option>)}
              </Select>
            </Field>
            <Field label="Due date"><Input type="date" value={due} onChange={(e) => setDue(e.target.value)} /></Field>
            <Field label="Owner (accountable)" hint={ownerFor(machineId || null, place?.line_id ?? null) ? "Starts as the machine or line owner." : "Starts as you. Pick the person accountable."}>
              <Select aria-label="Owner (accountable)" value={ownerId} onChange={(e) => setOwner(e.target.value)} required>
                {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </Select>
            </Field>
            <Field label="Assignee (doing the work, optional)">
              <Select value={assignee} onChange={(e) => setAssignee(e.target.value)}>
                <option value="">No assignee yet</option>
                {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </Select>
            </Field>
            <div className="sm:col-span-2"><Field label="Labels (optional)" hint="Separate with commas, e.g. safety, PM"><Input value={labels} onChange={(e) => setLabels(e.target.value)} maxLength={120} /></Field></div>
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
