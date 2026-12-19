"use client";
/** Case-study draft and LOI pack (brief 278). Built from approved numbers only; quotes are blanks; the customer name is
 *  off by default; the letter's commercial terms are blank. Nothing is sent anywhere. */
import { useMemo, useState } from "react";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input } from "@/components/ui/primitives";
import { approvedSnapshots } from "./logic";
import {
  CASE_STUDY_FOOTER, LOI_PACK_FOOTER, blocksText, buildPdf, buildWordHtml, caseStudyBlocks, loiPackBlocks, type Block,
} from "./documents";
import type { Scorecard, SignOff } from "./types";

function save(name: string, data: BlobPart, type: string) {
  const url = URL.createObjectURL(new Blob([data], { type }));
  const a = document.createElement("a");
  a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function Preview({ blocks, label }: { blocks: Block[]; label: string }) {
  return (
    <div className="space-y-3 rounded-lg border border-line bg-surface-sunken px-4 py-3" aria-label={label} data-testid="preview">
      {blocks.map((b, i) => (
        <section key={i}>
          <h3 className="text-sm font-semibold text-ink">{b.heading}</h3>
          {b.paragraphs.map((p, j) => <p key={j} className="text-sm text-ink">{p}</p>)}
        </section>
      ))}
    </div>
  );
}

export function CaseStudyPanel({ card, signOff, plantName }: { card: Scorecard; signOff: SignOff; plantName: string }) {
  const snaps = approvedSnapshots(signOff);
  const [showName, setShowName] = useState(false);
  const blocks = useMemo(() => snaps.length ? caseStudyBlocks(snaps, { plantName, showName, window: [card.go_live, card.as_of] }) : [], [snaps, plantName, showName, card]);
  return (
    <Card aria-label="Case-study draft">
      <CardHeader title="Case-study draft" subtitle="Built from approved numbers only. Quotes are blanks for the customer to write." />
      <div className="space-y-3 px-4 py-3">
        {!snaps.length ? (
          <EmptyState title="No approved lines yet" body="A case study uses only numbers the plant manager approved. Approve a line on the Scorecard tab first." />
        ) : (
          <>
            <label className="flex min-h-11 items-center gap-2 text-sm text-ink md:min-h-0">
              <input type="checkbox" checked={showName} onChange={(e) => setShowName(e.target.checked)} />
              Show the customer name and line names
            </label>
            <p className="text-xs text-ink-muted">{showName ? "The plant and line names will appear." : "Anonymous: the plant, line names and approver name are left out."}</p>
            <div className="flex flex-wrap gap-2">
              <Button variant="primary" size="sm" className="min-h-11 md:min-h-0" onClick={() => save("pilot-case-study-draft.pdf", buildPdf(blocks, CASE_STUDY_FOOTER) as BlobPart, "application/pdf")}>Download PDF</Button>
              <Button size="sm" className="min-h-11 md:min-h-0" onClick={() => save("pilot-case-study-draft.doc", buildWordHtml(blocks, CASE_STUDY_FOOTER), "application/msword")}>Download Word document</Button>
              <Button size="sm" className="min-h-11 md:min-h-0" onClick={() => void navigator.clipboard?.writeText(blocksText(blocks))}>Copy as text</Button>
            </div>
            <Preview blocks={blocks} label="Case-study preview" />
          </>
        )}
      </div>
    </Card>
  );
}

export function LoiPackPanel({ card, signOff, plantName }: { card: Scorecard; signOff: SignOff; plantName: string }) {
  const snaps = approvedSnapshots(signOff);
  const [target, setTarget] = useState("");
  const [nextStep, setNextStep] = useState("");
  const found = snaps.reduce((a, s) => a + s.recovered_minutes, 0);
  const blocks = useMemo(() => loiPackBlocks({
    plantName, lines: card.lines.map((l) => l.name), pilotStart: card.go_live, nextStep,
    criteria: [
      { label: "Downtime minutes recovered (clean weeks)", target: target.trim() || "to be agreed", found: snaps.length ? `${found.toFixed(1)} minutes, approved` : "" },
      { label: "Lines whose numbers the plant manager approved", target: `${card.lines.length} of ${card.lines.length}`, found: `${snaps.length} of ${card.lines.length}` },
    ],
  }), [plantName, card, target, nextStep, snaps, found]);
  return (
    <Card aria-label="LOI pack">
      <CardHeader title="LOI pack" subtitle="A one-pager and a template letter of intent. The commercial terms are left blank for both sides."
        actions={<Badge tone="neutral">Non-binding</Badge>} />
      <div className="space-y-3 px-4 py-3">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Target for minutes recovered" hint="Agreed with the plant. Left as “to be agreed” if empty."><Input value={target} onChange={(e) => setTarget(e.target.value)} placeholder="for example 300 per month" /></Field>
          <Field label="Next step" hint="Optional. A default is used if empty."><Input value={nextStep} onChange={(e) => setNextStep(e.target.value)} /></Field>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="primary" size="sm" className="min-h-11 md:min-h-0" onClick={() => save("pilot-loi-pack.pdf", buildPdf(blocks, LOI_PACK_FOOTER) as BlobPart, "application/pdf")}>Download PDF</Button>
          <Button size="sm" className="min-h-11 md:min-h-0" onClick={() => save("pilot-loi-pack.doc", buildWordHtml(blocks, LOI_PACK_FOOTER), "application/msword")}>Download Word document</Button>
        </div>
        <Preview blocks={blocks} label="LOI pack preview" />
      </div>
    </Card>
  );
}
