"use client";
/** Floor home (brief 205): five big buttons for gloves, the waiting-to-send badge, display and notification settings. */
import Link from "next/link";
import { cx } from "@/components/ui/primitives";
import { useT } from "@/lib/i18n/use-locale";
import { useOutbox } from "./floor-outbox";
import { ReasonsWaitingBadge } from "../stop-reasons/stops-view";
import { useWaitingRounds } from "../rounds/outbox";
import { DisplayToggles, InstallBanner, NotifyMe } from "./settings-bar";
import { ThumbDock } from "./glove-ui";

const TILE = "flex min-h-[56px] items-center justify-center rounded-lg border-2 px-4 py-4 text-lg font-bold text-center focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-accent";

/** The three floor tasks, in thumb reach at the bottom of the screen. */
const DOCK = [
  { id: "dock-stop", href: "/floor/stops", label: "home.tag_stop", primary: true },
  { id: "dock-round", href: "/floor/rounds", label: "home.do_round" },
  { id: "dock-changeover", href: "/floor/changeover", label: "home.start_changeover" },
];

export function FloorHome({ go }: { go: (v: string) => void }) {
  const { t } = useT();
  const { items } = useOutbox();
  const rounds = useWaitingRounds();
  const tiles: { v: string; label: string; primary?: boolean }[] = [
    { v: "work", label: "home.my_work", primary: true },
    { v: "scan", label: "home.scan", primary: true },
    { v: "ticket", label: "home.ticket" },
    { v: "board", label: "home.board" },
    { v: "book", label: "home.book" },
  ];
  return (
    <div className="space-y-4 pb-28" data-testid="floor-home">
      <InstallBanner />
      {items.length > 0 && (
        <p role="status" data-testid="outbox-badge" className="rounded-lg border-2 border-accent bg-accent-soft px-3 py-2 text-base font-semibold text-ink">{t("banner.waiting", { n: items.length })}</p>
      )}
      <ReasonsWaitingBadge />
      {rounds > 0 && <p role="status" className="rounded-lg border-2 border-accent bg-accent-soft px-3 py-2 text-base font-semibold text-ink">{t("home.rounds_waiting", { n: rounds })}</p>}
      <div className="grid gap-3 sm:grid-cols-2 sm:landscape:grid-cols-3">
        {tiles.map((x) => (
          <button key={x.v} type="button" onClick={() => go(x.v)}
            className={cx(TILE, x.primary ? "border-transparent bg-accent text-accent-ink" : "border-ink/70 bg-surface text-ink")}>{t(x.label)}</button>
        ))}
        <Link href="/floor/stops" data-testid="floor-stops-tile" className={cx(TILE, "border-ink/70 bg-surface text-ink")}>{t("home.stop_reasons")}</Link>
        <Link href="/floor/changeover" data-testid="floor-changeover-tile" className={cx(TILE, "border-ink/70 bg-surface text-ink")}>{t("home.changeover")}</Link>
        <Link href="/floor/rounds" data-testid="floor-rounds-tile" className={cx(TILE, "border-ink/70 bg-surface text-ink")}>{t("home.rounds")}</Link>
        <Link href="/departments/continuous_improvement/work/idea" data-testid="floor-idea-tile" className={cx(TILE, "border-ink/70 bg-surface text-ink")}>{t("home.idea")}</Link>
      </div>
      <DisplayToggles />
      <ThumbDock label={t("home.dock")}>
        {DOCK.map((x) => <Link key={x.href} href={x.href} data-testid={x.id} className={cx(TILE, "floor-target px-2 text-base", x.primary ? "border-transparent bg-accent text-accent-ink" : "border-ink bg-surface text-ink")}>{t(x.label)}</Link>)}
      </ThumbDock>
      <div className="flex flex-wrap items-center gap-2"><NotifyMe /><Link href="/floor/labels" className="min-h-12 content-center px-2 text-sm font-semibold underline">{t("home.print_labels")}</Link></div>
    </div>
  );
}
