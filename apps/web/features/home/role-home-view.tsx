"use client";
/**
 * Home by role (brief 173): the person's three most useful things, each ending in one action. Switching role swaps
 * the cards in place (no reload). Data comes from `loadRoleCards`; the cards are worded in `role-home.ts`.
 */
import Link from "next/link";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, PageHeader, cx } from "@/components/ui/primitives";
import { usePersona } from "@/features/personas/persona-provider";
import { PageSkeleton } from "@/components/ui/skeleton";
import { useLoad } from "@/features/plants/use-load";
import { focusRoleControl, ROLE_HINT, ROLE_LABEL, type Role } from "@/features/roles";
import { useShell } from "@/components/shell/shell-state";
import { UsageDue } from "@/features/usage-meters/usage-due";
import { API_CONFIGURED } from "@/lib/api";
import { loadRoleCards } from "./role-load";
import type { RoleCard } from "./role-home";
import { useMayRead } from "@/features/access/may-read";

const TONE = { ok: "border-line", warn: "border-warn", bad: "border-danger" } as const;

function Card({ c }: { c: RoleCard }) {
  return (
    <section data-role-card={c.key} aria-label={c.title} className={cx("flex flex-col rounded-lg border bg-surface p-4 shadow-card", TONE[c.tone ?? "ok"])}>
      <h2 className="text-sm font-medium text-ink-muted">{c.title}</h2>
      <p className="mt-2 text-2xl font-semibold tabular-nums text-ink">{c.value}</p>
      <p className="mt-1 flex-1 text-sm text-ink-muted">{c.detail}</p>
      <Link href={c.action.href} data-role-action className="mt-4 inline-flex min-h-11 items-center self-start rounded-md bg-accent px-3 text-sm font-medium text-white hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent md:min-h-9">
        {c.action.label}
      </Link>
    </section>
  );
}

export function RoleHome({ role }: { role: Role }) {
  const { homeLineId } = usePersona();
  const { setDrawerOpen } = useShell();
  const may = useMayRead("/admin/pilots");
  const seesPilots = role === "manager" ? may : true;       // only the manager's cards read the pilot list (brief 386)
  const data = useLoad(() => (seesPilots === undefined ? new Promise<never>(() => {}) : loadRoleCards(role, homeLineId, seesPilots)), [role, homeLineId, seesPilots]);
  return (
    <div className="mx-auto max-w-[1400px] space-y-5" data-role-home={role}>
      <PageHeader title={`Home · ${ROLE_LABEL[role]}`} description={ROLE_HINT[role]}
        actions={<>{!API_CONFIGURED && <Badge tone="info">Sample data</Badge>}<button type="button" data-change-role onClick={() => { if (!focusRoleControl()) setDrawerOpen(true); }}
          className="min-h-11 rounded-md px-2 text-sm text-accent underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent md:min-h-9">Change role</button></>} />
      {data.error != null ? <ErrorNotice error={data.error} />
        : !data.data ? <PageSkeleton shape="cards" label="Loading what needs you today" />
        : <div className="grid gap-4 md:grid-cols-3">{data.data.map((c) => <Card key={c.key} c={c} />)}</div>}
      {role === "maintenance" && <UsageDue />}
    </div>
  );
}
