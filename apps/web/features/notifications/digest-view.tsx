"use client";
/** /alerts/digest (brief 182): what the daily digest email would say for me today. A preview only: nothing is sent. */
import Link from "next/link";
import { Card, CardHeader, EmptyState, PageHeader, Skeleton } from "@/components/ui/primitives";
import { buildDigest } from "./inbox-logic";
import { useInbox } from "./use-inbox";

export function DigestView() {
  const { forMe, now } = useInbox();
  const digest = forMe && now ? buildDigest(forMe, now) : null;
  return (
    <div className="mx-auto max-w-[760px]">
      <PageHeader title="Daily digest preview" description="What your daily digest email would say today, built from your open inbox items. Nothing is sent from this page."
        actions={<Link href="/alerts/inbox" className="text-sm underline">Back to inbox</Link>} />
      <Card>
        <CardHeader title="Preview" subtitle="Subject and body as they would arrive." />
        {!digest ? <div className="p-4"><Skeleton className="h-24" /></div> : (
          <article aria-label="Digest preview" data-testid="digest" className="space-y-4 p-4">
            <p className="text-sm text-ink-muted">Subject</p>
            <h2 className="-mt-3 text-lg font-semibold text-ink" data-testid="digest-subject">{digest.subject}</h2>
            <p className="text-sm text-ink">{digest.intro}</p>
            {digest.sections.length === 0 && <EmptyState title="Nothing to report" body="A digest is not sent when nothing needs attention." />}
            {digest.sections.map((s) => (
              <section key={s.heading}>
                <h3 className="text-sm font-semibold text-ink">{s.heading}</h3>
                <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-ink">
                  {s.lines.map((l, i) => <li key={i}><Link href={l.href} className="underline">{l.text}</Link>{l.where ? ` (${l.where})` : ""}</li>)}
                </ul>
              </section>
            ))}
            <p className="border-t border-line pt-3 text-xs text-ink-muted">{digest.footer}</p>
          </article>
        )}
      </Card>
      <p className="mt-3 text-sm text-ink-muted">Choose when it arrives and set quiet hours in <Link href="/settings/notifications" className="underline">notification settings</Link>.</p>
    </div>
  );
}
