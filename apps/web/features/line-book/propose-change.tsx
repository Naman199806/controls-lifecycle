"use client";
/** Propose a change to a Controlled section (brief 202): an edited copy, the old and new side by side, why, what it
 *  affects, when, and a linked ticket or project. Nothing is published until every required team approves. */
import { useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { Button, Card, CardHeader, Field, Input } from "@/components/ui/primitives";
import { book } from "./api";
import { ContentEditor, DiffTable, TextDiff } from "./content";
import { errText, enc } from "./bits";
import { diffContent, sameContent, validateContent, BookError } from "./logic";
import type { Attachment, Content, Section } from "./types";

const split = (v: string) => v.split(",").map((x) => x.trim()).filter(Boolean);

export function ProposeChange({ section, onClose, line, machine }: { section: Section; onClose: () => void; line?: string; machine?: string }) {
  const router = useRouter();
  const [content, setContent] = useState<Content>(() => JSON.parse(JSON.stringify(section.content)) as Content);
  const [reason, setReason] = useState("");
  const [lines, setLines] = useState(line ?? "");
  const [machines, setMachines] = useState(machine ?? "");
  const [shifts, setShifts] = useState("");
  const [effective, setEffective] = useState("");
  const [ticket, setTicket] = useState("");
  const [files, setFiles] = useState<Attachment[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const photo = useRef<HTMLInputElement>(null);

  const diff = useMemo(() => {
    try { return diffContent(section.content_kind, section.content, validateContent(section.content_kind, content)); } catch { return null; }
  }, [content, section]);
  const unchanged = sameContent(content, section.content);

  async function send(submit: boolean) {
    setError(""); setBusy(true);
    try {
      const ch = await book.propose(section.id, {
        content, reason, submit, effective_on: effective || null, attachments: files, ticket_id: ticket.trim() || null,
        impact: { lines: split(lines), machines: split(machines), shifts: split(shifts) },
      });
      router.push(`/book/changes/${enc(ch.id)}`);
    } catch (e) {
      setError(e instanceof BookError || e instanceof Error ? errText(e) : "Could not send that.");
      setBusy(false);
    }
  }

  return (
    <Card data-testid="propose-change">
      <CardHeader title={`Propose a change: ${section.title}`}
        subtitle={`The page keeps showing version ${section.version} until ${section.team_names.join(", ") || "the approving teams"} all approve.`}
        actions={<Button size="sm" variant="ghost" onClick={onClose}>Cancel</Button>} />
      <form className="space-y-4 p-4" aria-label="Propose a change" onSubmit={(e) => { e.preventDefault(); void send(true); }}>
        <Field label="Edited copy" hint="Change the values here. The approved version stays on the page until the change is published.">
          <ContentEditor kind={section.content_kind} value={content} onChange={setContent} label={`Edit ${section.title}`} />
        </Field>
        <div aria-live="polite">
          <h3 className="mb-1 text-sm font-medium text-ink">What changes {diff && <span className="font-normal text-ink-muted">· {diff.summary}</span>}</h3>
          {diff && diff.changed ? (diff.kind === "rich_text" ? <TextDiff lines={diff.lines} /> : <DiffTable columns={diff.columns} rows={diff.rows} />)
            : <p className="text-sm text-ink-muted">{unchanged ? "Nothing differs from the approved version yet." : "Fix the highlighted problem to see the changes."}</p>}
        </div>
        <Field label="Why is this change needed?" hint="The approving teams read this first.">
          <textarea aria-label="Reason" value={reason} onChange={(e) => setReason(e.target.value)} rows={3} maxLength={2000}
            className="w-full rounded-md border border-line-strong bg-surface p-2 text-sm text-ink focus:border-accent focus:outline-none" />
        </Field>
        <fieldset className="grid gap-3 sm:grid-cols-3"><legend className="mb-1 text-sm font-medium text-ink">What it affects</legend>
          <Field label="Lines"><Input aria-label="Lines affected" value={lines} onChange={(e) => setLines(e.target.value)} placeholder="Filler line 1" /></Field>
          <Field label="Machines"><Input aria-label="Machines affected" value={machines} onChange={(e) => setMachines(e.target.value)} placeholder="Filler PLC cell" /></Field>
          <Field label="Shifts"><Input aria-label="Shifts affected" value={shifts} onChange={(e) => setShifts(e.target.value)} placeholder="day, night" /></Field>
        </fieldset>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Effective date" hint="Published on this day once approved. Empty: at once when approved."><Input type="date" aria-label="Effective date" value={effective} onChange={(e) => setEffective(e.target.value)} /></Field>
          <Field label="Linked ticket (optional)"><Input aria-label="Linked ticket" value={ticket} onChange={(e) => setTicket(e.target.value)} placeholder="Ticket id" /></Field>
        </div>
        <div className="space-y-2">
          <input ref={photo} type="file" accept="image/*" capture="environment" className="sr-only" aria-label="Add a photo"
            onChange={(e) => { const f = e.target.files?.[0]; if (f) setFiles((x) => [...x, { name: f.name, caption: "" }]); e.target.value = ""; }} />
          <Button size="sm" type="button" onClick={() => photo.current?.click()}>Add a photo</Button>
          {files.length > 0 && <ul className="text-sm text-ink-muted" aria-label="Photos attached">{files.map((f, i) => <li key={`${f.name}${i}`}>{f.name}</li>)}</ul>}
        </div>
        {error && <p role="alert" className="text-sm text-danger">{error}</p>}
        <div className="flex flex-wrap gap-2">
          <Button type="submit" variant="primary" disabled={busy || unchanged || !reason.trim()}>Send for approval</Button>
          <Button type="button" disabled={busy || unchanged} onClick={() => void send(false)}>Save as draft</Button>
        </div>
        <p className="text-xs text-ink-muted">Approval is by fixed rules: every required team approves, any can reject with a reason or ask for changes. Racklore records the change; it never writes it to a PLC or MES.</p>
      </form>
    </Card>
  );
}
