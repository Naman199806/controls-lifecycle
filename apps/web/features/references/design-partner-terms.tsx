/** The design-partner program terms (brief 119). Shown on Settings > References, and meant for the plan page too
 *  (see the PR's integration notes). Words come from ./logic PROGRAM, which a test keeps equal to the API and the doc. */
import { Card, CardHeader } from "@/components/ui/primitives";
import { PROGRAM } from "./logic";

function List({ title, items }: { title: string; items: string[] }) {
  return (
    <div>
      <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-muted">{title}</h3>
      <ul className="mt-2 space-y-1.5 text-sm text-ink">
        {items.map((t) => (
          <li key={t} className="flex gap-2"><span aria-hidden className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-accent" />{t}</li>
        ))}
      </ul>
    </div>
  );
}

export function DesignPartnerTerms({ compact = false }: { compact?: boolean }) {
  return (
    <Card>
      <CardHeader title={PROGRAM.title}
        subtitle="Your pilot becomes proof the next plant can check: a story built only from results your plant confirmed, and a reference call the founder arranges." />
      <div className={compact ? "grid gap-4 px-4 py-3 sm:grid-cols-2" : "grid gap-4 px-4 py-3 md:grid-cols-3"}>
        <List title="What you get" items={PROGRAM.you_get} />
        <List title="What we ask" items={PROGRAM.we_ask} />
        {!compact && <List title="What we promise" items={PROGRAM.promises} />}
      </div>
    </Card>
  );
}
