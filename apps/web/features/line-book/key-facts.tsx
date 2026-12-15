"use client";
/** The Key facts card (brief 202): the six to eight most important fields of a line or machine, from its book page. */
import Link from "next/link";
import { Card, CardHeader } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { book } from "./api";
import { enc, useActor } from "./bits";

export function KeyFactsCard({ pageId }: { pageId: string }) {
  const actor = useActor();
  const { data, error } = useLoad(() => book.keyFacts(pageId), [pageId, actor.id]);
  if (error != null || !data) return null;
  return (
    <Card data-testid="key-facts">
      <CardHeader title="Key facts" subtitle="From the approved sections of the line book. Open the page to read or change them." />
      <dl className="grid gap-x-6 gap-y-3 px-4 pb-4 sm:grid-cols-2 lg:grid-cols-4">
        {data.facts.map((f) => (
          <div key={f.key} data-fact={f.key}>
            <dt className="text-xs text-ink-muted">{f.label}</dt>
            <dd className="text-sm text-ink [overflow-wrap:anywhere]">{f.value ?? <span className="text-ink-muted">Not set</span>}</dd>
          </div>))}
      </dl>
    </Card>
  );
}

/** A compact card for a line or machine home: links to the book and the facts. */
export function KeyFactsOnHome({ line, machine }: { line?: string; machine?: string }) {
  const actor = useActor();
  const { data } = useLoad(async () => (machine ? await book.machinePage(machine) : await book.linePage(line!)), [line, machine, actor.id]);
  if (!data) return null;
  const href = machine ? `/machines/${enc(machine)}/book` : `/lines/${enc(line!)}/book`;
  return (
    <div className="mb-4" data-testid="key-facts-home">
      <KeyFactsCard pageId={data.id} />
      <p className="mt-1 text-right text-xs"><Link href={href} className="font-medium text-accent-strong hover:underline">Open the {machine ? "machine" : "line"} book</Link></p>
    </div>
  );
}
