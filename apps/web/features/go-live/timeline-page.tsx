"use client";
/** Go live › Day-one timeline (brief 207): the suggested schedule, printable as one page for the plant contact. */
import Link from "next/link";
import { Badge, Button, PageHeader } from "@/components/ui/primitives";
import { PLANT_PROMISES, TIMELINE } from "./timeline";

export function TimelinePage() {
  return (
    <div className="space-y-4">
      <div className="print:hidden">
        <PageHeader eyebrow={<Link href="/go-live" className="hover:underline">Go live</Link>} title="Day-one timeline"
          description="A suggested schedule from morning to the next day's review. Print it for the plant contact."
          actions={<Button size="sm" variant="primary" className="min-h-11 md:min-h-0" onClick={() => window.print()}>Print or save as PDF</Button>} />
      </div>
      <article aria-label="Day-one timeline" className="space-y-4 print:space-y-3 print:text-[11pt]">
        <header className="hidden border-b border-line pb-2 print:block">
          <h1 className="text-xl font-semibold text-ink">Racklore: your first day</h1>
          <p className="text-sm text-ink-muted">Plant contact: ______________________ · Date: ______________</p>
        </header>
        <ol className="space-y-3 print:space-y-2">
          {TIMELINE.map((b) => (
            <li key={b.id} data-block={b.id} className="break-inside-avoid rounded-lg border border-line bg-surface p-4 print:rounded-none print:border-x-0 print:border-t-0 print:p-2 print:shadow-none">
              <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                <Badge tone="accent">{b.when}</Badge>
                <h2 className="text-base font-semibold text-ink">{b.title}</h2>
                <span className="text-xs text-ink-muted">{b.who}</span>
              </div>
              <p className="mt-1 text-sm text-ink-muted">{b.goal}</p>
              <ul className="mt-2 space-y-1.5">
                {b.tasks.map((t) => (
                  <li key={t.text} className="flex items-start gap-2 text-sm text-ink">
                    <span aria-hidden className="mt-0.5 inline-block size-3.5 shrink-0 rounded-sm border border-ink-muted" />
                    <span>{t.href ? <Link href={t.href} className="underline-offset-2 hover:underline print:no-underline">{t.text}</Link> : t.text}</span>
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ol>
        <section aria-label="What the plant can count on" className="rounded-lg border border-line bg-surface-sunken p-4 print:rounded-none print:p-2">
          <h2 className="text-sm font-semibold text-ink">What the plant can count on</h2>
          <ul className="mt-1 list-disc pl-5 text-sm text-ink">{PLANT_PROMISES.map((p) => <li key={p}>{p}</li>)}</ul>
        </section>
      </article>
    </div>
  );
}
