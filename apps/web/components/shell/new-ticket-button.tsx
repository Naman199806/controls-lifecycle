"use client";
/** Brief 221: "New ticket" in the header, and `C` from anywhere when not typing, for every role that can create one. */
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { cx } from "@/components/ui/primitives";
import { getPermissions } from "@/features/permissions/api";
import { useTenant } from "@/features/tenants/tenant-provider";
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
  if (!can) return null;
  return (
    <Link href="/tickets/new" aria-keyshortcuts="C" data-new-ticket
      className={cx("inline-flex h-9 shrink-0 items-center gap-1.5 rounded-md bg-accent px-3 text-sm font-medium text-accent-ink hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2", className)}>
      <span aria-hidden>+</span> New ticket
    </Link>
  );
}

/** The `C` key. /review keeps its own `c` (confirm). */
export function NewTicketShortcut() {
  const can = useCanCreateTickets();
  const router = useRouter();
  const pathname = usePathname();
  useEffect(() => {
    if (!can || pathname === "/review") return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() !== "c" || e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented || e.repeat) return;
      if (isTypingTarget(document.activeElement as HTMLElement | null)) return;
      if (document.querySelector('[role="dialog"]:not([inert])')) return;
      e.preventDefault();
      router.push("/tickets/new");
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [can, pathname, router]);
  return null;
}
