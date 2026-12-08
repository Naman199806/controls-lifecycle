"use client";
/** The line's SOPs and one-point lessons: counts, filters, a card per document, and "write one by hand". Drafting
 *  from a fixed breakdown starts on the incident or the approved report (one click there). */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Badge, Button, Card, EmptyState, Field, Input, Select, Stat } from "@/components/ui/primitives";
import { createSop } from "./api";
import { KindBadge, StatusBadge } from "./bits";
import { countByStatus, filterSops, formatUtc, sopHref, type SopFilter } from "./logic";
import type { Sop, SopKind } from "./types";

export function SopList({ lineId, items }: { lineId: string; items: Sop[] }) {
  const router = useRouter();
  const [f, setF] = useState<SopFilter>({ kind: "all", status: "all", q: "" });
  const [newKind, setNewKind] = useState<SopKind | null>(null);
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const counts = countByStatus(items);
  const shown = filterSops(items, f);

  async function create() {
    if (!newKind) return;
    setBusy(true); setError(null);
    try { const x = await createSop(lineId, newKind, title.trim()); router.push(sopHref(lineId, x.id)); }
    catch (e) { setError((e as Error).message); setBusy(false); }
  }

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Approved" value={counts.approved} />
        <Stat label="In review" value={counts.in_review} />
        <Stat label="Drafts" value={counts.draft} tone={counts.draft ? "accent" : undefined} />
        <Stat label="One-point lessons" value={items.filter((x) => x.kind === "opl").length} />
      </div>
      <Card className="px-4 py-3">
        <div className="flex flex-wrap items-end gap-3">
          <Field label="Search"><Input value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} placeholder="Title, machine or fault code" className="w-64 max-w-full" /></Field>
          <Field label="Kind">
            <Select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value as SopFilter["kind"] })} className="w-44">
              <option value="all">All</option><option value="sop">SOPs</option><option value="opl">One-point lessons</option>
            </Select>
          </Field>
          <Field label="Status">
            <Select value={f.status} onChange={(e) => setF({ ...f, status: e.target.value as SopFilter["status"] })} className="w-36">
              <option value="all">All</option><option value="approved">Approved</option><option value="in_review">In review</option><option value="draft">Draft</option>
            </Select>
          </Field>
          <div className="ml-auto flex gap-2">
            <Button onClick={() => setNewKind("sop")}>New SOP</Button>
            <Button onClick={() => setNewKind("opl")}>New one-point lesson</Button>
          </div>
        </div>
        {newKind && (
          <div className="mt-3 flex flex-wrap items-end gap-2 border-t border-line pt-3">
            <Field label={newKind === "opl" ? "Lesson title" : "SOP title"}><Input autoFocus value={title} onChange={(e) => setTitle(e.target.value)} className="w-80 max-w-full" /></Field>
            <Button variant="primary" disabled={!title.trim() || busy} onClick={create}>Create draft</Button>
            <Button variant="ghost" onClick={() => setNewKind(null)}>Cancel</Button>
            {error && <p role="alert" className="w-full text-sm text-danger">{error}</p>}
          </div>
        )}
        <p className="mt-3 text-xs text-ink-muted">Faster: open a resolved incident or an approved 3D / 8D and choose “Write an SOP”. The AI drafts it from what was recorded, cited; you edit and approve.</p>
      </Card>
      {items.length === 0 ? (
        <EmptyState title="No SOPs on this line yet" body="Every fixed breakdown can become a short procedure the next shift can follow. Start from a resolved incident, or write one by hand." />
      ) : shown.length === 0 ? <EmptyState title="Nothing matches" body="Clear the search or the filters." /> : (
        <ul className="grid gap-3 md:grid-cols-2">
          {shown.map((x) => {
            const blocking = x.check.issues.filter((i) => i.blocking).length;
            return (
              <li key={x.id}>
                <Link href={sopHref(lineId, x.id)} className="block h-full rounded-lg border border-line bg-surface px-4 py-3 shadow-card hover:border-line-strong">
                  <div className="flex flex-wrap items-center gap-2"><KindBadge kind={x.kind} /><StatusBadge status={x.status} />
                    {x.status !== "approved" && (blocking ? <Badge tone="danger">{blocking} safety issue{blocking === 1 ? "" : "s"}</Badge> : <Badge tone="success">Ready</Badge>)}
                    {x.draft.ai_status === "ok" && x.status === "draft" && <Badge tone="info">AI draft</Badge>}</div>
                  <p className="mt-2 font-medium text-ink">{x.title}</p>
                  <p className="text-sm text-ink-muted">{[x.machine_name, x.fault_code ? `fault ${x.fault_code}` : null, `${x.doc.steps.length} step${x.doc.steps.length === 1 ? "" : "s"}`].filter(Boolean).join(" · ")}</p>
                  <p className="mt-1 text-xs tabular-nums text-ink-faint">v{x.version} · {x.approved_at ? `approved ${formatUtc(x.approved_at)}` : `updated ${formatUtc(x.updated_at)}`}</p>
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
