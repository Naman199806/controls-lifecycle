"use client";
/**
 * SPARETECH's values for one storeroom part, each with its citation. For the spares and risk views:
 * <SparetechFacts storeroomItemId={item.id} /> or, where only the part is known, <SparetechFacts catalogNumber={...} />. A source, never a verdict: our own rules still decide
 * lifecycle and compatibility. Renders nothing when SPARETECH has no confirmed or rule-matched data.
 */
import { useLoad } from "@/features/plants/use-load";
import { catalogFacts, partFacts } from "./api";
import { safeUrl } from "./logic";

export function SparetechFacts({ storeroomItemId, catalogNumber }: { storeroomItemId?: string; catalogNumber?: string }) {
  const { data } = useLoad(
    () => (storeroomItemId ? partFacts(storeroomItemId) : catalogNumber ? catalogFacts(catalogNumber) : Promise.resolve([])),
    [storeroomItemId, catalogNumber]);
  if (!data?.length) return null;
  return (
    <div className="space-y-2">
      {data.map((f) => (
        <figure key={f.link_id} className="rounded-md border border-line bg-surface-sunken px-3 py-2 text-xs">
          <figcaption className="mb-1 flex flex-wrap items-center gap-2 text-ink-muted">
            <span className="font-medium text-ink">Source: SPARETECH</span>
            <span>{f.status === "confirmed" ? "match confirmed by a person" : "matched by catalog number"}</span>
          </figcaption>
          <dl className="grid grid-cols-[max-content_1fr] gap-x-3 gap-y-0.5">
            {f.lifecycle && (<><dt className="text-ink-muted">Lifecycle (SPARETECH)</dt><dd className="text-ink">{f.lifecycle}</dd></>)}
            {f.manufacturer && (<><dt className="text-ink-muted">Manufacturer</dt><dd className="text-ink">{f.manufacturer}</dd></>)}
            {f.part_number && (<><dt className="text-ink-muted">Part number</dt><dd className="font-mono text-ink">{f.part_number}</dd></>)}
            {f.classification && (<><dt className="text-ink-muted">Classification</dt><dd className="font-mono text-ink">{f.classification}</dd></>)}
            {f.description && (<><dt className="text-ink-muted">Description</dt><dd className="text-ink">{f.description}</dd></>)}
          </dl>
          <p className="mt-1 text-ink-faint">
            {safeUrl(f.source_url) ? <a className="underline-offset-2 hover:underline" href={safeUrl(f.source_url)!} target="_blank" rel="noreferrer">{f.citation}</a> : f.citation}. {f.note}
          </p>
        </figure>
      ))}
    </div>
  );
}
