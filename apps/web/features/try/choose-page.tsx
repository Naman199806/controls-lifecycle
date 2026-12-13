import { ButtonLink, Card, CardHeader } from "@/components/ui/primitives";
import { SourceLabel } from "./source-label";

/** /try (brief 189): two ways in, neither needs an account. */
export default function ChoosePage() {
  return (
    <main className="mx-auto max-w-3xl space-y-6 px-4 py-8">
      <header>
        <p className="text-xs font-semibold uppercase tracking-wide text-accent-strong">Racklore AI · try it</p>
        <h1 className="mt-1 text-xl font-semibold">See your own minutes lost</h1>
        <p className="mt-1 text-ink-muted">No account, nothing to install, nothing connected to your plant. Pick how to start.</p>
        <p className="mt-2"><SourceLabel kind="choose" /></p>
      </header>
      <div className="grid gap-4 md:grid-cols-2">
        <Card aria-label="Use my stop log">
          <CardHeader title="Use my stop log" subtitle="One CSV or Excel file, about 15 minutes" />
          <p className="px-4 pb-3 text-sm text-ink">
            Minutes lost per day, your biggest repeat loss, repair time and every row we could not use. The file stays in
            your browser and is not uploaded.
          </p>
          <div className="px-4 pb-4"><ButtonLink href="/try/mine" variant="primary">Use my stop log</ButtonLink></div>
        </Card>
        <Card aria-label="Explore with sample data">
          <CardHeader title="Explore with sample data" subtitle="A made-up plant, one click" />
          <p className="px-4 pb-3 text-sm text-ink">
            Riverside Packaging, Line 2: odd PLC tags, a spares sheet full of typos, free-text work orders. Read-only, deleted after 24 hours.
          </p>
          <div className="px-4 pb-4"><ButtonLink href="/try/sample">Explore with sample data</ButtonLink></div>
        </Card>
      </div>
    </main>
  );
}
