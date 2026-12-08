"use client";
/** Phone view at the machine: hazards and PPE first ("Before you start"), then one step at a time in large type,
 *  lock-out steps marked, photos linked. Read-only; a not-approved version says so at the top. */
import Link from "next/link";
import { useState } from "react";
import { Badge, Button, ButtonLink, Card, cx } from "@/components/ui/primitives";
import { KIND_LABEL, STEP_LABEL, photoHref } from "./logic";
import type { Sop } from "./types";
import { PartChip } from "@/components/parts/part-chip";

export function SopPhone({ sop, fullHref }: { sop: Sop; fullHref: string }) {
  const [at, setAt] = useState(-1);                 // -1: before you start
  const steps = sop.doc.steps;
  const step = at >= 0 ? steps[at] : null;
  return (
    <div className="mx-auto max-w-md space-y-3">
      {sop.status !== "approved" && (
        <p role="alert" className="rounded-md bg-danger-soft px-3 py-2 text-sm font-medium text-danger">Not approved: do not use as a work instruction.</p>
      )}
      <div>
        <p className="text-xs uppercase tracking-wide text-ink-muted">{KIND_LABEL[sop.kind]} · v{sop.version}{sop.fault_code ? ` · ${sop.fault_code}` : ""}</p>
        <h1 className="text-xl font-semibold text-ink">{sop.title}</h1>
        {sop.machine_name && <p className="text-sm text-ink-muted">{sop.machine_name}</p>}
      </div>
      {sop.doc.key_point && <Card className="px-4 py-3"><p className="text-lg font-medium leading-snug">{sop.doc.key_point}</p></Card>}
      {step == null ? (
        <Card className="space-y-3 px-4 py-4">
          <h2 className="text-base font-semibold">Before you start</h2>
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-ink-muted">Hazards</p>
            <ul className="mt-1 space-y-1.5">{sop.doc.hazards.map((h, i) => <li key={i} className="text-base"><Badge tone="danger">{h.kind.replace("_", " ")}</Badge> {h.text}</li>)}</ul>
          </div>
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-ink-muted">Wear</p>
            <p className="text-base">{sop.doc.ppe.join(", ") || "—"}</p>
          </div>
          {sop.doc.tools.length > 0 && <div><p className="text-xs font-medium uppercase tracking-wide text-ink-muted">Bring</p><p className="text-base">{sop.doc.tools.join(", ")}</p></div>}
          {sop.doc.parts.length > 0 && <div><p className="text-xs font-medium uppercase tracking-wide text-ink-muted">Parts</p>
            <ul>{sop.doc.parts.map((p, i) => <li key={i}><PartChip catalog={p.catalog} /> × {p.qty}</li>)}</ul></div>}
          {sop.doc.photo && <Link className="block text-sm text-accent-strong underline" href={photoHref(sop.doc.photo.incident_id, sop.doc.photo.event_id)}>Picture: {sop.doc.photo.caption || "open"}</Link>}
        </Card>
      ) : (
        <Card className={cx("space-y-3 px-4 py-4", step.kind === "isolate" && "border-accent")}>
          <div className="flex items-center justify-between">
            <span className="text-sm font-semibold tabular-nums text-ink-muted">Step {at + 1} of {steps.length}</span>
            <Badge tone={step.kind === "isolate" ? "accent" : step.kind === "verify" ? "success" : "neutral"}>{STEP_LABEL[step.kind]}</Badge>
          </div>
          <p className="text-xl leading-snug text-ink">{step.text}</p>
          {step.caution && <p className="rounded-md bg-danger-soft px-3 py-2 text-base text-danger">Caution: {step.caution}</p>}
          {step.photo && <Link className="block text-sm text-accent-strong underline" href={photoHref(step.photo.incident_id, step.photo.event_id)}>Photo: {step.photo.caption || "open"}</Link>}
        </Card>
      )}
      {sop.doc.cautions.length > 0 && step == null && (
        <ul className="space-y-1 text-sm text-danger">{sop.doc.cautions.map((c, i) => <li key={i}>Caution: {c}</li>)}</ul>
      )}
      <div className="grid grid-cols-2 gap-2">
        <Button className="h-12" disabled={at < 0} onClick={() => setAt(at - 1)}>Back</Button>
        <Button className="h-12" variant="primary" disabled={at >= steps.length - 1} onClick={() => setAt(at + 1)}>
          {at < 0 ? (steps.length ? "Start" : "No steps") : "Next step"}
        </Button>
      </div>
      {at === steps.length - 1 && steps.length > 0 && <p className="text-center text-sm text-success">Last step. Check the verification before you leave.</p>}
      <ButtonLink variant="ghost" href={fullHref} className="w-full">Open the full page</ButtonLink>
    </div>
  );
}
