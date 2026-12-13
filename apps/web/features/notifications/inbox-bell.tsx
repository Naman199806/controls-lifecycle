"use client";
import Link from "next/link";
import { Icon } from "@/components/shell/icons";
import { cx } from "@/components/ui/primitives";
import { badgeCount } from "./inbox-logic";
import { useInbox } from "./use-inbox";

/** The bell in the header: one count for everything that needs me (my role's view). Quiet hours mute the badge. */
export function InboxBell({ className }: { className?: string }) {
  const { forMe, quiet } = useInbox();
  const n = forMe?.length ?? 0;
  return (
    <Link href="/alerts/inbox" data-testid="inbox-bell" aria-label={n ? `Inbox, ${n} need attention${quiet ? " (quiet hours)" : ""}` : "Inbox, nothing needs attention"}
      className={cx("relative flex h-10 min-w-10 items-center justify-center gap-1 rounded-md px-2 text-sidebar-ink hover:bg-sidebar-active hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent", className)}>
      <Icon name="alerts" className="size-5" />
      {n > 0 && (
        <span data-testid="inbox-count" className={cx("min-w-5 rounded-full px-1.5 text-center text-[11px] font-semibold leading-5 tabular-nums",
          quiet ? "bg-white/20 text-sidebar-ink" : "bg-accent text-accent-ink")}>{badgeCount(n)}</span>
      )}
    </Link>
  );
}
