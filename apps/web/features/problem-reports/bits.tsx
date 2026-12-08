"use client";
/** Small pieces this feature needs that components/ui does not have yet (listed under "Promote to components/ui"
 *  in the PR): a textarea with the Input look, an evidence chip and an inline "add evidence" form. */
import Link from "next/link";
import { useState, type ComponentProps } from "react";
import { Badge, Button, Input, Select, cx } from "@/components/ui/primitives";
import { EVIDENCE_LABEL, evidenceHref, evidenceText } from "./logic";
import type { Evidence, EvidenceKind } from "./types";

export function TextArea({ className, ...rest }: ComponentProps<"textarea">) {
  return (
    <textarea
      className={cx("min-h-[72px] w-full resize-y rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none disabled:cursor-not-allowed disabled:bg-surface-sunken disabled:text-ink-muted aria-invalid:border-danger", className)}
      {...rest} />
  );
}

export function OriginBadge({ origin }: { origin: "ai" | "record" | "person" | null }) {
  if (origin === "ai") return <Badge tone="accent">AI draft · cited · needs review</Badge>;
  if (origin === "record") return <Badge tone="info">From the incident record</Badge>;
  if (origin === "person") return <Badge>Edited</Badge>;
  return null;
}

export function EvidenceChip({ e, incidentId, onRemove }: { e: Evidence; incidentId: string; onRemove?: () => void }) {
  const href = evidenceHref(e, incidentId);
  const label = `${EVIDENCE_LABEL[e.kind]}: ${evidenceText(e)}`;
  const hyp = e.kind === "hypothesis";
  return (
    <span className={cx("inline-flex max-w-full items-center gap-1 rounded border px-1.5 py-0.5 text-xs",
      hyp ? "border-dashed border-line-strong text-ink-muted" : "border-line bg-surface-sunken text-ink")}>
      {href ? <Link href={href} className="truncate underline-offset-2 hover:underline">{label}</Link>
        : <span className="truncate">{label}</span>}
      {onRemove && (
        <button type="button" onClick={onRemove} aria-label={`Remove evidence ${label}`}
          className="ml-0.5 rounded px-1 text-ink-faint hover:bg-surface hover:text-danger">×</button>
      )}
    </span>
  );
}

const KINDS: EvidenceKind[] = ["event", "measurement", "part", "photo", "document", "manual", "report", "action", "downtime"];

export function EvidenceList({ items, incidentId, editable, onChange }:
  { items: Evidence[]; incidentId: string; editable: boolean; onChange: (next: Evidence[]) => void }) {
  const [adding, setAdding] = useState(false);
  const [kind, setKind] = useState<EvidenceKind>("event");
  const [label, setLabel] = useState("");
  const [ref, setRef] = useState("");
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {items.map((e, i) => (
        <EvidenceChip key={`${e.kind}-${e.ref}-${i}`} e={e} incidentId={incidentId}
          onRemove={editable ? () => onChange(items.filter((_, j) => j !== i)) : undefined} />
      ))}
      {items.length === 0 && <span className="text-xs text-ink-faint">No evidence yet</span>}
      {editable && !adding && <Button size="sm" variant="ghost" onClick={() => setAdding(true)}>Add evidence</Button>}
      {editable && adding && (
        <span className="flex w-full flex-wrap items-center gap-1.5 sm:w-auto">
          <span className="w-36 shrink-0"><Select aria-label="Evidence kind" value={kind} onChange={(e) => setKind(e.target.value as EvidenceKind)}>
            {KINDS.map((k) => <option key={k} value={k}>{EVIDENCE_LABEL[k]}</option>)}
          </Select></span>
          <span className="w-56 max-w-full"><Input aria-label="What it shows" placeholder="What it shows" value={label} onChange={(e) => setLabel(e.target.value)} /></span>
          <span className="w-44 max-w-full"><Input aria-label="Reference" placeholder="Ref (event id, part no.)" value={ref} onChange={(e) => setRef(e.target.value)} /></span>
          <Button size="sm" variant="primary" disabled={!label.trim() && !ref.trim()}
            onClick={() => { onChange([...items, { kind, label: label.trim(), ref: ref.trim() }]); setLabel(""); setRef(""); setAdding(false); }}>Add</Button>
          <Button size="sm" variant="ghost" onClick={() => setAdding(false)}>Cancel</Button>
        </span>
      )}
    </div>
  );
}
