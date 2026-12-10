/** Demo use cases (brief 133): the list of five stories and each story's guided walkthrough. */
import Link from "next/link";
import { Badge, ButtonLink, Card, CardHeader, PageHeader } from "@/components/ui/primitives";
import { benchmark, type Benchmark } from "./benchmarks";
import { DEMO_LABEL, USE_CASES, numbersFor, type SourceRef, type UseCase, type UseCaseNumber } from "./logic";

function SourceTag({ source }: { source: SourceRef }) {
  if (source.kind === "demo") return <Badge>{DEMO_LABEL}</Badge>;
  const b = benchmark(source.id);
  return (
    <a href={b.url} target="_blank" rel="noopener noreferrer" title={b.figure}
      className="text-xs text-info underline underline-offset-2 hover:text-ink">
      Source: {b.publisher}, {b.year}
    </a>
  );
}

function NumberRow({ n }: { n: UseCaseNumber }) {
  return (
    <div className="flex flex-col gap-1 border-b border-line px-4 py-3 last:border-b-0 sm:flex-row sm:items-baseline sm:justify-between">
      <div className="min-w-0">
        <div className="text-xs text-ink-muted">{n.label}</div>
        <div className="text-lg font-semibold tabular-nums text-ink">{n.value}</div>
      </div>
      <div className="shrink-0"><SourceTag source={n.source} /></div>
    </div>
  );
}

function FigureItem({ b }: { b: Benchmark }) {
  return (
    <li className="px-4 py-3">
      <p className="text-sm text-ink">{b.figure}</p>
      <p className="mt-1 text-xs text-ink-muted">
        <a href={b.url} target="_blank" rel="noopener noreferrer" className="text-info underline underline-offset-2 hover:text-ink">
          {b.publisher}, {b.title} ({b.year})
        </a>
        {" · accessed "}{b.accessed}
      </p>
    </li>
  );
}

function DemoNotice() {
  return (
    <p role="note" className="mb-4 rounded-lg border border-line bg-surface-sunken px-4 py-3 text-sm text-ink-muted">
      The plant, the line and every Racklore number on these pages (minutes, dollars, OEE, payback) are a{" "}
      <strong className="font-semibold text-ink">{DEMO_LABEL}</strong>. Industry figures are public and link to their source.
    </p>
  );
}

export function UseCasesList() {
  const cited = [...new Set(USE_CASES.flatMap((u) => u.sources))].map(benchmark);
  return (
    <div className="mx-auto max-w-[1400px]">
      <PageHeader eyebrow="Demo" title="Use cases"
        description="Five stories on the demo bottling line. Each opens a guided walkthrough through the real screens." />
      <DemoNotice />
      <ol aria-label="Use cases" className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {USE_CASES.map((u, i) => {
          const headline = numbersFor(u.id).slice(-1)[0];
          return (
            <li key={u.id}>
              <Card className="flex h-full flex-col">
                <div className="flex-1 px-4 py-3">
                  <div className="text-xs text-ink-faint">Story {i + 1} of {USE_CASES.length}</div>
                  <h2 className="mt-0.5 text-sm font-semibold text-ink">{u.title}</h2>
                  <p className="mt-1 text-sm text-ink-muted">{u.summary}</p>
                </div>
                <NumberRow n={headline} />
                <div className="border-t border-line px-4 py-3">
                  <ButtonLink href={`/use-cases/${u.id}`} variant="primary" aria-label={`Open walkthrough: ${u.title}`}>
                    Open walkthrough
                  </ButtonLink>
                </div>
              </Card>
            </li>
          );
        })}
      </ol>
      <Card className="mt-6">
        <CardHeader title="Public figures behind the stories" subtitle="Quoted with source and year, not rounded up." />
        <ul className="divide-y divide-line">{cited.map((b) => <FigureItem key={b.id} b={b} />)}</ul>
      </Card>
    </div>
  );
}

export function UseCaseWalkthrough({ u }: { u: UseCase }) {
  const i = USE_CASES.findIndex((x) => x.id === u.id);
  const prev = USE_CASES[i - 1];
  const next = USE_CASES[i + 1];
  return (
    <div className="mx-auto max-w-[1400px]">
      <nav aria-label="Breadcrumb" className="mb-2 text-xs text-ink-muted">
        <Link href="/use-cases" className="hover:text-ink">Use cases</Link> <span aria-hidden>›</span> {u.title}
      </nav>
      <PageHeader eyebrow={`Story ${i + 1} of ${USE_CASES.length}`} title={u.title} description={u.situation} />
      <DemoNotice />
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_380px]">
        <Card>
          <CardHeader title="Walkthrough" subtitle="Open each screen in order. They are the real demo screens." />
          <ol aria-label="Walkthrough steps" className="divide-y divide-line">
            {u.steps.map((s, n) => (
              <li key={`${s.href}-${n}`} className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="flex min-w-0 gap-3">
                  <span aria-hidden className="mt-0.5 inline-flex size-6 shrink-0 items-center justify-center rounded-full bg-accent-soft text-xs font-semibold text-accent-strong">{n + 1}</span>
                  <div className="min-w-0">
                    <div className="text-xs text-ink-faint">{s.screen}</div>
                    <div className="text-sm font-semibold text-ink">{s.title}</div>
                    <p className="text-sm text-ink-muted">{s.body}</p>
                  </div>
                </div>
                <ButtonLink href={s.href} className="shrink-0 self-start sm:self-center">Open {s.screen}</ButtonLink>
              </li>
            ))}
          </ol>
        </Card>
        <div className="space-y-4">
          <Card>
            <CardHeader title="Result" subtitle="Every number shows where it comes from." />
            <div>{numbersFor(u.id).map((n) => <NumberRow key={n.key} n={n} />)}</div>
          </Card>
          <Card>
            <CardHeader title="Why it matters" />
            <ul className="divide-y divide-line">{u.sources.map((id) => <FigureItem key={id} b={benchmark(id)} />)}</ul>
          </Card>
        </div>
      </div>
      <nav aria-label="Other stories" className="mt-6 flex flex-wrap justify-between gap-2">
        {prev ? <ButtonLink href={`/use-cases/${prev.id}`} variant="ghost">Previous: {prev.title}</ButtonLink> : <span />}
        {next ? <ButtonLink href={`/use-cases/${next.id}`} variant="ghost">Next: {next.title}</ButtonLink>
          : <ButtonLink href="/use-cases" variant="ghost">All use cases</ButtonLink>}
      </nav>
    </div>
  );
}
