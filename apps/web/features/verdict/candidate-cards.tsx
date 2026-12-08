"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { askCopilot, checkReplacement, isAiNotConfigured } from "@/lib/api";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, EmptyState, Skeleton } from "@/components/ui/primitives";
import type { CandidateIn, CopilotAnswer, Device, StoreroomItem, Verdict } from "@/lib/types";
import { successorsFor } from "@/features/migration/mock-migration";
import { AiBlock, AiLabel, CitationList, RuleVerdictBadge } from "./trust";
import { PartChip } from "@/components/parts/part-chip";

export interface Candidate { input: CandidateIn; kind: "like_for_like" | "successor" }

export function candidatesFor(device: Device): Candidate[] {
  return [
    { kind: "like_for_like", input: { catalog_number: device.catalog_number, series: device.series ?? null, firmware: device.firmware ?? null, manufacturer: device.vendor } },
    ...successorsFor(device.catalog_number).map((c) => ({ kind: "successor" as const, input: { catalog_number: c, manufacturer: device.vendor } })),
  ];
}

type Explain = { answer?: CopilotAnswer; error?: unknown; off?: boolean; busy?: boolean };

function CandidateCard({ device, candidate, controllerFirmware, devices, items }: {
  device: Device; candidate: Candidate; controllerFirmware?: string | null; devices: Device[]; items: StoreroomItem[];
}) {
  const [state, setState] = useState<{ verdict?: Verdict; error?: unknown }>({});
  const [explain, setExplain] = useState<Explain>({});
  const c = candidate.input;

  useEffect(() => {
    let live = true;
    checkReplacement(device, c, controllerFirmware ? { controller_firmware: controllerFirmware } : undefined)
      .then((verdict) => live && setState({ verdict }), (error) => live && setState({ error }));
    return () => { live = false; };
  }, [device, c, controllerFirmware]);

  async function onExplain() {
    setExplain({ busy: true });
    const q = `Explain the rule verdict for replacing ${device.name} (${device.catalog_number}) with ${c.catalog_number}. Do not decide compatibility.`;
    try {
      setExplain({ answer: await askCopilot(q, devices, items, []) });
    } catch (error) {
      setExplain(isAiNotConfigured(error) ? { off: true } : { error });
    }
  }

  return (
    <Card className="flex flex-col">
      <div className="flex flex-wrap items-start justify-between gap-2 border-b border-line px-4 py-3">
        <div className="min-w-0">
          <div className="text-base"><PartChip catalog={c.catalog_number} noReserve /></div>
          <div className="mt-0.5 text-xs text-ink-muted">
            {candidate.kind === "like_for_like" ? "Like-for-like" : "Listed successor"}
            {c.series ? ` · Series ${c.series}` : ""}{c.firmware ? ` · FW ${c.firmware}` : ""}
          </div>
        </div>
        <Badge tone={candidate.kind === "like_for_like" ? "neutral" : "info"}>{candidate.kind === "like_for_like" ? "Same part" : "Successor"}</Badge>
      </div>
      <div className="grid flex-1 content-start gap-3 px-4 py-3">
        {state.error != null ? <ErrorNotice error={state.error} /> : !state.verdict ? (
          <div className="grid gap-2" aria-label="Checking rules"><Skeleton className="h-7 w-48" /><Skeleton className="h-3 w-full" /><Skeleton className="h-3 w-2/3" /></div>
        ) : (
          <>
            <div><RuleVerdictBadge verdict={state.verdict} /></div>
            {state.verdict.reasons && state.verdict.reasons.length > 0 && (
              <ul className="ml-4 list-disc text-sm text-ink">{state.verdict.reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>
            )}
            <div>
              <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-ink-muted">Cited rule and source</h4>
              <CitationList citations={state.verdict.citations} />
            </div>
          </>
        )}
      </div>
      <div className="border-t border-line px-4 py-3">
        {explain.answer ? (
          <AiBlock>
            <AiLabel />
            <p className="mt-1.5 whitespace-pre-wrap text-sm text-ink">{explain.answer.text}</p>
            {explain.answer.citations.length > 0 && (
              <p className="mt-1 text-xs text-ink-muted">Sources:{" "}
                {explain.answer.citations.map((n, j) => (
                  <span key={n}>{j > 0 && ", "}<Link className="text-info underline" href={`/devices/${encodeURIComponent(n)}`}>{n}</Link></span>
                ))}
              </p>
            )}
            <p className="mt-1 text-xs text-ink-faint">AI explains the rule verdict above. It cannot change it.</p>
          </AiBlock>
        ) : explain.off ? (
          <p className="text-xs text-ink-muted">AI is not configured on this server. The rule verdict above is unaffected.</p>
        ) : (
          <>
            {explain.error != null && <ErrorNotice error={explain.error} className="mb-2" />}
            <Button size="sm" variant="ghost" className="h-10 sm:h-7" onClick={onExplain} disabled={explain.busy || !state.verdict}>
              {explain.busy ? "Asking AI…" : "Explain with AI"}
            </Button>
          </>
        )}
      </div>
    </Card>
  );
}

/** Replacement candidates as cards, each with its own rule verdict. */
export function CandidateCards({ device, controllerFirmware, devices, items }: {
  device: Device; controllerFirmware?: string | null; devices: Device[]; items: StoreroomItem[];
}) {
  const [list] = useState(() => candidatesFor(device));
  if (!list.length) {
    return <EmptyState title="No replacement candidates" body="Enter a catalog number below to check it against the rules." />;
  }
  return (
    <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
      {list.map((c) => (
        <CandidateCard key={`${c.kind}:${c.input.catalog_number}`} device={device} candidate={c}
          controllerFirmware={controllerFirmware} devices={devices} items={items} />
      ))}
    </div>
  );
}
