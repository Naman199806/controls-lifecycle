"use client";
/** The pause or unsubscribe link in a report message. Works without signing in: the token is signed by the server and says which
 *  subscription and which action. Opening the link changes nothing (mail scanners open links); pressing the button does. */
import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { Button, Card } from "@/components/ui/primitives";
import { applyLink, previewLink } from "./api";
import { CHANNEL_SHORT } from "./logic";
import type { LinkInfo } from "./types";

type Phase = "checking" | "ask" | "busy" | "done" | "invalid";

export function ReportLinkView() {
  const token = useSearchParams().get("token") ?? "";
  const [phase, setPhase] = useState<Phase>(token ? "checking" : "invalid");
  const [info, setInfo] = useState<LinkInfo | null>(null);

  useEffect(() => {
    if (!token) return;
    let live = true;
    previewLink(token).then((r) => { if (live) { setInfo(r); setPhase("ask"); } }, () => { if (live) setPhase("invalid"); });
    return () => { live = false; };
  }, [token]);

  const go = async () => {
    setPhase("busy");
    try { setInfo(await applyLink(token)); setPhase("done"); } catch { setPhase("invalid"); }
  };
  const pause = info?.action === "pause";
  const what = info ? `${info.pack_title} by ${CHANNEL_SHORT[info.channel].toLowerCase()}` : "this report";
  return (
    <main className="mx-auto max-w-md p-4 pt-10" data-testid="report-link">
      <Card>
        <div className="space-y-3 p-5">
          <h1 className="text-lg font-semibold text-ink">{pause ? "Pause" : "Stop"} {what}</h1>
          {phase === "checking" && <p className="text-sm text-ink-muted">Checking the link…</p>}
          {(phase === "ask" || phase === "busy") && (
            <>
              <p className="text-sm text-ink-muted">
                {pause ? "You will not get this report until you turn it back on." : "You will stop getting this report."} Your other reports are not touched. You can change this any time under Reports › Schedules.
              </p>
              <Button variant="primary" size="md" onClick={() => void go()} disabled={phase === "busy"}>{pause ? "Pause this report" : "Unsubscribe"}</Button>
            </>
          )}
          {phase === "done" && <p role="status" className="text-sm text-ink">{pause ? "Paused." : "Done."} You will not get {what} any more{pause ? " until you resume it" : ""}.</p>}
          {phase === "invalid" && <p role="alert" className="text-sm text-danger">This link is not valid. Open Reports › Schedules in Racklore to change what you get.</p>}
        </div>
      </Card>
    </main>
  );
}
