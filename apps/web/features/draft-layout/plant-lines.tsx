"use client";
/** Brief 343: the plant map draws lines too, so it names the ones whose drawing is still a draft. */
import { useEffect, useState } from "react";
import { draftLines } from "./api";

export function DraftLines({ plantId, lines }: { plantId: string; lines: ReadonlyArray<{ line_id: string; name: string }> }) {
  const [ids, setIds] = useState<string[]>([]);
  useEffect(() => {
    let live = true;
    draftLines(plantId).then((got) => { if (live) setIds(got); }, () => {});
    return () => { live = false; };
  }, [plantId]);
  const names = lines.filter((l) => ids.includes(l.line_id)).map((l) => l.name);
  if (!names.length) return null;
  return <p data-draft-notice role="note" className="text-sm text-ink"><strong>Draft: not to scale.</strong> {names.join(", ")}</p>;
}
