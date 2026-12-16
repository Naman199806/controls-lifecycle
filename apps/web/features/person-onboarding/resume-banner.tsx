"use client";
/** "Finish your welcome" on Home (brief 228), for someone who left the flow part way in this browser. No API call: the
 *  flag is set and cleared by the welcome page. */
import Link from "next/link";
import { useSyncExternalStore } from "react";

export const OPEN_FLAG = "racklore.welcome.open";
const isOpen = () => { try { return window.localStorage.getItem(OPEN_FLAG) === "1"; } catch { return false; } };
export function setWelcomeOpen(open: boolean) {
  try { if (open) window.localStorage.setItem(OPEN_FLAG, "1"); else window.localStorage.removeItem(OPEN_FLAG); } catch { /* no banner */ }
}
const subscribe = () => () => {};

export function ResumeWelcome() {
  const open = useSyncExternalStore(subscribe, isOpen, () => false);
  if (!open) return null;
  return (
    <p className="mx-auto mb-4 max-w-[1400px] rounded-md border border-line bg-surface px-4 py-3 text-sm text-ink" data-testid="resume-welcome">
      You have steps left. <Link className="font-medium text-accent-strong underline" href="/welcome">Finish your welcome</Link>
    </p>
  );
}
