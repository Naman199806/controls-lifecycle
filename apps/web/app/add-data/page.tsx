"use client";
/** Add data (brief 103): one hub for every way data gets in. Each card links to the page that already does it. */
import Link from "next/link";
import { ADD_DATA_CARDS, cardHref } from "@/components/shell/add-data-cards";
import { Icon } from "@/components/shell/icons";
import { useShell } from "@/components/shell/shell-state";
import { PageHeader } from "@/components/ui/primitives";
import { DataHub } from "@/features/ingest/hub-view";
import { FirstDayChecklist } from "@/features/onboarding/first-day-checklist";

export default function AddDataPage() {
  const { lastLine } = useShell();
  return (
    <div className="mx-auto max-w-[1400px]">
      <PageHeader title="Connect data"
        description="One place for every source: what is in, how fresh it is, and what to import next. All of it is read only toward your plant systems." />
      <FirstDayChecklist />
      <DataHub />
      <h2 className="mb-2 text-sm font-semibold text-ink">Other ways to bring data in</h2>
      <ul className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {ADD_DATA_CARDS.map((c) => (
          <li key={c.key}>
            <Link href={cardHref(c, lastLine)} aria-describedby={`card-${c.key}`}
              className="group flex h-full gap-3 rounded-lg border border-line bg-surface px-4 py-3 shadow-card hover:border-line-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
              <span aria-hidden className="grid size-9 shrink-0 place-items-center rounded-md bg-surface-sunken text-ink-muted group-hover:text-accent-strong">
                <Icon name={c.icon} className="size-5" />
              </span>
              <span className="min-w-0">
                <span className="block text-sm font-semibold text-ink">{c.title}</span>
                <span id={`card-${c.key}`} className="mt-0.5 block text-sm text-ink-muted">{c.body}</span>
                {c.hint && <span className="mt-1 block text-xs text-ink-faint">{lastLine || !c.hint ? c.hint : `Choose a line first. ${c.hint}`}</span>}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
