"use client";
/** Brief 256: the + in the header opens the two-tap capture sheet (brief 221 made it "New ticket"), and `C` from anywhere when not typing, for every role that can create one. */
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { cx } from "@/components/ui/primitives";
import { openCapture } from "@/features/capture/capture-state";
import { getPermissions } from "@/features/permissions/api";
import { useTenant } from "@/features/tenants/tenant-provider";
import { useShellT } from "@/lib/i18n/shell";
import { isTypingTarget } from "./nav-items";

/** Viewers never create; otherwise the plant's matrix decides (206). If it cannot answer, the API still checks. */
export function useCanCreateTickets(): boolean {
  const { active } = useTenant();
  const viewer = (active?.role as string | undefined) === "viewer";
  const [allowed, setAllowed] = useState(true);
  useEffect(() => {
    let live = true;
    getPermissions().then((p) => { if (live) setAllowed(p.me.allowed.includes("tickets.create")); }, () => { if (live) setAllowed(true); });
    return () => { live = false; };
  }, [active?.id]);
  return !viewer && allowed;
}

export function NewTicketButton({ className }: { className?: string }) {
  const can = useCanCreateTickets();
  const { t } = useShellT();
  if (!can) return null;
  return (
    <button type="button" onClick={() => openCapture()} aria-keyshortcuts="C" data-new-ticket aria-label={t("shell.capture")}
      className={cx("hidden h-9 shrink-0 items-center gap-1.5 rounded-md bg-accent md:inline-flex px-3 text-sm font-medium text-accent-ink hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2", className)}>
      <span aria-hidden>+</span> {t("shell.capture")}
    </button>
  );
}

/** The `C` key. /review keeps its own `c` (confirm). */
export function NewTicketShortcut() {
  const can = useCanCreateTickets();
  const pathname = usePathname();
  useEffect(() => {
    if (!can || pathname === "/review") return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() !== "c" || e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented || e.repeat) return;
      if (isTypingTarget(document.activeElement as HTMLElement | null)) return;
      if (document.querySelector('[role="dialog"]:not([inert])')) return;
      e.preventDefault();
      openCapture();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [can, pathname]);
  return null;
}
