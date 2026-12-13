"use client";
/** Listens for `announce(step)` calls, records them with the company, role and line, and asks "Was this easy?" once
 *  after the first upload and the first fix (brief 192). Mount once in the app shell (PR integration note). */
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/primitives";
import { useTenant } from "@/features/tenants/tenant-provider";
import { markAsked, saveEase, shouldAsk, track } from "./store";
import { STEPS, type EaseTrigger, type StepKey } from "./types";

const ASK_AFTER: Partial<Record<StepKey, EaseTrigger>> = { first_upload: "first_upload", first_fix_logged: "first_fix_logged" };
const WHAT: Record<EaseTrigger, string> = { first_upload: "uploading your first file", first_fix_logged: "logging your first fix" };

export function FunnelHost({ role = "other", plant = "Unassigned", line = "No line" }: { role?: string; plant?: string; line?: string }) {
  const { active, userId } = useTenant();
  const tenant = active?.id ?? "sample";
  const ctx = useRef({ tenant, userId, role, plant, line });
  const [ask, setAsk] = useState<EaseTrigger | null>(null);
  const [score, setScore] = useState(0);
  const [comment, setComment] = useState("");
  const [thanks, setThanks] = useState(false);
  useEffect(() => { ctx.current = { tenant, userId, role, plant, line }; });

  useEffect(() => {
    function onAnnounce(ev: Event) {
      const step = (ev as CustomEvent<{ step: StepKey }>).detail?.step;
      if (!STEPS.some((s) => s.key === step)) return;
      const c = ctx.current;
      track({ step, tenant: c.tenant, account: `acct-${(c.userId ?? "me").slice(0, 8)}`, role: c.role, plant: c.plant, line: c.line, at: new Date().toISOString() });
      const t = ASK_AFTER[step];
      if (t && shouldAsk(c.tenant, t)) { markAsked(c.tenant, t); setScore(0); setComment(""); setThanks(false); setAsk(t); }
    }
    window.addEventListener("cl:funnel", onAnnounce);
    return () => window.removeEventListener("cl:funnel", onAnnounce);
  }, []);

  if (!ask) return null;
  const close = () => { setAsk(null); setThanks(false); };
  return (
    <div role="dialog" aria-label="Was this easy?" data-testid="ease-survey"
      className="fixed bottom-4 right-4 z-50 w-80 rounded-lg border border-line bg-surface p-4 shadow-lg">
      {thanks ? (
        <div className="space-y-3">
          <p role="status" className="text-sm text-ink">Thanks, that helps.</p>
          <Button onClick={close}>Close</Button>
        </div>
      ) : (
        <form className="space-y-3" onSubmit={(e) => {
          e.preventDefault();
          if (score) saveEase({ trigger: ask, tenant: ctx.current.tenant, score, comment, at: new Date().toISOString() });
          setThanks(true);
        }}>
          <div>
            <p className="text-sm font-semibold text-ink">Was this easy?</p>
            <p className="text-xs text-ink-muted">Think about {WHAT[ask]}. 1 is hard, 5 is easy.</p>
          </div>
          <div role="radiogroup" aria-label="Score from 1 to 5" className="flex gap-2">
            {[1, 2, 3, 4, 5].map((n) => (
              <button key={n} type="button" role="radio" aria-checked={score === n} onClick={() => setScore(n)}
                className={`size-9 rounded-md border text-sm font-medium ${score === n ? "border-accent bg-accent text-white" : "border-line text-ink hover:bg-surface-sunken"}`}>{n}</button>
            ))}
          </div>
          <textarea value={comment} onChange={(e) => setComment(e.target.value)} rows={2} maxLength={500} aria-label="Comment (optional)"
            placeholder="Anything we should know? (optional)" className="block w-full rounded-md border border-line bg-surface px-2 py-1 text-sm text-ink" />
          <div className="flex gap-2">
            <Button type="submit" variant="primary" disabled={!score}>Send</Button>
            <Button type="button" onClick={close}>Not now</Button>
          </div>
        </form>
      )}
    </div>
  );
}
