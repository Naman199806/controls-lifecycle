import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, ButtonLink, Card, CardHeader, EmptyState, Skeleton, StatusPill, cx } from "@/components/ui/primitives";
import { sortFacts, type LifecycleFact } from "./lifecycle-facts";
import { AiLabel, AiBlock } from "./trust";
import { PartChip } from "@/components/parts/part-chip";

const fmt = (d?: string | null) => (d ? new Date(`${d}T00:00:00Z`).toLocaleDateString("en-US", { year: "numeric", month: "short", day: "numeric", timeZone: "UTC" }) : null);

function Source({ f }: { f: LifecycleFact }) {
  return (
    <p className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink-muted">
      <span>Source:</span>
      <a className="text-info underline underline-offset-2 hover:text-ink" href={f.source_url} target="_blank" rel="noreferrer">{f.source_title}</a>
      <span aria-hidden>·</span>
      <span>Checked {fmt(f.checked_at)}</span>
      {f.synthetic && <Badge>Synthetic</Badge>}
    </p>
  );
}

function FactBody({ f }: { f: LifecycleFact }) {
  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <StatusPill status={f.status} />
        {f.effective_date && <span className="text-xs text-ink-muted">since {fmt(f.effective_date)}</span>}
      </div>
      {f.successors && f.successors.length > 0 && (
        <p className="mt-1.5 text-sm">Successor: {f.successors.map((s, i) => <span key={s}>{i > 0 && ", "}<PartChip catalog={s} /></span>)}</p>
      )}
      {f.note && <p className="mt-1 text-sm text-ink-muted">{f.note}</p>}
      <Source f={f} />
    </>
  );
}

/** Status history: confirmed facts as solid entries, AI suggestions as dashed, labelled blocks. */
export function LifecyclePanel({ facts, error, loading }: { facts: LifecycleFact[] | null; error?: unknown; loading?: boolean }) {
  let body;
  if (error != null) body = <div className="px-4 py-3"><ErrorNotice error={error} /></div>;
  else if (loading || !facts) {
    body = (
      <div className="grid gap-4 px-4 py-4" aria-label="Loading lifecycle">
        {[0, 1, 2].map((i) => <div key={i} className="grid gap-2"><Skeleton className="h-5 w-32" /><Skeleton className="h-3 w-3/4" /></div>)}
      </div>
    );
  } else if (!facts.length) {
    body = (
      <div className="px-4 py-4">
        <EmptyState title="No lifecycle facts yet"
          body="Status history appears here once a research result is confirmed in the review queue."
          action={<ButtonLink href="/review">Open review queue</ButtonLink>} />
      </div>
    );
  } else {
    body = (
      <ol className="relative px-4 py-4">
        {sortFacts(facts).map((f, i, all) => (
          <li key={f.id} className="relative grid grid-cols-[1.25rem_1fr] gap-3 pb-5 last:pb-0">
            <div className="relative flex justify-center">
              {i < all.length - 1 && <span aria-hidden className="absolute top-4 bottom-[-1.25rem] w-px bg-line" />}
              <span aria-hidden className={cx("relative mt-1 size-3 rounded-full border-2",
                f.kind === "confirmed" ? "border-ink-muted bg-ink-muted" : "border-dashed border-info bg-surface")} />
            </div>
            <div className="min-w-0">
              {f.kind === "confirmed" ? (
                <div>
                  <p className="mb-1.5 text-xs font-semibold text-ink">Confirmed</p>
                  <FactBody f={f} />
                </div>
              ) : (
                <AiBlock>
                  <div className="mb-1.5"><AiLabel confidence={f.confidence} /></div>
                  <FactBody f={f} />
                </AiBlock>
              )}
            </div>
          </li>
        ))}
      </ol>
    );
  }
  return (
    <Card aria-labelledby="lifecycle-title">
      <CardHeader title={<span id="lifecycle-title">Lifecycle history</span>}
        subtitle="Newest first. Only confirmed facts set the status shown at the top of the page." />
      {body}
    </Card>
  );
}
