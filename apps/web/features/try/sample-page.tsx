"use client";
import { useState } from "react";
import { Button, ButtonLink } from "@/components/ui/primitives";
import TryPage from "@/features/sandbox/try-page";
import { TOKEN_KEY } from "@/features/sandbox/logic";
import { SourceLabel } from "./source-label";

/** /try/sample: the existing sandbox demo, labelled "Sample data", with a way back to the start. */
export default function SamplePage() {
  const [run, setRun] = useState(0);
  const [done, setDone] = useState(false);
  return (
    <>
      <div className="mx-auto flex max-w-3xl flex-wrap items-center justify-between gap-2 px-4 pt-6">
        <div className="flex items-center gap-2"><SourceLabel kind="sample" /><span className="text-sm text-ink-muted">Made-up plant, not yours.</span></div>
        <div className="flex items-center gap-2">
          <Button size="sm" onClick={() => { window.sessionStorage.removeItem(TOKEN_KEY); setRun((n) => n + 1); setDone(true); }}>Reset demo</Button>
          <ButtonLink size="sm" variant="ghost" href="/try/mine">Use my stop log instead</ButtonLink>
        </div>
      </div>
      {done && <p role="status" className="mx-auto max-w-3xl px-4 pt-2 text-sm text-ink-muted">Demo reset. Open the sandbox for a fresh copy.</p>}
      <TryPage key={run} />
    </>
  );
}
