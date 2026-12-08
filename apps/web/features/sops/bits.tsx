"use client";
/** Small shared pieces of the SOP screens: status and kind badges, the AI / record origin tag, the local
 *  SOPs / Skills switch, and the rule check card. */
import Link from "next/link";
import type { ComponentProps } from "react";
import { usePathname } from "next/navigation";
import { Badge, Card, CardHeader, cx } from "@/components/ui/primitives";
import { KIND_LABEL, STATUS_LABEL, skillsHref, sopsHref } from "./logic";
import type { CheckResult, SopKind, SopStatus } from "./types";

const STATUS_TONE = { draft: "neutral", in_review: "info", approved: "success" } as const;

/** A textarea with the Input look (promote to components/ui: same as problem-reports' TextArea). */
export function TextArea({ className, ...rest }: ComponentProps<"textarea">) {
  return (
    <textarea
      className={cx("min-h-[72px] w-full resize-y rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none disabled:cursor-not-allowed disabled:bg-surface-sunken disabled:text-ink-muted aria-invalid:border-danger", className)}
      {...rest} />
  );
}

export function StatusBadge({ status }: { status: SopStatus }) {
  return <Badge tone={STATUS_TONE[status]}>{STATUS_LABEL[status]}</Badge>;
}

export function KindBadge({ kind }: { kind: SopKind }) {
  return <Badge tone={kind === "opl" ? "accent" : "neutral"}>{KIND_LABEL[kind]}</Badge>;
}

/** "AI draft · cited" or "From the record" while an item is unchanged; nothing once a person edited it. */
export function OriginTag({ origin, cites }: { origin: "ai" | "record" | "person" | null; cites?: string[] }) {
  if (origin === "ai") {
    return <span className="text-xs text-info" title={cites?.length ? `Cites ${cites.join(", ")}` : undefined}>AI draft · cited{cites?.length ? ` (${cites.length})` : ""}</span>;
  }
  if (origin === "record") return <span className="text-xs text-ink-muted">From the incident record</span>;
  return null;
}

const TAB = "-mb-px inline-flex h-10 items-center border-b-2 px-3 text-sm font-medium md:h-9";

/** SOPs / Skills switch inside the line (the line hub tabs come from brief 90; see the PR's integration notes). */
export function SopSkillsNav({ lineId }: { lineId: string }) {
  const path = usePathname() ?? "";
  const items = [{ href: sopsHref(lineId), label: "SOPs and lessons", on: path.includes("/sops") },
    { href: skillsHref(lineId), label: "Skills matrix", on: path.includes("/skills") }];
  return (
    <nav aria-label="Know-how" className="mb-4 flex gap-1 border-b border-line">
      {items.map((t) => (
        <Link key={t.href} href={t.href} aria-current={t.on ? "page" : undefined}
          className={cx(TAB, t.on ? "border-accent text-ink" : "border-transparent text-ink-muted hover:text-ink")}>{t.label}</Link>
      ))}
    </nav>
  );
}

/** What rules.sop says about the saved document: ready for approval, or every reason it is not. */
export function CheckPanel({ check, stale }: { check: CheckResult; stale: string | null }) {
  const blocking = check.issues.filter((i) => i.blocking);
  const warnings = check.issues.filter((i) => !i.blocking);
  return (
    <Card>
      <CardHeader title="Safety check" subtitle={`Rule check ${check.policy_version}`}
        actions={check.ready ? <Badge tone="success">Ready</Badge> : <Badge tone="danger">{blocking.length} to fix</Badge>} />
      <div className="space-y-3 px-4 py-3 text-sm">
        {stale && <p className="rounded-md bg-info-soft px-2.5 py-1.5 text-xs text-info">{stale}</p>}
        {check.ready && (
          <p className="text-ink-muted">Hazards and PPE are listed, every hands-on step comes after the lock-out, there is a verification step, and nothing bypasses a guard or interlock.</p>
        )}
        {blocking.length > 0 && (
          <ul className="space-y-1.5" aria-label="Blocking issues">
            {blocking.map((i, n) => (
              <li key={n} className="flex gap-2">
                <span aria-hidden className="mt-1.5 size-1.5 shrink-0 rounded-full bg-danger" />
                <span>{i.message}</span>
              </li>
            ))}
          </ul>
        )}
        {warnings.length > 0 && (
          <ul className="space-y-1.5 text-ink-muted" aria-label="Warnings">
            {warnings.map((i, n) => (
              <li key={n} className="flex gap-2">
                <span aria-hidden className="mt-1.5 size-1.5 shrink-0 rounded-full bg-accent" />
                <span>{i.message}</span>
              </li>
            ))}
          </ul>
        )}
        <details className="text-xs text-ink-faint">
          <summary className="cursor-pointer select-none">Sources</summary>
          <p className="mt-1">{check.source}</p>
        </details>
      </div>
    </Card>
  );
}
