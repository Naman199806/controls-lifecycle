"use client";
/**
 * The link at the bottom of a Racklore email (brief 204). Works without signing in: the token in the link is signed by
 * the server and says whose email and which channel. Opening the link changes nothing (mail scanners open links);
 * pressing the button does.
 */
import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { Button, Card } from "@/components/ui/primitives";
import { confirmUnsubscribe, previewUnsubscribe } from "./api";
import { CHANNEL_LABEL, type DeliveryChannel } from "./logic";

type Phase = "checking" | "ask" | "done" | "invalid" | "busy";

export function UnsubscribeView() {
  const token = useSearchParams().get("token") ?? "";
  const [phase, setPhase] = useState<Phase>(token ? "checking" : "invalid");
  const [channel, setChannel] = useState<DeliveryChannel>("email");

  useEffect(() => {
    if (!token) return;
    let live = true;
    previewUnsubscribe(token).then((r) => { if (live) { setChannel(r.channel as DeliveryChannel); setPhase("ask"); } }, () => { if (live) setPhase("invalid"); });
    return () => { live = false; };
  }, [token]);

  const stop = async () => {
    setPhase("busy");
    try { await confirmUnsubscribe(token); setPhase("done"); } catch { setPhase("invalid"); }
  };
  const label = (CHANNEL_LABEL[channel] ?? "Email").toLowerCase();
  return (
    <main className="mx-auto max-w-md p-4 pt-10" data-testid="unsubscribe">
      <Card>
        <div className="space-y-3 p-5">
          <h1 className="text-lg font-semibold text-ink">Stop {label} from Racklore</h1>
          {phase === "checking" && <p className="text-sm text-ink-muted">Checking the link…</p>}
          {(phase === "ask" || phase === "busy") && (
            <>
              <p className="text-sm text-ink-muted">You will stop getting {label} messages from Racklore. You keep your in-app inbox, and you can turn {label} back on in Settings › Notifications.</p>
              <Button variant="primary" size="md" onClick={() => void stop()} disabled={phase === "busy"}>Stop {label}</Button>
            </>
          )}
          {phase === "done" && <p role="status" className="text-sm text-ink">Done. You will not get {label} messages from Racklore any more.</p>}
          {phase === "invalid" && <p role="alert" className="text-sm text-danger">This link is not valid. Open Settings › Notifications in Racklore to change what you get.</p>}
        </div>
      </Card>
    </main>
  );
}
