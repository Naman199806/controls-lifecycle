"use client";
/** An empty page that says what fills it and links to that import (brief 176): "No stops yet. Import your stop log to
 *  see minutes lost." One place for the words, so every page says the same thing (first-day-logic EMPTY_COPY). */
import { useEffect, useState } from "react";
import { ButtonLink, EmptyState } from "@/components/ui/primitives";
import { usePersona } from "@/features/personas/persona-provider";
import { API_CONFIGURED } from "@/lib/api";
import { emptyDemo, firstLineId, getFirstDayCounts } from "./first-day-api";
import { EMPTY_COPY, importerHref, type EmptyKind } from "./first-day-logic";

export function FirstDayEmpty({ kind, lineId = null }: { kind: EmptyKind; lineId?: string | null }) {
  const { homeLineId } = usePersona();
  const known = lineId ?? homeLineId;
  const [found, setFound] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    if (kind === "stops" && !known) firstLineId(null).then((id) => { if (live) setFound(id); }, () => {});
    return () => { live = false; };
  }, [kind, known]);
  const c = EMPTY_COPY[kind];
  return <EmptyState title={c.title} body={c.body}
    action={<ButtonLink variant="primary" href={importerHref(kind, known ?? found)} className="min-h-11 md:min-h-0">{c.cta}</ButtonLink>} />;
}

/** Shows the empty-page hint only while nothing of that kind is imported (for pages with no data of their own to test). */
export function FirstDayHint({ kind }: { kind: EmptyKind }) {
  const { homeLineId } = usePersona();
  const [none, setNone] = useState(false);
  useEffect(() => {
    let live = true;
    if (!API_CONFIGURED && !emptyDemo()) return;
    firstLineId(homeLineId).then((id) => getFirstDayCounts(id)).then((c) => { if (live) setNone(c[kind] === 0); }, () => {});
    return () => { live = false; };
  }, [kind, homeLineId]);
  return none ? <FirstDayEmpty kind={kind} /> : null;
}
