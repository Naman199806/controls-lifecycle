"use client";
/** For troubleshooting (brief 73) and Ask the line (brief 87) screens, lead-owned: see the PR's integration notes.
 *  Root causes people approved in a 3D / 8D for this machine (or its model) and fault code, cited to the report.
 *  Retrieval of confirmed knowledge; no model is trained on plant data. */
import Link from "next/link";
import { Badge, Card, CardHeader } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { getConfirmedKnowledge } from "./api";
import { SIX_M_LABEL } from "./logic";
import type { SixM } from "./types";

const MATCH = { machine_and_fault_code: "This machine, same fault code", model_and_fault_code: "Same model, same fault code",
  machine: "This machine", fault_code: "Same fault code" } as const;

export function ConfirmedKnowledge({ machineId, faultCode }: { machineId: string; faultCode?: string | null }) {
  const { data, error } = useLoad(() => getConfirmedKnowledge(machineId, faultCode), [machineId, faultCode]);
  if (error || !data || data.length === 0) return null;
  return (
    <Card>
      <CardHeader title="Confirmed root causes" subtitle="From approved problem-solving reports. Check these first." />
      <ul className="divide-y divide-line">
        {data.map((k) => (
          <li key={k.report_id} className="px-4 py-2.5 text-sm">
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge tone="success">Confirmed</Badge>
              <span className="text-xs text-ink-muted">{MATCH[k.match]}</span>
              {k.root_cause_category && <span className="text-xs text-ink-faint">· {SIX_M_LABEL[k.root_cause_category as SixM] ?? k.root_cause_category}</span>}
            </div>
            <p className="mt-1 text-ink">{k.root_cause}</p>
            {k.permanent_fixes.length > 0 && <p className="text-xs text-ink-muted">Permanent fix: {k.permanent_fixes.join("; ")}</p>}
            <Link href={k.href} className="text-xs text-ink-muted underline underline-offset-2">{k.label}</Link>
          </li>
        ))}
      </ul>
    </Card>
  );
}
