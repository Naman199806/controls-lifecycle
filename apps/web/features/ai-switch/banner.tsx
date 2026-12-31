"use client";
/** Shown on every screen while the company has AI off (brief 321), so a missing AI answer is never a mystery. */
import { useEffect, useState } from "react";
import { API_CONFIGURED } from "@/lib/api";
import { useAuth } from "@/lib/auth/auth-provider";
import { useShellT } from "@/lib/i18n/shell";
import { AI_CHANGED, getAiSetting } from "./api";

export function AiOffBanner() {
  const signedIn = useAuth()?.user != null;
  const [off, setOff] = useState(false);
  const { t } = useShellT();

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
      <span className="font-medium">{t("shell.ai_off")}</span>{" "}
      <span className="text-ink-muted">{t("shell.ai_off_body")}</span>
    </div>
  );
}
