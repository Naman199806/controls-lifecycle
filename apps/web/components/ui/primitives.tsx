/**
 * Racklore base primitives. Rules in docs/design-system.md.
 * Feature code composes these; add variants here (owned by brief 47) instead of restyling locally.
 * Export names and props are a contract: other screens build on them. Add, never rename.
 */
import Link from "next/link";
import type { ComponentProps, ReactNode } from "react";
import { PagePurposeLine } from "@/components/shell/page-purpose-line";
import { PageHeaderHelp } from "./page-header-help";
import { DensityApplier } from "./density";
import { NamedTable } from "./named-table";
import { LIFECYCLE_LABEL, toLifecycleStatus, type LifecycleStatus } from "./lifecycle";

function cx(...parts: Array<string | false | null | undefined>) {
  return parts.filter(Boolean).join(" ");
}
export { cx, toLifecycleStatus, type LifecycleStatus };

/* ---------- Button ---------- */
type Variant = "primary" | "secondary" | "ghost" | "danger";
type Size = "sm" | "md";
const VARIANT: Record<Variant, string> = {
  primary: "bg-accent text-accent-ink hover:bg-accent-strong hover:text-white border-transparent",
  secondary: "bg-surface text-ink border-line-strong hover:bg-surface-sunken",
  ghost: "bg-transparent text-ink-muted border-transparent hover:bg-surface-sunken hover:text-ink",
  danger: "bg-surface text-danger border-danger hover:bg-danger-soft",
};
/* md is 40px tall on touch-sized screens (tap target rule), 36px from md up. */
const SIZE: Record<Size, string> = { sm: "h-8 px-2.5 text-xs md:h-7", md: "h-10 px-3.5 text-sm md:h-9" };
const BTN = "inline-flex min-w-0 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus items-center justify-center gap-1.5 whitespace-nowrap rounded-md border font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50";

export function Button({ variant = "secondary", size = "md", className, ...rest }:
  ComponentProps<"button"> & { variant?: Variant; size?: Size }) {
  return <button type="button" className={cx(BTN, VARIANT[variant], SIZE[size], className)} {...rest} />;
}

export function ButtonLink({ variant = "secondary", size = "md", className, ...rest }:
  ComponentProps<typeof Link> & { variant?: Variant; size?: Size }) {
  return <Link className={cx(BTN, VARIANT[variant], SIZE[size], className)} {...rest} />;
}

/* ---------- Card / Panel ---------- */
export function Card({ className, ...rest }: ComponentProps<"section">) {
  return <section className={cx("rounded-lg border border-line bg-surface shadow-card", className)} {...rest} />;
}

export function CardHeader({ title, subtitle, actions }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-3 border-b border-line px-4 py-3">
      <div className="min-w-0">
        <h2 className="text-sm font-semibold text-ink">{title}</h2>
        {subtitle && <p className="mt-0.5 text-xs text-ink-muted">{subtitle}</p>}
      </div>
      {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
    </div>
  );
}

/* ---------- Page header ----------
 * The one page anatomy: title, a one-line why, the primary action on the right. Breadcrumbs come from the context bar
 * above it (brief 231), so the header does not draw its own. Pass the single primary action as `actions`
 * (secondary ones go in a Menu beside it). `eyebrow` is for a short context line only. */
export function PageHeader({ title, description, actions, eyebrow }:
  { title: ReactNode; description?: ReactNode; actions?: ReactNode; eyebrow?: ReactNode }) {
  return (
    <header className="mb-5 flex flex-wrap items-end justify-between gap-3" data-page-header>
      <DensityApplier />
      <div className="min-w-0">
        {eyebrow && <div className="mb-1 text-xs text-ink-muted">{eyebrow}</div>}
        <h1 className="truncate text-xl font-semibold tracking-tight text-ink">{title}</h1>
        {description ? <p className="mt-1 max-w-2xl text-sm text-ink-muted">{description}</p> : <PagePurposeLine />}
      </div>
      <div className="flex flex-wrap items-center gap-2">{actions}<PageHeaderHelp /></div>
    </header>
  );
}

/* ---------- Lifecycle status pill ---------- */
const STATUS_CLS: Record<LifecycleStatus, string> = {
  active: "bg-status-active-soft text-status-active",
  active_mature: "bg-status-mature-soft text-status-mature",
  end_of_life: "bg-status-eol-soft text-status-eol",
  discontinued: "bg-status-discontinued-soft text-status-discontinued",
  unknown: "bg-status-unknown-soft text-status-unknown",
};

/** Color plus text: the label always carries the meaning. */
export function StatusPill({ status, label }: { status: LifecycleStatus | string | null | undefined; label?: string }) {
  const key: LifecycleStatus = typeof status === "string" && status in STATUS_CLS ? (status as LifecycleStatus) : toLifecycleStatus(status);
  return (
    <span className={cx("inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium", STATUS_CLS[key])}>
      <span aria-hidden className="size-1.5 rounded-full bg-current" />
      {label ?? LIFECYCLE_LABEL[key]}
    </span>
  );
}

/* ---------- Generic badge ---------- */
type Tone = "neutral" | "accent" | "success" | "danger" | "info";
const TONE: Record<Tone, string> = {
  neutral: "bg-surface-sunken text-ink-muted",
  accent: "bg-accent-soft text-accent-strong",
  success: "bg-success-soft text-success",
  danger: "bg-danger-soft text-danger",
  info: "bg-info-soft text-info",
};
export function Badge({ tone = "neutral", children }: { tone?: Tone; children: ReactNode }) {
  return <span className={cx("inline-flex items-center whitespace-nowrap rounded px-1.5 py-0.5 text-xs font-medium tabular-nums", TONE[tone])}>{children}</span>;
}

/* ---------- Catalog number (always mono) ---------- */
export function CatalogNo({ children }: { children: ReactNode }) {
  return <span className="font-mono text-sm tracking-tight text-ink">{children}</span>;
}

/* ---------- Stat tile ---------- */
export function Stat({ label, value, hint, tone }: { label: ReactNode; value: ReactNode; hint?: ReactNode; tone?: "danger" | "accent" }) {
  return (
    <Card className="px-4 py-3">
      <div className="text-xs font-medium text-ink-muted">{label}</div>
      <div className={cx("mt-1 text-2xl font-semibold tabular-nums",
        tone === "danger" ? "text-danger" : tone === "accent" ? "text-accent-strong" : "text-ink")}>{value}</div>
      {hint && <div className="mt-0.5 text-xs text-ink-faint">{hint}</div>}
    </Card>
  );
}

/* ---------- Data table ---------- */
export function Table({ className, ...rest }: ComponentProps<"table"> & { caption?: string }) {
  return (
    <div className="overflow-x-auto rounded-lg border border-line bg-surface" tabIndex={0}>
      <NamedTable className={cx("w-full border-collapse text-sm", className)} {...rest} />
    </div>
  );
}
export function Th({ className, ...rest }: ComponentProps<"th">) {
  return <th className={cx("border-b border-line bg-surface-sunken px-3 cell-y text-left text-xs font-semibold text-ink-muted", className)} {...rest} />;
}
export function Td({ className, ...rest }: ComponentProps<"td">) {
  return <td className={cx("border-b border-line px-3 cell-y align-middle text-ink", className)} {...rest} />;
}

/* ---------- Form fields ---------- */
const FIELD = "h-10 w-full rounded-md border border-line-strong bg-surface px-3 text-sm text-ink placeholder:text-ink-faint focus:border-focus focus:outline-2 focus:outline-offset-0 focus:outline-focus disabled:cursor-not-allowed disabled:bg-surface-sunken disabled:text-ink-muted aria-invalid:border-danger md:h-9";
export function Input({ className, ...rest }: ComponentProps<"input">) {
  return <input className={cx(FIELD, className)} {...rest} />;
}
export function Select({ className, ...rest }: ComponentProps<"select">) {
  return <select className={cx(FIELD, "pr-8", className)} {...rest} />;
}
export function Field({ label, hint, children }: { label: ReactNode; hint?: ReactNode; children: ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1 block text-xs font-medium text-ink">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-ink-faint">{hint}</span>}
    </label>
  );
}

/* ---------- Empty state ---------- */
export function EmptyState({ title, body, action }: { title: ReactNode; body?: ReactNode; action?: ReactNode }) {
  return (
    <div className="rounded-lg border border-dashed border-line-strong bg-surface px-6 py-10 text-center">
      <p className="text-sm font-semibold text-ink">{title}</p>
      {body && <p className="mx-auto mt-1 max-w-md text-sm text-ink-muted">{body}</p>}
      {action && <div className="mt-4 flex flex-wrap justify-center gap-2">{action}</div>}
    </div>
  );
}

/* ---------- Skeleton ---------- */
export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden data-skeleton="" className={cx("rounded bg-surface-sunken", className)} />;
}
