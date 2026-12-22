"use client";
/** Shown on every screen while the company has AI off (brief 321), so a missing AI answer is never a mystery. */
import { useEffect, useState } from "react";
import { API_CONFIGURED } from "@/lib/api";
import { useAuth } from "@/lib/auth/auth-provider";
import { AI_CHANGED, getAiSetting } from "./api";

export function AiOffBanner() {
  const signedIn = useAuth()?.user != null;
  const [off, setOff] = useState(false);

  useEffect(() => {
    if (API_CONFIGURED && !signedIn) return;
    let gone = false;
    const load = () => getAiSetting().then((s) => { if (!gone) setOff(s.ai_off); }, () => {});   // unknown: say nothing
    load();
    window.addEventListener(AI_CHANGED, load);
    return () => { gone = true; window.removeEventListener(AI_CHANGED, load); };
  }, [signedIn]);

  if (!off) return null;
  return (
    <div role="status" data-ai-off className="mb-4 rounded-md border border-line bg-surface-sunken px-3 py-2 text-sm text-ink">
      <span className="font-medium">AI is off for your company.</span>{" "}
      <span className="text-ink-muted">Nothing is sent to an AI provider. Results that come from fixed rules keep working.</span>
    </div>
  );
}
