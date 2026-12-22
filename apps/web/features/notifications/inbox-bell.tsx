"use client";
import Link from "next/link";
import { Icon } from "@/components/shell/icons";
import { cx } from "@/components/ui/primitives";
import { useShellT } from "@/lib/i18n/shell";
import { badgeCount } from "./inbox-logic";
import { useInbox } from "./use-inbox";

/**
 * The bell in the header: one count for what needs me (my role's view). FYI items (reports, what changed) are in the
 * inbox but never counted; items held by quiet hours or off-shift are not counted either, except safety and critical.
 */
export function InboxBell({ className }: { className?: string }) {
  const { counted, quiet } = useInbox();
  const n = counted?.length ?? 0;
  const { t } = useShellT();
  return (
    <Link href="/alerts/inbox" data-testid="inbox-bell" aria-label={n ? t(quiet ? "shell.inbox_quiet" : "shell.inbox", { n }) : t("shell.inbox_empty")}
      className={cx("relative flex h-10 min-w-10 items-center justify-center gap-1 rounded-md px-2 text-sidebar-ink hover:bg-sidebar-active hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent", className)}>
      <Icon name="alerts" className="size-5" />
      {n > 0 && (
        <span data-testid="inbox-count" className={cx("min-w-5 rounded-full px-1.5 text-center text-xs font-semibold leading-5 tabular-nums",
          quiet ? "bg-white/20 text-sidebar-ink" : "bg-accent text-accent-ink")}>{badgeCount(n)}</span>
      )}
    </Link>
  );
}
