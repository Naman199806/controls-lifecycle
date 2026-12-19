"use client";
/** Pilot proof (brief 278): the scorecard a plant manager can sign, the case-study draft built from approved numbers, and
 *  the LOI pack. Fixed rules only; the numbers are the rule's, never an AI's. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, PageHeader, Stat } from "@/components/ui/primitives";
import { Tabs } from "@/components/ui/tabs";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { decide, getScorecard, loadSignOff, resetSample } from "./api";
import { CaseStudyPanel, LoiPackPanel } from "./documents-panel";
import { LineCard } from "./line-card";
import { SignOffError } from "./logic";
import { SAMPLE_PLANT } from "./mock";
import type { Decision, LineScorecard, SignOff } from "./types";

export function PilotProof() {
  const { data, error } = useLoad(getScorecard, []);
  const [signOff, setSignOff] = useState<SignOff>(() => loadSignOff());
  const approved = Object.values(signOff.states).filter((s) => s === "approved").length;
  const disputed = Object.values(signOff.states).filter((s) => s === "disputed").length;

  function onDecide(card: LineScorecard, action: Decision, o: { by: string; role: string; comment: string }): string | null {
    try { setSignOff(decide(card, action, { ...o, seenDigest: card.digest })); return null; }
    catch (e) { return e instanceof SignOffError ? e.message : "Could not save that decision."; }
  }

  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Pilot" title="Pilot proof"
        description="Baseline locked before go-live, minutes recovered week by week, and a sign-off the plant manager can stand behind."
        actions={<Badge tone="info">Sample data</Badge>} />
      {error ? <ErrorNotice error={error} /> : !data ? <SkeletonRows rows={4} /> : (
        <>
          <div className="grid gap-3 sm:grid-cols-3">
            <Stat label="Baseline locked" value={data.locked_at.slice(0, 10)} hint={`${data.baseline_start} to ${data.baseline_end}, before go-live on ${data.go_live}`} />
            <Stat label="Lines approved" value={`${approved} of ${data.lines.length}`} hint={disputed ? `${disputed} disputed` : "Approved numbers lock"} />
            <Stat label="Numbers as of" value={data.as_of} hint="Only finished weeks are counted" />
          </div>
          <Tabs label="Pilot proof" items={[
            { value: "scorecard", label: "Scorecard and sign-off", panel: (
              <div className="space-y-4">
                {data.lines.map((l) => <LineCard key={l.line_id} card={l} signOff={signOff} onDecide={onDecide} />)}
                <Card className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
                  <p className="text-xs text-ink-muted">{data.source}</p>
                  <Button size="sm" onClick={() => { resetSample(); setSignOff(loadSignOff()); }}>Reset the sample sign-offs</Button>
                </Card>
              </div>) },
            { value: "case-study", label: "Case-study draft", count: approved, panel: <CaseStudyPanel card={data} signOff={signOff} plantName={SAMPLE_PLANT} /> },
            { value: "loi", label: "LOI pack", panel: <LoiPackPanel card={data} signOff={signOff} plantName={SAMPLE_PLANT} /> },
          ]} />
        </>
      )}
    </div>
  );
}
