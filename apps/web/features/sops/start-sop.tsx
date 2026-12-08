"use client";
/** Pieces other screens mount (see the PR's integration notes):
 *  - StartSop: the one-click "Write an SOP / one-point lesson" on a resolved incident or an approved 3D / 8D.
 *  - MachineSops: "SOP for this fault" links for troubleshoot and the HMI view. */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Badge, Button } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { createSopFrom, machineSops } from "./api";
import { KIND_LABEL, sopHref } from "./logic";
import type { SopKind } from "./types";

export function StartSop({ incidentId, reportId, ready, lineId }: {
  incidentId?: string; reportId?: string; lineId?: string | null;
  /** The incident is resolved / the report is approved. Otherwise the buttons explain why they wait. */
  ready: boolean;
}) {
  const router = useRouter();
  const [busy, setBusy] = useState<SopKind | null>(null);
  const [error, setError] = useState<string | null>(null);
  async function go(kind: SopKind) {
    setBusy(kind); setError(null);
    try { const x = await createSopFrom({ incidentId, reportId }, kind); router.push(sopHref(lineId ?? x.line_id, x.id)); }
    catch (e) { setError((e as Error).message); setBusy(null); }
  }
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2">
        <Button variant="primary" disabled={!ready || busy != null} onClick={() => go("sop")}>{busy === "sop" ? "Drafting…" : "Write an SOP"}</Button>
        <Button disabled={!ready || busy != null} onClick={() => go("opl")}>{busy === "opl" ? "Drafting…" : "Write a one-point lesson"}</Button>
      </div>
      <p className="text-xs text-ink-muted">
        {ready ? "The AI drafts it from what was recorded (steps, photos, parts), every line cited. You edit and approve; the safety rules check it."
          : reportId ? "Approve the report first: an SOP is written from a confirmed fix." : "Resolve the incident first: an SOP is written from a fix that worked."}
      </p>
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </div>
  );
}

export function MachineSops({ machineId, faultCode }: { machineId: string; faultCode?: string | null }) {
  const got = useLoad(() => machineSops(machineId, faultCode), [machineId, faultCode ?? ""]);
  if (!got.data || got.data.length === 0) return null;
  return (
    <ul className="space-y-1 text-sm" aria-label="Approved SOPs for this machine">
      {got.data.map((x) => (
        <li key={x.id} className="flex flex-wrap items-center gap-2">
          <Badge tone={x.match === "fault_code" ? "success" : "neutral"}>{x.match === "fault_code" ? `SOP for ${x.fault_code}` : KIND_LABEL[x.kind]}</Badge>
          <Link className="text-accent-strong hover:underline" href={x.href}>{x.title}</Link>
          <Link className="text-xs text-ink-muted hover:underline" href={x.phone_href}>phone view</Link>
        </li>
      ))}
    </ul>
  );
}
