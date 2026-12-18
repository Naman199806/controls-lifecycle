"use client";
/**
 * Pieces of the floor screens: gloves-sized buttons (48px and up), high-contrast sections, the spare-part badge
 * (a local stand-in until brief 108's PartChip is merged) and the sync bar. Candidates for components/ui
 * (listed under "Promote to components/ui" in the PR).
 */
import Link from "next/link";
import type { ComponentProps, ReactNode } from "react";
import { cx } from "@/components/ui/primitives";
import { useT } from "@/lib/i18n/use-locale";
import { cacheAgeLabel } from "./logic";
import type { FloorSpare } from "./types";
import { useFloorSync } from "./use-floor-sync";
import { StatusMark } from "./glove-ui";

const BIG = "inline-flex min-h-14 items-center justify-center gap-2 rounded-lg border-2 px-4 text-base font-semibold transition-colors focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:cursor-not-allowed disabled:opacity-50";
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
  const { t } = useT();
  const where = spare.locations[0];
  const none = spare.on_shelf === 0;
  return (
    <span className={cx("inline-flex items-center gap-1.5 rounded-md border-2 px-2 py-1 text-sm font-semibold tabular-nums",
      none ? "border-danger text-danger" : "border-success text-success")}>
      <span aria-hidden="true">{none ? "■" : "●"}</span>{none ? t("floor.none_on_shelf") : t("floor.on_shelf", { n: spare.on_shelf })}
      {where && <span className="font-normal text-ink">· {where.storeroom}{where.bin ? ` ${where.bin}` : ""}</span>}
    </span>
  );
}

/** The waiting-to-send state, always visible at the top of the floor screens. */
export function SyncBar() {
  const { t } = useT();
  const s = useFloorSync();
  const rejected = s.queue.filter((x) => x.status === "rejected").length;
  let text: string;
  let tone: string;
  if (!s.online || s.status === "offline") {
    text = s.pending ? t("floor.sync_offline_waiting", { n: s.pending }) : t("floor.sync_offline");
    tone = "border-accent bg-accent-soft text-ink";
  } else if (s.status === "syncing") {
    text = t("floor.sync_sending", { n: s.pending });
    tone = "border-info bg-info-soft text-ink";
  } else if (s.pending) {
    text = t("floor.sync_waiting", { n: s.pending });
    tone = "border-accent bg-accent-soft text-ink";
  } else {
    text = s.lastSent ? t("floor.sync_all_sent_at", { age: cacheAgeLabel(new Date(s.lastSent).toISOString(), new Date(), t) }) : t("floor.sync_all_sent");
    tone = "border-success bg-success-soft text-ink";
  }
  return (
    <div role="status" aria-live="polite" data-testid="sync-bar"
      className={cx("flex min-h-14 items-center justify-between gap-3 rounded-lg border-2 px-3 py-1.5 text-base font-semibold", tone)}>
      <span className="flex flex-wrap items-center gap-x-3"><StatusMark status={!s.online || s.status === "offline" ? "offline" : s.pending || rejected ? "warn" : "ok"} label="" className="[&>span:last-child]:hidden" /><span>{text}{rejected ? t("floor.sync_not_accepted", { n: rejected }) : ""}</span></span>
      {s.pending > 0 && s.online && s.status !== "syncing" && (
        <button type="button" onClick={() => void s.sync()} className="min-h-14 rounded-md border-2 border-ink/70 bg-surface px-3 text-sm">{t("floor.send_now")}</button>
      )}
    </div>
  );
}

export function SampleBadge() {
  const { t } = useT();
  return <span className="rounded border border-info px-1.5 py-0.5 text-xs font-semibold text-info">{t("floor.sample")}</span>;
}
