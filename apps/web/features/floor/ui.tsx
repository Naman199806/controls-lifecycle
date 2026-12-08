"use client";
/**
 * Pieces of the floor screens: gloves-sized buttons (48px and up), high-contrast sections, the spare-part badge
 * (a local stand-in until brief 108's PartChip is merged) and the sync bar. Candidates for components/ui
 * (listed under "Promote to components/ui" in the PR).
 */
import Link from "next/link";
import type { ComponentProps, ReactNode } from "react";
import { cx } from "@/components/ui/primitives";
import { cacheAgeLabel } from "./logic";
import type { FloorSpare } from "./types";
import { useFloorSync } from "./use-floor-sync";

const BIG = "inline-flex min-h-12 items-center justify-center gap-2 rounded-lg border-2 px-4 text-base font-semibold transition-colors focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:cursor-not-allowed disabled:opacity-50";
const TONE = {
  primary: "border-transparent bg-accent text-accent-ink hover:bg-accent-strong hover:text-white",
  secondary: "border-ink/70 bg-surface text-ink hover:bg-surface-sunken",
  danger: "border-danger bg-surface text-danger hover:bg-danger-soft",
};
type Tone = keyof typeof TONE;

export function BigButton({ tone = "secondary", className, ...rest }: ComponentProps<"button"> & { tone?: Tone }) {
  return <button type="button" className={cx(BIG, TONE[tone], className)} {...rest} />;
}

export function BigLink({ tone = "secondary", className, ...rest }: ComponentProps<typeof Link> & { tone?: Tone }) {
  return <Link className={cx(BIG, TONE[tone], className)} {...rest} />;
}

export function Section({ title, count, children, tone }: { title: string; count?: number; children: ReactNode; tone?: "danger" }) {
  return (
    <section aria-label={title} className={cx("rounded-lg border-2 bg-surface", tone === "danger" ? "border-danger" : "border-ink/50")}>
      <h2 className={cx("flex items-center justify-between border-b-2 px-4 py-2.5 text-base font-semibold", tone === "danger" ? "border-danger bg-danger-soft text-danger" : "border-ink/50 text-ink")}>
        <span>{title}</span>
        {count !== undefined && <span className="tabular-nums">{count}</span>}
      </h2>
      <div className="px-4 py-3">{children}</div>
    </section>
  );
}

/** Spare on the shelf, with where it is. Text carries the meaning; color only backs it up. */
export function PartBadge({ spare }: { spare: FloorSpare }) {
  const where = spare.locations[0];
  const none = spare.on_shelf === 0;
  return (
    <span className={cx("inline-flex items-center gap-1.5 rounded-md border-2 px-2 py-1 text-sm font-semibold tabular-nums",
      none ? "border-danger text-danger" : "border-success text-success")}>
      {none ? "None on shelf" : `${spare.on_shelf} on shelf`}
      {where && <span className="font-normal text-ink">· {where.storeroom}{where.bin ? ` ${where.bin}` : ""}</span>}
    </span>
  );
}

/** "Waiting to send" state, always visible at the top of the floor screens. */
export function SyncBar() {
  const s = useFloorSync();
  const rejected = s.queue.filter((x) => x.status === "rejected").length;
  let text: string;
  let tone: string;
  if (!s.online || s.status === "offline") {
    text = s.pending ? `Offline · ${s.pending} waiting to send` : "Offline · cards saved on this device";
    tone = "border-accent bg-accent-soft text-ink";
  } else if (s.status === "syncing") {
    text = `Sending ${s.pending}…`;
    tone = "border-info bg-info-soft text-ink";
  } else if (s.pending) {
    text = `${s.pending} waiting to send`;
    tone = "border-accent bg-accent-soft text-ink";
  } else {
    text = s.lastSent ? `All sent · ${cacheAgeLabel(new Date(s.lastSent).toISOString())}` : "All sent";
    tone = "border-success bg-success-soft text-ink";
  }
  return (
    <div role="status" aria-live="polite" data-testid="sync-bar"
      className={cx("flex min-h-12 items-center justify-between gap-3 rounded-lg border-2 px-3 py-1.5 text-base font-semibold", tone)}>
      <span>{text}{rejected ? ` · ${rejected} not accepted` : ""}</span>
      {s.pending > 0 && s.online && s.status !== "syncing" && (
        <button type="button" onClick={() => void s.sync()} className="min-h-10 rounded-md border-2 border-ink/70 bg-surface px-3 text-sm">Send now</button>
      )}
    </div>
  );
}

export function SampleBadge() {
  return <span className="rounded border border-info px-1.5 py-0.5 text-xs font-semibold text-info">Sample data</span>;
}
