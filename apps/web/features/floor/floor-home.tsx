"use client";
/** Floor home (brief 205): five big buttons for gloves, the waiting-to-send badge, display and notification settings. */
import Link from "next/link";
import { cx } from "@/components/ui/primitives";
import { useOutbox } from "./floor-outbox";
import { waitingLabel } from "./outbox";
import { ReasonsWaitingBadge } from "../stop-reasons/stops-view";
import { useWaitingRounds } from "../rounds/outbox";
import { DisplayToggles, InstallBanner, NotifyMe } from "./settings-bar";
import { ThumbDock } from "./glove-ui";

const TILE = "flex min-h-[56px] items-center justify-center rounded-lg border-2 px-4 py-4 text-lg font-bold text-center focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-accent";

/** The three floor tasks, in thumb reach at the bottom of the screen. */
const DOCK = [
  { id: "dock-stop", href: "/floor/stops", label: "Tag a stop", primary: true },
  { id: "dock-round", href: "/floor/rounds", label: "Do a round" },
  { id: "dock-changeover", href: "/floor/changeover", label: "Start a changeover" },
];

export function FloorHome({ go }: { go: (v: string) => void }) {
  const { items } = useOutbox();
  const rounds = useWaitingRounds();
  const tiles: { v: string; label: string; primary?: boolean }[] = [
    { v: "work", label: "My work", primary: true },
    { v: "scan", label: "Scan machine", primary: true },
    { v: "ticket", label: "New ticket with photo" },
    { v: "board", label: "Shift board" },
    { v: "book", label: "Line book for this machine" },
  ];
  return (
    <div className="space-y-4 pb-28" data-testid="floor-home">
      <InstallBanner />
      {items.length > 0 && (
        <p role="status" data-testid="outbox-badge" className="rounded-lg border-2 border-accent bg-accent-soft px-3 py-2 text-base font-semibold text-ink">{waitingLabel(items.length)}</p>
      )}
      <ReasonsWaitingBadge />
      {rounds > 0 && <p role="status" className="rounded-lg border-2 border-accent bg-accent-soft px-3 py-2 text-base font-semibold text-ink">{rounds} round{rounds === 1 ? "" : "s"} waiting to send</p>}
      <div className="grid gap-3 sm:grid-cols-2 sm:landscape:grid-cols-3">
        {tiles.map((x) => (
          <button key={x.v} type="button" onClick={() => go(x.v)}
            className={cx(TILE, x.primary ? "border-transparent bg-accent text-accent-ink" : "border-ink/70 bg-surface text-ink")}>{x.label}</button>
        ))}
        <Link href="/floor/stops" data-testid="floor-stops-tile" className={cx(TILE, "border-ink/70 bg-surface text-ink")}>Stop reasons</Link>
        <Link href="/floor/changeover" data-testid="floor-changeover-tile" className={cx(TILE, "border-ink/70 bg-surface text-ink")}>Changeover</Link>
        <Link href="/floor/rounds" data-testid="floor-rounds-tile" className={cx(TILE, "border-ink/70 bg-surface text-ink")}>Operator rounds</Link>
        <Link href="/departments/continuous_improvement/work/idea" data-testid="floor-idea-tile" className={cx(TILE, "border-ink/70 bg-surface text-ink")}>I have an idea</Link>
      </div>
      <DisplayToggles />
      <ThumbDock label="Floor tasks">
        {DOCK.map((x) => <Link key={x.href} href={x.href} data-testid={x.id} className={cx(TILE, "floor-target px-2 text-base", x.primary ? "border-transparent bg-accent text-accent-ink" : "border-ink bg-surface text-ink")}>{x.label}</Link>)}
      </ThumbDock>
      <div className="flex flex-wrap items-center gap-2"><NotifyMe /><Link href="/floor/labels" className="min-h-12 content-center px-2 text-sm font-semibold underline">Print labels</Link></div>
    </div>
  );
}
