"use client";
/** Development: what I am signed off on (skills matrix) and my development goals. */
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Card, CardHeader } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { getSummary } from "./api";
import { goalLabel, goalTone } from "./logic";

export function Development() {
  const { data: d, error } = useLoad(getSummary, []);
  if (error != null) return <ErrorNotice error={error} />;
  if (!d) return null;
  return (
    <Card data-testid="me-development" aria-label="Development" className="mb-5">
      <CardHeader title="Development" subtitle="Goals whose title starts with “Development”, and your skill sign-offs." />
      <div className="grid gap-4 px-4 py-3 text-sm sm:grid-cols-2">
        <div>
          <h3 className="font-semibold text-ink">Development goals</h3>
          {d.development_goals.length === 0 ? <p className="text-ink-muted">None yet.</p> : (
            <ul className="space-y-1">
              {d.development_goals.map((g) => (
                <li key={g.title} className="flex flex-wrap items-center gap-2 text-ink">{g.title}<Badge tone={goalTone(g.status)}>{goalLabel(g.status)}</Badge></li>
              ))}
            </ul>
          )}
        </div>
        <div>
          <h3 className="font-semibold text-ink">Signed off on</h3>
          {d.skills == null ? <p className="text-ink-muted">You are not in a skills matrix.</p>
            : d.skills.length === 0 ? <p className="text-ink-muted">No sign-off yet.</p> : (
              <ul className="space-y-1">{d.skills.map((s) => <li key={`${s.line}-${s.title}-${s.on}`} className="text-ink">{s.title} <span className="text-ink-muted">· {s.line} · {s.on}</span></li>)}</ul>
            )}
          <p className="mt-1 text-xs text-ink-faint">Expiry dates are not recorded, so nothing is shown as expiring.</p>
        </div>
      </div>
    </Card>
  );
}
